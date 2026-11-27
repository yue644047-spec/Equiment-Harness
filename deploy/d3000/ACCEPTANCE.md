# 智盒 D3000 目标机验收清单

> 用法：远程（ToDesk）部署完成后，**逐条执行**，把结果填进最后一列。
> 判据来自项目已登记口径：`docs/01`（指标体系与 P1 首字 ≤10s）、`docs/16`（ADR-D54）、`docs/17`（图数据库：自研 Rust 图库与国产化适配）。
> **纪律**：没有实测数据的项一律写「未验证」，不得写「已适配」（`docs/16` R6 证据留痕）。

## A. 服务可达性

| # | 检查项 | 命令 | 通过判据 | 结果 |
| --- | --- | --- | --- | --- |
| A1 | 产品服务健康 | `curl -s http://127.0.0.1:8095/api/health` | 返回 JSON，模型探针字段齐全（**不看配置看是否真活着**） | |
| A2 | 门户首页可取 | `curl -sI http://127.0.0.1:8095/ \| head -1` | `HTTP/1.1 200` | |
| A3 | 两内核子进程被拉起 | `systemctl status equipment-product --no-pager` + `curl -s http://127.0.0.1:8095/api/platform/processes` | 知识内核 / 编排内核状态 `running`（首次需数十秒） | |
| A4 | 产品日志无内核启动错误 | `tail -50 /var/log/equipment/product.log` | 无 `KNOWLEDGE_SOURCE` / `ORCHESTRATION_SOURCE` 找不到之类的报错 | |

## B. 模型侧

| # | 检查项 | 命令 | 通过判据 | 结果 |
| --- | --- | --- | --- | --- |
| B1 | vLLM 在线且模型名对得上 | `curl -s http://<智盒IP>:8000/v1/models` | 列表含 `Qwen3-30B-A3B-W4A8`，与 `MODEL_CHAT_NAME` 一致 | |
| B2 | 对话一次真实调用 | `curl -s http://<智盒IP>:8000/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"Qwen3-30B-A3B-W4A8","messages":[{"role":"user","content":"你好"}],"max_tokens":32}'` | 返回 `choices[0].message.content` 非空 | |
| B3 | **嵌入服务可用（报告未覆盖）** | `curl -s http://127.0.0.1:11434/v1/embeddings -H 'Content-Type: application/json' -d '{"model":"bge-m3","input":"滤芯更换"}'`（若嵌入改走其它服务，换对应 URL） | 返回向量，且**维度 = 1024**，与 `MODEL_EMBEDDING_DIM` 一致 | |
| B4 | **重排服务可用（报告未覆盖）** | `curl -s -X POST http://127.0.0.1:8196/v1/rerank -H 'Content-Type: application/json' -H 'Authorization: Bearer <RERANK_API_KEY>' -d '{"query":"滤芯更换","documents":["更换滤芯前应泄压","液压泵站日常保养"]}'` | 返回 `results` 数组、`relevance_score` 降序、相关那条分更高 | |
| B5 | **显存分配合理（报告未覆盖）** | 厂商工具（如 `nvidia-smi` / 国产 GPGPU 对应命令）查显存占用 | vLLM + 嵌入 + 重排**三家总和 < 32GB**；未出现 OOM | |
| B6 | 重排服务就绪日志 | `tail -20 /var/log/equipment/rerank.log` | 出现 `[rerank] 监听 http://...` 行 | |

## C. 知识库端到端

| # | 检查项 | 命令 | 通过判据 | 结果 |
| --- | --- | --- | --- | --- |
| C1 | 建库 + 上传 + 解析 | 门户 `#/data-governance` 或产品自检 | 文档状态 `DONE`，切片数 > 0 | |
| C2 | 检索可命中且带元数据 | `POST /api/kb/retrieval-test` | 命中片段含 `document_name` / `doc_no` / `version`；`mode` 显示是否带 `+rerank` | |
| C3 | 问答链带引用 | 门户 `#/chat` 或 `POST /api/chat/stream` | 答案含引用条目，且引用可追溯到资料编号 + 版本 | |
| C4 | 产品自检 | `/opt/equipment/venvs/product/bin/python /opt/equipment/platform/product/selftest.py` | 逐项 `[ok]`；**注意**：自检脚本内含 Windows 绝对路径（交付 docx / 各 venv 的 `python.exe`），需先按实际路径改，否则失败属脚本问题而非产品缺陷 | |

## D. 图数据库（自研 Rust 图库）

| # | 检查项 | 命令 | 通过判据 | 结果 |
| --- | --- | --- | --- | --- |
| D1 | 架构与二进制 | `uname -m` / `ls -l bin/graphctl` / `bin/graphctl --version` | `aarch64`；二进制可执行；版本 `0.1.0`（`docs/17` §2） | |
| D2 | 图库可达 | `curl -s http://127.0.0.1:7710/api/health` 或 `GET /api/graph/status` | `backend=graph`、`version=0.1.0`、`storage=disk`、`reachable=true` | |
| D3 | 构图入库 | `POST /api/kb/datasets/{id}/graph/build` | 实体 / 关系数 > 0，`graphdb.ok=true` 且 `built_at` 有值 | |
| D4 | 图查询 | `GET /api/graph/entities` / `/neighbours` / `/path` | 实体检索（带 degree）、邻居（带 relation+type）、最短路径（双向 BFS，≤6 跳）均有返回 | |
| D5 | 图模型自述 | `GET /api/graph/model` | 标签 8 类、关系类型 5 种、属性索引 3 个 | |
| D6 | 自检图库 8 项 | `platform/product/selftest.py` 中「图数据库可达 … 删库级联清理图库」 | 全部 `[ok]`，末项残留 0 个实体 | |

## E. 编排

| # | 检查项 | 命令 | 通过判据 | 结果 |
| --- | --- | --- | --- | --- |
| E1 | 工作流可运行 | 门户 `#/orchestration` 运行内置工作流，或 `POST /api/orchestration/workflows` 后运行 | 状态 `succeeded`，有输出 | |
| E2 | 代码节点（沙箱）可用 | 含 `code` 节点的工作流运行 | 沙箱 8194 连通，无 `sandbox disconnected` | |

## F. 性能（对照报告实测，口径 `docs/01` P1 首字 ≤10s）

| # | 检查项 | 判据 | 结果 |
| --- | --- | --- | --- |
| F1 | 单用户问答首字延迟 | 应显著优于 P1 上限 10s。参照报告：Qwen3-30B-A3B-W4A8 单并发 TTFT **0.1719s**、32 并发 **0.8531s**（`docs/08` §12.2） | |
| F2 | 单用户答案生成速率 | 参照报告：单并发输出 **62.742 tok/s** | |
| F3 | 并发 32 时吞吐 | 参照报告：输出 **631.666 tok/s**、无失败请求 | |

> ⚠️ **不要用下面两个模型做在线主力**（报告已实测击穿 P1）：
> `Qwen3-32B-AWQ` 32 并发 TTFT **24.1404s**；`DeepSeek-R1-Distill-Qwen-32B-Int4` 32 并发 TTFT **123.185s**。

## G. 口径与交付物

| # | 检查项 | 命令 / 位置 | 通过判据 | 结果 |
| --- | --- | --- | --- | --- |
| G1 | 项目门禁（构建机侧） | `powershell -ExecutionPolicy Bypass -File tools\run_all_checks.ps1` | 7 个套件全部 exit=0 | |
| G2 | 漂移检查 | `python tools\check_drift.py` | 失败 0 项 | |
| G3 | 配置与模板一致 | `python tools/check_model_offline.py --align`（等价于 `diff <(grep -oE '^[A-Z_]+' platform/config/equipment.env) <(grep -oE '^[A-Z_]+' platform/config/equipment.d3000.env.template)`） | 键名集合与键序无差异（**69 键**；56 为二期基线，五期新增 5 个 `BIZ_*` 业务库只读查询键，密级过滤新增 `PRODUCT_USER_SECRETS`，操作审计新增 `AUDIT_RETENTION_DAYS`，备份恢复新增 `BACKUP_DIR` / `BACKUP_FULL_DAYS` / `BACKUP_KEEP`，发布卡点新增 `EVAL_DB_PATH` / `EVAL_OUT_DIR`，审计按日归档新增 `AUDIT_ARCHIVE_DIR`）；该检查也已并入 `tools/check_drift.py`，随门禁每次跑 | |
| G4 | 未授权扩围检查 | 人工确认 | 未引入 OCR / 图像与视频理解 / 抽帧 / 语音转写；未容器化（`docs/16` R7） | |
| G5 | **切换只改配置**（二期） | `& "D:\llm-stack\src\portal\bff\.venv\Scripts\python.exe" tools/check_model_offline.py --switch`（目标机上用产品 venv 跑） | 本地桩下对话 / 嵌入 / 重排三类调用与整条问答链全部命中桩；`--egress` 一节报「公网 0」 | |
| G6 | **部署自检**（六期③） | `python3 deploy/d3000/selfcheck.py --base http://127.0.0.1:8095` | **16/16 通过**；报告落 `state/reports/selfcheck-*/`（登录/模型三角色/建库/入库/检索问答/评价/平台/清理） | |
| G7 | **离线包完整性**（六期⑤） | `python3 deploy/d3000/pack_offline.py --verify <包目录>` | 缺失 0、内容不符 0 | |
| G8 | **模型权重接入**（六期⑤） | `python3 deploy/d3000/models/mount_models.py --check --source <摆渡目录> --target /opt/models` | 三项权重全部「就位」；`models.env` 已生成；缺失时**不得**继续 | |
| G9 | **升级四步与回退**（六期⑥） | `python3 deploy/d3000/upgrade.py --action upgrade --root /opt/equipment --version <新版本> --bundle <包>`；另跑一次 `--action rollback` | 停机/替换/自检/回归四步都有记录；回退后自检通过；`state/history.jsonl` 有记录 | |
| G10 | **参数标定**（六期①） | `python3 tools/bench_calibration.py --run` | 固定题集（黄金集）跑通；首字 ≤10s 达标；报告含逐题首字/吞吐/显存三分账与 sha256 | |
| G11 | **Q4 一致率抽检**（六期②） | `python3 tools/check_q4_agreement.py --sample 30` → 人工填分 → `--score <csv>` | 完全一致率 ≥70%、相邻 ≥95%、FA ≥85%；n<100 标注「样本不足」 | |
| G12 | **Q6 批次对比**（六期②） | `python3 tools/check_q6_gap.py --source product --batch <批次名>` | 缺口率 ≤10% 且**不高于上一批次**；台账 `reports/q6-batches.json` 更新 | |
| G13 | **首字埋点**（六期②） | 问答数次后 `wc -l platform/data/metrics/chat_latency.jsonl`；`python3 tools/bench_calibration.py --from-log` | 行数随问答增加；汇总出首字 P50/P95 与 P1 达标率 | |

## 签字区

| 项 | 内容 |
| --- | --- |
| 验收日期 | |
| 执行人 | |
| 目标机型号 / 系统版本 | 智盒 d3000 / 银河麒麟 V10 SP?（`cat /etc/kylin-release`） |
| 未通过项与处置 | |
| 仍属「未验证」的项 | 至少应包含：**ARM64 真机离线安装本身**（六期④，本机为 x86_64 开发机）、对话模型权重切换与**显存三分账**（vLLM+嵌入+重排 < 32GB）、嵌入与重排的**吞吐**（本清单只验可用性与维度，未做压测）、**并发 32** 的吞吐与失败率、自研图库的 **aarch64 交叉编译产物与真机长期稳定性**、**Q4 一致率数值**（需人工抽检打分）、首字埋点在产品进程里**实际落盘**（本轮未重启服务未验证） |
