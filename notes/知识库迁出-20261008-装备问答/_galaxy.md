---
id: equipment-rag
name: 装备技术资料智能问答与评价
status: active
parent:
planet_cap: 7
tags: [装备保障, RAG, 评价体系, 知识库]
created: 2026-10-05
updated: 2026-10-05
---

# 装备技术资料智能问答与评价

## 一句话定义

**管**：在 Dify 上把装备技术资料（原理 / 操作规程 / 维修规程 / 故障案例）变成可检索、可问答、可量化评价、可闭环整改的知识系统。
**不管**：通用领域问答、图像生成、涉密与个人信息数据；装备本身的维修工艺知识只作为语料，不在这里展开。

## 成员

| 等级 | importance | 星球 | 一句话 |
|---|---|---|---|
| 恒星 | 100 | [[system-master-plan]] | 总体技术方案：三个应用 + 一个本地评测服务 + 七表数据底座 |
| 行星 | 90 | [[satisfaction-metrics]] | 多维度满意度评价指标体系：CSI 主指数 + 三个装备域专项维度 |
| 行星 | 60 | [[architecture-deploy]] | 系统架构与部署指南：仅 Dify Cloud、必须手工导入、12 条排查项 |
| 卫星 | 30 | [[web-ui-selection]] | Web 界面方案对比与选型：依附于架构部署，是它的一节展开 |
| 彗星 | 0 | [[obsolete-cz-v3]] | 已作废的 V3.0 操作规程：**现行版本是 V4.0，不得作为作答依据** |

## 待迁入（下一批，已核到原文）

来源目录 `D:\app\dify\docs\` 实际有 **18 篇**（`00`–`17`），本样板先落 5 颗验证规则，其余按入度从高到低分批迁入：

| 候选 | 来源 | 预计入度 | 预计等级 |
|---|---|---|---|
| `closed-loop-sop` 闭环迭代 SOP | `D:\app\dify\docs\03-闭环迭代SOP.md` | 1（被 04 的 gravity 指向） | 行星 |
| `technical-challenges` 技术难点分析 | `D:\app\dify\docs\05-技术难点分析.md` | 1 | 行星 |
| `graph-db-adoption` 图数据库落地与国产化适配 | `D:\app\dify\docs\17-图数据库落地与国产化适配.md` | 1 | 行星（或改为跨星系 `same-orbit` 指向 `graph-engine` 星系） |
| `baseline-discipline` 项目基线、口径与变更纪律 | `D:\app\dify\docs\16-项目基线、口径与变更纪律.md` | 2 | 行星 |

迁入后行星数 = 4–6，仍未触及上限 7；到第 8 颗时才触发拆分。

## 边界与拆分记录

- 不含：Qwen/DeepSeek 等模型本身的原理（归 `llm-engineering`）；Neo4j 图检索实现（归 `graph-engine`）。
- 拆分历史：暂无。拆分触发条件为行星 > 7，规则见 `schema/星系注册表.md` 第三节。
- 语料口径：示例装备对象「某型液压举升系统 HYS-1」，全部数值为教学演示值，非真实装备参数。
