"""账号口令的加盐哈希（ADR-D93，标准库实现，不引依赖）。

为什么需要
    `PRODUCT_USERS` 一直是 `admin:admin123:系统管理员:admin` 这样的明文，随
    `platform/config/equipment.env` 一起进了 git 并推到公网。口令是**只需校验、不需还原**的
    凭据，正确做法是存单向哈希，而不是存原文。

为什么是 PBKDF2 而不是 bcrypt/argon2
    产品 venv 只有 21 个包、要交付到麒麟 ARM64 离线单机，**不能引入新依赖**。
    `hashlib.pbkdf2_hmac` 是标准库，且是 NIST SP 800-132 认可的 KDF。
    代价是抗 GPU 能力弱于 argon2id，所以用足够高的迭代次数补足（见 `PBKDF2_ITERATIONS`）。

存储格式（单行、可读、可人工核对）
    ``pbkdf2_sha256$<迭代次数>$<salt-base64>$<hash-base64>``
    前缀带算法名，将来换算法（例如真有 argon2 依赖时）可以按前缀分派，老格式继续可验。

**兼容旧明文**：现场已有明文配置，升级不能把人锁在门外。`verify_password` 对不带前缀的
值按明文比较并返回 ``needs_upgrade=True``，由调用方决定是否替换（默认只告警，不擅自改文件）。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from typing import Tuple

#: PBKDF2-HMAC-SHA256 迭代次数。取 OWASP 2023 推荐值 600,000：
#: 本机（x86）实测 66-71 ms，麒麟 ARM64 估算约 160 ms。登录是低频人工动作，这个延迟无感；
#: 同时它把离线爆破的单次成本抬高了三个数量级。
#: 注意：它**不能替代**登录速率限制——高迭代反而会把爆破放大成 CPU 耗尽，两者必须配套。
PBKDF2_ITERATIONS = 600_000
#: 算法前缀（格式的一部分，不要改）
ALGORITHM = "pbkdf2_sha256"
#: 盐长度：16 字节（128 位），每个口令独立随机
SALT_BYTES = 16
#: 严格格式：`pbkdf2_sha256$迭代次数$salt$hash`。
#: base64 用 **urlsafe 字母表并去掉 padding** —— `,` 与 `:` 都不在字母表里，
#: 因此整串可以安全地嵌进 `PRODUCT_USERS` 的 `用户名:口令:显示名:角色` 而不会被切错。
_STORED_RE = re.compile(r"^pbkdf2_sha256\$(\d{4,9})\$([A-Za-z0-9_\-]{10,64})\$([A-Za-z0-9_\-]{20,128})$")


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    """生成可直接写进 `PRODUCT_USERS` 的哈希串。"""
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), salt, int(iterations))
    return f"{ALGORITHM}${int(iterations)}${_b64(salt)}${_b64(digest)}"


def is_hashed(stored: str) -> bool:
    """是否已是哈希格式（用于启动时统计「还有几条明文」）。"""
    return str(stored or "").startswith(ALGORITHM + "$")


def verify_password(password: str, stored: str) -> Tuple[bool, bool]:
    """校验口令，返回 ``(是否通过, 是否需要升级为哈希)``。

    三种情况：
      * 明文（旧配置）：按常量时间比较，通过则 ``needs_upgrade=True``；
      * 哈希：按存储里的迭代次数重算（**不读当前常量**，否则改常量会让老口令全部失效）；
      * 格式损坏：**拒绝**，不回落明文。回落等于「把哈希格式打错一个字符就能绕过口令」。
    """
    stored = str(stored or "")
    if not stored:
        return False, False
    if not is_hashed(stored):
        # **必须 encode 成 bytes 再比**：`hmac.compare_digest` 对含非 ASCII 字符的 str
        # 会抛 TypeError（Python 的已知限制），而口令完全可能是中文。
        # 这个坑由离线自检抓到——模块单测当时全用 ASCII 口令，漏了。
        return hmac.compare_digest(stored.encode("utf-8"),
                                   str(password or "").encode("utf-8")), True
    if not _STORED_RE.match(stored):
        # 格式不合规**一律拒绝**，绝不回落明文比较：
        # 回落等于「把哈希串改坏一个字符就能绕过口令校验」，比不加密更糟。
        return False, False
    _, raw_iterations, raw_salt, raw_digest = stored.split("$")
    try:
        iterations = int(raw_iterations)
        salt = _unb64(raw_salt)
        expected = _unb64(raw_digest)
    except (TypeError, ValueError):
        return False, False
    if iterations <= 0 or not salt or not expected:
        return False, False
    actual = hashlib.pbkdf2_hmac("sha256", str(password or "").encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected), False


def plaintext_accounts(raw: str) -> list:
    """从 `PRODUCT_USERS` 原串里挑出仍为明文口令的账号名（启动告警用，不打印口令）。"""
    names = []
    for item in str(raw or "").split(","):
        parts = [part.strip() for part in item.split(":")]
        if len(parts) >= 2 and parts[0] and not is_hashed(parts[1]):
            names.append(parts[0])
    return names
