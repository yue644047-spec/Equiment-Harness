"""统一提问入口 · 四类意图识别（docs/11 §3.6.2 表 28 + V8.3 3.7.2/3.7.4）。

四类意图：
  * `knowledge` 知识库问答：原理 / 参数 / 规程 / 条款 / 故障处理；
  * `biz`       业务库查询：台账 / 履历 / 统计 / 数量 / 时间范围；
  * `eval`      评价反馈：对上一轮回答打分、赞踩、提改进建议；
  * `other`     其他：寒暄、系统操作咨询、与装备保障无关的输入。

设计约束（W1 第一步，**只做纯函数，不接线**）：
  1. 规则判定，不调模型——可离线、可解释、可单测；模型兜底留到接线后再加；
  2. 输出 `intent / confidence / signals / ambiguous / clarify`，调用方据此分流或追问；
  3. 知识库问答是**默认类**：没有结构化信号时仍走资料问答，不轻易判「其他」；
  4. 业务库查询必须出现结构化信号（台账/履历/统计/数量/时间范围等），
     避免把「有哪些步骤」这类资料清单问题误判成查库。

与 `qachain.route_question` 的关系：本模块只判「问哪类服务」；判为 `knowledge`
之后，仍由既有规则链/大模型链二路路由决定怎么答，两者不互相替代。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

INTENTS = ("knowledge", "biz", "eval", "other")
LABELS = {"knowledge": "知识库问答", "biz": "业务库查询", "eval": "评价反馈", "other": "其他"}

#: 明确指向业务库的结构化词。权重 4 = 单独出现即可定类，3 = 强信号，2 = 上下文信号。
_BIZ_TERMS: Dict[str, int] = {
    "台账": 4, "履历": 4, "检修记录": 4, "维修记录": 4, "故障记录": 4,
    "设备清单": 4, "资产清单": 4, "数据库": 4, "sql": 4,
    "统计": 4, "汇总": 4, "占比": 4, "排名": 4, "同比": 4, "环比": 4,
    "故障率": 3, "合格率": 3, "完成率": 3, "平均值": 3, "总数": 3, "合计": 3,
    "多少台": 3, "几台": 3, "几次": 3, "哪些设备": 3, "哪些装备": 3, "表结构": 3, "明细": 2,
    "今年": 2, "去年": 2, "上月": 2, "本月": 2, "本周": 2, "截至": 2, "截止到": 2,
    "数量": 2, "次数": 2, "查询": 2, "字段": 2, "记录": 1, "清单": 1, "多少": 1,
}

#: 明确指向资料的词。与业务库词重叠时按总分比较，不搞「谁先出现谁赢」。
_KNOWLEDGE_TERMS: Dict[str, int] = {
    "规程": 4, "条款": 4, "原理": 4, "术语": 4, "缩略语": 4, "怎么修": 4, "如何操作": 4,
    "结构": 3, "组成": 3, "作用": 3, "参数": 3, "压力": 3, "温度": 3, "流量": 3,
    "转速": 3, "力矩": 3, "排量": 3, "容量": 3, "重量": 3, "故障": 3, "排除": 3,
    "维修": 3, "操作": 3, "步骤": 3, "规定": 3, "标准": 3, "型号": 3, "备件": 3,
    "禁止": 3, "为什么": 3, "区别": 3, "对比": 3, "定义": 3, "指标": 3, "规范": 3,
    "流程": 3, "章节": 3, "手册": 3, "要求": 2, "工具": 2, "注意": 2, "必须": 2,
    "应当": 2, "允许": 2, "原因": 2, "影响": 2, "方法": 2, "依据": 2, "资料": 2, "文档": 2,
}

#: 评价动作：必须带「回答/答案/结果」等上下文，避免把「评价指标」误判成打分。
_EVAL_ACTIONS = [
    re.compile(r"(打(?:个)?分|评(?:个)?分|评分|评价|点评|反馈).{0,8}(回答|答案|结果|上一轮|刚才)"),
    re.compile(r"(回答|答案|结果|上一轮|刚才).{0,8}(打(?:个)?分|评(?:个)?分|评分|评价|点评|反馈)"),
    re.compile(r"(给|对).{0,6}(这个|这条|刚才的)?(回答|答案).{0,4}(打(?:个)?分|评(?:个)?分|评价|点评)"),
    re.compile(r"(重新|再|换个).{0,3}(回答|答一遍|生成)"),
    re.compile(r"(改进|优化).{0,6}(建议|意见|回答)"),
]
#: 评价态度：不一定出现「回答」二字，但语义只在评价场景成立。
_EVAL_SENTIMENT = re.compile(
    r"(答非所问|答得不对|回答得不对|回答不对|答案不对|答错|太笼统|不准确|没帮助|有帮助|不满意|很满意)")
_EVAL_BARE = re.compile(r"^(赞|踩|点赞|点踩|好评|差评|有用|没用)[!！。.\s]*$")

#: 寒暄 / 元问题：只有整句就是这些内容时才判「其他」，避免吞掉「你好，压力是多少」。
_OTHER_PATTERNS = [
    re.compile(r"^(你好|您好|hi|hello|嗨|在吗|在么|早上好|晚上好)[!！。,.，\s]*$", re.I),
    re.compile(r"^(谢谢|多谢|感谢|再见|拜拜|辛苦了)[!！。,.，\s]*$"),
    re.compile(r"^(你是谁|你叫什么|你能做什么|你会什么|你是什么模型)[?？!！。\s]*$"),
    re.compile(r"^(测试|test|111|123)[!！。.\s]*$", re.I),
    re.compile(r"(今天|现在).{0,2}(几号|几点|日期|时间|天气)"),
    re.compile(r"(讲个笑话|写首诗|翻译一下|帮我写代码)"),
]

#: 业务库的「句式信号」：词序不固定时，用相邻关系补。
_BIZ_PATTERNS = [
    (re.compile(r"(设备|装备|车辆|器材).{0,4}(有哪些|多少|清单|列表)"), 3),
    (re.compile(r"(有多少|几台|多少台).{0,4}(设备|装备|车辆|器材)"), 3),
    (re.compile(r"(按|分).{0,2}(月|年|季度|单位|部门).{0,4}(统计|汇总|排名)"), 3),
]


def _normalize(question: str) -> str:
    text = str(question or "").strip().lower()
    return text.replace("\u3000", " ")


def _matched_terms(text: str, table: Dict[str, int]) -> List[Tuple[str, int]]:
    """命中的词；被更长命中词包含的短词不重复计分（「检修记录」不再叠加「记录」）。"""
    hits = [(term, weight) for term, weight in table.items() if term in text]
    kept: List[Tuple[str, int]] = []
    for term, weight in hits:
        if any(term != other and term in other for other, _ in hits):
            continue
        kept.append((term, weight))
    return kept


def _scores(text: str) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
    scores = {name: 0 for name in INTENTS}
    signals: List[Dict[str, Any]] = []

    for term, weight in _matched_terms(text, _BIZ_TERMS):
        scores["biz"] += weight
        signals.append({"intent": "biz", "term": term, "weight": weight})
    for term, weight in _matched_terms(text, _KNOWLEDGE_TERMS):
        scores["knowledge"] += weight
        signals.append({"intent": "knowledge", "term": term, "weight": weight})
    for pattern, weight in _BIZ_PATTERNS:
        match = pattern.search(text)
        if match and not any(match.group(0) == item["term"] for item in signals):
            scores["biz"] += weight
            signals.append({"intent": "biz", "term": match.group(0), "weight": weight})

    if any(pattern.search(text) for pattern in _EVAL_ACTIONS) or _EVAL_BARE.match(text):
        scores["eval"] += 5
        signals.append({"intent": "eval", "term": "评价动作", "weight": 5})
    for sentiment in _EVAL_SENTIMENT.findall(text):
        scores["eval"] += 3
        signals.append({"intent": "eval", "term": sentiment, "weight": 3})
    return scores, signals


def _confidence(scores: Dict[str, int], intent: str) -> float:
    top = scores.get(intent, 0)
    if top <= 0:  # 默认知识库但一个信号都没有：低置信，调用方可提示补充
        return 0.30
    total = sum(scores.values())
    if total <= 0:
        return 0.30
    runner_up = max((value for name, value in scores.items() if name != intent), default=0)
    margin = max(0.0, (top - runner_up) / top)
    return round(min(0.95, 0.45 + 0.35 * margin + 0.20 * min(top, 6) / 6), 2)


def classify(question: str, has_previous: bool = True) -> Dict[str, Any]:
    """判四类意图。纯函数，不依赖 Store / 模型 / 网络。

    `has_previous=False` 时，评价动作会转为澄清（没有上一轮可评价）。
    """
    text = _normalize(question)
    scores, signals = _scores(text)

    # 1. 寒暄 / 元问题：整句匹配才算，避免吞掉领域问题
    if any(pattern.search(text) for pattern in _OTHER_PATTERNS):
        return {"intent": "other", "label": LABELS["other"], "confidence": 0.90,
                "scores": scores, "signals": signals, "ambiguous": False, "clarify": ""}

    # 2. 评价：明确动作优先；只有态度词时，要求没有更强的领域信号
    if scores["eval"] >= 5:
        clarify = "" if has_previous else "你要评价的是哪一条回答？请先指出对应回答，或直接在回答下方打分。"
        return {"intent": "eval", "label": LABELS["eval"],
                "confidence": _confidence(scores, "eval"), "scores": scores,
                "signals": signals, "ambiguous": not has_previous, "clarify": clarify}

    knowledge, biz = scores["knowledge"], scores["biz"]
    if scores["eval"] >= 3 and knowledge < 3 and biz < 3:
        return {"intent": "eval", "label": LABELS["eval"],
                "confidence": _confidence(scores, "eval"), "scores": scores,
                "signals": signals, "ambiguous": False, "clarify": ""}

    # 3. 业务库与知识库**完全打平**才澄清；只差 1 分按高分走，避免正常问句被反复追问
    if biz >= 3 and knowledge >= 3 and biz == knowledge:
        return {"intent": "biz" if biz >= knowledge else "knowledge",
                "label": "待澄清", "confidence": 0.40, "scores": scores, "signals": signals,
                "ambiguous": True,
                "clarify": "你是想查资料里的规定/参数，还是查业务库里的台账与统计？"}

    if biz >= 3 and biz > knowledge:
        return {"intent": "biz", "label": LABELS["biz"], "confidence": _confidence(scores, "biz"),
                "scores": scores, "signals": signals, "ambiguous": False, "clarify": ""}

    # 4. 默认知识库：没有结构化信号就按资料问答处理，不轻易判「其他」
    ambiguous = not text
    clarify = "请补充一下：你想问的是资料条款、业务数据，还是对回答的评价？" if ambiguous else ""
    if len(text) <= 6 and sum(scores.values()) == 0:
        ambiguous = True
        clarify = "请补充一下：你想问的是资料条款、业务数据，还是对回答的评价？"
    return {"intent": "knowledge", "label": LABELS["knowledge"],
            "confidence": _confidence(scores, "knowledge"), "scores": scores,
            "signals": signals, "ambiguous": ambiguous, "clarify": clarify}


__all__ = ["INTENTS", "LABELS", "classify"]
