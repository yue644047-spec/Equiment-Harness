# -*- coding: utf-8 -*-
r"""提示词快照检查：把「组装好的提示词」钉成基线，防止提示词改造悄悄改变行为。

为什么单独一个套件：M1（提示词一次重构：五段化 + 记忆注入 + 安全段）要求
**无记忆/无片段时逐字一致**。没有快照，这条只能靠人眼看 diff——而提示词恰恰是
"改一个字、模型行为变一片"的地方，必须机器比。

两层检查：
  1. **快照**（tools/golden/prompts/*.txt）：逐字比对渲染结果，任何字符变动都失败；
  2. **不变量**：与措辞无关的硬要求（未收录兜底、引用格式、安全段优先级、片段编号连续、
     片段条数不漏、问题在末尾、提示词里不出现绝对路径、记忆只注入标题+正文）。

改动提示词的正确姿势：
    python tools/check_prompt.py            # 先看红在哪
    python tools/check_prompt.py --update   # 确认新措辞是有意为之，再刷新基线
    # 刷新后必须把 tools/golden/prompts 的 diff 一并提交/记录——基线变了就是口径变了

用法：
    python tools/check_prompt.py
    python tools/check_prompt.py --update
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "platform"))

from product import orchestrator  # noqa: E402

GOLDEN_DIR = ROOT / "tools" / "golden" / "prompts"

#: 每条用例都是**确定的输入**：不连库、不调模型，跑一遍 10 毫秒。
CASES = [
    {
        "key": "01-empty",
        "title": "无记忆、无片段（M1 要求逐字不变的那一档）",
        "question": "液压系统由哪些部分组成？",
        "hits": [],
        "memories": None,
    },
    {
        "key": "02-memory-only",
        "title": "只有记忆、没有检索片段",
        "question": "保养周期怎么算？",
        "hits": [],
        "memories": [
            {"title": "回答口径", "content": "先给结论，再给依据，最后给安全前置条件。"},
        ],
    },
    {
        "key": "03-hits-basic",
        "title": "两条带条款级引用的片段",
        "question": "溢流阀的开启压力是多少？",
        "hits": [
            {
                "citation": "HYS-CZ-002 V4.0 §3.2.1",
                "title_path": "3 使用与操作 › 3.2 压力参数",
                "similarity": 0.8123,
                "content": "溢流阀开启压力为 17.5 MPa，额定工作压力 16 MPa。",
            },
            {
                "citation": "HYS-WX-003 V2.0 §4.1",
                "title_path": "4 维修 › 4.1 压力调整",
                "similarity": 0.7611,
                "content": "调整溢流阀须在系统泄压至 0 MPa 后进行，调整后复测三次。",
            },
        ],
        "memories": None,
    },
    {
        "key": "04-hits-legacy",
        "title": "老数据：没有 citation，只能从元数据拼（含 clause_no 与都没有的两种回落）",
        "question": "出厂检验做了哪些项目？",
        "hits": [
            {
                "document_name": "01_出厂检验报告.docx",
                "similarity": 0.55,
                "content": "检验项目包括空载试验、额定载荷试验、超载 110% 试验。",
                "metadata": {"doc_no": "HYS-JY-001", "version": "V1.2", "clause_no": "5.3"},
            },
            {
                "document_name": "02_需求规格说明.docx",
                "similarity": 0.41,
                "content": "系统应支持不少于 20 人的并发问答。",
                "metadata": {},
            },
        ],
        "memories": None,
    },
    {
        "key": "05-html-table",
        "title": "片段正文是 HTML 表格（提示词里要还原成竖线文本）",
        "question": "各部件代号是什么？",
        "hits": [
            {
                "citation": "HYS-ZL-005 V3.0 表 1",
                "title_path": "2 系统组成",
                "similarity": 0.93,
                "content": (
                    "<table><tr><th>序号</th><th>部件名称</th><th>代号</th></tr>"
                    "<tr><td>1</td><td>举升油缸</td><td>HYD-CY-02</td></tr>"
                    "<tr><td>2</td><td>液压泵站</td><td>HYD-BS-01</td></tr></table>"
                ),
            },
        ],
        "memories": None,
    },
    {
        "key": "06-truncated-memory",
        "title": "被预算截断的记忆（省略号必须在提示词里看得见）",
        "question": "拆装油缸前要做什么？",
        "hits": [
            {
                "citation": "HYS-WX-003 V2.0 §1.1",
                "title_path": "1 安全要求 › 1.1 前置条件",
                "similarity": 0.88,
                "content": "维修拆装前必须停机、断电挂牌上锁、泄压至 0 MPa、机械支撑并插安全销。",
            },
        ],
        "memories": [
            {
                "title": "长记忆（已被截断）",
                "content": "现场作业习惯：先确认停机与挂牌上锁，再确认系统压力表读数为 0，接着加机械支撑并插入安全销，"
                           "然后测量油温，油温高于 45 ℃ 时等待降温；……",
            },
        ],
    },
]

#: 绝对路径一旦进提示词，等于把内网目录结构告诉模型和日志读者（与资产契约同口径）
PATH_MARKERS = ("D:\\", "C:\\", "/home/", "/opt/", "/mnt/")


def render(case: dict) -> str:
    return orchestrator.build_prompt(case["question"], case["hits"], case["memories"])


def norm(text: str) -> str:
    """比对前统一换行：Windows 的 CRLF 不该算作提示词变化。"""
    return text.replace("\r\n", "\n")


def invariants(rendered: dict) -> list[tuple[str, bool, str]]:
    """与措辞无关的硬要求。改造提示词时这些一条都不能掉。"""
    system = orchestrator.SYSTEM_PROMPT
    empty = rendered["01-empty"]
    memory_only = rendered["02-memory-only"]
    hits_basic = rendered["03-hits-basic"]
    q_empty = CASES[0]["question"]
    q_hits = CASES[2]["question"]
    # 记忆段的表头本身也提到「【检索片段】」（说明冲突时以片段为准），
    # 所以要从右边切，否则会把表头当成段的结尾。
    memory_parts = memory_only.split("【长期记忆】", 1)
    memory_block = memory_parts[1].rsplit("【检索片段】", 1)[0] if len(memory_parts) == 2 else ""

    def snippet_count(text: str) -> int:
        return sum(1 for line in text.splitlines() if line.startswith("[片段"))

    return [
        ("未收录兜底仍写在系统提示词里", "资料中未收录" in system, "条款缺失会让模型硬编答案"),
        ("引用格式要求仍在", "引用" in system, "没有引用要求，答案不可溯源"),
        ("安全前置与禁止事项要求仍在", "安全" in system and "禁止" in system, "装备域的安全段不能被弱化"),
        ("要求不输出思考过程", "思考" in system, "输出思考过程会污染引用与评价"),
        ("记忆段声明「冲突以检索片段为准」", "以检索片段为准" in memory_only,
         "记忆优先级高于片段的唯一依据，掉了就会出现记忆覆盖现行资料"),
        ("无片段时给出「没有检索到相关片段」占位", "（没有检索到相关片段）" in empty,
         "空缺必须显式写出来，不能留空白让模型自由发挥"),
        ("无记忆无片段时逐字等于 M1 基线",
         empty == "【检索片段】\n（没有检索到相关片段）\n\n【用户问题】\n" + q_empty,
         "M1 验收口径：这一档必须逐字一致"),
        ("片段编号从 1 连续且不漏条", snippet_count(hits_basic) == 2 and "[片段1]" in hits_basic
         and "[片段2]" in hits_basic, "编号断裂会让模型把两条片段当一条"),
        ("用户问题固定在末尾且只出现一次", hits_basic.rstrip().endswith(q_hits)
         and hits_basic.count(q_hits) == 1, "问题放末尾是长上下文里最稳的位置"),
        ("提示词里不出现绝对路径",
         not any(mark in "\n".join(rendered.values()) for mark in PATH_MARKERS),
         "内网目录结构不该进提示词/日志"),
        ("记忆只注入标题+正文（不带 id/范围/截断字段）",
         bool(memory_block) and "- 回答口径：" in memory_block
         and not any(field in memory_block for field in ("scope", "truncated", "chars", "global"))
         and re.search(r"mem[0-9a-f]{6,}", memory_block) is None,
         "回显字段是给人看的，进提示词只是噪声"),
        ("截断标记（……）原样带进提示词", "……" in rendered["06-truncated-memory"],
         "模型要能看出这条记忆是不完整的"),
    ]


SYSTEM_KEY = "00-system"
SYSTEM_TITLE = "系统提示词（五段化改造的主战场，措辞一动这里就现形）"


def snapshots() -> "dict[str, tuple[str, str]]":
    """key -> (标题, 文本)。系统提示词也要快照：它比组装逻辑更容易被"顺手润色"改坏。"""
    out: dict[str, tuple[str, str]] = {SYSTEM_KEY: (SYSTEM_TITLE, norm(orchestrator.SYSTEM_PROMPT))}
    for case in CASES:
        out[case["key"]] = (case["title"], norm(render(case)))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="提示词快照检查（默认只比对，不写文件）")
    parser.add_argument("--update", action="store_true", help="把当前渲染结果写成新基线")
    args = parser.parse_args()

    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    items = snapshots()
    rendered = {key: text for key, (_, text) in items.items()}

    if args.update:
        for key, (title, text) in items.items():
            path = GOLDEN_DIR / f"{key}.txt"
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"  [写入] {path.name:<26} {len(text):>5} 字  {title}")
        print(f"提示词基线已更新：{len(items)} 个快照（提交前确认 diff 是有意为之）")
        return 0

    fails: list[str] = []
    for key, (title, actual) in items.items():
        path = GOLDEN_DIR / f"{key}.txt"
        if not path.exists():
            fails.append(f"{key} 基线缺失")
            print(f"  [FAIL] {key:<24} 基线缺失：{path.relative_to(ROOT)}（先跑 --update）")
            continue
        expected = norm(path.read_text(encoding="utf-8"))
        if actual == expected:
            print(f"  [ok]   {key:<24} {len(actual):>5} 字  {title}")
            continue
        fails.append(f"{key} 与基线不一致")
        print(f"  [FAIL] {key:<24} 与基线不一致（实 {len(actual)} 字 / 基线 {len(expected)} 字）")
        for index, (left, right) in enumerate(zip(expected.splitlines(), actual.splitlines()), 1):
            if left != right:
                print(f"         第 {index} 行")
                print(f"           基线：{left[:160]}")
                print(f"           实际：{right[:160]}")
                break
        if len(expected.splitlines()) != len(actual.splitlines()):
            print(f"         行数不同：基线 {len(expected.splitlines())} / 实际 {len(actual.splitlines())}")

    checks = invariants(rendered)
    holds = 0
    for label, ok, why in checks:
        if ok:
            holds += 1
            continue
        fails.append(label)
        print(f"  [FAIL] 不变量：{label} —— {why}")

    print("-" * 78)
    if fails:
        print(f"提示词检查：{len(items)} 个快照 / {len(checks)} 项不变量，失败 {len(fails)} 项："
              + "、".join(fails))
        return 1
    print(f"提示词检查：{len(items)} 个快照逐字一致，{holds} 项不变量全部成立，失败 0 项")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
