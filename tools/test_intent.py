# -*- coding: utf-8 -*-
r"""统一提问入口 · 四类意图识别自检（W1 第一步，纯函数，不接线）。

对应 V8.3 设计报告 3.7.2 / 3.7.4（G1）与 docs/11 §3.6.2 表 28。
验证 `platform/product/intent.py` 的判定：知识库问答 / 业务库查询 / 评价反馈 / 其他，
以及「结构化信号不足时不误判查库」「两类都强时发起澄清」。

用法：
    python tools/test_intent.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "platform") not in sys.path:
    sys.path.insert(0, str(ROOT / "platform"))

from product import intent  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

ok_count = 0
failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global ok_count
    if condition:
        ok_count += 1
        print("  [ok]   " + label + (" — " + detail if detail else ""))
    else:
        failures.append(label)
        print("  [FAIL] " + label + (" — " + detail if detail else ""))


#: (问句, 期望意图, 期望 ambiguous)
CASES = [
    # 知识库问答：资料里的原理、参数、规程、条款
    ("溢流阀的开启压力是多少？", "knowledge", False),
    ("某型液压举升系统的维修规程有哪些步骤？", "knowledge", False),
    ("液压系统由哪些部分组成？", "knowledge", False),
    ("HYS-CZ-002 的额定压力是多少", "knowledge", False),
    ("蓄能器的作用是什么", "knowledge", False),
    ("更换液压油的步骤和注意事项", "knowledge", False),
    ("溢流阀为什么会出现异响", "knowledge", False),
    ("这个回答的依据是哪条条款", "knowledge", False),
    ("满意度评价指标有哪些", "knowledge", False),
    ("评价一下这份资料的质量", "knowledge", False),
    ("备件清单", "knowledge", False),
    ("检修规程", "knowledge", False),
    ("压力表多久校验一次", "knowledge", False),
    ("故障原因有哪些", "knowledge", False),
    ("术语与缩略语对照表在哪", "knowledge", False),
    ("作废版本还能用吗", "knowledge", False),
    # 业务库查询：台账、履历、统计、数量、时间范围
    ("现在有多少台在用的设备？", "biz", False),
    ("查一下今年的检修记录", "biz", False),
    ("设备台账里有哪些设备", "biz", False),
    ("按月份统计故障数量", "biz", False),
    ("各单位的设备占比排名", "biz", False),
    ("数据库里 tb_equipment 有哪些字段", "biz", False),
    ("上个月故障率是多少", "biz", False),
    ("今年检修了几次", "biz", False),
    ("按部门统计设备数量", "biz", False),
    ("设备故障统计", "biz", False),
    ("导出所有设备清单", "biz", False),
    ("查询最近三个月的维修记录", "biz", False),
    ("一共有多少台装备", "biz", False),
    ("各单位人员的平均值", "biz", False),
    ("今年的故障统计", "biz", False),
    # 评价反馈：对回答打分、赞踩、改进建议
    ("给这个回答打个分：4 分", "eval", False),
    ("刚才的回答答非所问", "eval", False),
    ("我对这个回答不满意，太笼统了", "eval", False),
    ("评价一下刚才的回答", "eval", False),
    ("帮我改进一下刚才的回答", "eval", False),
    ("赞", "eval", False),
    ("重新回答", "eval", False),
    ("这个回答不对", "eval", False),
    # 其他：寒暄、元问题、无关输入
    ("你好", "other", False),
    ("谢谢！", "other", False),
    ("你能做什么", "other", False),
    ("现在几点", "other", False),
    ("讲个笑话", "other", False),
    # 模糊：两类都强或信息不足 → 澄清
    ("台账里的条款", "biz", True),
    ("这个怎么弄", "knowledge", True),
    ("", "knowledge", True),
]

print("一、四类判定")
for question, expected, expected_ambiguous in CASES:
    result = intent.classify(question)
    label = question if question else "（空串）"
    check(f"{label} → {expected}",
          result["intent"] == expected and result["ambiguous"] == expected_ambiguous,
          f"实得 {result['intent']} / ambiguous={result['ambiguous']} / "
          f"conf={result['confidence']} / signals={[item['term'] for item in result['signals']][:4]}")

print()
print("二、澄清与边界")
ambiguous = intent.classify("台账里的条款")
check("两类都强时给澄清问句", bool(ambiguous["clarify"]) and ambiguous["label"] == "待澄清",
      ambiguous["clarify"])

short = intent.classify("这个怎么弄")
check("信息不足时发起澄清", short["ambiguous"] and "资料条款" in short["clarify"], short["clarify"])

no_previous = intent.classify("给这个回答打分", has_previous=False)
check("没有上一轮时评价转澄清",
      no_previous["intent"] == "eval" and no_previous["ambiguous"] and bool(no_previous["clarify"]),
      no_previous["clarify"])

domain = intent.classify("溢流阀的开启压力是多少？")
check("领域问题不被寒暄规则吞掉",
      domain["intent"] == "knowledge" and any(item["term"] == "压力" for item in domain["signals"]))

meta = intent.classify("你能做什么")
check("元问题归其他", meta["intent"] == "other" and meta["label"] == "其他")

print()
print("三、输出契约")
for question, _, _ in CASES[:5] + CASES[16:20] + CASES[31:35]:
    result = intent.classify(question)
    ok = (0.0 <= result["confidence"] <= 0.95
          and isinstance(result["signals"], list)
          and isinstance(result["scores"], dict)
          and set(result["scores"]) == set(intent.INTENTS))
    check(f"字段完整 · {question[:16]}", ok, f"conf={result['confidence']} / {len(result['signals'])} 个信号")

print()
print(f"意图识别自检：通过 {ok_count} 项，失败 {len(failures)} 项")
if failures:
    print("失败项：" + "、".join(failures))
sys.exit(0 if not failures else 1)
