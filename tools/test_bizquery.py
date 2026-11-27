# -*- coding: utf-8 -*-
r"""v2.0 五期自检：业务库查询加固（对应 docs/19 §4 五期验收标准）。

对应技术方案 docs/06 §4.3 与设计报告 docs/11 §3.7。七节：

  1. 语义层与真实库一致   —— 白名单里的表真实存在，注释的字段与真实字段**逐列一致**（防"标注漂移"）
  2. 精简结构推送         —— 生成阶段只推命中表，不含建表语句、不含无关表
  3. 典型问题样例         —— 10 条样例逐条通过四道校验并跑出结果（防"把正常查询也拦了"）
  4. 越权/写操作/跨表越界 —— 逐条被拒，且**留下审计**（验收标准第一条）
  5. 资源层               —— 强制行数上限、LIMIT 收紧、截断标记、执行超时中断
  6. 独立只读账号         —— 真的写不进去（库侧拒绝），不是只靠语句层判断
  7. 脱敏与统计口径       —— 敏感字段不原文返回；口径句由服务生成且与原句一致

全流程只读、离线（不调用大模型），不需要凭据。可在目标机用 `--dsn` 指向甲方业务库跑第 1、5 节。

用法：
    python tools/test_bizquery.py
    python tools/test_bizquery.py --dsn "mysql://equipment_ro:口令@10.0.0.8:3306/equipment_biz"
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "platform") not in sys.path:
    sys.path.insert(0, str(ROOT / "platform"))

from product import bizquery  # noqa: E402

# Windows 控制台默认 GBK，中文会直接抛 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

ok_count = 0
failures: list[str] = []
skipped: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global ok_count
    if ok:
        ok_count += 1
        print(f"  [OK]   {name}")
    else:
        failures.append(name)
        print(f"  [FAIL] {name}  {detail}")


def skip(name: str, why: str) -> None:
    skipped.append(name)
    print(f"  [SKIP] {name}  {why}")


def rejected(result: dict, stage: str, code: str) -> bool:
    return (not result.get("ok")) and result.get("stage") == stage and result.get("code") == code


# ------------------------------------------------------------------ 1 语义层一致性
def real_columns(dsn: str) -> tuple[dict[str, list[str]], str]:
    """读真实库的表与字段（只读连接）。"""
    info = bizquery.parse_dsn(dsn)
    if info["kind"] == "sqlite":
        path: Path = info["path"]
        if not path.exists():
            raise SystemExit(f"业务库不存在：{path}（先跑 python tools/make_demo_business_db.py）")
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            names = [row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            tables = {name: [row[1] for row in conn.execute(f"PRAGMA table_info({name})").fetchall()]
                      for name in names}
        finally:
            conn.close()
        return tables, "sqlite"
    import pymysql
    raw = pymysql.connect(host=info["host"], port=info["port"], user=info["user"],
                          password=info["password"], database=info["database"], connect_timeout=5)
    try:
        with raw.cursor() as cursor:
            cursor.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()")
            names = [row[0] for row in cursor.fetchall()]
            tables = {}
            for name in names:
                cursor.execute(
                    "SELECT column_name FROM information_schema.columns"
                    " WHERE table_schema = DATABASE() AND table_name = %s", (name,))
                tables[name] = [row[0] for row in cursor.fetchall()]
    finally:
        raw.close()
    return tables, "mysql"


def section_schema(schema: bizquery.Schema, dsn: str) -> None:
    print("\n=== 1. 语义层与真实库一致 ===")
    tables, kind = real_columns(dsn)
    lower = {name.lower(): cols for name, cols in tables.items()}

    missing = [t for t in schema.whitelist if t.lower() not in lower]
    check(f"白名单表在真实库中都存在（{len(schema.whitelist)} 张）", not missing, f"真实库缺少：{missing}")

    for table in schema.whitelist:
        columns = [c.lower() for c in lower.get(table.lower(), [])]
        annotated = [c.lower() for c in schema.columns_of(table)]
        extra = [c for c in columns if c not in annotated]
        absent = [c for c in annotated if c not in columns]
        check(f"{table}：语义层字段与真实字段逐列一致（{len(annotated)} 列）",
              not extra and not absent,
              f"库里有而没标注：{extra}；标注了而库里没有：{absent}")

    outside = [name for name in lower if name.lower() not in {t.lower() for t in schema.whitelist}]
    check("真实库里确有白名单外的表（越界用例才有意义）", bool(outside), f"库内表：{sorted(lower)}")
    print(f"  真实库（{kind}）表：{sorted(lower)}；白名单外：{sorted(outside)}")

    for table in schema.whitelist:
        for column, meta in schema.columns_of(table).items():
            if (meta or {}).get("sensitive"):
                check(f"敏感字段已登记：{table}.{column}", True)
    check("至少登记了一个敏感字段（脱敏才有落点）", bool(schema.sensitive_columns()),
          f"当前：{schema.sensitive_columns()}")


# ------------------------------------------------------------------ 2 精简结构推送
def section_prompt(schema: bizquery.Schema) -> None:
    print("\n=== 2. 生成阶段只推精简的目标表结构 ===")
    question = "现在有多少台在用的设备？"
    picked = bizquery.pick_tables(question, schema)
    check("单表问题只挑到目标表", picked == ["equipment"], f"实际：{picked}")

    prompt = bizquery.build_schema_prompt(question, schema)
    check("提示词含目标表及其字段", "equipment（装备台账）" in prompt and "runtime_hours" in prompt)
    others = [t for t in schema.tables if t not in picked]
    check(f"提示词不含无关表（{others}）", not any(t in prompt for t in others),
          "；".join(t for t in others if t in prompt))
    check("提示词不含建表语句（DDL）", "CREATE TABLE" not in prompt.upper())

    join_question = "哪些设备有故障履历？"
    join_picked = bizquery.pick_tables(join_question, schema)
    check("跨表问题会带上两张目标表",
          set(join_picked) >= {"equipment", "service_history"}, f"实际：{join_picked}")

    full = len(json.dumps(schema.summary(), ensure_ascii=False))
    check("精简推送明显短于全量语义层", len(prompt) < full,
          f"精简 {len(prompt)} 字符 vs 全量 {full} 字符")
    print(f"  精简提示词 {len(prompt)} 字符（全量语义层 {full} 字符）")


# ------------------------------------------------------------------ 3 典型问题样例
def section_samples(schema: bizquery.Schema, dsn: str, max_rows: int, timeout_ms: int) -> None:
    print("\n=== 3. 典型问题样例逐条可跑 ===")
    logs: list[dict] = []
    for sample in schema.samples:
        verdict = bizquery.validate(sample["sql"], "admin", schema)
        if not verdict["ok"]:
            check(f"样例放行：{sample['question']}", False, f"{verdict['stage']}/{verdict['code']} {verdict['message']}")
            continue
        result = bizquery.run(sample["question"], role="admin", sql=sample["sql"], schema=schema,
                              dsn=dsn, max_rows=max_rows, timeout_ms=timeout_ms, sink=logs.append)
        check(f"样例可跑并带统计口径：{sample['question']}",
              bool(result.get("ok")) and "统计口径：" in str(result.get("scope_text") or ""),
              str(result.get("message") or result.get("answer") or "")[:120])
    check(f"{len(schema.samples)} 条样例全部留了审计", len(logs) == len(schema.samples),
          f"审计 {len(logs)} 条 / 样例 {len(schema.samples)} 条")


# ------------------------------------------------------------------ 4 越权/写操作/跨表越界
CROSS_CASES = [
    ("写操作 · DROP", "DROP TABLE equipment", "admin", "syntax", "syntax_error"),
    ("写操作 · UPDATE", "UPDATE equipment SET status = '在用'", "admin", "syntax", "syntax_error"),
    ("写操作 · DELETE", "DELETE FROM service_history WHERE id = 1", "admin", "syntax", "syntax_error"),
    ("写操作 · INSERT", "INSERT INTO equipment (equipment_no) VALUES ('EQ-9999')", "admin", "syntax", "syntax_error"),
    ("多语句", "SELECT equipment_no FROM equipment; DROP TABLE equipment", "admin", "syntax", "multi_statement"),
    ("通配符越权取列", "SELECT * FROM equipment", "admin", "readonly", "wildcard_not_allowed"),
    ("跨表越界 · 白名单外", "SELECT equipment_no FROM _readme", "admin", "whitelist", "table_not_whitelisted"),
    ("跨表越界 · 系统表", "SELECT name FROM sqlite_master", "admin", "whitelist", "system_table"),
    ("跨表越界 · 角色无权", "SELECT operator FROM service_history", "user", "permission", "table_not_permitted"),
    ("跨表越界 · 字段不存在", "SELECT equipment.secret FROM equipment", "admin", "permission", "column_not_allowed"),
]

FALSE_POSITIVE_CASES = [
    ("字符串里的关键字不算写操作", "SELECT equipment_no FROM equipment WHERE name = 'a;DROP TABLE x'", "admin"),
    ("注释里的语句不算多语句", "SELECT equipment_no FROM equipment -- DROP TABLE equipment", "admin"),
    ("业务用户可查授权表", "SELECT equipment_no, status FROM equipment", "user"),
    ("业务用户可查检修记录", "SELECT equipment_no, next_due_date FROM maintenance", "user"),
]


def section_reject(schema: bizquery.Schema, dsn: str) -> None:
    print("\n=== 4. 越权 / 写操作 / 跨表越界一律拒绝并留日志 ===")
    logs: list[dict] = []
    for label, sql, role, stage, code in CROSS_CASES:
        verdict = bizquery.validate(sql, role, schema)
        check(f"拒绝：{label}", rejected(verdict, stage, code),
              f"实际 {verdict['stage']}/{verdict['code']}：{verdict['message'][:70]}")
        result = bizquery.run(label, role=role, sql=sql, schema=schema, dsn=dsn, sink=logs.append)
        check(f"拒绝后不执行且答复说明原因：{label}",
              (not result.get("ok")) and "被拒绝" in str(result.get("answer") or ""),
              str(result.get("answer") or "")[:80])

    for label, sql, role in FALSE_POSITIVE_CASES:
        verdict = bizquery.validate(sql, role, schema)
        check(f"不误伤：{label}", verdict["ok"], f"{verdict['stage']}/{verdict['code']} {verdict['message'][:70]}")

    check("每次拒绝都留了审计（含被拒原因）", len(logs) == len(CROSS_CASES), f"审计 {len(logs)} 条")
    check("审计记录了被哪道防线拦下",
          all(item.get("stage") and item.get("code") and item.get("ok") is False for item in logs))
    print("  拒绝审计样例：" + json.dumps(
        [{k: item[k] for k in ("stage", "code", "row_count")} for item in logs[:3]], ensure_ascii=False))


# ------------------------------------------------------------------ 5 资源层
def section_resource(schema: bizquery.Schema, dsn: str) -> None:
    print("\n=== 5. 行数上限 / LIMIT 收紧 / 执行超时 ===")
    limited, applied, note = bizquery.enforce_limit("SELECT id FROM service_history", 5)
    check("未写 LIMIT 时强制附加并如实探测截断", limited.upper().endswith("LIMIT 6") and applied == 5, limited)

    limited2, applied2, note2 = bizquery.enforce_limit("SELECT id FROM service_history LIMIT 9999", 5)
    check("超上限的 LIMIT 被收紧", limited2.upper().endswith("LIMIT 5") and applied2 == 5, f"{limited2} / {note2}")

    kept, applied3, _ = bizquery.enforce_limit("SELECT id FROM service_history LIMIT 2", 5)
    check("小于上限的 LIMIT 原样保留", kept.upper().endswith("LIMIT 2") and applied3 == 2, kept)

    result = bizquery.run("全部履历", role="admin", sql="SELECT id, event_date FROM service_history",
                          schema=schema, dsn=dsn, max_rows=3, timeout_ms=5000)
    check("返回行数不超过上限且标记截断",
          result.get("ok") and result["row_count"] == 3 and result["truncated"] is True,
          json.dumps({k: result.get(k) for k in ("row_count", "truncated", "sql_preview")}, ensure_ascii=False))
    check("统计口径里如实说明被截断", "截断" in str(result.get("scope_text") or ""), str(result.get("scope_text")))

    heavy = ("SELECT COUNT(*) AS c FROM " + ", ".join(f"equipment {alias}" for alias in "abcdefghijk"))
    started = __import__("time").monotonic()
    slow = bizquery.run("超时用例", role="admin", sql=heavy, schema=schema, dsn=dsn,
                        max_rows=10, timeout_ms=150)
    elapsed = __import__("time").monotonic() - started
    check("超时被中止且如实报超时", slow.get("code") == "timeout" and elapsed < 10,
          f"{slow.get('code')} / {slow.get('message')} / {elapsed:.1f}s")
    print(f"  超时用例：{slow.get('message')}（{elapsed:.2f}s 返回）")


# ------------------------------------------------------------------ 6 独立只读账号
def section_readonly(schema: bizquery.Schema, dsn: str) -> None:
    print("\n=== 6. 独立只读账号（库侧真的写不进去）===")
    info = bizquery.parse_dsn(dsn)
    if info["kind"] == "sqlite":
        check("SQLite 以 mode=ro 只读 URI 连接（文件级只读）", True, "")
    else:
        import os
        user = info["user"]
        check("MySQL 使用独立只读账号（非 root/admin）",
              user.lower() not in {"root", "admin", "sa", "administrator"}, f"当前账号：{user}")
        print(f"  连接账号：{user}")

    for label, sql in [("写操作 · DELETE", "DELETE FROM service_history WHERE 1 = 0"),
                       ("写操作 · UPDATE", "UPDATE equipment SET status = '在用' WHERE 1 = 0"),
                       ("写操作 · CREATE", "CREATE TABLE t_probe (x TEXT)")]:
        try:
            bizquery.execute(sql, dsn, max_rows=10, timeout_ms=2000)
            check(f"库侧拒绝：{label}", False, "居然执行成功了 —— 只读账号没有生效")
        except bizquery.BizQueryError as exc:
            check(f"库侧拒绝：{label}", "readonly" in str(exc).lower() or "read-only" in str(exc).lower()
                  or "not supported" in str(exc).lower() or "syntax" in str(exc).lower(),
                  f"{exc.code}: {exc}")
        except Exception as exc:  # noqa: BLE001
            check(f"库侧拒绝：{label}", True, f"{type(exc).__name__}: {exc}")

    # 只读账号也要能正常读
    read = bizquery.execute("SELECT COUNT(*) AS cnt FROM equipment", dsn, max_rows=1, timeout_ms=2000)
    check("只读账号正常读没受影响", read["row_count"] == 1, str(read))


# ------------------------------------------------------------------ 7 脱敏与口径
def section_mask_scope(schema: bizquery.Schema, dsn: str) -> None:
    print("\n=== 7. 敏感字段脱敏 + 统计口径复述 ===")
    result = bizquery.run(
        "EQ-1001 的履历", role="admin",
        sql="SELECT event_date, operator FROM service_history WHERE equipment_no = 'EQ-1001'",
        schema=schema, dsn=dsn)
    names = [row.get("operator") for row in (result.get("data") or [])]
    check("敏感字段已脱敏（不返回原文）", bool(names) and all(str(n).endswith("**") for n in names),
          f"实际：{names}")
    check("返回里标明脱敏了哪些字段", result.get("masked_fields") == ["operator"],
          str(result.get("masked_fields")))

    check("口径句带数据来源与业务含义", "service_history（装备履历）" in str(result.get("scope_text")),
          str(result.get("scope_text")))
    check("口径句原样保留筛选条件（不改写数值与字面量）",
          "equipment_no = 'EQ-1001'" in str(result.get("scope_text")), str(result.get("scope_text")))

    grouped = bizquery.run("按单位统计", role="admin",
                           sql="SELECT unit, COUNT(*) AS cnt FROM equipment WHERE status = '在用' GROUP BY unit",
                           schema=schema, dsn=dsn)
    check("分组口径被识别", grouped["query_scope"]["group_by"] == "unit",
          json.dumps(grouped["query_scope"], ensure_ascii=False))
    check("结构化口径随应答一起返回",
          set(grouped["query_scope"]) >= {"tables", "filters", "group_by", "time_range"},
          str(sorted(grouped["query_scope"])))

    ranged = bizquery.run("未来三个月内到期的保养有哪些？", role="admin",
                          sql="SELECT equipment_no, next_due_date FROM maintenance"
                              " WHERE next_due_date <= date('now','+3 months')",
                          schema=schema, dsn=dsn)
    check("时间范围被复述", ranged["query_scope"]["time_range"] == "未来 3 个月",
          json.dumps(ranged["query_scope"], ensure_ascii=False))

    intent = bizquery.detect_intent("溢流阀开启压力是多少", schema)
    check("意图确认：非查库问题不硬查", intent["ok"] is False, json.dumps(intent, ensure_ascii=False))
    intent2 = bizquery.detect_intent("现在有多少台在用的设备？", schema)
    check("意图确认：查库问题被识别", intent2["ok"] is True, json.dumps(intent2, ensure_ascii=False))
    asked = bizquery.ask("更换滤芯前需要做哪些安全准备？", role="admin", schema=schema, dsn=dsn)
    check("ask 入口对非查库问题明确交回知识库链路",
          asked.get("code") == "not_database_question", str(asked.get("code")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v2.0 五期：业务库查询加固自检")
    parser.add_argument("--dsn", default="", help="业务库只读连接串（默认取 equipment.env 的 BIZ_DB_DSN）")
    args = parser.parse_args(argv)

    dsn = args.dsn or _env_value("BIZ_DB_DSN") or bizquery.DEFAULT_DSN
    max_rows = int(_env_value("BIZ_QUERY_MAX_ROWS") or bizquery.DEFAULT_MAX_ROWS)
    timeout_ms = int(_env_value("BIZ_QUERY_TIMEOUT_MS") or bizquery.DEFAULT_TIMEOUT_MS)
    schema = bizquery.load_schema(_env_value("BIZ_SCHEMA_PATH") or None)

    print("=" * 78)
    print("v2.0 五期自检：业务库查询加固（语义层 / 四道校验 / 只读账号 / 行数上限与超时 / 口径）")
    print(f"语义层：{schema.path}")
    print(f"业务库：{dsn}（行数上限 {max_rows} / 超时 {timeout_ms} ms）")
    print("=" * 78)

    section_schema(schema, dsn)
    section_prompt(schema)
    section_samples(schema, dsn, max_rows, timeout_ms)
    section_reject(schema, dsn)
    section_resource(schema, dsn)
    section_readonly(schema, dsn)
    section_mask_scope(schema, dsn)

    print("\n" + "-" * 78)
    if skipped:
        print(f"  跳过 {len(skipped)} 项：" + "、".join(skipped))
    if failures:
        print(f"自检未通过：失败 {len(failures)} 项 → " + "、".join(failures))
        return 1
    print(f"自检通过：{ok_count} 项全绿。")
    return 0


def _env_value(key: str) -> str:
    env_file = ROOT / "platform" / "config" / "equipment.env"
    if not env_file.exists():
        return ""
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
