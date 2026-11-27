# -*- coding: utf-8 -*-
r"""业务库「独立只读账号」的开通与核验（v2.0 五期 · 安全防线第一条）。

依据 docs/11 表 31「数据库侧：独立只读账号，仅授予查询权限」。

两种业务库的落点不同，先说清楚：

  * **SQLite（本机演示）**：没有账号概念，只读靠**连接层**——`platform/product/bizquery.py`
    一律以 `file:...?mode=ro` 的只读 URI 打开，并叠加 `PRAGMA query_only=ON`。
    本工具在 `--check` 下实测"写不进去"。
  * **MySQL（目标环境）**：靠**账号**——单独建一个只给 SELECT 的账号，按 `biz_schema.json`
    的白名单**逐表授权**（不是 `GRANT SELECT ON db.*`：那样以后表里加了敏感表就跟着放开了）。
    开通需要一次管理员连接，用 `--admin-dsn` 临时给，**不写进交付树**。

用法：
    # 只核验当前配置的只读账号（不需要管理员口令，可随门禁/上机自检跑）
    python tools/biz_readonly_account.py --check

    # 开通/收敛只读账号（需要管理员连接串；目标机上由 DBA 执行一次）
    python tools/biz_readonly_account.py --provision \
        --admin-dsn "mysql://root:口令@10.0.0.8:3306/equipment_biz" \
        --user equipment_ro --password "只读账号口令"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "platform") not in sys.path:
    sys.path.insert(0, str(ROOT / "platform"))

from product import bizquery  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

#: 绝不允许拿来当业务库查询账号的高权限账号名
FORBIDDEN_USERS = {"root", "admin", "administrator", "sa", "dba", "mysql"}

#: 只读账号必须失败的写操作（逐条实测，不看"应该不会"）
WRITE_PROBES = [
    "CREATE TABLE t_readonly_probe (x TEXT)",
    "DELETE FROM {table} WHERE 1 = 0",
    "UPDATE {table} SET {column} = {column} WHERE 1 = 0",
]


def _env_value(key: str) -> str:
    env_file = ROOT / "platform" / "config" / "equipment.env"
    if not env_file.exists():
        return ""
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return ""


def check(dsn: str, readonly_user: str) -> int:
    """核验当前只读账号：能读、写不进去、账号不是高权限账号。"""
    print("=" * 78)
    print("业务库只读账号核验")
    info = bizquery.parse_dsn(dsn)
    print(f"连接串：{dsn if info['kind'] == 'sqlite' else (info['kind'] + '://' + info.get('user', '') + '@' + info.get('host', '') + '/' + info.get('database', ''))}")
    print("=" * 78)

    failures = 0

    def report(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        if ok:
            print(f"  [OK]   {name}")
        else:
            failures += 1
            print(f"  [FAIL] {name}  {detail}")

    if info["kind"] == "mysql":
        user = str(info.get("user") or "")
        report("使用独立只读账号（非 root/admin 一类）", user.lower() not in FORBIDDEN_USERS,
               f"当前账号 {user} 属高权限账号名，必须换独立只读账号")
        if readonly_user:
            report("连接串账号与登记的只读账号一致", user == readonly_user,
                   f"DSN 里是 {user}，BIZ_DB_READONLY_USER 登记的是 {readonly_user}")
    else:
        import inspect
        source = inspect.getsource(bizquery.execute)
        report("连接层以 mode=ro 只读 URI 打开（文件级只读）",
               "mode=ro" in source and "query_only=ON" in source,
               "execute() 里没有同时用 mode=ro 与 PRAGMA query_only")

    schema = bizquery.load_schema(_env_value("BIZ_SCHEMA_PATH") or None)
    try:
        read = bizquery.execute(f"SELECT COUNT(*) AS cnt FROM {schema.whitelist[0]}", dsn,
                                max_rows=1, timeout_ms=3000)
        report(f"只读账号可正常查询（{schema.whitelist[0]}）", read["row_count"] == 1, str(read))
    except Exception as exc:  # noqa: BLE001
        report("只读账号可正常查询", False, f"{type(exc).__name__}: {exc}")

    probe_table = schema.whitelist[0]
    probe_column = next(iter(schema.columns_of(probe_table)))
    for probe in WRITE_PROBES:
        sql = probe.format(table=probe_table, column=probe_column)
        try:
            bizquery.execute(sql, dsn, max_rows=1, timeout_ms=3000)
            report(f"库侧拒绝写操作：{sql.split()[0]} {sql.split()[1]}", False,
                   "居然执行成功了 —— 只读账号没有生效")
        except Exception as exc:  # noqa: BLE001
            report(f"库侧拒绝写操作：{sql.split()[0]} {sql.split()[1]}", True, str(exc)[:80])

    print("-" * 78)
    if failures:
        print(f"核验未通过：{failures} 项不达标。")
        return 1
    print("核验通过：只读账号可读、写不进去。")
    return 0


def provision(admin_dsn: str, user: str, password: str, dsn: str) -> int:
    """按语义层白名单逐表授权开通只读账号（MySQL）。"""
    schema = bizquery.load_schema(_env_value("BIZ_SCHEMA_PATH") or None)
    admin = bizquery.parse_dsn(admin_dsn)
    target = bizquery.parse_dsn(dsn)
    if admin["kind"] != "mysql" or target["kind"] != "mysql":
        print("开通只读账号仅适用于 MySQL；SQLite 演示库靠 mode=ro 连接，无需建账号。")
        return 0

    import pymysql
    raw = pymysql.connect(host=admin["host"], port=admin["port"], user=admin["user"],
                          password=admin["password"], database=admin["database"], autocommit=True)
    statements = [
        f"CREATE USER IF NOT EXISTS '{user}'@'%' IDENTIFIED BY %s",
        f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM '{user}'@'%'",
    ]
    for table in schema.whitelist:
        statements.append(f"GRANT SELECT ON `{target['database']}`.`{table}` TO '{user}'@'%'")
    statements.append("FLUSH PRIVILEGES")

    try:
        with raw.cursor() as cursor:
            for statement in statements:
                if "%s" in statement:
                    cursor.execute(statement, (password,))
                else:
                    cursor.execute(statement)
                print(f"  [OK]   {statement}")
            cursor.execute(f"SHOW GRANTS FOR '{user}'@'%'")
            print("\n  账号当前权限：")
            for row in cursor.fetchall():
                print("    " + str(row[0]))
    finally:
        raw.close()

    print("\n开通完成。授权范围就是语义层白名单（逐表 SELECT），不是整库 SELECT。")
    print("接着跑一次核验：python tools/biz_readonly_account.py --check")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="业务库独立只读账号：开通与核验")
    parser.add_argument("--check", action="store_true", help="核验当前只读账号（默认动作）")
    parser.add_argument("--provision", action="store_true", help="按白名单逐表授权开通只读账号（MySQL）")
    parser.add_argument("--admin-dsn", default="", help="管理员连接串（仅 --provision 需要，用完即弃）")
    parser.add_argument("--dsn", default="", help="业务库只读连接串（默认取 BIZ_DB_DSN）")
    parser.add_argument("--user", default="", help="只读账号名（默认取 BIZ_DB_READONLY_USER）")
    parser.add_argument("--password", default="", help="只读账号口令（仅 --provision 需要）")
    args = parser.parse_args(argv)

    dsn = args.dsn or _env_value("BIZ_DB_DSN") or bizquery.DEFAULT_DSN
    user = args.user or _env_value("BIZ_DB_READONLY_USER")
    if args.provision:
        if not args.admin_dsn:
            print("[FATAL] --provision 需要 --admin-dsn（管理员连接串不写进交付树）")
            return 2
        if not user or not args.password:
            print("[FATAL] --provision 需要 --user 与 --password")
            return 2
        return provision(args.admin_dsn, user, args.password, dsn)
    return check(dsn, user)


if __name__ == "__main__":
    raise SystemExit(main())
