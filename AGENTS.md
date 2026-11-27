# AGENTS.md — 本项目对 AI 会话 / Agent 的硬性约束

> 本文件是**给 AI 看的入口**：任何会话（含新开会话）在动手前必须读完 `docs/16-项目基线、口径与变更纪律.md`。
> 项目根目录：`D:\app\dify`（交付树）；运行平台在 `D:\llm-stack` 与 `E:\llm-stack`（交付树 ≠ 运行树，别混）。

## 七条硬规则

1. **先读基线**：`docs/16` 是防跑偏总纲；口径唯一来源是 `docs/01`（指标体系）与 `docs/11`（设计报告 EVAL-DESIGN-011）。12 号报告是另一客户口径，不得混用。
2. **门禁前置**：任何改动前后都跑 `powershell -ExecutionPolicy Bypass -File tools\run_all_checks.ps1`，**9 个套件**必须全部 exit=0（第 9 套件是离线自检，mock 网关 + 临时数据目录，不需要预起模型/重排/图库）；发布工作流后再跑 `python tools\check_drift.py --online` 确认线上与本地一致。
3. **改 DSL 必同步**：改 `dsl/*.yml` 的 code / prompt / variables / outputs 后，必须同步评测服务侧契约（`judge.build_inputs`、`collector` 解析、`store` 落库列、自检用例），再执行
   `python E:\llm-stack\setup\dify_sync_dsl.py --apply` 重新发布，并用服务 API 跑通一次作为复验。
4. **禁止改测试凑绿**：测试红了先判断"实现漂移"还是"契约变更"，两种情况都要留证据与记录。
5. **口径变更要留痕**：改权重 / 阈值 / 维度 / 标签 / 契约字段，必须先改 `docs/01` 并在 `docs/16` §2、§7 登记决策，再改代码并重算历史。
6. **交付树整洁**：`D:\app\dify` 只留长期有用的文件；一次性排查脚本放 `%TEMP%` 并在结束前删除。
7. **不做无授权扩围**：不引入 OCR / 图像与视频理解 / 抽帧 / 语音转写 / **图生视频（含文生视频、图生视频）**，不容器化，除非甲方书面变更。
   资产模块（ADR-D73）只做**登记、检索、缩略图与引用挂接**，不做任何内容生成；「视频不抽帧」同此条。

## 常用入口

| 目的 | 命令 / 位置 |
| --- | --- |
| 一键自检门禁（9 套件） | `tools\run_all_checks.ps1` |
| 漂移检查（文档/代码/线上） | `tools\check_drift.py`、`python tools\check_drift.py --online` |
| DSL 静态校验 / 代码节点测试 / 跨文件契约 | `tools\validate_dsl.py`、`tools\test_code_nodes.py`、`tools\test_contract.py` |
| 语料与版本治理门禁 | `tools\check_corpus.py` |
| 评测服务自检 | `eval_service\tests\selftest.py`（无凭据可跑，mock 模式） |
| 检索契约层自测 | `kb_bridge\selftest.py` |
| DSL → 线上同步（草稿 + 发布） | `E:\llm-stack\setup\dify_sync_dsl.py --apply` |
| 数据治理台（RAGFlow 全生命周期） | 门户 → http://127.0.0.1:8090/#/data-governance（开发态 5173） |
| 数据标注 / 长期记忆 | 门户 → `#/annotation`、`#/memory` |
| **完整产品（一键启动，ADR-D24）** | `启动装备数据治理.bat` 或 `python platform\serve.py` → http://127.0.0.1:8095 |
| **桌面启动器（双击，免命令行）** | 源码 `tools\launch_portal.py`；打包：`python -m PyInstaller --onefile --noconsole --name 启动装备数据治理 tools\launch_portal.py`；一次拉起 **8196 重排 / 8095 门户（含 7710 图库自启）/ 8848 治理看板**，已在监听就跳过，全部就绪才开浏览器；**不经过 .bat**；日志 `platform\logs\launcher*.log`；`--check[=路径]` 只体检、`--batch` 不弹窗不开浏览器 |
| 产品端到端自检 | `platform\product\selftest.py` |
| **模型接口本地化 / 出站白名单自检（v2.0 二期）** | `python tools\check_model_offline.py`（切换与断网实测需产品 venv：`& "D:\llm-stack\src\portal\bff\.venv\Scripts\python.exe" tools\check_model_offline.py`） |
| **业务库只读查询（v2.0 五期，NL2SQL）** | 实现 `platform\product\bizquery.py` + 语义层 `platform\config\biz_schema.json`；接口 `/api/biz/schema`、`/api/biz/query`、`/api/biz/ask`、`/api/biz/logs` |
| **五期自检 / 业务库只读账号** | `python tools\test_bizquery.py`（72 项）；`python tools\biz_readonly_account.py --check`（MySQL 开通加 `--provision --admin-dsn`；`--dsn` 可指向甲方业务库） |
| 图数据库（自研 Rust 图库） | 独立实例 `http://127.0.0.1:7710`，数据在 `platform\data\graphstore`；源码 `D:\app\Graph`，产品服务启动时会自动拉起 |
| harness 宿主与插件（ADR-D23、D102） | 宿主 `platform/gateway`（`/api/engine/*`）；插件 `platform/engine_knowledge`（知识插件）、`platform/engine_orchestration`（编排插件） |
| 插件自检三件套 | `platform\engine_knowledge\selftest.py`、`platform\engine_orchestration\selftest.py`、`platform\gateway\selftest.py` |
| 治理看板（Windows 本地） | `启动治理看板.bat` → http://127.0.0.1:8848/ |

## 已知平台缺陷与既定绕行

见 `docs/16` §5（SSE 只发 ping → BFF 阻塞回落；sandbox 间歇断开 → 不要随手重启 shim；思考段花括号 → 已修并有回归用例）。**不要重复踩，也不要在没登记的情况下改变绕行方式。**

## 本项目专属图数据库实例（跟着项目启停）

图数据跑在**自研 Rust 图库**（源码 `D:\app\Graph`）上，**不再依赖 Neo4j**：目标机是麒麟 ARM64，
Neo4j 需要 JVM + 独立进程 + JRE 离线包；自研库是单二进制、落盘引擎、Cypher 语法够用。

| 项 | 值 |
| --- | --- |
| 服务 | `graphctl serve --addr 127.0.0.1:7710 --bolt off --data-dir platform\data\graphstore` |
| 接口 | `POST /api/cypher {"query":"...","params":{...}}`；`GET /api/health`、`/api/stats`、`/api/schema` |
| 工作台 | http://127.0.0.1:7710 （图库自带，浏览器里可直接跑 Cypher） |
| 认证 | 本地实例默认无认证；对公网暴露前必须配置用户表（`--users`） |
| 启动 | 产品服务（`platform\serve.py`）启动时探测 7710，不可达则自动拉起；`GRAPH_AUTOSTART=0` 可关闭 |

```bat
D:\app\dify\graph-dify.bat status            rem 查状态（默认动作）
D:\app\dify\graph-dify.bat serve             rem 前台启动
D:\app\dify\graph-dify.bat stop              rem 停掉 7710 上的进程
D:\app\dify\graph-dify.bat query "MATCH (n:Entity {dataset:$ds}) RETURN count(n)" -p ds=ds8a2ef...
```

**规则**

- 产品用 **7710**；用户自己的图库实例常驻 **7700**（Galaxy 数据），不要互相抢占、也不要往对方库里写。
- 多知识库靠节点属性 `dataset` 隔离；节点业务 id 存在 `eid`，语义类别存在 `category`。
- 图库是权威存储；产品库里的 `graph_nodes` / `graph_edges` 只在图库不可达时作为只读兜底。
- `GRAPH_BACKEND=sqlite` 可强制走只读兜底（排障用），不需要改代码。

**踩过的坑（2026-10-21）**

| 现象 | 根因 | 处置 |
| --- | --- | --- |
| 重排服务（`platform\rerank_server.py`）启动后**零输出、秒退**，日志空白 | 终端里存在 `HTTP_PROXY`/`HTTPS_PROXY`（例如被 IDE 或某些 CLI 注入），脚本启动期 httpx 初始化走代理卡死。双击 `启动重排服务.bat` 不会有这问题（用户环境无该变量） | 在干净环境启动，或 `set HTTP_PROXY=` / `env -u HTTP_PROXY -u HTTPS_PROXY` 后再跑。看日志确认：正常应有 `[rerank] 模型已加载 … 耗时≈5~12s` |
| 进程页把图库显示成「未运行」 | `_listening_pids_windows` 用 `text=True` 读本地化 `netstat`，UTF-8 venv 下 `UnicodeDecodeError` → 端口映射为空 | 已修为按字节收取 + `mbcs` 解码（见 `server.py`） |
| 门户「图模型」面板空 | `/api/graph/status` 取样自「第一个数据集」，而自检会在最前面留一张 0 切片空库 | 已修为取「第一个真有图的库」（见 `server.py`） |
