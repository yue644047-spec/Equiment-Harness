# 上线前全检报告（V8.4 候选版本）

**日期**：2026-10-23
**场景**：上线前全检（代码审查 + 安全审计 + QA 测试）
**参与成员**：产品评审员（代码审查）、安全官（OWASP + STRIDE）、QA 与发布（门禁 + 验收清单）
**检查对象**：`D:\app\dify` 产品 v2.0，含近期三块改动 —— D91 检索索引常驻内存、D92 单体按域拆分第一批、D72 长期记忆四层分管

---

## 📌 TL;DR

- **整体结论：🔴 No-Go（当前状态不可上线）**，但不是「质量不行」——门禁 9/9 全绿、自检两遍 293/293 无随机失败；**阻断来自凭据管理与两处越权**。
- **2 个 P0 已取证**：签名密钥、DeepSeek API Key、三个账号口令**明文提交进 git 并已推送到公网 GitHub**；用其中的 `PRODUCT_SECRET` 可离线伪造 admin 会话（实测返回 200 + `role=admin` + 密级「机密」）。
- **2 个 P1 越权已取证**：`POST /api/memory/mine` 带他人 `id` 可**改写任意记忆**（实测把 admin 的 global 记忆改成 auditor 私有）；业务用户可读他人会话正文（IDOR）。
- 修复路径明确、成本低：**轮换凭据 + env 出库**（半天）、**两处归属校验**（各几行）。修完可转 Go。

---

## 🎯 核心结论卡片

| 项目 | 内容 |
|------|------|
| Go / No-Go | 🔴 **No-Go**（修复 2 个 P0 + 4 个 P1 后可 Go） |
| 严重度分布 | 🔴 P0 × 2 ／ 🟠 P1 × 6 ／ 🟡 P2 × 8 |
| 门禁状态 | 🟢 **9/9 exit=0**（漂移 183 / DSL 3 / 节点 61 / 契约 78 / 语料 288 / 检索契约 18 / 评测 166 / 提示词 12 / 离线自检 293） |
| 关键行动项 | 8 条（见行动清单） |
| 建议负责人 | 运维 + 后端负责人（P0）、后端负责人（P1 越权）、QA（补断言） |

---

## 1. 各成员核心结论

### 🔍 产品评审员（代码审查）

- **判断：🟡 有条件上线**，无 P0，4 个 P1。
- 三块改动的**主路径是对的**：`visible()` 的 `dropped` 分母写成「文档过滤后总数」而非密级 mask 自身，两条路径才对得上；索引失效用「进程内写计数 + `PRAGMA data_version`」双保险；D72 把 `user`/`conversation_id`/`dataset_ids` 做成显式参数，把易漏点变成了签名。
- 最需要修的是**并发与配置健壮性**：`_build_index` 在锁外，写库清缓存后 N 个并发各自构建整份索引（10 万片约 800 MB/份），32 并发可达 25 GB → OOM；`RETRIEVAL_INDEX_MAX_CHUNKS` 直接 `int(os.environ.get(...))`，现场写错一个字符服务就起不来（违反项目自己「打错字不该让服务起不来」的规矩）。
- 明确指出**降级路径没有一条带数据用例**：`RETRIEVAL_INDEX_MAX_CHUNKS` 从未在任何套件里设小，两条路径的数值等价只有结构守卫、没有实测对照。

### 🛡️ 安全官（OWASP + STRIDE）

- **判断：🔴 不通过**，2 个 P0 已取证。
- **P0-1 凭据入库并推送公网**：`platform/config/equipment.env` 被 git 跟踪，远端为 `git@github.com:yue644047-spec/dify.git`，`main` 跟踪 `origin/main`（提交 `1ea580c`）；文件内含 `PRODUCT_SECRET`、DeepSeek `sk-` 密钥、`admin123`/`audit123` 等口令。
- **P0-2 可伪造管理员会话**：用该 `PRODUCT_SECRET` 签 `{"u":"admin","r":"admin"}` 打 `GET /api/auth/me` → **200**，返回 `role=admin`、`secret_level=机密`；同一 cookie 打 `GET /api/memory/logs` → 200。
- **P1 记忆更新越权（已取证）**：auditor 发 `POST /api/memory/mine` 带 admin 所建记忆的 `id`，**200** 返回该行已被改写为 `scope=user, owner_id=auditor` —— 原 global 记忆被接管，且绕过配额。
- **P1 会话消息 IDOR（已取证）**：`guest`（role=user）`GET /api/conversations/{他人会话}/messages` → **200**，返回 admin 会话的问题正文。
- **P1 会话记忆归属可伪造（已取证）**：`scope=conversation` 时 `owner_id` 取自客户端 `project` 字段，实测原样落库为 `convVICTIM0000…`，随后 `memories_for_chat(user="bob", conversation_id="conv1")` 能取到该会话记忆。
- **正向确认**：密级裁剪顺序正确（造 4 档切片、问句最像「机密」片，上限=内部时 `dropped=2` 该片被裁）；接口清单**无 unregistered、无「无鉴权标 public」**。

### ✅ QA 与发布（门禁 + 验收）

- **判断：🟡 有条件发布**。
- 门禁 **9/9 exit=0**（1m24s）；离线自检**连跑两遍均 293/293**，历史「同秒取错行」随机失败未复现。
- 独立探针验证 **D91 索引失效 13 项全过**（增/删/改/停用/启用后检索立刻反映）——并指出**产品自检本身没覆盖这一项**。
- 三个阻塞项：① **17 个新模块（含 `api/`、`runtime.py`）未纳入版本库**，仓库只有 1 个提交，回滚无依据；② 会话归属越权（与安全官同一问题）；③ `BACKUP_DIR` 未配置 → 备份落在 `data/backup` **与运行介质同盘**，且**无日志落盘目录**（只有 stdout）。
- 列出 7 条测试盲区，其中「索引失效只断言 `chunk_count`、不重跑检索」最危险——**退化成「新资料搜不到」时门禁照样全绿**。

---

## 2. 综合审查发现（去重合并，按严重度）

| # | 严重度 | 类别 | 位置 | 问题 | 建议 | 来源 |
|---|--------|------|------|------|------|------|
| 1 | 🔴 P0 | 凭据管理 | `platform/config/equipment.env`（git 跟踪） | 签名密钥、DeepSeek API Key、三个账号口令**明文入库并已推送公网 GitHub** | 轮换 Key 与全部口令；随机生成 `PRODUCT_SECRET`；env 移出 git 并加 `.gitignore`；清历史；交付包不含 `.git` | 安全官（主理人复核：`git ls-files` 命中、`origin` 为 GitHub、`main` 跟踪 `origin/main`） |
| 2 | 🔴 P0 | 鉴权失效 | `api/common.py:24` + 上条密钥 | 用已公开的 `PRODUCT_SECRET` 可离线伪造任意角色会话（实测 admin 200） | 密钥缺失或等于默认值时**拒绝启动**；启动日志打印密钥指纹（不打印密钥） | 安全官（已取证） |
| 3 | 🟠 P1 | 越权 | `server.py:2988,3070` `_memory_write` | 更新路径**不校验归属**：带他人 `id` 即可改写整行（含 `scope`/`owner_id`），并复活软删行、绕过配额 | `existing` 必须满足 `scope ∈ 允许集 且 owner_id == 服务端归属`，否则 403 | **代码审查 + 安全官双重发现**，安全官已取证 |
| 4 | 🟠 P1 | 越权 | `server.py:2271` | 会话消息 IDOR：任意登录用户可读他人会话正文 | 校验 `conversation.user == 当前用户`（管理员除外） | 安全官（已取证）、QA（盲区） |
| 5 | 🟠 P1 | 越权 | `server.py:3072` | `conversation` 层 `owner_id` 取客户端 `project` 字段 → 可向他人会话注入记忆 | owner 由服务端从 chat 上下文派生，客户端字段一律忽略 | 安全官（已取证） |
| 6 | 🟠 P1 | 稳定性 | `store.py:1181-1189` | `_build_index` 在锁外：写库清缓存后并发各自构建整份索引，10 万片 ×32 并发 ≈25 GB → OOM | 加构建锁 + 双重检查；构建中其余线程走逐题路径 | 产品评审员 |
| 7 | 🟠 P1 | 可用性 | `store.py:668` | `int(os.environ.get("RETRIEVAL_INDEX_MAX_CHUNKS"))` 非数字 → `Store()` 抛错，**服务起不来** | 复用 `runtime._env_int` 兜底 | 产品评审员 |
| 8 | 🟠 P1 | 口径矛盾 | `runtime.py:96` vs `server.py` 记忆接口 | `/api/memory*` 不在 `USER_API_PREFIXES` → `role=user` 全 403，与 `docs/16` §2-9「`user`/`conversation` 由本人写（`current_user`）」矛盾；另一面 auditor 经 `current_admin` 实际可写，与「可看不可改」矛盾 | 二选一：放行 `/api/memory/mine` 与 `GET /api/memory`，或在 §2-9 登记偏差；角色矩阵统一后同步文档 | 产品评审员 + 安全官（两个方向同一根因） |
| 9 | 🟡 P2 | 定序 | `store.py:1994,2072` | `ORDER BY updated_at DESC` 无 `rowid` 兜底，违反 D90 唯一写法；自检用 `sleep(1.1)` 绕过即是证据 | 改 `_desc_recent()` | 产品评审员 |
| 10 | 🟡 P2 | 数据 | `store.py:2081` | `expires_at` 字符串比较且写入不校验格式：`2026-10-22` 当天即过期，`2026/10/22` **永不过期** | 写入归一为 `%Y-%m-%d %H:%M:%S` | 产品评审员 |
| 11 | 🟡 P2 | 安全 | `orchestrator.py:55` | 记忆无密级字段，`global` 原文直接拼进提示词 | 记忆加 `secret_level`，注入前按上限裁 | 安全官 |
| 12 | 🟡 P2 | 审计 | `audit.py:40` | 登录失败不入审计、无锁定，爆破无信号 | 记失败（username + IP）并计数锁定 | 安全官 |
| 13 | 🟡 P2 | 完整性 | `server.py:2282` | 任意 `message_id` 可打引用反馈（可篡改评价） | 校验 message 归属 | 安全官 |
| 14 | 🟡 P2 | 测试 | `tools/` 各套件 | 索引与逐题路径**无数值对照用例**；配额上限无断言；删除他人记忆 403 无断言；20 万片阈值与内存峰值无断言 | 见「待完善」 | 产品评审员 + QA |
| 15 | 🟡 P2 | 运维 | `platform/config/equipment.env` | `BACKUP_DIR` 未配 → 备份与运行介质**同盘**；无 `platform/logs` 目录，日志只有 stdout | 配独立备份盘；日志落盘并设权限 | QA |
| 16 | 🟡 P2 | 交付 | git | 17 个新模块（`api/`、`runtime.py` 等）**未纳入版本库**，仓库仅 1 个提交 | 发布前提交并打 tag | QA |

> **数字核对说明**：安全官报「接口 145 条 = 2/78/57/8」，QA 报「148 条 = 2/81/57/8」。主理人实测为 **148 条 / 19 模块 / public 2 · user 81 · admin 57 · superadmin 8 / unregistered 0**，与 QA 一致。差额来自 D72 新增 3 个路由（`/api/memory/mine`、`/{id}/restore`、`/logs`）与 `DELETE /api/memory/{id}` 从 admin 降为 user。**本报告一律采用实测值 148**。

---

## ✅ 行动清单

| # | 行动 | 负责方 | 紧急度 | 期望完成 |
|---|------|--------|--------|---------|
| 1 | 轮换 DeepSeek API Key 与 `admin`/`auditor`/`guest` 三个口令；随机生成新的 `PRODUCT_SECRET` | 运维 | **P0** | 上线前必须 |
| 2 | `platform/config/equipment.env` 移出版本控制（加 `.gitignore`，保留 `*.template`），清理 git 历史中的该文件，交付包排除 `.git` | 运维 + 后端 | **P0** | 上线前必须 |
| 3 | `_memory_write` 更新路径加归属校验（`scope` 允许集 + `owner_id` 匹配），补一条「越权改他人记忆 → 403」自检 | 后端 | **P0** | 上线前必须 |
| 4 | 会话消息与 `conversation` 记忆的归属校验：`/api/conversations/{id}/messages` 校验 owner；`owner_id` 由服务端派生 | 后端 | **P1** | 上线前必须 |
| 5 | `_build_index` 加构建锁 + 双重检查；`RETRIEVAL_INDEX_MAX_CHUNKS` 改用 `_env_int` | 后端 | **P1** | 上线前必须 |
| 6 | 统一角色矩阵：明确 `role=user` 能否用 `/#/memory`（放行 `/api/memory/mine` 或登记偏差）；auditor 是否可写 global 记忆 | 后端 + 文档 | **P1** | 上线前 |
| 7 | 发布前提交全部新模块并打 tag（否则回滚无依据）；配 `BACKUP_DIR` 到独立盘、建日志落盘目录 | 运维 | **P1** | 上线前 |
| 8 | 补 4 条关键断言：索引 vs 逐题数值对照、索引失效后重跑检索、记忆配额上限、越权删除 403 | QA | P2 | 上线后一周内 |

---

## ⚠️ 待完善 / 已知局限

**本次未覆盖**
- 10 万片真实规模压测（性能数字引用 D91 自述：235 ms/题）；未在**麒麟 ARM64 真机**验证。
- 前端产物（`PORTAL_DIST` 在 `D:\llm-stack`，不在交付树）的 XSS/CSP/依赖未审；`/#/memory` 四层 UI 未做自动化冒烟。
- 7710 图库 / 8196 重排 / 11434 ollama 三个上游服务**自身**的鉴权与暴露面未审。
- `bizquery` 的 NL2SQL 注入面只读了只读账号 + 关键字黑名单，**未构造对抗样本**。
- 真实备份恢复未测（只走了演练路径）；MySQL 后端仅静态推断（当前无调用方）。
- 离线环境无 CVE 库，21 个依赖未逐版本比对已知漏洞。

**已知未决项（不阻断，但需决策）**
- **G13 账号与口令是否落库**：当前口令明文在 env，与 P0 叠加等于无鉴权。上线前必须至少做到「轮换 + 出库 + 0600」，正式修复仍应落库加盐哈希。
- **P11-2 `audit_logs.username` 加盐哈希**：安全官建议**降级为 P3**——哈希会破坏审计可读性，且不直接提权；改为「库文件权限收紧 + 导出侧脱敏」更划算。

**风险提示**
- P1-6（并发重建索引）在交付语料 2206 片下不致命，但若验收用 10 万片 + 32 并发压测会 OOM 崩服务，届时升级为 P0。

---

## 📚 成员产出索引

- **产品评审员**（`gstack-product-reviewer`）：代码审查，4 个 P1 + 6 个 P2，附「值得保留的 4 处设计」；基线自跑 `check_drift` 183/0。
- **安全官**（`gstack-security-officer`）：STRIDE 威胁表 8 行 + 10 条问题，**5 条已实测取证**；测试数据已清理（`memories` 归零、`memory_logs`/`audit_logs` 本次记录已删）。
- **QA 与发布**（`gstack-qa-lead`）：门禁 9/9、离线自检两遍 293/293、索引失效 13 项独立探针、六组上线验收清单、7 条测试盲区、发布与回滚预案。探针脚本在交付树外 `D:\tmp\qa-probe.py`，临时日志已清理。

---

> 本报告由软件工坊 AI 协作生成（团队创建工具不可用，采用主理人直调 + 汇编模式）。**P0/P1 结论均有实测取证，可直接据此排期；关键决策请由工程负责人复核。**
