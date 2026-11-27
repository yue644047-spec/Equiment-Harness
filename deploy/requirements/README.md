# 目标机依赖清单（智盒 D3000 / 银河麒麟 ARM64）

> 用途：`D:\app\dify` 交付树里 `platform/` **没有任何 `requirements.txt`**，四个运行角色的依赖原先只存在于构建机的 Windows venv 中。
> 本目录把它们导出为可核对、可重建的清单，作为**目标机（飞腾腾锐 D3000，ARM64）离线依赖树重建**的输入。
> 依据与目标机规格见 `docs/08` §12；决策见 `docs/16` ADR-D54。

## 一、四个角色

| 文件 | 角色 | 来源解释器（构建机） | 包总数 | 含平台相关二进制 |
| --- | --- | --- | --- | --- |
| `product.txt` | 产品服务（门户 + 全部 API） | `D:\llm-stack\src\portal\bff\.venv` | 21 | 3 |
| `knowledge.txt` | 知识内核（RAGFlow 源码） | `E:\llm-stack\src\ragflow-py\.venv` | 411 | 81 |
| `orchestration.txt` | 编排内核（Dify graphon） | `E:\llm-stack\src\dify\api\.venv` | 446 | 77 |
| `rerank.txt` | 重排服务（BGE Reranker v2 m3） | `E:\llm-stack\src\rerank-py\.venv` | 46 | 12 |

四个 venv 均为 **Python 3.12.13**（Windows x64）。

## 二、怎么读这些清单

- 每行 `包名==版本`；带 **`[native]`** 标记的包内含 `.so / .pyd / .dll` —— **aarch64 目标机必须换用或重建对应 wheel，不能在构建机上直接搬运**。
- 无标记的是纯 Python 包，可跨平台复用。
- 三个 venv 的 `numpy` 版本互不相同（knowledge 1.26.4 / orchestration 2.4.4 / product 2.5.3），这是**各 venv 独立**的正常结果 —— 重建时**不要合并成一个依赖树**（docs/16 ADR-D23：两套源码依赖树互斥，只能以进程拓扑整合）。

## 三、重建时的关键风险（逐条都需要目标机实测）

| 风险 | 事实 | 处置 |
| --- | --- | --- |
| **`torch==2.14.0+cu130` 是 NVIDIA CUDA 13.0 构建** | `rerank.txt`；CUDA 版 torch 依赖 NVIDIA 驱动与 CUDA 运行时，智盒为**国产 GPGPU**，不可直接使用 | 必须换为目标机 GPGPU 厂商提供的 torch 适配版（或官方 CPU 版并接受明显变慢）；**换 torch 后 `RERANK_DEVICE` 与吞吐要重新实测** |
| `onnxruntime` 的 glibc 门槛 | knowledge 用 `1.19.2`、orchestration 用 `1.23.2`；docs/08 已实测 `onnxruntime` **无 manylinux_2_17 wheel**，最低 manylinux_2_27/2_28 | 目标机 glibc 必须 **≥ 2.28**（麒麟 V10 SP1+ 满足） |
| `bcrypt==5.0.0` 要求 `GLIBC_2.28` | docs/08 实测（456 个 ELF 文件之一） | 同上，glibc ≥ 2.28 |
| 大量 `[native]` 包需要 aarch64 wheel | 三家合计约 170 个（含 `numpy / pandas / scipy / pillow / lxml / cryptography / grpcio / tokenizers / onnxruntime`） | 用 `manylinux_2_28_aarch64` 目标平台预装（做法见 `deploy/README.md` 的 ARM64 构建流程） |
| 嵌入与重排模型未在目标机实测 | 报告只测对话模型（docs/08 §12.4） | 上机后补测 `embedding.dim=1024`、`/v1/rerank` 可用性；vLLM 的 `--gpu-memory-utilization 0.99` 须下调到 0.6~0.7 才能与嵌入/重排共享 32GB 显存 |

## 四、导出方式（可复现）

各角色用**自己的解释器**执行同一段导出逻辑（按 `importlib.metadata` 枚举已安装分发，并扫描 `RECORD` 中是否含 `.so/.pyd/.dll` 判定 `[native]`）：

```powershell
& <该角色的 python.exe> export_requirements.py <角色名> <输出文件>
```

清单为**一次性导出产物**，导出脚本按 AGENTS R5 未留在交付树内。
若某个 venv 后续装了新包，重新执行上述命令即可覆盖更新（幂等）。
