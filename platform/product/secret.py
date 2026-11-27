"""资料密级与用户密级上限（docs/18 §3.8 元数据 / §7.2 安全与保密设计）。

四档：公开 < 内部 < 秘密 < 机密。

三条口径（2026-10-21 甲方确认，见 docs/16 ADR-D71）：
1. **资料侧**：入库时从文档头抓「密级：X」；抓不到按「内部」并标 ``secret_source=default``；
   识别不出的非空值按「机密」处理（宁严勿松，避免写错一个字就变成全员可见）。
2. **用户侧**：``PRODUCT_USER_SECRETS=alice:秘密,bob:内部``；未配置的人按角色缺省——
   管理员/审核员 = 机密，其余 = 内部。配置值非法时退回角色缺省（只收紧，不放宽）。
3. **判定**：``rank(资料) <= rank(用户上限)`` 才可见；比较用秩，不用字符串。

本模块只依赖标准库，服务端、入库流水线、自检共用同一份口径。
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from typing import Any, Dict, Optional

#: 四档由低到高（顺序即秩，不要随意调整）
LEVELS = ("公开", "内部", "秘密", "机密")
RANK = {level: index for index, level in enumerate(LEVELS)}

#: 资料未定级时的默认档（不是「公开」——没标不等于谁都能看）
DEFAULT_DOC_LEVEL = "内部"
HIGHEST = LEVELS[-1]

#: 文档头里可能出现的别名（只收语义明确的；其余交给 _STRICT 判定）
_ALIASES = {
    "非密": "公开",
    "公开级": "公开",
    "内部级": "内部",
    "秘密级": "秘密",
    "机密级": "机密",
    "绝密": "机密",
    "绝密级": "机密",
}

#: 严格识别：只有这四个词（含别名）才认；不认的值由调用方决定从严还是从宽
_STRICT = {**{level: level for level in LEVELS}, **_ALIASES}

#: 文档头密级行：``| 密级 | 内部 |`` / ``密级：秘密`` / ``保密等级：公开``。
#: 不在「密级」后放宽到任意字符，避免把正文里「密级为内部的资料……」当成文档定级。
_HEADER_RE = re.compile(
    r"(?:密\s*级|保密等级)\s*[|｜:：]\s*[|｜]?\s*(公开|非密|内部|秘密|机密|绝密)(?:级)?"
)

#: docx 表格被拼成「密级 内部」（单元格之间只剩空格）时用宽松版；只在**正文前 800 字**内兜底
#: （够覆盖封面 + 目录前的文档头表格），避免正文深处的「密级 内部资料……」把整份文档定成内部。
_HEADER_RE_LOOSE = re.compile(
    r"(?:密\s*级|保密等级)[\s|｜:：]*?(公开|非密|内部|秘密|机密|绝密)(?:级)?"
)


def parse_level(value: Any) -> str:
    """把配置/元数据里的值归一成四档之一；不认识或为空返回空串。"""
    text = str(value or "").strip()
    if not text:
        return ""
    return _STRICT.get(text, "")


def doc_level(value: Any) -> str:
    """资料密级：空 → 内部（未定级）；非空但不认识 → 机密（从严）。"""
    text = str(value or "").strip()
    if not text:
        return DEFAULT_DOC_LEVEL
    return parse_level(text) or HIGHEST


def user_level(value: Any, role: str = "user") -> str:
    """用户上限：空/非法 → 角色缺省；缺省 admin/auditor 机密、其余内部。"""
    parsed = parse_level(value)
    if parsed:
        return parsed
    return HIGHEST if str(role or "").lower() in ("admin", "auditor") else DEFAULT_DOC_LEVEL


def rank(level: Any) -> int:
    return RANK[doc_level(level)]


def visible(level: Any, limit: Any) -> bool:
    """资料能否被该上限的用户看到。"""
    return rank(level) <= rank(user_level(limit, "user"))


def parse_user_secrets(raw: str) -> Dict[str, str]:
    """解析 ``alice:秘密,bob:内部``；容忍中英文逗号/分号与多余空格。"""
    out: Dict[str, str] = {}
    for item in re.split(r"[,;，；]", str(raw or "")):
        piece = item.strip()
        if not piece or ":" not in piece:
            continue
        name, _, value = piece.partition(":")
        name = name.strip()
        level = parse_level(value)
        if name and level:
            out[name] = level
    return out


def limit_for(username: str, role: str, raw: str) -> str:
    """某个账号的密级上限（未配置 → 角色缺省）。"""
    mapped = parse_user_secrets(raw)
    return user_level(mapped.get(str(username or "").strip()), role)


def detect_from_text(text: str, limit: int = 3000) -> str:
    """从文档正文前 limit 字里抓密级；抓不到返回空串（由调用方按内部兜底）。"""
    head = str(text or "")[:limit]
    match = _HEADER_RE.search(head) or _HEADER_RE_LOOSE.search(head[:800])
    return parse_level(match.group(1)) if match else ""


# ---------------------------------------------------------------- 请求上下文
#: 当前请求的密级上限。服务端中间件按登录态写入，检索器在未显式传参时读取；
#: 直接调 retrieve 的脚本/自检不受影响（默认最高，行为与改造前逐字一致）。
_CURRENT_LIMIT: ContextVar[str] = ContextVar("secret_limit", default=HIGHEST)


def push_limit(level: str):
    """设置当前请求上限，返回 token（必须 reset）。"""
    return _CURRENT_LIMIT.set(user_level(level, "user"))


def current_limit() -> str:
    return _CURRENT_LIMIT.get()


def pop_limit(token) -> None:
    try:
        _CURRENT_LIMIT.reset(token)
    except ValueError:
        # 跨线程 reset 会抛 ValueError：上下文已随线程结束，无需处理
        pass


def row_level(row: Dict[str, Any]) -> str:
    """从检索行（store.vectors 的输出）取资料密级，兼容三种历史键名。"""
    meta = row.get("meta") or {}
    if isinstance(meta, str):
        try:
            import json

            meta = json.loads(meta)
        except ValueError:
            meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return doc_level(meta.get("secret_level") or meta.get("security") or meta.get("secrecy"))


def filter_rows(rows, limit: Optional[str] = None):
    """按上限裁掉高密切片，返回 (可见行, 被裁条数)。"""
    cap = user_level(limit or current_limit(), "user")
    kept = [row for row in rows if rank(row_level(row)) <= RANK[cap]]
    return kept, len(rows) - len(kept)
