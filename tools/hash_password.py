"""生成 `PRODUCT_USERS` 可用的口令哈希（ADR-D93）。

用法
    # 单个：交互输入（不回显）
    python tools/hash_password.py --user admin

    # 单个：命令行给（会进 shell 历史，仅演示/自检用）
    python tools/hash_password.py --user admin --password admin123

    # 直接输出整行 PRODUCT_USERS（三个账号一次生成）
    python tools/hash_password.py --preset default

    # 校验一个哈希串是否匹配某个口令
    python tools/hash_password.py --verify 'pbkdf2_sha256$600000$...' --password admin123

输出格式与 `platform/product/credentials.py` 一致：
    pbkdf2_sha256$<迭代次数>$<salt-base64>$<hash-base64>

为什么要有这个脚本
    口令哈希是单向的，**只能生成、不能反查**。现场要把 `PRODUCT_USERS` 里的明文换成哈希，
    就得有一个能在目标机上跑（标准库、无依赖）的生成器。
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "platform") not in sys.path:
    sys.path.insert(0, str(ROOT / "platform"))

from product.credentials import PBKDF2_ITERATIONS, hash_password, is_hashed, verify_password  # noqa: E402

#: 与 `api/common.py::users()` 的缺省值一致，方便一次替换
PRESET = (
    ("admin", "系统管理员", "admin"),
    ("auditor", "质量审核员", "auditor"),
    ("guest", "业务用户", "user"),
)


def _read_password(explicit: str) -> str:
    if explicit:
        return explicit
    first = getpass.getpass("口令（不回显）：")
    second = getpass.getpass("再输一次：")
    if first != second:
        raise SystemExit("两次输入不一致")
    if not first:
        raise SystemExit("口令不能为空")
    return first


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 PRODUCT_USERS 的口令哈希（ADR-D93）")
    parser.add_argument("--user", help="账号名（单个生成）")
    parser.add_argument("--password", default="", help="口令；不传则交互输入（推荐）")
    parser.add_argument("--display", default="", help="显示名（单个生成时可选）")
    parser.add_argument("--role", default="user", help="角色：admin / auditor / user")
    parser.add_argument("--preset", action="store_true", help="生成 admin/auditor/guest 三行整串")
    parser.add_argument("--verify", default="", help="校验一个哈希串是否匹配 --password")
    parser.add_argument("--iterations", type=int, default=PBKDF2_ITERATIONS,
                        help=f"PBKDF2 迭代次数（默认 {PBKDF2_ITERATIONS}）")
    args = parser.parse_args(argv)

    if args.verify:
        # 允许直接粘 `PRODUCT_USERS` 的一整段（user:hash:display:role）——现场最常见的就是
        # 从配置里复制一行来验，要求他手工切出哈希串是多余的。
        # 哈希串本身是 base64，不含 `:`，所以按 `:` 切分不会误伤。
        stored = args.verify
        if ":" in stored and "$" in stored:
            parts = stored.split(":")
            if len(parts) >= 2:
                stored = parts[1]
        passed, needs_upgrade = verify_password(args.password, stored)
        print(f"匹配={passed} 明文条目={needs_upgrade}")
        return 0 if passed else 1

    if args.preset:
        rows = []
        for name, display, role in PRESET:
            password = _read_password("")
            rows.append(f"{name}:{hash_password(password, args.iterations)}:{display}:{role}")
        print("\nPRODUCT_USERS=" + ",".join(rows))
        print("\n# 直接替换 platform/config/equipment.env 里的 PRODUCT_USERS 整行即可（重启生效）")
        return 0

    if not args.user:
        parser.error("需要 --user，或使用 --preset / --verify")

    password = _read_password(args.password)
    digest = hash_password(password, args.iterations)
    assert is_hashed(digest)
    display = args.display or args.user
    print(f"{args.user}:{digest}:{display}:{args.role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
