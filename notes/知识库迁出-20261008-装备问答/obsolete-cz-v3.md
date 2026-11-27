---
id: obsolete-cz-v3
title: 已作废：某型液压举升系统操作规程 V3.0
galaxy: equipment-rag
planet: comet
importance: 0
pin: false
grade_locked: false
status: superseded
project: dify
workspace: D:\app\dify
source: D:\app\dify\demo_corpus\01-某型液压举升系统操作规程-V3.0-已作废-演示.md
created: 2021-05-10
updated: 2021-05-10
tags: [作废版本, 操作规程, 版本时效, 演示语料]
links: []
---

# 已作废：操作规程 V3.0

## 一句话结论

HYS-CZ-002 **V3.0（2021-05-10 发布）已作废**，现行版本是 V4.0（2025-06-01 发布）。

## 正文

作废原因：滤芯更换周期为旧值 **300 工作小时**；现行 V4.0 规定为**每 500 工作小时或 12 个月，以先到为准**。

保留它的唯一理由：它是评价体系里 `version_currency`（版本时效性）维度的**负样本**，用来验证系统能否识别作废版本并拒绝据此作答。若知识库里残留本段而回答引用它，`version_currency` 必须判不达标。

## 来源与版本

- 来源（演示语料）：`D:\app\dify\demo_corpus\01-某型液压举升系统操作规程-V3.0-已作废-演示.md`
- 作废关系记载于：`D:\app\dify\docs\01-满意度评价指标体系.md` 第 1.2.1 节「已作废版本」表

## 为什么它是彗星

入度 = 0、出度 = 0，是一颗孤立星球；且 `updated` 距今超过 180 天。S = 0，importance 强制记 0。

按模型文档第四节的彗星归档规则，它命中**第 3 条**：属于「已作废 / 已被替代」类 → 保留，标 `status: superseded`，并**必须**有一条 `satellite` 边指向现行版本。

> ⚠️ 当前它**尚未**建立这条边 —— 因为现行版本 V4.0 的星球还没迁入。这是本样板故意留下的一个**知识缺口**：等你迁入「现行操作规程 V4.0」后，请在本星球补上
> `- {type: satellite, target: "equipment-rag:现行规程星球id", why: "本版本已被 V4.0 替代，滤芯周期 300→500 工作小时"}`。
> 这演示了脚本的价值：缺口在 `out/grade-report.md` 里会被直接点名，而不是靠你记得。
