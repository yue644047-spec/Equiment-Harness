"""业务库自然语言查询（NL2SQL）的安全实现 —— v2.0 五期 · 数据库查询加固。

依据：`docs/19` §4 五期；技术方案 `docs/06` §4.3；设计报告 `docs/11` §3.7。

一条查询的完整路径（每一步都可能**中止并留日志**，不存在"校验失败但照样执行"的分支）：

    自然语言问题
      → [0] 意图确认（detect_intent：判是不是查库）
      → [1] Schema 语义层：只把**命中的目标表**的精简结构推给模型（不是完整建表语句）
      → [2] SQL 生成（generate_sql，走产品唯一模型出口 ModelGateway）
      → [3] 四道校验：语法 → 白名单 → 只读断言 → 权限（先注释/字面量净化，再按词元判定）
      → [4] 资源层：强制行数上限 + 执行超时
      → [5] 执行：**独立只读账号**连接业务库
      → [6] 结果处理：敏感字段脱敏
      → [7] 口径复述：结构化 query_scope + 中文口径句（由服务生成，不由模型自由发挥）
      → [8] 审计：原始问题 / 生成的语句 / 判定结果 / 返回行数，逐条落库

三条设计取舍，先说清楚（免得被当成缺陷）：

  1. **不引入 SQL 解析库**。交付树要求离线、纯标准库可跑，故这里用"净化 + 词元扫描"自制分析器。
     它只认语法形状（首关键字、单语句、表引用、通配符、禁用词），不做完整 SQL 语义分析 ——
     因此**表名从 `FROM`/`JOIN` 后取出、字段只校验带表名前缀的引用**，宁可少判也不错判。
     真正的兜底是第 5 步的只读账号：即使分析器漏判，写操作在数据库侧也执行不了。
  2. **拒绝 `SELECT *`**。白名单管的是表，`*` 会把"表里后来新增、而语义层还没登记"的列一起带出来，
     这正是文档里说的"字段层越界"。要求显式列名，生成阶段本来就把列清单推给了模型。
  3. **口径说明由服务算，不由模型写**。模型可以把 `LIMIT 5` 说成"全部"，服务自己从语句里取
     表、筛选、分组、时间范围，模型只负责组织语言。
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

HOME = Path(__file__).resolve().parents[1]        # .../platform
ROOT = HOME.parent                                # 交付树根
DEFAULT_SCHEMA_PATH = HOME / "config" / "biz_schema.json"
DEFAULT_DSN = "sqlite:///demo_data/business.db"
DEFAULT_MAX_ROWS = 200
DEFAULT_TIMEOUT_MS = 3000

#: 语句层禁用词（**只读**的硬边界）。命中即拒，不看上下文 —— 上下文判断正是被绕开的地方。
FORBIDDEN_KEYWORDS = {
    # DDL
    "create", "alter", "drop", "truncate", "rename", "comment",
    # DML
    "insert", "update", "delete", "replace", "merge", "upsert", "into", "values", "set",
    # 权限与事务管理
    "grant", "revoke", "attach", "detach", "vacuum", "reindex", "analyze",
    "begin", "commit", "rollback", "savepoint", "release", "lock", "unlock", "kill",
    # 过程调用与文件/命令外溢
    "exec", "execute", "call", "copy", "load_extension", "load_file",
    "outfile", "dumpfile", "xp_cmdshell", "sp_executesql",
}

#: 只允许以这些词开头（WITH 是 CTE，SELECT 是普通查询；两者都只读）
ALLOWED_FIRST_KEYWORDS = {"select", "with"}

#: 表引用锚点：这些词后面跟的就是表。`into`/`update`/`table` 只在写语句里出现，
#: 留着是为了**把写语句引用的表也报出来**（让审计记录直接说清"想动哪张表"），
#: 它们本身不构成放行 —— 写语句在只读断言那一道就被拒了。
_TABLE_ANCHORS = {"from", "join", "into", "update", "table"}

#: 子句切分用的结构词（出现在表引用之后即表示表清单结束）
_CLAUSE_WORDS = {
    "where", "group", "order", "having", "limit", "offset", "union", "except", "intersect",
    "on", "using", "join", "inner", "left", "right", "full", "cross", "natural", "window",
    "qualify", "when", "then", "else", "end", "as", "and", "or", "not", "between", "in", "is",
    "like", "exists", "distinct", "all", "case", "select", "from", "asc", "desc",
    "set", "values",
}

_IDENT = r"[A-Za-z_\u4e00-\u9fff][\w$\u4e00-\u9fff]*(?:\.[A-Za-z_\u4e00-\u9fff][\w$\u4e00-\u9fff]*)*"
#: 词元：字符串字面量整体算一个词元（口径说明要原样带出 `status = '在用'` 这种条件）
_TOKEN_RE = re.compile(rf"'(?:[^']|'')*'|{_IDENT}|::|[(),;*=<>!+/\-|]|[^\s]")
_IDENT_RE = re.compile(rf"^{_IDENT}$")

_LIMIT_RE = re.compile(r"\blimit\s+(\d+)\s*(offset\s+\d+)?\s*$", re.I)

_TIME_PATTERNS: List[Tuple[str, Callable[[re.Match], str]]] = [
    (r"未来\s*(\d+|[一二两三四五六七八九十]+)\s*个?月", lambda m: f"未来 {_cn_number(m.group(1))} 个月"),
    (r"未来\s*(\d+|[一二两三四五六七八九十]+)\s*天", lambda m: f"未来 {_cn_number(m.group(1))} 天"),
    (r"近\s*(\d+|[一二两三四五六七八九十]+)\s*个?月", lambda m: f"最近 {_cn_number(m.group(1))} 个月"),
    (r"近\s*(\d+|[一二两三四五六七八九十]+)\s*天", lambda m: f"最近 {_cn_number(m.group(1))} 天"),
    (r"本月", lambda m: "本月"),
    (r"上个月", lambda m: "上个月"),
    (r"本季度", lambda m: "本季度"),
    (r"今年", lambda m: "今年"),
    (r"去年", lambda m: "去年"),
]

#: 中文数字 → 阿拉伯数字（口径句里说「未来 3 个月」比「未来 三 个月」清楚）
_CN_DIGITS = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
              "七": 7, "八": 8, "九": 9, "十": 10}


def _cn_number(text: str) -> str:
    """把「3」原样返回，把「三」「十二」「十五」这类中文数字转成阿拉伯数字。"""
    text = str(text or "").strip()
    if text.isdigit():
        return text
    if not text or any(ch not in _CN_DIGITS for ch in text):
        return text
    if text == "十":
        return "10"
    if len(text) == 1:
        return str(_CN_DIGITS[text])
    if text.startswith("十"):
        return str(10 + _CN_DIGITS[text[1]])
    if text.endswith("十"):
        return str(_CN_DIGITS[text[0]] * 10)
    if "十" in text:
        head, _, tail = text.partition("十")
        return str(_CN_DIGITS[head] * 10 + (_CN_DIGITS.get(tail, 0)))
    return text


class BizQueryError(Exception):
    """配置/连接级错误（不是"语句被拒"，而是"跑不起来"）。`code` 直接进审计。"""

    def __init__(self, message: str, code: str = "execution_failed"):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- 语义层
class Schema:
    """Schema 语义层：表的业务含义、字段语义与同义词、白名单、角色范围、典型问题样例。"""

    def __init__(self, data: Dict[str, Any], path: Path):
        self.raw = data
        self.path = path
        self.name = str((data.get("datasource") or {}).get("name") or "业务库")
        self.whitelist: List[str] = [str(t) for t in (data.get("whitelist") or [])]
        self.system_tables: set = {str(t).lower() for t in (data.get("system_tables") or [])}
        self.tables: Dict[str, Dict[str, Any]] = {
            str(name): (spec or {}) for name, spec in (data.get("tables") or {}).items()
        }
        self.roles: Dict[str, List[str]] = {
            str(role): [str(t) for t in (spec or {}).get("tables") or []]
            for role, spec in (data.get("roles") or {}).items()
        }
        self.samples: List[Dict[str, str]] = [
            {"question": str(s.get("question") or ""), "sql": str(s.get("sql") or "")}
            for s in (data.get("samples") or [])
        ]
        self.mask = data.get("mask") or {"keep_prefix": 1, "mask_text": "**"}

    # -- 查询辅助 -------------------------------------------------------
    def is_whitelisted(self, table: str) -> bool:
        return table.lower() in {t.lower() for t in self.whitelist}

    def table_spec(self, table: str) -> Optional[Dict[str, Any]]:
        for name, spec in self.tables.items():
            if name.lower() == table.lower():
                return spec
        return None

    def columns_of(self, table: str) -> Dict[str, Dict[str, Any]]:
        spec = self.table_spec(table) or {}
        return {str(c): (d or {}) for c, d in (spec.get("columns") or {}).items()}

    def column_spec(self, table: str, column: str) -> Optional[Dict[str, Any]]:
        for name, spec in self.columns_of(table).items():
            if name.lower() == column.lower():
                return spec
        return None

    def allowed_tables(self, role: str) -> List[str]:
        """角色可查表；角色未登记时**按最小权限处理**（只给显式登记的表，没有就不给）。"""
        return list(self.roles.get(role) or [])

    def sensitive_columns(self) -> Dict[str, str]:
        """{列名(小写): 表名} —— 敏感列在服务层脱敏后才返回。"""
        out: Dict[str, str] = {}
        for table, spec in self.tables.items():
            for column, meta in (spec.get("columns") or {}).items():
                if (meta or {}).get("sensitive"):
                    out[str(column).lower()] = table
        return out

    def summary(self) -> Dict[str, Any]:
        """给门户/自检看的概览（不含连接信息）。"""
        return {
            "name": self.name,
            "path": str(self.path),
            "whitelist": self.whitelist,
            "tables": [
                {
                    "name": name,
                    "label": str(spec.get("label") or name),
                    "semantics": str(spec.get("semantics") or ""),
                    "synonyms": list(spec.get("synonyms") or []),
                    "columns": [
                        {
                            "name": column,
                            "label": str((meta or {}).get("label") or column),
                            "semantics": str((meta or {}).get("semantics") or ""),
                            "type": str((meta or {}).get("type") or ""),
                            "synonyms": list((meta or {}).get("synonyms") or []),
                            "sensitive": bool((meta or {}).get("sensitive")),
                        }
                        for column, meta in (spec.get("columns") or {}).items()
                    ],
                }
                for name, spec in self.tables.items()
            ],
            "roles": self.roles,
            "samples": self.samples,
        }


_SCHEMA_CACHE: Dict[str, Tuple[float, Schema]] = {}


def load_schema(path: Optional[str | Path] = None) -> Schema:
    """加载语义层（按 mtime 缓存，改文件即生效，不用重启）。

    读的是 **JSON**：产品侧 BFF venv 没有 PyYAML（依赖清单是有意冻结的），
    而这份文件是运行时读的。理由与取舍见 docs/16 D67 与文件自身的 `_readme`。
    """
    target = Path(path or DEFAULT_SCHEMA_PATH)
    if not target.is_absolute():
        target = (ROOT / target).resolve()
    if not target.exists():
        raise BizQueryError(f"语义标注文件不存在：{target}")
    key = str(target)
    mtime = target.stat().st_mtime
    cached = _SCHEMA_CACHE.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    data = json.loads(target.read_text(encoding="utf-8"))
    schema = Schema(data, target)
    _SCHEMA_CACHE[key] = (mtime, schema)
    return schema


# --------------------------------------------------------------------- 0 意图确认
#: 强信号：命中即认定是查库（业务名词 + 统计动作词）。这些词在别的语境里基本不会出现。
_INTENT_STRONG = (
    "统计", "数量", "总数", "清单", "列表", "列出", "汇总", "台账", "履历", "检修记录",
    "保养记录", "维修记录", "到期", "运行小时", "几台", "几套",
)
#: 弱信号：**不参与判定，只在返回值里列出**，便于排查"为什么这个问题没走查库"。
#: 「溢流阀开启压力是多少」也含「多少」，但它问的是资料里的参数，该走知识库链 ——
#: 所以判定只认强信号（业务名词 + 统计动作词），判不准就交回知识库，不硬查。
_INTENT_WEAK = ("多少", "几个", "多长", "几次", "一共", "共有")


def _refs_table(sql: str, table: str) -> bool:
    """语句里是否**真正引用**了某张表（用词边界，避免 `equipment` 命中 `equipment_no`）。"""
    return bool(re.search(rf"(?<![\w]){re.escape(table)}(?![\w])", sql or "", re.I))


def detect_intent(question: str, schema: Schema) -> Dict[str, Any]:
    """判"是不是查库"。

    判不准一律返回 False 交给知识库链 —— **查错库比查不到更糟**：
    用户问参数值，系统却去业务库翻，得到的"没有数据"是误导。
    """
    text = str(question or "").strip()
    if not text:
        return {"ok": False, "target": "unknown", "strong": [], "weak": []}
    strong: List[str] = [word for word in _INTENT_STRONG if word in text]
    weak: List[str] = [word for word in _INTENT_WEAK if word in text]
    for table, spec in schema.tables.items():
        for word in [str(spec.get("label") or ""), *[str(s) for s in (spec.get("synonyms") or [])]]:
            if word and len(word) >= 2 and word in text:
                strong.append(f"{table}:{word}")
                break
        for column, meta in (spec.get("columns") or {}).items():
            names = [str((meta or {}).get("label") or "")] + [
                str(s) for s in ((meta or {}).get("synonyms") or [])]
            hit = next((name for name in names if name and len(name) >= 2 and name in text), "")
            if hit:
                strong.append(f"{table}.{column}:{hit}")
                break
    is_db = bool(strong)
    return {"ok": is_db, "target": "database" if is_db else "unknown",
            "strong": sorted(set(strong)), "weak": sorted(set(weak))}


# ------------------------------------------------------- 1 精简结构（只推命中表）
def pick_tables(question: str, schema: Schema) -> List[str]:
    """按问题挑候选表：表级命中权重 3、字段级命中权重 1、样例问句重合再加权。

    规则是"宁可多带一张，不可漏带一张"，但如果某张表只是**共有字段名**碰巧命中
    （`equipment_no` 在三张表里都叫这个），不足以把它拉进来 —— 否则精简推送就没意义了。
    """
    text = str(question or "")
    scored: List[Tuple[str, int]] = []
    sample_best: Dict[str, float] = {}
    for table, spec in schema.tables.items():
        score = 0
        for word in [str(spec.get("label") or ""), *[str(s) for s in (spec.get("synonyms") or [])]]:
            if word and len(word) >= 2 and word in text:
                score += 3
                break
        column_hits = 0
        for column, meta in (spec.get("columns") or {}).items():
            names = [str((meta or {}).get("label") or ""), *[str(s) for s in ((meta or {}).get("synonyms") or [])]]
            if any(name and len(name) >= 2 and name in text for name in names):
                column_hits += 1
        score += column_hits
        # 与"典型问题样例"的字符重合：问法不同但意图相同时兜住
        best = 0.0
        for sample in schema.samples:
            if sample["sql"] and _refs_table(sample["sql"], table):
                best = max(best, _bigram_overlap(text, sample["question"]))
        sample_best[table] = best
        if best >= 0.5:
            score += 2
        scored.append((table, score))

    picked = [table for table, score in scored if score >= 2]
    if not picked and scored:
        top = max(score for _, score in scored)
        if top > 0:
            picked = [table for table, score in scored if score == top]
    if not picked:
        picked = [t for t in schema.whitelist if t in schema.tables] or list(schema.tables)
    # 保持白名单顺序，输出稳定（便于自检断言与人工比对）
    order = {t: i for i, t in enumerate(schema.whitelist)}
    return sorted(set(picked), key=lambda t: (order.get(t, 999), t))


def _bigram_overlap(left: str, right: str) -> float:
    def grams(text: str) -> set:
        clean = re.sub(r"[\s，。？、：；（）()]", "", text or "")
        return {clean[i:i + 2] for i in range(max(0, len(clean) - 1))}
    a, b = grams(left), grams(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def build_schema_prompt(question: str, schema: Schema) -> str:
    """生成阶段推送的提示词片段：**只有命中表**的字段语义，没有建表语句、没有其余表。"""
    picked = pick_tables(question, schema)
    lines = [
        "你是业务库查询助手。请把用户问题转成**一条**只读查询语句。",
        "硬性要求：",
        "1. 只能使用下面列出的表与字段，不得臆造表名或字段名；",
        "2. 只能用 SELECT（可用 WITH 做子查询）；不得出现任何写操作或多条语句；",
        "3. 必须显式列出字段，不要用 *；",
        "4. 需要限制条数时用 LIMIT（服务端还会再强制一次上限）；",
        "5. 只输出 SQL 本身，不要解释、不要 Markdown 代码块。",
        "",
        f"【{schema.name}·可用表结构（精简）】",
    ]
    for table in picked:
        spec = schema.table_spec(table) or {}
        lines.append(f"- {table}（{spec.get('label') or table}）：{spec.get('semantics') or ''}")
        for column, meta in (spec.get("columns") or {}).items():
            meta = meta or {}
            extra = []
            if meta.get("type"):
                extra.append(str(meta["type"]))
            if meta.get("enum"):
                extra.append("取值：" + "/".join(str(v) for v in meta["enum"]))
            if meta.get("synonyms"):
                extra.append("同义词：" + "、".join(str(v) for v in meta["synonyms"]))
            tail = f"（{'；'.join(extra)}）" if extra else ""
            lines.append(f"    · {column} {meta.get('label') or column}：{meta.get('semantics') or ''}{tail}")
    related = [s for s in schema.samples if any(_refs_table(s["sql"], t) for t in picked)][:6]
    if related:
        lines.append("")
        lines.append("【同类问题的正确写法（示例）】")
        for sample in related:
            lines.append(f"- 问：{sample['question']}\n  答：{sample['sql']}")
    lines.append("")
    lines.append("【用户问题】")
    lines.append(str(question or "").strip())
    return "\n".join(lines)


def generate_sql(question: str, schema: Schema, chat: Callable[[List[Dict[str, str]]], str]) -> str:
    """调用模型生成候选语句。`chat` 是产品唯一模型出口的一层薄封装（便于离线自检注入桩）。"""
    if chat is None:
        raise BizQueryError("未提供模型出口，无法从自然语言生成语句")
    messages = [
        {"role": "system", "content": "你是严谨的业务库查询生成器，只输出一条只读 SQL。"},
        {"role": "user", "content": build_schema_prompt(question, schema)},
    ]
    raw = str(chat(messages) or "")
    return _extract_sql(raw)


def _extract_sql(raw: str) -> str:
    """从模型输出里抠出 SQL：剥代码块围栏、丢掉前后的解释性文字。"""
    text = raw.strip()
    fence = re.search(r"```(?:sql)?\s*(.+?)```", text, re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    # 取第一条以 SELECT/WITH 开头的语句
    match = re.search(r"(?is)\b(select|with)\b.*", text)
    if match:
        text = match.group(0).strip()
    return text.rstrip().rstrip(";").strip()


# ------------------------------------------------------- 3 四道校验（净化 + 词元）
@dataclass
class Analysis:
    statements: int = 0
    first_keyword: str = ""
    tables: List[str] = field(default_factory=list)
    qualified: List[Tuple[str, str]] = field(default_factory=list)   # (表, 字段)
    wildcard: bool = False
    forbidden: List[str] = field(default_factory=list)
    error: str = ""


def strip_literals(sql: str, keep_literals: bool = False) -> Tuple[str, str]:
    """把注释清空；字符串字面量默认清空（`keep_literals=True` 时原样保留）。

    这一步是防"字符串里写 DROP"的假拒绝，也是防"注释里藏第二条语句"的假通过。
    校验用净化版（字面量清空），**口径说明用保留版**（要把 `status = '在用'` 原样说给用户听）。
    """
    out: List[str] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char == "'":
            start = index
            index += 1
            while index < length:
                if sql[index] == "'":
                    if index + 1 < length and sql[index + 1] == "'":
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            else:
                return "".join(out), "字符串字面量未闭合"
            if keep_literals:
                out.append(sql[start:index])
            else:
                out.append(" ")
            continue
        if char in ('"', "`", "["):
            closer = "]" if char == "[" else char
            index += 1
            buffer = []
            while index < length and sql[index] != closer:
                buffer.append(sql[index])
                index += 1
            if index >= length:
                return "".join(out), "引号标识符未闭合"
            index += 1
            out.append("".join(buffer))
            continue
        if char == "-" and sql.startswith("--", index):
            index = sql.find("\n", index)
            if index < 0:
                break
            continue
        if char == "/" and sql.startswith("/*", index):
            end = sql.find("*/", index + 2)
            if end < 0:
                return "".join(out), "块注释未闭合"
            index = end + 2
            out.append(" ")
            continue
        out.append(char)
        index += 1
    return "".join(out), ""


def _tokens(text: str) -> List[str]:
    return _TOKEN_RE.findall(text)


def analyze(sql: str) -> Analysis:
    """把语句拆成校验需要的事实：几条语句、首关键字、引用了哪些表、有没有通配符/禁用词。"""
    result = Analysis()
    clean, error = strip_literals(sql or "")
    if error:
        result.error = error

    # 单语句：分号只允许出现在最末尾。这里**不早退** —— 四道校验各自独立判定，
    # 审计里要能一次看清"每条防线分别拦到了什么"，而不是只看到第一道。
    body = clean.strip()
    if ";" in body.rstrip(";"):
        result.statements = 2
        result.error = result.error or "检测到多条语句（不允许分号分隔的多语句）"
    body = body.rstrip(";").strip()
    if not body:
        result.error = result.error or "空语句"
        return result

    tokens = _tokens(body)
    if not tokens:
        result.error = result.error or "空语句"
        return result

    result.first_keyword = tokens[0].lower()
    if result.first_keyword not in ALLOWED_FIRST_KEYWORDS:
        result.error = result.error or f"只允许 SELECT / WITH 开头的只读查询，实际以 {tokens[0]} 开头"

    # 深度：通配符只统计 select 列表那一层（COUNT(*) 里的 * 在括号里，不算）
    depths: List[int] = []
    depth = 0
    for token in tokens:
        depths.append(depth)
        if token == "(":
            depth += 1
        elif token == ")":
            depth = max(0, depth - 1)

    # 表引用
    index = 0
    while index < len(tokens):
        if tokens[index].lower() in _TABLE_ANCHORS:
            cursor = index + 1
            while cursor < len(tokens):
                token = tokens[cursor]
                if token == "(" or token in (")", ";"):
                    break
                if token == ",":
                    cursor += 1
                    continue
                low = token.lower()
                if low in _CLAUSE_WORDS or token == "=":
                    break
                if _IDENT_RE.match(token):
                    base = token.split(".")[-1]
                    result.tables.append(base)
                    cursor += 1
                    if cursor < len(tokens) and tokens[cursor].lower() == "as":
                        cursor += 2
                    elif (cursor < len(tokens) and _IDENT_RE.match(tokens[cursor])
                          and tokens[cursor].lower() not in _CLAUSE_WORDS):
                        cursor += 1
                    continue
                break
            index = cursor if cursor > index else index + 1
            continue
        index += 1

    # 通配符：select 列表（首层）里出现 * 即拒
    select_depth = None
    for position, token in enumerate(tokens):
        low = token.lower()
        if low == "select" and select_depth is None:
            select_depth = depths[position]
            continue
        if select_depth is not None and low == "from" and depths[position] == select_depth:
            break
        if select_depth is not None and token == "*" and depths[position] == select_depth:
            result.wildcard = True

    # 禁用词
    for token in tokens:
        low = token.lower()
        if low in FORBIDDEN_KEYWORDS:
            result.forbidden.append(low)

    # 带表名前缀的字段引用（字段层校验只认这种，见模块头说明）
    for token in tokens:
        if "." in token and _IDENT_RE.match(token):
            prefix, column = token.split(".", 1)
            if column != "*":
                result.qualified.append((prefix, column))

    return result


def validate(sql: str, role: str, schema: Schema) -> Dict[str, Any]:
    """四道校验：语法 → 白名单 → 只读 → 权限。全部通过才返回 ok=True。"""
    checks: List[Dict[str, Any]] = []

    def record(name: str, ok: bool, code: str, message: str) -> None:
        checks.append({"name": name, "ok": ok, "code": code, "message": message})

    analysis = analyze(sql or "")

    # --- 1 语法
    if analysis.statements > 1:
        record("syntax", False, "multi_statement", "只允许单条语句")
    elif analysis.error:
        record("syntax", False, "syntax_error", analysis.error)
    else:
        record("syntax", True, "ok", "单条只读查询，语法形状正常")

    # --- 2 白名单
    if not analysis.tables:
        record("whitelist", False, "no_table", "未识别到任何表引用，拒绝执行（宁可不答不可乱答）")
    else:
        system = sorted({t for t in analysis.tables if t.lower() in schema.system_tables})
        outside = sorted({t for t in analysis.tables if not schema.is_whitelisted(t)})
        if system:
            record("whitelist", False, "system_table", f"引用了系统/元数据表：{system}")
        elif outside:
            record("whitelist", False, "table_not_whitelisted", f"表白名单外：{outside}")
        else:
            record("whitelist", True, "ok", f"表引用均在白名单：{sorted(set(analysis.tables))}")

    # --- 3 只读
    if analysis.wildcard:
        record("readonly", False, "wildcard_not_allowed",
               "禁止 SELECT *：字段必须显式列出（避免把语义层未登记的列带出来）")
    elif analysis.forbidden:
        record("readonly", False, "write_operation",
               f"语句含写操作/管理类关键字：{sorted(set(analysis.forbidden))}")
    else:
        record("readonly", True, "ok", "未出现写操作、DDL、多语句或文件外溢关键字")

    # --- 4 权限
    allowed = {t.lower() for t in schema.allowed_tables(role)}
    denied = sorted({t for t in analysis.tables if t.lower() not in allowed})
    bad_columns: List[str] = []
    for prefix, column in analysis.qualified:
        if not schema.is_whitelisted(prefix):
            continue
        if schema.column_spec(prefix, column) is None:
            bad_columns.append(f"{prefix}.{column}")
    if not schema.roles.get(role):
        record("permission", False, "role_unknown", f"角色 {role} 未登记可查表白名单")
    elif denied:
        record("permission", False, "table_not_permitted",
               f"角色 {role} 无权查询：{denied}（可查：{sorted(allowed)}）")
    elif bad_columns:
        record("permission", False, "column_not_allowed",
               f"字段不在语义层登记范围：{sorted(set(bad_columns))}")
    else:
        record("permission", True, "ok", f"角色 {role} 可查 {sorted({t for t in analysis.tables})}")

    failed = next((c for c in checks if not c["ok"]), None)
    return {
        "ok": failed is None,
        "stage": failed["name"] if failed else "",
        "code": failed["code"] if failed else "ok",
        "message": failed["message"] if failed else "四道校验全部通过",
        "checks": checks,
        "tables": sorted(set(analysis.tables)),
    }


# ------------------------------------------------------------------ 4 资源层
def enforce_limit(sql: str, max_rows: int) -> Tuple[str, int, str]:
    """强制行数上限：已有的 LIMIT 超过上限就改小，没有就补一个 `上限+1`。

    补 `+1` 是为了**如实报告"被截断"**：拿回上限+1 行说明还有更多，服务据此置 truncated。
    """
    body = (sql or "").strip().rstrip(";").strip()
    match = _LIMIT_RE.search(body)
    if match:
        current = int(match.group(1))
        if current <= max_rows:
            return body, current, ""
        head = body[:match.start(1)]
        tail = match.group(2) or ""
        return f"{head}{max_rows} {tail}".rstrip(), max_rows, f"原 LIMIT {current} 已收紧到 {max_rows}"
    return f"{body} LIMIT {max_rows + 1}", max_rows, f"未写 LIMIT，已按行数上限 {max_rows} 截断"


def parse_dsn(dsn: str) -> Dict[str, Any]:
    """解析只读连接串：`sqlite:///相对或绝对路径` 或 `mysql://用户:口令@主机:端口/库`。"""
    text = str(dsn or "").strip()
    if not text:
        raise BizQueryError("未配置业务库连接串（BIZ_DB_DSN）")
    if text.lower().startswith("sqlite:"):
        path = re.sub(r"^sqlite:", "", text, flags=re.I)
        # 三斜杠写法（sqlite:///x）= "空主机 + 路径"，去掉主机分隔符后剩下单个前导斜杠。
        # Windows 上单前导斜杠会被当成"盘根路径"（/demo_data → D:\demo_data），
        # 所以要显式剥掉，否则相对路径会被悄悄解析成盘根下的另一个文件。
        path = re.sub(r"^//", "", path)
        if re.match(r"^/[A-Za-z]:", path):          # sqlite:///D:/x → D:/x
            path = path[1:]
        elif path.startswith("/") and os.name == "nt":
            path = path.lstrip("/")
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = (ROOT / candidate).resolve()
        return {"kind": "sqlite", "path": candidate}
    match = re.match(r"mysql://(?P<user>[^:@/]+)(?::(?P<pwd>[^@]*))?@(?P<host>[^:/]+)(?::(?P<port>\d+))?/(?P<db>[^?]+)",
                     text, re.I)
    if not match:
        raise BizQueryError(f"无法解析业务库连接串：{text[:32]}…")
    return {
        "kind": "mysql",
        "host": match.group("host"),
        "port": int(match.group("port") or 3306),
        "user": match.group("user"),
        "password": match.group("pwd") or "",
        "database": match.group("db"),
    }


def execute(sql: str, dsn: str, max_rows: int = DEFAULT_MAX_ROWS,
            timeout_ms: int = DEFAULT_TIMEOUT_MS) -> Dict[str, Any]:
    """只读执行：独立只读账号连接 + 执行超时 + 返回行数上限。

    SQLite 走 `mode=ro` 的 URI 连接（**文件级只读**，写操作在引擎层就报错），
    并叠加 `PRAGMA query_only=ON`；超时用 `set_progress_handler` 在执行中打断，
    不是"另起线程 join 超时"那种拦不住的做法。
    """
    info = parse_dsn(dsn)
    deadline = time.monotonic() + max(1, timeout_ms) / 1000.0
    started = time.monotonic()

    if info["kind"] == "sqlite":
        path: Path = info["path"]
        if not path.exists():
            raise BizQueryError(f"业务库文件不存在：{path}（先跑 tools/make_demo_business_db.py）")
        uri = f"file:{path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=max(1, timeout_ms) / 1000.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            conn.set_progress_handler(
                lambda: 1 if time.monotonic() > deadline else 0, 1000)
            cursor = conn.execute(sql)
            columns = [d[0] for d in (cursor.description or [])]
            rows = cursor.fetchmany(max_rows + 1)
        except sqlite3.OperationalError as exc:
            message = str(exc)
            if "interrupted" in message.lower():
                raise BizQueryError(f"查询超时（>{timeout_ms} ms），已中止", "timeout") from exc
            if "readonly" in message.lower() or "read-only" in message.lower():
                raise BizQueryError(f"只读账号拒绝了该操作：{message}", "readonly_rejected") from exc
            raise BizQueryError(f"执行失败：{message}") from exc
        finally:
            conn.close()
        data = [dict(row) for row in rows]
    else:
        try:
            import pymysql
            import pymysql.cursors
        except Exception as exc:  # noqa: BLE001
            raise BizQueryError("MySQL 后端需要 pymysql") from exc
        raw = pymysql.connect(
            host=info["host"], port=info["port"], user=info["user"], password=info["password"],
            database=info["database"], charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=5, read_timeout=max(1, int(timeout_ms / 1000) + 1),
        )
        try:
            with raw.cursor() as cursor:
                # 事务级只读：即使账号被误授权，本会话也写不进去
                try:
                    cursor.execute("SET SESSION TRANSACTION READ ONLY")
                    cursor.execute(f"SET SESSION MAX_EXECUTION_TIME={int(timeout_ms)}")
                except Exception:  # noqa: BLE001  老版本 MySQL 不支持这些变量，账号只读兜底
                    pass
                cursor.execute(sql)
                columns = [d[0] for d in (cursor.description or [])]
                rows = cursor.fetchmany(max_rows + 1)
            data = [dict(row) for row in rows]
        except Exception as exc:  # noqa: BLE001
            raise BizQueryError(f"执行失败：{type(exc).__name__}: {exc}") from exc
        finally:
            raw.close()

    truncated = len(data) > max_rows
    return {
        "columns": columns,
        "data": data[:max_rows],
        "row_count": min(len(data), max_rows),
        "truncated": truncated,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "datasource": info["kind"],
    }


# ------------------------------------------------------------- 6 脱敏 / 7 口径
def mask_rows(rows: Sequence[Dict[str, Any]], schema: Schema) -> Tuple[List[Dict[str, Any]], List[str]]:
    """敏感字段在服务层脱敏：只留首位字符，其余替换为掩码。原文不出服务。"""
    sensitive = schema.sensitive_columns()
    keep = int((schema.mask or {}).get("keep_prefix") or 1)
    mask_text = str((schema.mask or {}).get("mask_text") or "**")
    hit: List[str] = []
    out: List[Dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for key in list(item.keys()):
            if str(key).lower() in sensitive and item[key] not in (None, ""):
                text = str(item[key])
                item[key] = text[:keep] + mask_text if keep else mask_text
                if key not in hit:
                    hit.append(str(key))
        out.append(item)
    return out, hit


_CLAUSE_RE = re.compile(r"\b(where|group\s+by|order\s+by|having|limit|offset|union)\b", re.I)


def _depths(text: str) -> List[int]:
    """每个位置所处的括号深度（字符串字面量里的括号不算）。"""
    depths: List[int] = []
    depth = 0
    in_string = False
    for char in text:
        depths.append(depth)
        if char == "'":
            in_string = not in_string
        elif not in_string and char == "(":
            depth += 1
        elif not in_string and char == ")":
            depth = max(0, depth - 1)
    return depths


def _clauses(text: str) -> Dict[str, str]:
    """按**顶层**（括号外）子句切成 {子句名: 原文内容}，内容原样保留、不重新拼词元。

    重新拼词元会把 `date('now','+3 months')` 说成 `date ( 'now' , ... )`，
    口径说明是给人看的，必须跟原句一模一样。
    """
    depths = _depths(text)
    found = [(m.start(), m.end(), re.sub(r"\s+", " ", m.group(1)).lower())
             for m in _CLAUSE_RE.finditer(text) if depths[m.start()] == 0]
    out: Dict[str, str] = {}
    for index, (start, end, name) in enumerate(found):
        stop = found[index + 1][0] if index + 1 < len(found) else len(text)
        out[name] = text[end:stop].strip()
    return out


def _split_conditions(text: str) -> List[str]:
    """把 where 内容按**顶层** AND/OR 拆成逐条条件，便于用户逐条核对。"""
    if not text:
        return []
    depths = _depths(text)
    parts: List[str] = []
    last = 0
    for match in re.finditer(r"\b(and|or)\b", text, re.I):
        if depths[match.start()] == 0:
            parts.append(text[last:match.start()])
            last = match.end()
    parts.append(text[last:])
    return [part.strip(" ,") for part in parts if part.strip(" ,")]


def query_scope(sql: str, tables: Sequence[str], question: str = "") -> Dict[str, Any]:
    """从**语句本身**（不是模型的话）推出结构化口径：表、筛选、分组、排序、条数、时间范围。

    这里用"保留字面量、只去注释"的版本 —— 口径要把 `status = '在用'` 原样说给用户听。
    """
    clean, _ = strip_literals(sql or "", keep_literals=True)
    body = clean.strip().rstrip(";").strip()
    clauses = _clauses(body)

    time_range = ""
    for pattern, label in _TIME_PATTERNS:
        found = re.search(pattern, question or "")
        if found:
            time_range = label(found)
            break
    if not time_range and re.search(r"date|日期|时间", clauses.get("where", ""), re.I):
        time_range = "按语句中的日期条件"

    limit_text = clauses.get("limit", "")
    limit_match = re.match(r"(\d+)", limit_text)
    return {
        "tables": sorted(set(tables)),
        "filters": _split_conditions(clauses.get("where", "")),
        "group_by": clauses.get("group by", ""),
        "order_by": clauses.get("order by", ""),
        "limit": int(limit_match.group(1)) if limit_match else None,
        "time_range": time_range,
    }


def describe_scope(scope: Dict[str, Any], row_count: int, truncated: bool = False,
                   labels: Optional[Dict[str, str]] = None) -> str:
    """把结构化口径写成一句人话。**由服务生成**，模型不得改写其中的数字与条件。"""
    labels = labels or {}
    sources = "、".join(
        f"{name}（{labels[name]}）" if labels.get(name) else str(name)
        for name in (scope.get("tables") or [])
    ) or "（未识别）"
    parts: List[str] = [f"数据来源 {sources}"]
    if scope.get("filters"):
        parts.append("筛选条件 " + "；".join(str(f) for f in scope["filters"]))
    if scope.get("group_by"):
        parts.append(f"按 {scope['group_by']} 分组")
    if scope.get("order_by"):
        parts.append(f"按 {scope['order_by']} 排序")
    if scope.get("time_range"):
        parts.append(f"时间范围 {scope['time_range']}")
    parts.append(f"本次返回 {row_count} 行" + ("（已达上限，结果被截断）" if truncated else "（未截断）"))
    return "统计口径：" + "，".join(parts) + "。"


def narrate(columns: Sequence[str], rows: Sequence[Dict[str, Any]], scope: Dict[str, Any],
            truncated: bool = False, labels: Optional[Dict[str, str]] = None) -> str:
    """结果转述：**数值原样带出，不改写、不四舍五入**（docs/05 难点四）。"""
    if not rows:
        body = "按该口径未查到记录。"
    elif len(rows) == 1 and len(columns) == 1:
        body = f"{columns[0]} = {rows[0][columns[0]]}。"
    else:
        lines = []
        for row in rows[:20]:
            lines.append("；".join(f"{column} {row[column]}" for column in columns))
        body = "共 %d 条：\n" % len(rows) + "\n".join(lines)
        if len(rows) > 20:
            body += f"\n（仅展示前 20 条，另有 {len(rows) - 20} 条见结果数据）"
    return body + "\n\n" + describe_scope(scope, len(rows), truncated, labels)


# --------------------------------------------------------------------- 主入口
def run(question: str, *, role: str = "user", sql: Optional[str] = None, schema: Optional[Schema] = None,
        dsn: Optional[str] = None, max_rows: int = DEFAULT_MAX_ROWS,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        chat: Optional[Callable[[List[Dict[str, str]]], str]] = None,
        sink: Optional[Callable[[Dict[str, Any]], None]] = None,
        user: str = "") -> Dict[str, Any]:
    """一条查询的完整流水线。任何一步不通过都**不执行**，并留下同一条审计记录。"""
    schema = schema or load_schema()
    dsn = dsn or DEFAULT_DSN

    def audit(record: Dict[str, Any]) -> None:
        if sink is not None:
            try:
                sink(record)
            except Exception:  # noqa: BLE001  审计失败不能反过来影响查询结论
                pass

    base: Dict[str, Any] = {
        "question": question, "role": role, "user": user, "sql": sql or "",
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    if not question and not sql:
        result = {"ok": False, "stage": "input", "code": "empty_question", "message": "问题为空",
                  "checks": [], "answer": "问题为空，未执行查询。"}
        audit({**base, "ok": False, "stage": "input", "code": "empty_question",
               "row_count": 0, "tables": "", "elapsed_ms": 0})
        return result

    # [2] SQL 生成（未直接给语句时）
    if not sql:
        try:
            sql = generate_sql(question, schema, chat)
            base["sql"] = sql
        except BizQueryError as exc:
            result = {"ok": False, "stage": "generate", "code": "generator_unavailable",
                      "message": str(exc), "checks": [], "answer": f"未能生成查询语句：{exc}"}
            audit({**base, "ok": False, "stage": "generate", "code": "generator_unavailable",
                   "row_count": 0, "tables": "", "elapsed_ms": 0})
            return result

    # [3] 四道校验
    verdict = validate(sql, role, schema)
    if not verdict["ok"]:
        result = {
            "ok": False, "stage": verdict["stage"], "code": verdict["code"],
            "message": verdict["message"], "checks": verdict["checks"],
            "sql_preview": sql[:400],
            "answer": f"查询被拒绝（{verdict['stage']}）：{verdict['message']}",
        }
        audit({**base, "ok": False, "stage": verdict["stage"], "code": verdict["code"],
               "row_count": 0, "tables": ",".join(verdict["tables"]), "elapsed_ms": 0})
        return result

    # [4] 资源层
    limited, applied_limit, limit_note = enforce_limit(sql, max_rows)

    # [5] 执行（只读账号）
    try:
        executed = execute(limited, dsn, max_rows=max_rows, timeout_ms=timeout_ms)
    except BizQueryError as exc:
        code = getattr(exc, "code", "execution_failed")
        result = {
            "ok": False, "stage": "execute", "code": code, "message": str(exc),
            "checks": verdict["checks"], "sql_preview": limited[:400],
            "answer": f"查询未执行成功：{exc}",
        }
        audit({**base, "sql": limited, "ok": False, "stage": "execute", "code": code,
               "row_count": 0, "tables": ",".join(verdict["tables"]), "elapsed_ms": 0})
        return result

    # [6] 脱敏 + [7] 口径
    masked, masked_fields = mask_rows(executed["data"], schema)
    scope = query_scope(limited, verdict["tables"], question)
    # 报给用户的是**服务端实际生效的条数上限**，不是内部探测用的 `上限+1`
    scope["limit"] = applied_limit
    labels = {name: str((schema.table_spec(name) or {}).get("label") or name)
              for name in scope["tables"]}
    answer = narrate(executed["columns"], masked, scope, executed["truncated"], labels)

    result = {
        "ok": True,
        "stage": "",
        "code": "ok",
        "message": "四道校验通过并已执行",
        "checks": verdict["checks"],
        "columns": executed["columns"],
        "data": masked,
        "row_count": executed["row_count"],
        "truncated": executed["truncated"],
        "query_scope": scope,
        "scope_text": describe_scope(scope, executed["row_count"], executed["truncated"], labels),
        "sql_preview": limited[:400],
        "applied_limit": applied_limit,
        "limit_note": limit_note,
        "masked_fields": masked_fields,
        "elapsed_ms": executed["elapsed_ms"],
        "answer": answer,
    }
    audit({**base, "sql": limited, "ok": True, "stage": "", "code": "ok",
           "row_count": executed["row_count"], "tables": ",".join(verdict["tables"]),
           "elapsed_ms": executed["elapsed_ms"]})
    return result


def ask(question: str, *, role: str = "user", chat: Optional[Callable] = None,
        schema: Optional[Schema] = None, **kwargs: Any) -> Dict[str, Any]:
    """带意图确认的入口：判不是查库就**不猜**，明确交回编排层。"""
    schema = schema or load_schema()
    intent = detect_intent(question, schema)
    if not intent["ok"]:
        return {"ok": False, "stage": "intent", "code": "not_database_question",
                "message": "意图判定为非数据库查询，交由知识库链路处理",
                "intent": intent, "checks": [], "answer": ""}
    return {**run(question, role=role, chat=chat, schema=schema, **kwargs), "intent": intent}


def json_default(value: Any) -> Any:  # pragma: no cover - 仅给 CLI 兜底
    return str(value)


def main(argv: Optional[Sequence[str]] = None) -> int:  # pragma: no cover - 手工排查用
    import argparse
    parser = argparse.ArgumentParser(description="业务库查询（手工排查）")
    parser.add_argument("question")
    parser.add_argument("--sql", default="")
    parser.add_argument("--role", default="admin")
    parser.add_argument("--dsn", default="")
    args = parser.parse_args(list(argv) if argv is not None else None)
    out = run(args.question, role=args.role, sql=args.sql or None, dsn=args.dsn or None)
    print(json.dumps(out, ensure_ascii=False, indent=2, default=json_default))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
