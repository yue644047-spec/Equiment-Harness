"""精确查询 · 规则抽取链（docs/18 §6.1.1）。

把「答案本来就写在文件里」的问句**直接抽出来**，不改写、不换算、逐条带出处：
  * 五步：解析问句 → 定位 → 抽取 → 组合 → 落库；
  * 四类：参数值 / 条款原文 / 表格某行 / 清单；内置三类（参数、条款、清单）**不可删**，只能停用或改关键词；
  * 三条路由：用户显式选 / 系统按强信号判 / 抽不到如实说未命中（不报错），auto 模式下标注后回落大模型链；
  * 多候选不自行裁决：同一参数取值不一致时把候选列出来，由人定；
  * 条款类输出与原文逐字一致（只去首尾空白），这是它和大模型链最本质的区别。

本模块不依赖 RAGFlow；定位复用产品自己的混合检索（retriever），词项口径与检索层同源。
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .orchestrator import SYSTEM_PROMPT, build_prompt
from .retriever import _query_terms, retrieve
from .store import Store, new_id

KINDS = ["param", "clause", "table", "list"]
LABELS = {"param": "参数值", "clause": "条款原文", "table": "表格某行", "list": "清单"}

#: 内置规则：docs/18 §6.1.1「初期内置三类通用规则（参数抽取、条款抽取、清单抽取）」。
#: 表格行是第四类，出厂不预置规则，由管理员按自己的表头建。
BUILTIN_RULES: List[Dict[str, Any]] = [
    {"id": "qrbuiltinparam", "name": "参数值抽取（内置）", "kind": "param", "builtin": True,
     "config": {"ask_words": ["是多少", "多少", "多大", "额定", "参数", "数值", "力矩", "压力",
                              "周期", "温度", "排量", "容量", "重量", "转速", "流量"]},
     "note": "问数值的问句走这条：从原文抽「参数名 + 数值 + 单位」，不改写、不换算。"},
    {"id": "qrbuiltinclause", "name": "条款原文抽取（内置）", "kind": "clause", "builtin": True,
     "config": {"clause_words": ["怎么规定", "如何规定", "规定", "条款", "要求", "是否允许",
                                 "禁止", "必须", "应当"]},
     "note": "问「XX 怎么规定」走这条：整段原文照抄，只去首尾空白。"},
    {"id": "qrbuiltinlist", "name": "清单抽取（内置）", "kind": "list", "builtin": True,
     "config": {"list_words": ["有哪些", "哪些", "清单", "包括", "包含", "步骤", "顺序", "项目"]},
     "note": "问「有哪些 / 包括什么」走这条：把原文里的清单条目逐条列出。"},
]

#: 问句里出现这些词，说明要归纳推理，规则链做不了（docs/18 §6.1.1 第 (f) 条三条路由）。
LLM_WORDS = ["为什么", "为何", "如何理解", "怎么理解", "区别", "对比", "综合", "归纳", "总结", "有什么影响"]

_ASK_KEYS = ("ask_words", "value_words", "clause_words", "list_words", "row_words")

#: 参数：名 + 数值（含区间）+ 可选单位。单位只收常见写法，宁缺勿造。
#: 名字用**非贪婪**：贪婪会把「开启压力为」整段吃掉，非贪婪让它停在连接词前。
_PARAM_RE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9]{1,11}?)"
    r"\s*(?:为|是|应|不得超过|不超过|不得低于|不低于|不大于|不小于)?\s*[:：]?\s*"
    r"(-?\d+(?:\.\d+)?(?:\s*[~～]\s*-?\d+(?:\.\d+)?)?)"
    r"\s*([A-Za-z%℃°·/]{0,10})")

#: 清单条目：1. / 1.1 / 7.2.1 / （一） / ① / - 开头。
#: 数字段整体吃掉再吃掉可选分隔符——否则 7.2.1 会被切成「7.2 + 正文 1」，序号和条目都错。
_LIST_RE = re.compile(
    r"^\s*(?:((?:\d+\.)*\d+)[.、)）]?|([（(]?[一二三四五六七八九十]+[）)]|[①②③④⑤⑥⑦⑧⑨⑩])|([-•*]))"
    r"\s*(?!\d)(.+)$")


def ensure_builtin(store: Store) -> int:
    """播种内置规则（已存在就不动：管理员改过的关键词不能被重启覆盖）。返回本次新增条数。"""
    return sum(1 for rule in BUILTIN_RULES if store.seed_rule(rule))


def ask_words(rule: Dict[str, Any]) -> List[str]:
    config = rule.get("config") or {}
    for key in _ASK_KEYS:
        words = config.get(key)
        if isinstance(words, list):
            return [str(word) for word in words if str(word).strip()]
    return []


def route_question(question: str, rules: List[Dict[str, Any]], mode: str = "auto") -> Dict[str, Any]:
    """三条路由：用户显式选 → 按问句强信号判 → 判不出交给大模型。

    「精确查询」（exact）只约束**不走大模型**，不约束**走哪条规则**：规则类型仍按
    问句关键词判（界面上叫「自动（按问句类型选链）」）。早前版本在这个分支直接
    return 而不带 kind，抽取器取不到 → exact 模式恒报未命中，「精确查询」整体失效。
    """
    explicit = mode == "exact"
    if mode == "smart":
        return {"chain": "llm", "routed_by": "user", "reason": "用户显式选「智能问答」（只走大模型链）"}
    if not explicit:
        for word in LLM_WORDS:
            if word in question:
                return {"chain": "llm", "routed_by": "auto",
                        "reason": f"问句里有归纳类词「{word}」，规则链做不了这类问题"}
    best: Optional[Dict[str, Any]] = None
    hit_words: List[str] = []
    for rule in rules:
        if not rule.get("enabled"):
            continue
        matched = [word for word in ask_words(rule) if word in question]
        if len(matched) > len(hit_words):
            best, hit_words = rule, matched
    if best:
        return {"chain": "rule", "kind": best["kind"], "rule": best,
                "routed_by": "user" if explicit else "auto",
                "reason": ("用户显式选「精确查询」，问句命中规则关键词：" if explicit
                           else "问句命中规则关键词：") + "、".join(hit_words)}
    if explicit:
        return {"chain": "rule", "kind": "", "routed_by": "user",
                "reason": "用户显式选「精确查询」，但问句没有命中任何规则关键词"}
    return {"chain": "llm", "routed_by": "auto",
            "reason": "问句里没有强信号（装备型号 / 部件名 + 参数名或条款），交给大模型链"}



def _citation(hit: Dict[str, Any]) -> str:
    text = str(hit.get("citation") or "").strip()
    if text:
        return text
    return str(hit.get("document_name") or hit.get("document_id") or "")


def _out_hit(hit: Dict[str, Any]) -> Dict[str, Any]:
    """出处条目：页码对 docx / md / txt 记为「无页码」，不编页码。"""
    return {"document_name": hit.get("document_name") or "",
            "citation": _citation(hit),
            "clause_no": hit.get("clause_no") or "",
            "title_path": hit.get("title_path") or "",
            "page": 0}


def _sentences(content: str) -> List[str]:
    return [part.strip() for part in re.split(r"(?<=[。；;！？!?\n])", content or "") if part.strip()]


#: 参数名里不该出现的虚词与动词：出现就说明这段不是「参数名 = 值」，而是叙述句被切了一刀。
_BAD_NAME_CHARS = "的是了由写和与及或者如按为以确观指示达到"


def _query_term_set(question: str) -> set:
    """问句词项：只要长度 ≥2 的实词。单字词（的 / 是 / 多少）会把什么句子都匹配上。"""
    return {word for word in _query_terms(question)
            if len(word.strip()) >= 2 and not word.strip().isdigit()}


def _name_matches(name: str, terms: set) -> bool:
    """参数名要跟问句问到的实词真对上（词是问句里的，又出现在名字里）。"""
    if any(ch in _BAD_NAME_CHARS for ch in name):
        return False
    return any(term in name for term in terms)


def _extract_param(hits: List[Dict[str, Any]], terms: set,
                   question: str = "") -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    items: List[Dict[str, Any]] = []
    seen = set()
    for hit in hits:
        citation = _citation(hit)
        for sentence in _sentences(hit.get("content") or ""):
            for match in _PARAM_RE.finditer(sentence):
                name, value, unit = match.group(1), match.group(2), match.group(3)
                # 参数名必须和问句问到的东西对得上，且不像型号/编号（含数字的一律不要，
                # 否则 HYS-CZ-002 会被切成「CZ = -002」这种漂亮但没用的行）。
                if (len(name) < 2 or len(name) > 8
                        or any(ch.isdigit() for ch in name) or not _name_matches(name, terms)):
                    continue
                key = (name, value.replace(" ", ""), citation)
                if key in seen:
                    continue
                seen.add(key)
                items.append({"参数": name, "数值": value.replace(" ", ""), "单位": unit or "—",
                              "出处": citation, "原文": sentence[:200]})
    conflicts: List[Dict[str, Any]] = []
    # 清洗名字后再按「参数名 + 数值」去重：同一件事被三份资料各记一遍，列三行只会显得啰嗦。
    # 关键是清洗完还要能对上问句词——否则「载荷超过」被削成「载荷」也照样混进温度题里。
    deduped: List[Dict[str, Any]] = []
    seen_pairs = set()
    for item in items:
        raw = str(item["参数"])
        item["参数"] = _clean_param_name(raw)
        if not _param_name_ok(item["参数"]):
            continue
        # 清洗后必须还留着当初让它命中的那个词：「载荷超过」削成「载荷」后，问温度时就不该再算命中。
        if not any(term in raw and term in item["参数"] for term in terms):
            continue
        pair = (item["参数"], item["数值"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        deduped.append(item)
    head = _head_term(question, terms) if question else ""
    if head:
        narrowed = [item for item in deduped if head in item["参数"]]
        if narrowed:
            deduped = narrowed
    # 末尾两个词都在名字里（「额定」+「压力」→ 额定工作压力）才算问到同一个参数；
    # 只对上「压力」的那些（系统压力 / 最高允许压力）在这一步被剔掉。
    tail = _tail_terms(question, terms, 2) if question else []
    if len(tail) == 2:
        strict = [item for item in deduped if all(term in item["参数"] for term in tail)]
        if strict:
            deduped = strict
    items = deduped
    by_name: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        by_name.setdefault(item["参数"], []).append(item)
    for name, group in by_name.items():
        values = sorted({item["数值"] for item in group})
        if len(values) > 1:
            conflicts.append({"参数": name, "候选值": values,
                              "说明": "同一参数在不同资料里取值不一致，规则链不自行裁决，请核版本",
                              "出处": [item["出处"] for item in group]})
    return items[:30], conflicts


def _extract_clause(hits: List[Dict[str, Any]], terms: set) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    items: List[Dict[str, Any]] = []
    # 带条款号的排前面：条款号是引用可定位的前提，抽到没编号的整段放后面。
    ordered = sorted(hits, key=lambda hit: 0 if hit.get("clause_no") else 1)
    for hit in ordered:
        body = str(hit.get("content") or "").strip()
        if not body:
            continue
        items.append({"条款号": hit.get("clause_no") or "—", "原文": body[:400],
                      "出处": _citation(hit), "标题路径": hit.get("title_path") or ""})
    return items[:10], []


def _extract_table(hits: List[Dict[str, Any]], terms: set) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    items: List[Dict[str, Any]] = []
    seen = set()
    for hit in hits:
        citation = _citation(hit)
        for line in (hit.get("content") or "").splitlines():
            if "|" not in line:
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) < 2 or set("".join(cells)) <= set("-: "):
                continue
            if not any(term in " ".join(cells) for term in terms):
                continue
            row = " ｜ ".join(cells)
            key = (row, citation)
            if key in seen:
                continue
            seen.add(key)
            items.append({"表格行": row[:300], "出处": citation,
                          "标题路径": hit.get("title_path") or ""})
    return items[:20], []


#: 清单问句里的空壳词：它们只是「问的形式」，不是「问的对象」，不能用来判定条目是否相关。
#: 不去掉的话，「有哪些 / 包括」这类词在条款里几乎不出现，会把最专指的词算成 0 次命中。
_LIST_FILLER = {
    "有哪些", "哪些", "哪个", "什么", "怎么", "如何", "怎样", "是否", "能否", "可以",
    "包括", "包含", "需要", "应该", "必须", "以及", "还有", "相关", "一下", "请问", "说明",
}

#: 交叉引用 / 元信息句式：命中这些的条目是在「指向别处」，不是清单本身。
_LIST_META_RE = re.compile(
    r"第\s*[0-9]+(?:\.[0-9]+)*\s*条|见\s*表|详见|为准|替代|适用于|本规程规定|本文件规定|本文件规定|见表")


def _focus_terms(terms: set, bodies: List[str]) -> set:
    """从问句词项里挑出**最专指**的那几个，用于判定条目是否切题。

    旧实现用「任一词出现即算命中」：问「液压举升系统有哪些安全阀」，只要条款里
    出现「液压举升系统」（整篇操作规程都有）就全算命中，于是把整篇 30 条监控/维修
    条款倒了出来，答非所问。这里改成按命中次数取最稀有的一档：

    * 最稀有的词在候选条目里出现 0 次 → 说明问的那个东西资料里根本没写，
      返回空集，由调用方如实报未命中（不拿文档主题词凑答案）；
    * 否则只保留出现次数等于最小值的词，用它们筛条目。
    """
    useful = [term for term in terms if term not in _LIST_FILLER]
    if not useful or not bodies:
        return set()
    counts = {term: sum(1 for body in bodies if term in body) for term in useful}
    rarest = min(counts.values())
    if rarest == 0:
        return set()
    return {term for term, count in counts.items() if count == rarest}


#: 参数名的尾巴上常见比较词（「油温超过 75 ℃」），剥掉才是参数名本身。
_PARAM_TAILS = ("不低于", "不高于", "不大于", "不小于", "超过", "达到", "至少", "最多", "以上", "以下")
#: 只剩比较词的名字（「超过：75 ℃」）不是参数名。
_PARAM_STOP = {"超过", "达到", "大于", "小于", "至少", "最多", "以上", "以下", "左右"}
#: 含动作词的名字是句子被切了一刀（「立即停机并泄压至：0 MPa」），不是参数。
#: 必须按**词**匹配：早前按单字匹配，把「泄压」里的「压」也当成动作词，
#: 结果所有「××压力」全被判死，额定压力直接抽不出来。
_PARAM_VERB_WORDS = ("停机", "泄压", "更换", "安装", "拆卸", "检查", "记录", "确认",
                     "保持", "禁止", "立即", "停止", "拆除", "启动", "关闭")


def _clean_param_name(name: str) -> str:
    """去掉粘在参数名上的虚词与比较词（「将溢流阀开启压力」「油温超过」）。

    正则按「名词 = 值」切句，动词和比较词会连进名字，列出来像机器翻译。
    剥完不足 3 字就原样返回，避免把「对流」「余量」这类真名词削坏。
    """
    text = (name or "").strip()
    while len(text) > 2 and text[0] in "将把其该此则即应需可对向给使经已再由从被":
        text = text[1:]
    for tail in _PARAM_TAILS:
        if len(text) - len(tail) >= 2 and text.endswith(tail):
            text = text[:-len(tail)]
            break
    return text


def _param_name_ok(name: str) -> bool:
    if name in _PARAM_STOP:
        return False
    return not any(word in name for word in _PARAM_VERB_WORDS)


def _head_term(question: str, terms: set) -> str:
    """问句的中心词：句尾最后出现的实词（「额定压力」→ 压力，「最大高度」→ 高度）。

    主题词（液压 / 举升 / 系统）在这一题里处处都在，拿它判相关等于不判；真正决定
    「问的是哪个参数」的是最后那个名词，中文问句的重心通常就落在句尾。
    """
    tail = _tail_terms(question, terms, 1)
    return tail[0] if tail else ""


def _tail_terms(question: str, terms: set, count: int = 2) -> List[str]:
    """问句末尾的 count 个实词，按在句中出现的先后排列。

    只取中心词（压力）仍然太宽——「系统压力」「额定工作压力」都含压力；取末尾两个词
    组成「额定压力」「开启压力」「最大高度」，才真正区分开问的是哪个参数。
    """
    stop = {"多少", "多少度", "什么", "哪些", "哪个", "怎么", "如何", "怎样", "是否", "能否",
            "可以", "必须", "需要", "应该", "是", "的", "了", "吗", "呢", "请问", "说明"}
    ordered = sorted((term for term in terms if term not in stop),
                     key=lambda term: question.rfind(term))
    return ordered[-count:] if ordered else []


def _concentrate_by_doc(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """清单只保留主文档的条目。

    同一批检索片段会横跨操作规程、故障案例、台账三类文档，混在一起列出来就是「拼盘」：
    问举升前检查，却夹带启动、试车、资料管理。主文档占到一半以上时以它为准；
    不足一半说明本来就该跨文档汇总，不动。
    """
    if not items:
        return items
    counts: Dict[str, int] = {}
    for item in items:
        key = str(item.get("出处") or "")
        counts[key] = counts.get(key, 0) + 1
    top = max(counts.values())
    if top * 2 < len(items):
        return items
    main = next(key for key, count in counts.items() if count == top)
    return [item for item in items if str(item.get("出处") or "") == main]


def _list_is_weak(items: List[Dict[str, Any]]) -> bool:
    """抽出来的条目算不算「真清单」。

    关键词清单只能捞到「带编号、且字面出现关键词」的行。当原文把清单写成表格
    （「由七个部件组成，见表 1」）或用交叉引用指向别处（「第 4.1 条（油温监控）」
    「以维修规程为准」）时，捞到的就只是元信息，看着有出处、其实没答案。
    这类结果不能当结论给用户：少于 2 条，或过半是交叉引用，一律判弱，交大模型归纳。
    """
    if len(items) < 2:
        return True
    # 条目一多又横跨几份文档，基本是「把带关键词的条款都抄出来」，不是一份清单：
    # 问举升前检查，会连适用范围、故障案例、维修试车一起倒给用户。这种交给大模型归纳。
    if len(items) >= 10 and len({str(item.get("出处") or "") for item in items}) >= 2:
        return True
    meta = sum(1 for item in items if _LIST_META_RE.search(str(item.get("条目") or "")))
    return meta * 2 >= len(items)


def _extract_list(hits: List[Dict[str, Any]], terms: set) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    candidates: List[Tuple[Dict[str, Any], str, Any, str]] = []
    for hit in hits:
        citation = _citation(hit)
        for line in (hit.get("content") or "").splitlines():
            if "|" in line:      # 表格行归「表格某行」那类规则，不混进清单
                continue
            match = _LIST_RE.match(line)
            if not match:
                continue
            body = match.group(4).strip()
            if body:
                candidates.append((hit, citation, match, body))
    focus = _focus_terms(terms, [item[3] for item in candidates])
    if not focus:
        return [], []
    items: List[Dict[str, Any]] = []
    seen = set()
    for _hit, citation, match, body in candidates:
        if not any(term in body for term in focus):
            continue
        number = match.group(1) or match.group(2) or match.group(3) or ""
        key = (number, body, citation)
        if key in seen:
            continue
        seen.add(key)
        items.append({"序号": number or "—", "条目": body[:200], "出处": citation})
    items = _concentrate_by_doc(items[:30])
    # 捞到的是交叉引用或只有一条 → 不是真清单，返回空让调用方回落大模型（exact 模式则如实报未命中）
    return ([], []) if _list_is_weak(items) else (items, [])



_EXTRACTORS = {"param": _extract_param, "clause": _extract_clause,
               "table": _extract_table, "list": _extract_list}


def _run_extractor(kind: str, hits: List[Dict[str, Any]], terms: set,
                   question: str = "") -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """统一入口：只有参数抽取需要问句（用来定位中心词），其余按片段抽即可。"""
    extractor = _EXTRACTORS.get(kind)
    if extractor is None:
        return [], []
    if kind == "param":
        return extractor(hits, terms, question)
    return extractor(hits, terms)


def _compose(kind: str, items: List[Dict[str, Any]], conflicts: List[Dict[str, Any]]) -> str:
    """组合：按模板拼装，单值直接给、多项出条目，每条都带出处；不改写原文。"""
    if not items:
        return ""
    lines = [f"{LABELS.get(kind, kind)}抽取结果（{len(items)} 条，逐条带出处）："]
    for item in items:
        if kind == "param":
            unit = "" if item["单位"] in ("", "—") else item["单位"]
            lines.append(f"- {item['参数']}：{item['数值']} {unit}（{item['出处']}）")
        elif kind == "clause":
            lines.append(f"- 【{item['出处']}】§{item['条款号']}\n  {item['原文']}")
        elif kind == "table":
            lines.append(f"- {item['表格行']}（{item['出处']}）")
        else:
            lines.append(f"- {item['序号']} {item['条目']}（{item['出处']}）")
    for conflict in conflicts:
        lines.append(f"！{conflict['参数']} 取值冲突：{'、'.join(conflict['候选值'])} —— 不自行裁决，请核版本")
    return "\n".join(lines)


def extract_with_hits(question: str, kind: str, hits: List[Dict[str, Any]]) -> Dict[str, Any]:
    """给**已经检索好的片段**做一次抽取（问答链复用同一批片段，不重复检索一遍）。

    返回 {items, conflicts, answer}；抽不到就是空 items + 空 answer，由调用方决定回落还是如实报未命中。
    """
    extractor = _EXTRACTORS.get(kind)
    if not extractor or not hits:
        return {"items": [], "conflicts": [], "answer": ""}
    items, conflicts = _run_extractor(kind, hits, _query_term_set(question), question)
    return {"items": items, "conflicts": conflicts,
            "answer": _compose(kind, items, conflicts) if items else ""}


def record_rule_run(store: Store, *, question: str, user: str = "", mode: str = "auto",
                    routed_by: str = "auto", chain: str = "rule", kind: str = "", rule: str = "",
                    items: Optional[List[Dict[str, Any]]] = None, conflicts: Optional[List[Dict[str, Any]]] = None,
                    hits: Optional[List[Dict[str, Any]]] = None, answer: str = "", hit: bool = False,
                    miss_reason: str = "", elapsed_ms: int = 0, trace_id: str = "") -> str:
    """把一次规则链作答写进抽取留痕（问题 → 规则 → 命中位置 → 输出）。"""
    return store.add_rule_log({
        "trace_id": trace_id or new_id("tr"), "user": user, "question": question, "mode": mode,
        "routed_by": routed_by, "chain": chain, "kind": kind, "rules": rule,
        "hits": [_out_hit(item) for item in (hits or [])[:10]],
        "output": items or [], "answer": answer, "hit": hit, "conflict": bool(conflicts),
        "miss_reason": miss_reason, "elapsed_ms": elapsed_ms})


def run_extract(store: Store, gateway, question: str, dataset_ids: List[str], *,
                mode: str = "auto", top_k: int = 10, threshold: float = 0.2,
                use_kg: bool = False, user: str = "",
                max_secret: Optional[str] = None) -> Dict[str, Any]:
    """跑一次精确查询（试跑也用这条）。返回 ExtractResult 形状的字典，并落一条抽取留痕。"""
    started = time.perf_counter()
    trace_id = new_id("tr")
    rules = store.list_rules()
    decision = route_question(question, rules, mode)
    chain = decision["chain"]
    kind = decision.get("kind") or ""
    rule = decision.get("rule") or {}

    result = retrieve(store, gateway, question, dataset_ids, top_k=top_k, threshold=threshold,
                      vector_weight=0.3, use_kg=use_kg, max_secret=max_secret)
    hits = result.get("chunks") or []
    out_hits = [_out_hit(hit) for hit in hits[:10]]

    items: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    answer_text = ""
    miss_reason = ""
    routed_by = decision["routed_by"]

    if chain == "rule":
        if _EXTRACTORS.get(kind) and hits:
            terms = _query_term_set(question)
            items, conflicts = _run_extractor(kind, hits, terms, question)
        if items:
            answer_text = _compose(kind, items, conflicts)
        else:
            miss_reason = "规则未命中：库里没有能直接抽成结构化结果的片段"
            # auto 模式按设计回落大模型链，并明确标注；exact 模式只走规则链，如实报未命中。
            if mode == "auto":
                answer_text = _llm_answer(store, gateway, question, hits)
                chain, routed_by = "llm", "fallback"
                miss_reason = "规则链未命中，以下为模型归纳"
    else:
        answer_text = _llm_answer(store, gateway, question, hits)

    hit = bool(items) if routed_by != "fallback" else bool(hits)
    payload = {
        "chain": chain, "mode": mode, "routed_by": routed_by, "kind": kind,
        "rules": str(rule.get("name") or ""), "items": items, "conflicts": conflicts,
        "answer": answer_text, "hit": bool(hit), "miss": not items and chain == "rule",
        "miss_reason": miss_reason, "hits": out_hits,
        "locate_note": "出处精确到 文件｜资料编号 版本 §条款号；docx / md / txt 无固定分页，页码记为「无页码」。",
        "route_reason": decision["reason"],
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }
    record_rule_run(store, question=question, user=user, mode=mode, routed_by=routed_by, chain=chain,
                    kind=kind, rule=str(rule.get("name") or ""), items=items, conflicts=conflicts,
                    hits=out_hits, answer=answer_text, hit=payload["hit"],
                    miss_reason=miss_reason, elapsed_ms=payload["elapsed_ms"], trace_id=trace_id)
    payload["trace_id"] = trace_id
    return payload


def _llm_answer(store: Store, gateway, question: str, hits: List[Dict[str, Any]]) -> str:
    """大模型链：同一套检索片段 + 同一套系统提示词，只是让模型组织语言。"""
    try:
        messages = [{"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": build_prompt(question, hits)}]
        return str(gateway.chat(messages))
    except Exception as exc:  # noqa: BLE001 —— 试跑页不该因为模型不可用就整页报错
        return f"（大模型链不可用：{exc}）"
