# 智盒 D3000 目标机部署手册（银河麒麟 ARM64 · 无容器 · systemd）

> **用途**：远程（ToDesk）登录目标机后，照本手册一步步执行即可完成部署。
> **目标机**：智盒 d3000（飞腾腾锐 D3000 8 核 / 32GB 内存 / 32GB 显存国产 GPGPU / 2TB SSD）。
> **依据**：《智盒 d3000 性能测试报告》V1.0 → 规格与模型实测见 `docs/08` §12；决策见 `docs/16` ADR-D54。
> **前置约束**：全程**不使用容器**；组件以原生进程由 systemd 托管；模型与数据全部内网离线。

---

## 0. 一分钟看懂要装什么

| 组件 | 运行形态 | 端口 | 依赖清单 |
| --- | --- | --- | --- |
| 产品服务（门户 + 全部 API） | systemd: `equipment-product` | 8095 | `deploy/requirements/product.txt` |
| 知识内核（RAGFlow 源码） | 由产品服务**自动拉起**子进程 | — | `deploy/requirements/knowledge.txt` |
| 编排内核（Dify graphon） | 由产品服务**自动拉起**子进程 | — | `deploy/requirements/orchestration.txt` |
| 本地重排服务（bge-reranker-v2-m3） | systemd: `equipment-rerank` | 8196 | `deploy/requirements/rerank.txt` |
| 对话模型（Qwen3-30B-A3B-W4A8） | vLLM（报告原文命令） | 8000 | 目标机自带模型权重 |
| 图数据库（自研 Rust 图库） | systemd: `graphctl serve`（单二进制，落盘引擎） | 7710 | 无运行时依赖，见 `docs/17` |

> 两个内核**不需要单独启动**：`platform/product/kernels.py` 的 `warmup()` 会在产品启动时后台把它们拉起来。

---

## 1. 目录布局（本手册全程使用这套路径）

```
/opt/equipment/                     产品根（= 交付树的 platform/ 内容 + venv）
├─ platform/                        产品源码（含 config/、product/、两个内核）
│  └─ config/equipment.env          ★ 唯一配置文件（见 §3 的陷阱）
├─ venvs/
│  ├─ product/                      产品服务解释器
│  ├─ knowledge/                    知识内核解释器
│  ├─ orchestration/                编排内核解释器
│  └─ rerank/                       重排服务解释器
├─ portal/dist/                     门户前端静态产物（PORTAL_DIST）
├─ bin/dify-plugin-daemon-slim      插件守护进程（aarch64）
└─ data/                            EQUIPMENT_DATA（SQLite + 上传原件）

/opt/ragflow/                       知识内核源码（RAGFlow，KNOWLEDGE_SOURCE）
/opt/dify/api/                      编排内核源码（Dify api，ORCHESTRATION_SOURCE）
/opt/models/bge-reranker-v2-m3/     重排权重（RERANK_MODEL_PATH）
/data/demo/llm/<模型>/              vLLM 模型权重（报告机路径，按实际挂载点调整）
/var/log/equipment/                 日志
```

---

## 2. 执行顺序（ToDesk 远程照做）

### Step 0 · 预检（**先跑这个，别跳过**）

```bash
bash deploy/d3000/preflight.sh
```

它会一次性核对：架构 / glibc / JDK / 内存磁盘 / 端口占用 / GPU 设备 / Python 可用性。
**任何 `[FAIL]` 都要先解决再往下走**（尤其是 glibc < 2.28，那会导致 onnxruntime / bcrypt 装不上）。

### Step 1 · 摆渡与解包

离线包按 `deploy/README.md` 的 ARM64 流程构建（`build-arm64.ps1`）。
注意：**现有 `deploy-bundle-arm64/` 只覆盖 Dify 1.17.1 单体，不含本产品**，`platform` 部分需按 §5 的待办补齐后才有包；在补齐之前，用源码 + 依赖清单手工摆渡。

```bash
sudo mkdir -p /opt/equipment /opt/ragflow /opt/dify /opt/models /var/log/equipment
sudo cp -a <摆渡目录>/platform/* /opt/equipment/platform/
sudo cp -a <摆渡目录>/ragflow/*  /opt/ragflow/
sudo cp -a <摆渡目录>/dify-api/* /opt/dify/api/
sudo cp -a <摆渡目录>/portal-dist /opt/equipment/portal/dist
sudo cp -a <摆渡目录>/bge-reranker-v2-m3 /opt/models/
```

### Step 2 · 建四个 venv 并装依赖

四个角色的**依赖树必须彼此独立**（两套源码依赖互斥，见 `docs/16` ADR-D23），不要合并。

```bash
for role in product knowledge orchestration rerank; do
  /usr/bin/python3.12 -m venv /opt/equipment/venvs/$role
  /opt/equipment/venvs/$role/bin/pip install -U pip
done

# 无标记的纯 Python 包可直接装；带 [native] 的包需要 aarch64 wheel，
# 先按 deploy/requirements/README.md §三 处理这几条高风险项：
#   ★ rerank：torch==2.14.0+cu130 是 NVIDIA CUDA 13.0 构建，目标机不可用 → 换厂商适配版
#   ★ onnxruntime / bcrypt 要求 glibc ≥ 2.28
grep -v '\[native\]' deploy/requirements/product.txt | grep -v '^#' | \
  xargs /opt/equipment/venvs/product/bin/pip install
# knowledge / orchestration / rerank 同理，逐个角色执行
```

### Step 3 · 落配置（**这一步最容易踩坑，先读 §3**）

```bash
cd /opt/equipment/platform/config
sudo cp equipment.d3000.env.template equipment.env
sudo vi equipment.env        # 替换全部 <必填> 占位
```

### Step 4 · 起对话模型（vLLM）

报告原文命令（`docs/08` §12.2 同源）：

```bash
python3 -m vllm.entrypoints.openai.api_server --served-model-name Qwen3-30B-A3B-W4A8 \
    --model /data/demo/llm/Qwen3-30B-A3B-W4A8/ --gpu-memory-utilization 0.99 --disable-log-requests
```

> ★ **同机要跑嵌入/重排时，必须把 `--gpu-memory-utilization` 从 0.99 降到 0.6~0.7**，
>   否则 vLLM 会独占 32GB 显存，嵌入与重排拿不到显存。这是报告未覆盖、必须现场确认的一条。

### Step 5 · 装并起重排服务

```bash
sudo cp deploy/d3000/systemd/equipment-rerank.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now equipment-rerank
systemctl status equipment-rerank --no-pager
```

### Step 6 · 装并起产品服务

```bash
sudo cp deploy/d3000/systemd/equipment-product.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now equipment-product
systemctl status equipment-product --no-pager
curl -s http://127.0.0.1:8095/api/health | head -c 800
```

产品会自动拉两个内核子进程（首次约需数十秒，内核导入较重）。

### Step 7 · 验收

```bash
# 先跑一条命令的全链路自检（登录 / 模型连通 / 建库 / 入库 / 检索问答 / 评价 / 平台 / 清理）
python3 deploy/d3000/selfcheck.py --base http://127.0.0.1:8095
#   报告落 deploy/d3000/reports/selfcheck-<时间>/（selfcheck.md 可归档）；
#   退出码 0 = 全通过；非 0 = 失败项数。临时知识库跑完自动删除（--keep 可保留）。

# 再逐条对照 deploy/d3000/ACCEPTANCE.md 执行

# 二期新增：切换只改配置 + 出站白名单（除模型外无外呼）
/opt/equipment/venvs/product/bin/python /opt/equipment/platform/tools/check_model_offline.py
#   四节全跑；--keys/--align/--egress 为纯标准库静态检查，--switch 会起本地桩实测三类模型调用
```

---

## 3. ★ 必须注意的五个点（都在真实代码里核对过）

### 3.1 配置文件的「双份陷阱」（**最容易把内核搞挂**）

`platform/gateway/engine_client.py:61` 在拉起内核子进程时，**强制**设置：

```python
env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
           EQUIPMENT_ENV=str(HOME / "config" / "equipment.env"))
```

它**不继承**你外部设的 `EQUIPMENT_ENV`。而 `serve.py:30` 与 `rerank_server.py:206` **会**继承。

→ 若你用 `EQUIPMENT_ENV=/etc/equipment/equipment.env` 启动产品，会出现：
**产品服务读 `/etc/...`，两个内核读 `platform/config/equipment.env`** —— 两份不一致时内核按旧路径找不到 RAGFlow/graphon 源码，直接起不来。

**本手册的处置（不改代码）**：配置就放在 `platform/config/equipment.env`（Step 3 已如此），systemd 单元里的 `EQUIPMENT_ENV` 也指向同一文件。**不要**用外置路径。

### 3.2 `torch==2.14.0+cu130` 不可直接用

`deploy/requirements/rerank.txt` 里是 **NVIDIA CUDA 13.0** 构建；智盒是国产 GPGPU。
必须换为目标机厂商提供的 torch 适配版，或退到 CPU 版（会明显变慢）。
换完要重新实测重排耗时，并复核 `RERANK_DEVICE`（目标机的设备名现场确认，确认前保持 `auto`）。

### 3.3 显存三家用一个 32GB

vLLM（对话）+ 嵌入（bge-m3）+ 重排（bge-reranker-v2-m3）共享 32GB 显存。
`--gpu-memory-utilization 0.99` 只适用于"单独跑对话模型"；三家同机必须先分配（见 Step 4 的 ★）。

**本机 16GB 与目标 32GB 的预算差异（`docs/19` §5 工作项④，本机只是开发机、不追平）**：

| 项 | 本机（RTX 4060 Ti **16GB**） | 目标机（国产 GPGPU **32GB**） |
| --- | --- | --- |
| 对话模型 | 无本地权重，走公网 DeepSeek（不占显存） | Qwen3-30B-A3B-W4A8，约 **17GB** |
| 嵌入 bge-m3 | 本机 Ollama（实测**权重已不在位**，见下） | 与重排合计约 **3GB** |
| 重排 bge-reranker-v2-m3 | 权重在位，CUDA，加载后约 **2.3GB** | 同上 |
| 可用余量 | 约 13GB，但**放不下 30B 级对话模型** | vLLM 需把 `--gpu-memory-utilization` 从 0.99 降到 **0.6~0.7** 才给嵌入/重排留得出显存 |
| 结论 | 只做「接口就位 + 链路跑通」，**不做真机权重切换** | 权重切换与显存预算**必须在真机实测**，不得在本机写「已适配」 |

> 本机实测（2026-10-09）：`ollama list` 为空、`POST http://127.0.0.1:11434/v1/embeddings` 返回 404，
> 即本机**连嵌入权重也不在位**；因此二期的三类模型切换是用本地 OpenAI 兼容桩验证的
> （`tools/check_model_offline.py --switch`），**不是**用真实权重验证的。

### 3.4 图数据库没有前置（`docs/17` §2）

自研 Rust 图库是**单二进制**，不再需要 JDK / JRE、不需要第三方 ARM64 发行包、不涉及 GPLv3 履行义务。
现场只需要：

1. `uname -m` 为 `aarch64`（确认拿到的是对的架构产物）；
2. 交付包内 `bin/graphctl` 可执行（我方交叉编译产出）；
3. 首次启动后 `curl http://127.0.0.1:7710/api/health` 返回 `0.1.0` 且 `storage=disk`。

> 产品服务会自动拉起图库（`GRAPH_AUTOSTART=1`），一般不需要单独起。
> 手工排障用 `graphctl serve --addr 127.0.0.1:7710 --bolt off --data-dir <目录>`。
> **端口分工**：本产品固定 7710；用户自建 Galaxy 实例在 7700，互不干扰。

### 3.5 语言环境

服务进程均已显式设 `PYTHONIOENCODING=utf-8` / `PYTHONUTF8=1`（systemd 单元内）。
建议系统层同时设 `LANG=zh_CN.UTF-8`，避免中文路径与日志乱码。

### 3.6 ★ GPGPU 只知算力、不知型号（**上机前先向厂商要资料**）

报告第 1 页只写「搭载**国产 GPGPU 模组**」，给出算力（fp32 24 TFLOPS / fp16·bf16 96 TFLOPS / int8 384 TOPS，
显存 32GB），**没有给具体厂商与型号**。这不是术语问题，是迁移的硬约束：

1. `deploy/requirements/rerank.txt` 现为 **`torch==2.14.0+cu130`（NVIDIA CUDA 13.0 构建）**，国产 GPGPU **不可用**；
   换成哪种 torch、vLLM 用哪个分支，**完全取决于厂商软件栈**（各家互不兼容：ROCm/HIP、MUSA、CoreX 等）。
2. 线索：报告能用 `vllm.entrypoints.openai.api_server` 跑通 5 个模型，说明**厂商已提供 vLLM 适配**
   —— 直接索取该适配包与安装文档，比自行适配省得多。
3. 顺带注意：int8 算力（384 TOPS，= 4× fp16）明显是给低比特量化准备的，
   报告主力 **Qwen3-30B-A3B-W4A8**（权重 4bit / 激活 8bit）正好走这条路径 —— 换模型前先确认量化格式仍被支持。

上机确认（`preflight.sh` 第 6 节已做基础探测）：

```bash
lspci | grep -iE 'display|3d|processing'        # PCI 设备与厂商 ID
ls /dev/dri 2>/dev/null; ls /dev/*smi* 2>/dev/null
<厂商工具> --list                                # mx-smi / ixsmi / cnmon / brsmi 等
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

**动作项**：向威固信息索取「GPGPU 型号 + 推理软件栈（torch / vLLM 适配包 + 驱动版本要求）」。

---

## 4. 目标机上仍需改的硬编码位置（代码级，供远程改代码时用）

以下为**默认值兜底**：只要 `equipment.env` 填对就不生效，但建议一并改成 Linux 路径以减少隐患。

| 文件 | 行 | 现状（Windows） |
| --- | --- | --- |
| `platform/engine_knowledge/worker.py` | 54 | `KNOWLEDGE_SOURCE` 默认 `E:\llm-stack\src\ragflow-py` |
| `platform/engine_orchestration/worker.py` | 56 | `ORCHESTRATION_SOURCE` 默认 `E:\llm-stack\src\dify\api` |
| `platform/gateway/engine_client.py` | 194 / 199 | `KNOWLEDGE_PYTHON` / `ORCHESTRATION_PYTHON` 默认 `...\Scripts\python.exe` |
| `platform/product/server.py` | 2147 | `PORTAL_DIST` 默认 `D:\llm-stack\src\portal\web-modao\...\dist` |
| `platform/rerank_server.py` | 50 | `DEFAULT_MODEL_PATH` 默认 `E:\llm-stack\data\models\bge-reranker-v2-m3` |

**自检脚本**（`platform/*/selftest.py`）里另有测试用绝对路径（如交付成果 docx、各 venv 的 `python.exe`），
目标机上跑自检前需按实际路径调整，否则自检会在「准备数据」阶段失败（**不是产品缺陷**）。

> 好消息：产品本体的平台相关逻辑**已经跨平台**——`product/server.py:1479/1542` 用 `os.name == "nt"` 分别走
> Windows（`netstat` + PowerShell）与 Linux（`/proc`）两套进程采样，进程资源管理器页在目标机不需要改。

---

## 5. 本次尚未准备完的项（远程当天若需要，先确认）

| 项 | 状态 |
| --- | --- |
| **自研部分的 aarch64 离线包** | **已构建并校验**（`deploy/d3000/pack_offline.py`；本机验证 146 个文件 / 归档 1.1 MB。注意：`deploy-bundle-arm64/` 那份只含 Dify 1.17.1，与本包不是一回事） |
| 四个 venv 的 **aarch64 依赖 wheelhouse** | **未构建**；现只有清单（`deploy/requirements/`）与包内 `wheels/README.md` 的预取步骤 |
| 嵌入 bge-m3 / 重排 bge-reranker-v2-m3 的**目标机实测** | **未做**（报告未覆盖），已入全局 inbox 跟踪 |
| 自研图库 aarch64 交叉编译产物与真机启动 | **未做**（`docs/17` §5；本机为 x86_64 开发机） |

---

## 6. 六期新增的交付物（2026-10-09 · 结论一律标注「本机验证 / 未验证」）

| 文件 | 用途 | 本机证据 |
| --- | --- | --- |
| `deploy/d3000/selfcheck.py` | 部署自检：登录 / 模型连通 / 建库 / 入库 / 检索问答 / 评价 / 平台 / 清理 | 本机 **16/16 通过**（7.6s）；脚本自测 9 项 |
| `deploy/d3000/upgrade.py` | 版本升级四步（停机/替换/自检/回归）+ 自动回退 | 自测 **21 项**；用真包真服务演练通过（见 `06` 文档 §4.3） |
| `deploy/d3000/pack_offline.py` | 离线包构建与逐文件 sha256 校验 | 自测 **19 项**；实包 146 个文件、校验通过 |
| `deploy/d3000/models/mount_models.py` | 模型权重校验与接入（软链/复制/出配置，缺失即拒绝） | 自测 **12 项**；真实权重目录试跑（bge-reranker 2187 MB 通过） |
| `deploy/d3000/inference/*.sh` | vLLM 与重排服务启动（含显存比例、torch 适配陷阱说明） | **未在 bash 下执行**（本机无 bash） |
| `tools/bench_calibration.py` | 参数标定：固定题集记首字 / 吞吐 / 显存 + 升级回归门与基线对比 | 自测 **20 项**；本机标定报告已归档 |
| `tools/check_q4_agreement.py` | Q4 一致率抽检（≥70% / ≥95% / FA ≥85%，带 95% CI） | 自测 **15 项**；真实抽检表已生成 |
| `tools/check_q6_gap.py` | Q6 知识缺口率批次对比（≤10% 且不高于上一批次） | 自测 **19 项**；3 个真实批次台账已落 |
| `platform/product/latency.py` | 首字埋点（P1 口径），包在 `/api/chat/stream` 外层 | 自测 **21 项**；**线上生效未验证**（未重启产品服务） |
| `deploy/d3000/05~07-*.md` | 参数标定与质量抽检 / 离线包与升级回退 / 真机验证执行单 | 见各文件 |

> 这些工具各自带 `--selftest`（合计 **150 项 / 9 套**，全是纯标准库、不联网、秒级）。
> 它们**暂不进 `tools\run_all_checks.ps1` 的 7 套件门禁**——门禁套件数是基线口径（`docs/16` ADR-D64 定了"不新增套件数"），
> 需要纳入时再单独决策一次，不要顺手改。
