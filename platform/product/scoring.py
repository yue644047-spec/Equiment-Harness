"""三主观 + 三客观的评价落点（ADR-D25；维度口径见 docs/01 V2.2）。

主观三项（用户在门户打分）：满意度 / 有用性 / 体验感（docs/01 回执三项）。
客观三项（系统自动算，人工可复核覆盖）：**FA 事实准确性 / KC 知识完备性 / RE 相关性**
（与技术方案 V7.0 表 4「主观、客观各 3 项」逐项一致）；CL 表达清晰度改为**诊断项**，
照常采集展示但不进入综合指数（docs/01 §8.11，ADR-D66）。

核心一致性要求（甲方 2026-09-27 明确）：
  **检索不到就是检索不到**——主观侧要能反映"未检索"，客观侧同样判为未命中，
  并且必须告诉用户"这份资料缺了什么"，而不是给一个假分数糊过去。

因此：
  * 命中为空 → 客观三项返回 no_hit=True 且三项为 None（不参与均值，不补 0）；
  * 命中有但要点缺失 → 客观分照打，并把缺口写入覆盖缺口表（维度 D1/D7）。
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from .embedder import ModelError, ModelGateway
from .store import Store
from .textutil import normalize_for_prompt

FENCE = chr(96) * 3

STOPWORDS = {
    "如何", "怎么", "怎样", "什么", "哪些", "哪个", "是否", "能否", "可以", "为什么", "多少", "多久",
    "请", "说明", "介绍", "告诉我", "一下", "以及", "还有", "需要", "应该", "必须", "这个", "那个",
    "我们", "你们", "他们", "的", "了", "吗", "呢", "和", "与", "或", "在", "把", "是",
    "有", "无", "中", "上", "下", "里", "时", "后", "前", "等", "根据", "按照", "关于",
    # 不用单字「对 / 被」做分隔：会把「读者对象」「被控对象」这类真词拆成两半
}

JUDGE_PROMPT = (
    "你是装备技术资料问答的严格判官。依据【检索片段】给【回答】打三项客观分，1–5 整数：\n"
    "FA 事实准确性：回答里的事实是否都能在片段中找到依据；出现片段中没有的数值/编号/结论记 1。\n"
    "KC 知识完备性：**先看片段里有没有问题所问的信息**——片段里根本没有所问内容（无法据资料作答）时 KC 记 1–2；"
    "片段有该信息但回答漏了要点，按缺口大小扣分。\n"
    "RE 相关性：是否切题、没有答非所问或夹带无关内容。\n"
    "CL 表达清晰度（诊断项，不进入综合指数）：结构是否清楚、术语是否规范、是否便于按步骤执行。\n"
    "【出处口径】片段开头的《文件名》与条款号是检索元数据带的真实出处，回答标注出处即以此为准；"
    "不得以「片段正文里没出现文件名」为由扣 FA。\n"
    "判据只写能在【检索片段】和【回答】里直接核对的事实，条数/页数只允许引用【核对表】给的数字。\n"
    "只输出 JSON，不要任何解释文字："
    '{"fa": 1, "kc": 1, "re": 1, "cl": 1, "reason": "一句话判据"}'
)

#: 判分输出本身很短（一个 JSON），但推理类模型（如 deepseek-flash）会先花预算输出思维链，
#: 预算过小会把 content 挤空（finish_reason=length → content=""，判分解析失败、三项变 null）。
#: 因此给足预算，并在 content 仍为空时放大预算再判一次。
JUDGE_MAX_TOKENS = 1024
JUDGE_RETRY_TOKENS = 4096


#: 指代前缀：问题里的「本计划规定…」「该手册…」不是要素，剥掉后才剩实体
_TERM_PREFIX = ("本开发计划", "本计划", "本文件", "本手册", "本系统", "本项目", "本产品", "本次",
                "上述", "以上", "该", "其", "其中")
#: 头部动词：「包括几个模块」里的「包括」不是要素
_TERM_HEAD_VERB = ("包括", "包含", "分为", "共有", "主要有", "有")
#: 量词/虚词开头：分词后常见「个模块」「条要求」这类残渣，开头的量词不是要素
_TERM_HEAD_DROP = "个些条项种次部分批量几"
#: 尾部虚词：中文不分词，问句尾部的「分别」「几个」会粘在实体后面
_TERM_TAIL_STOP = ("分别", "包括", "如下", "几个", "哪些", "什么", "多少")
#: 纯泛词：没有实体信息，作为缺口要素无法整改
_TERM_BAD = {"如下", "以下", "上述", "以上", "相关", "有关", "分别", "包括", "其中", "进行", "按照",
             "根据", "规定", "要求", "说明", "情况", "内容", "方面", "问题", "方法"}


def _clean_term(word: str) -> str:
    """清洗分词残渣，返回可整改的要素名（空串表示丢弃）。"""
    term = (word or "").strip()
    changed = True
    while changed and len(term) >= 2:
        changed = False
        for prefix in sorted(_TERM_PREFIX, key=len, reverse=True):
            if term.startswith(prefix) and len(term) > len(prefix):
                term = term[len(prefix):]
                changed = True
                break
        for verb in _TERM_HEAD_VERB:
            if term.startswith(verb) and len(term) > len(verb) + 1:
                term = term[len(verb):]
                changed = True
                break
        while term and term[0] in _TERM_HEAD_DROP and len(term) > 2:
            term = term[1:]
            changed = True
        for tail in _TERM_TAIL_STOP:
            if term.endswith(tail) and len(term) > len(tail) + 1:
                term = term[:-len(tail)]
                changed = True
                break
    term = term.strip()
    if len(term) < 2 or len(term) > 12:
        return ""
    if term in _TERM_BAD:
        return ""
    return term


def question_terms(question: str, limit: int = 6) -> List[str]:
    """从问题里抽取要素（去疑问词与停用词，保留 2–12 字的中文词块与英文代号）。"""
    text = question or ""
    text = re.sub(r"[？?！!。，,；;：:、（）()\[\]【】]", " ", text)
    text = text.replace(chr(34), " ").replace(chr(39), " ")
    terms: List[str] = []
    for piece in text.split():
        if not piece:
            continue
        if re.fullmatch(r"[0-9A-Za-z_.\-]{2,}", piece):
            terms.append(piece)
            continue
        chunk = piece
        for stop in sorted(STOPWORDS, key=len, reverse=True):
            chunk = chunk.replace(stop, " ")
        for word in chunk.split():
            cleaned = _clean_term(word)
            if cleaned:
                terms.append(cleaned)
    seen: List[str] = []
    for term in terms:
        if term not in seen:
            seen.append(term)
    return seen[:limit]


def detect_no_hit(hits: List[Dict[str, Any]]) -> bool:
    return not hits


def _term_in_text(term: str, text: str) -> bool:
    """要素是否出现在片段里。

    中文不分词，问句里的复合词常连成一串（「液压泵站溢流阀调定压力」），整串匹配会
    因为中间夹了型号/空格而判不中，把有资料的问句误判成未命中。因此整串不中时，
    按 2-gram 覆盖率兜底：一半以上的二字片段出现，就认为该要素在片段里有依据。
    """
    if term in text:
        return True
    if len(term) < 4:
        return False
    grams = [term[i:i + 2] for i in range(len(term) - 1)]
    if not grams:
        return False
    hits = sum(1 for gram in grams if gram in text)
    return hits / len(grams) >= 0.5


def coverage_miss(question: str, hits: List[Dict[str, Any]], min_rate: float = 0.34) -> Dict[str, Any]:
    """命中片段是否真的回答了问题：用「问题要素在片段里的出现比例」判定。

    检索器总会返回 top_k 条（哪怕都不相关），所以「检索不到」不能只看 hits 是否为空。
    覆盖率低于阈值时判为**未命中**：客观三项不适用、给出缺口清单，
    与主观侧的「未检索」保持一致（ADR-D25）。
    """
    if not hits:
        return {"miss": True, "rate": 0.0, "reason": "检索命中为空"}
    terms = question_terms(question)
    if not terms:
        return {"miss": False, "rate": 0.0, "reason": ""}
    best = 0.0
    for hit in hits[:6]:
        text = normalize_for_prompt(str(hit.get("content") or ""), limit=2000)
        hit_rate = sum(1 for term in terms if _term_in_text(term, text)) / len(terms)
        best = max(best, hit_rate)
    return {"miss": best < min_rate, "rate": round(best, 3),
            "reason": "命中片段的要素覆盖率仅 " + str(round(best * 100)) + "%（阈值 " + str(int(min_rate * 100)) + "%）"}


def build_gaps(store: Store, dataset_ids: List[str], question: str,
               hits: List[Dict[str, Any]], reason: str = "",
               blame: str = "文档", coverage_rate: Optional[float] = None) -> List[Dict[str, Any]]:
    """把「差什么」写成可整改的缺口条目（含已入库资料清单，便于判断该补哪一份）。

    blame 决定整改方向，不能一律记成「资料覆盖缺口」：
      * 文档 —— 已入库资料里确实没有/没写细，补条款、补文档；
      * 系统 —— 资料检索到了（hits 非空），但规则链没抽出结构化条目，属规则覆盖或抽取能力问题，
        该补的是规则/抽取器，不是再往库里塞一份同样的资料。
    """
    terms = question_terms(question)
    datasets = [item for item in store.list_datasets() if item["id"] in dataset_ids] or store.list_datasets()
    inventory: List[str] = []
    for dataset in datasets:
        for document in store.list_documents(dataset["id"])[:12]:
            inventory.append(dataset["name"] + " / " + document["name"])
    system_side = blame == "系统"
    # 命中但覆盖不足 ≠ 完全没检索到：措辞必须分开，否则整改人会拿着「未检索到」的结论
    # 去找一份其实已经入库、只是写得不细的资料（实测「命中片段未覆盖」被写成了「未检索到」）。
    # coverage_rate 是检索命中的要素覆盖率：0 表示片段与问题毫不相关，本质仍是「没这份资料」，
    # 不能因为 hits 非空就说「已检索到相关资料」。
    thin = bool(hits) and not system_side and (coverage_rate is None or coverage_rate >= 0.2)
    gaps: List[Dict[str, Any]] = []
    for term in terms:
        if system_side:
            missing = ("资料已检索到（" + str(len(hits)) + " 片），但规则链未抽出「" + term
                       + "」的可判定条目，已回落大模型归纳")
            suggestion = ("为「" + term + "」补一条抽取规则或调整句式模板，确认规则试跑能抽出条目"
                          "（维度 D1 覆盖完备性 / 规则覆盖率）")
        elif thin:
            missing = ("已检索到相关资料，但「" + term + "」的条款不足以支撑回答（" + (reason or "覆盖不足") + "）")
            suggestion = ("补充「" + term + "」的细则条款（数值、判定条件、适用工况等），"
                          "并确认细分标题可被切片（维度 D1 覆盖完备性）")
        else:
            missing = ("已入库资料中未检索到与「" + term + "」相关的条款（" + (reason or "检索命中为空") + "）")
            suggestion = ("补充「" + term + "」相关条款并确认标题层级与编号可解析"
                          "（维度 D1 覆盖完备性 / D7 结构可检索性）")
        gaps.append({
            "term": term,
            "missing": missing,
            "suggestion": suggestion,
            "dimension": "D1",
            "inventory": inventory[:8],
        })
    if not gaps:
        gaps.append({
            "term": question[:20],
            "missing": ("资料已检索到，但规则链未抽出与该问题对应的条目，已回落大模型归纳")
                       if system_side else "已入库资料中未检索到与该问题相关的条款",
            "suggestion": ("补抽取规则并试跑验证命中（规则覆盖率）") if system_side
                          else "补充对应条款或新增资料后重新入库（维度 D1 覆盖完备性）",
            "dimension": "D1",
            "inventory": inventory[:8],
        })
    return gaps


def judge_objective(gateway: ModelGateway, question: str, answer: str,
                    hits: List[Dict[str, Any]]) -> Dict[str, Any]:
    """自动客观三项（FA/KC/RE）+ 诊断项 CL。未命中直接返回 no_hit，不调用模型、不给假分。

    判官看得到的东西必须和回答依据一致，否则会出现「判据里断言一个回答中并不存在的缺陷」
    （实测：回答正好 30 条，判据却说「声称30条实际不足」）。因此这里：
      * 片段上限从 8 提到 12，尽量覆盖回答实际引用的范围；
      * 先给一张**核对表**（片段数 / 回答条目数 / 出处数），并禁止判官断言核对表之外的数字；
      * 判分返回后再做一次**可核对性校验**，把无法在回答或片段中验证的数量断言剔掉。
    """
    if not hits:
        return {"no_hit": True, "fa": None, "kc": None, "re": None, "cl": None,
                "reason": "本次未检索到任何资料片段，客观三项不适用（不参与均值）", "source": "auto"}

    blocks = []
    for index, hit in enumerate(hits[:12], 1):
        # 片段带头标注来源文件与条款定位：判官才能核对「回答给的出处」是否真实，
        # 否则会以「片段里没有文件名」为由误判 FA（实测：回答正确标注了 06-术语表，仍被扣分）。
        head = str(hit.get("citation") or hit.get("document_name") or "").strip()
        body = normalize_for_prompt(str(hit.get("content") or ""), limit=800)
        blocks.append("[" + str(index) + "] " + (("《" + head + "》") if head else "") + body)
    bullets = sum(1 for line in (answer or "").splitlines() if line.strip().startswith(("-", "*")))
    citations = len({str(hit.get("citation") or "") for hit in hits if hit.get("citation")})
    facts = (f"【核对表】检索片段 {len(hits)} 条（下列仅展示前 {min(len(hits), 12)} 条）；"
             f"回答中的条目 {bullets} 条；涉及出处 {citations} 处。"
             "判据只允许引用这三种数字，其他数量断言（条数 / 页数 / 章节数）一律不要写。")
    user = (facts
            + "\n\n【检索片段】\n" + "\n\n".join(blocks)
            + "\n\n【用户问题】\n" + question
            + "\n\n【回答】\n" + (answer or "")[:2000])
    messages = [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": user}]
    try:
        raw = gateway.chat(messages, temperature=0.0, max_tokens=JUDGE_MAX_TOKENS)
        if not (raw or "").strip():
            # 推理类模型的思维链把预算吃满、content 被挤空：放大预算再判一次
            raw = gateway.chat(messages, temperature=0.0, max_tokens=JUDGE_RETRY_TOKENS)
    except ModelError as exc:
        return {"no_hit": False, "fa": None, "kc": None, "re": None, "cl": None,
                "reason": "自动判分未完成：" + str(exc)[:200], "source": "auto"}
    parsed = _parse_json(raw)
    if not parsed:
        return {"no_hit": False, "fa": None, "kc": None, "re": None, "cl": None,
                "reason": "自动判分返回无法解析：" + (raw or "")[:150], "source": "auto"}
    return {
        "no_hit": False,
        "fa": _clip(parsed.get("fa")),
        "kc": _clip(parsed.get("kc")),
        # 兼容只回 cl 的旧提示词输出：把 cl 当作 re 的回落值（避免历史模型输出直接判空）
        "re": _clip(parsed.get("re") if parsed.get("re") is not None else parsed.get("cl")),
        "cl": _clip(parsed.get("cl")),
        "reason": _sanitize_reason(str(parsed.get("reason") or ""), answer, hits),
        "source": "auto",
    }


#: 判据里「数字 + 量词」的断言（条 / 项 / 页 / 处 / 份），用于核对它是否在说回答里没有的事。
_CLAIM_RE = re.compile(r"([0-9]+)\s*(条|项|页|处|份)")


def _sanitize_reason(reason: str, answer: str, hits: List[Dict[str, Any]]) -> str:
    """剔除判据里无法核对的数量断言。

    判官是模型，会顺手写「声称 30 条实际不足」这类听上去很专业、但一核对就假的话。
    判据是要给人看的复核依据，宁可少一句，也不能留一句站不住的。
    """
    text = (reason or "").strip()
    if not text:
        return ""
    allowed = {len(hits)}
    bullets = sum(1 for line in (answer or "").splitlines() if line.strip().startswith(("-", "*")))
    allowed.add(bullets)
    # 只认回答里自己「带着量词说出来的数」（如「清单抽取结果（30 条）」），
    # 不认条款号里的数字——否则「第 7 页」会被条款 7 放过去。
    allowed.update(int(match.group(1)) for match in _CLAIM_RE.finditer(answer or ""))
    unsupported = [match.group(0) for match in _CLAIM_RE.finditer(text)
                   if int(match.group(1)) not in allowed]
    if not unsupported:
        return text
    # 整句丢弃而不是挖掉数字：挖完会留下「回答只列了，遗漏第的内容」这种残句。
    kept = [sentence for sentence in re.split(r"(?<=[。；;])", text)
            if sentence.strip() and not any(match.group(0) in sentence for match in _CLAIM_RE.finditer(sentence)
                                            if int(match.group(1)) not in allowed)]
    cleaned = "".join(kept).strip("，,。；; ")
    note = "（判据中「" + "、".join(unsupported[:3]) + "」无法在回答与片段中核对，已略去）"
    if len(cleaned) < 6:
        cleaned = "自动判分未能给出可核对的依据"
    return cleaned + note + "〔核对：回答 " + str(bullets) + " 条 / 片段 " + str(len(hits)) + " 条〕"



def _clip(value: Any) -> Optional[int]:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(1, min(5, number))


def _parse_json(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    text = raw.strip()
    if FENCE in text:
        text = text.split(FENCE, 1)[1]
        text = text.split(FENCE, 1)[0]
        text = text.replace("json", "", 1) if text.strip().lower().startswith("json") else text
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        return None


def miss_answer(question: str, gaps: List[Dict[str, Any]], datasets: List[str]) -> str:
    """未命中时的回答：明确说"没检索到"，并列出缺什么、建议补什么（不编造）。"""
    terms = "、".join(item["term"] for item in gaps[:6])
    lines = [
        "**资料中未收录**：本次在已入库资料（" + "、".join(datasets[:5]) + "）中未检索到与「" + terms
        + "」相关的内容，因此无法依据资料作答。",
        "",
        "**缺口要素**",
    ]
    for item in gaps[:6]:
        lines.append("- " + item["term"] + "：" + item["missing"])
    lines.append("")
    lines.append("**建议补充**")
    for item in gaps[:4]:
        lines.append("- " + item["suggestion"])
    lines.append("")
    lines.append("> 本条已记入「覆盖缺口」，可在数据治理台或缺陷整改单中指派补充资料后重新入库。")
    return "\n".join(lines)
