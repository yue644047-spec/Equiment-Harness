---
id: architecture-deploy
title: 系统架构与部署指南
galaxy: equipment-rag
planet: planet
importance: 60
pin: false
grade_locked: false
status: active
project: dify
workspace: D:\app\dify
source: D:\app\dify\docs\02-系统架构与部署指南.md
created: 2026-09-21
updated: 2026-10-05
tags: [部署, Dify Cloud, 架构, 排障, 装备保障]
links:
  - {type: orbit, target: "equipment-rag/system-master-plan", why: "本指南搭建的正是总体方案指定的三个应用与一个评测服务，删掉总体方案则组件清单失去依据"}
  - {type: same-orbit, target: "equipment-rag/satisfaction-metrics", why: "同属配套文档，平级互补：本文管怎么搭怎么跑，01 管指标怎么算怎么验收"}
---

# 系统架构与部署指南

## 一句话结论

面向**实施人员**的逐步部署手册（文档编号 EVAL-SPEC-002）：系统由哪些部分组成、数据怎么流动、如何在 Dify Cloud 上把三个 DSL 应用与一个知识库搭起来、搭好后怎么确认它是通的。

## 正文

文档分工：`01` 关注指标怎么定义怎么算阈值多少怎么验收（读者：产品/算法/验收方）；本文关注系统怎么搭怎么连怎么跑起来怎么排障（读者：实施/运维/开发）。

**部署形态只有一种：仅 Dify Cloud（cloud.dify.ai），本地不部署 Dify，不依赖 Docker。** 应用形态为 1 个 `advanced-chat`（Chatflow）+ 2 个 `workflow`；本地组件只需 Python 3.11+（推荐 Anaconda 的 python.exe）与 SQLite（标准库自带）；外部依赖为 DeepSeek 插件、Dify 知识库、Dify Service API。

**最重要的前提**：Dify Cloud **不提供 Console API Token**（该 Token 仅私有化部署可用），因此**不能**用脚本调 Console API 创建应用与知识库，**必须**由人在网页界面里导入 DSL、创建知识库、创建 API 密钥。Service API（`app-xxx` / `dataset-xxx`）Cloud 版提供，用于运行期调用与数据拉取，**不用于建应用**。

V1.1 装备域改造要点：术语统一为「装备技术资料知识库」；第 6 章改为装备资料分段规则并新增「资料元数据与版本台账」、Rerank 强制开启建议；第 7 章知识检索 `top_k` 由 4 调整为 6；附录 A 按实际 DSL 增补 `safety_compliance`/`version_currency`/`terminology_norm`（02）与 `obsolete_warnings`（03）；第 9 章新增 4 条装备域排查项；第 10 章新增资料密级管理与参数准确性责任。

## 关键判据 / 参数

- 文档结构：四层架构、组件清单、模型与知识库配置、**9 步部署**、**5 项导入后检查**、**12 条排查项**、安全合规、三份 DSL 节点清单附录。
- **不兼容变更定义**：DSL 节点 `id`、输入输出字段名、`[[EVAL_RECEIPT]]` 回执格式的任何变化都属于不兼容变更 —— 改这三样就必须同步改评测服务与本文档。
- 知识检索 `top_k = 6`；Rerank 建议强制开启。

## 来源与版本

- 原文：`D:\app\dify\docs\02-系统架构与部署指南.md`（1048 行）
- 版本记录：V1.0 2026-09-21 首次发布；V1.1 2026-09-21 装备域改造（修订人：实施交付组）

## 本星球的连接

- `orbit → equipment-rag/system-master-plan`、`same-orbit → equipment-rag/satisfaction-metrics`。
- 被 `web-ui-selection` 以 `satellite` 指向 —— 那个星球是本星球第 6 章「用户标识/密级/看板」的横向展开。
