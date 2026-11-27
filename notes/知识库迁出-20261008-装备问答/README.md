# 从知识宇宙迁出的装备问答笔记（2026-10-08）

这 5 篇原本是知识宇宙（`D:\app\knowledge-galaxy`）里 `equipment-rag` 星系的星球，2026-10-08 整体迁出到本项目。

## 为什么迁出

- 它们的 `source` 全部指向本项目自己的 `D:\app\dify\docs\*`，性质是**项目方案笔记**，不是能跨项目复用的知识。
- `obsolete-cz-v3.md` 的来源是 `demo_corpus` 里一份「已作废-演示」语料，既不是现行知识，评级脚本也已把它标成知识缺口。
- 知识宇宙按主题域划分星系，这批内容混在里面会让「哪条是真的知识」无法判断。

## 迁出后的状态

- 文件内容一字未改，frontmatter 原样保留。
- frontmatter 里的 `galaxy: equipment-rag` 字段**已失效**（知识宇宙里不再有这个星系），保留仅为可追溯。
- 原路径：`D:\app\knowledge-galaxy\galaxies\equipment-rag\`
- 知识宇宙侧备份：`D:\app\knowledge-galaxy\_bak\20261008\`

## 文件

| 文件 | 内容 | 来源 |
| --- | --- | --- |
| `system-master-plan.md` | 装备技术资料智能问答与评价系统技术方案 | `docs\00-…技术方案.md` |
| `satisfaction-metrics.md` | 多维度满意度评价指标体系设计 | `docs\01-满意度评价指标体系.md` |
| `architecture-deploy.md` | 系统架构与部署指南 | `docs\02-系统架构与部署指南.md` |
| `web-ui-selection.md` | Web 界面方案对比与选型 | `docs\04-Web界面方案对比与选型.md` |
| `obsolete-cz-v3.md` | 已作废：某型液压举升系统操作规程 V3.0（演示语料） | `demo_corpus\01-…已作废-演示.md` |
| `_galaxy.md` | 原星系索引（记录这个主题域管什么、不管什么） | — |

## 如果要搬回去

把本目录下的 `*.md` 放回 `D:\app\knowledge-galaxy\galaxies\equipment-rag\`，并在 `schema\星系注册表.md` 的星系清单里把该行改回 active，然后重跑 `tools\grade-galaxies.ps1 -Apply` 与 `tools\galaxy-to-cypher.ps1` 并重新导入 Neo4j。
