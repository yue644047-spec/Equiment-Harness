# 部署自检报告（v2.0 六期 ③）

| 项 | 内容 |
| --- | --- |
| 生成时间 | 2026-10-09T19:59:48 |
| 被测地址 | http://127.0.0.1:8096 |
| 结论标签 | **本机验证（开发机）** |
| 执行机 | USER-20260306FX / Windows-10-10.0.19045-SP0 / AMD64 / python 3.13.9 |
| 结果 | 通过 15 / 失败 1 / 跳过 0，用时 47.7s |
| 总体判定 | **不通过** |

## 1 检查项

| 编号 | 检查项 | 结果 | 说明 |
| --- | --- | --- | --- |
| S0 | 环境 | 通过 | python 3.13.9 / Windows-10-10.0.19045-SP0 / 磁盘余量 42.8 GB |
| S1 | 登录 | 通过 | 登录成功：admin（系统管理员 / admin） |
| S2.chat | 模型连通 · 对话 | 通过 | 对话：模型回复： |
| S2.embedding | 模型连通 · 嵌入 | 通过 | 嵌入：嵌入维度 1024 |
| S2.rerank | 模型连通 · 重排 | 通过 | 重排：重排可用：2 条打分，最高 0.941761（模型 bge-reranker-v2-m3） |
| S3 | 知识库构建 | 通过 | 已建知识库 自检知识库-20261009-195949（id=ds8dfc6902ba） |
| S4 | 资料入库 | 通过 | 状态 DONE / 切片 1（样本 242 字） |
| S5.1 | 检索命中 | 通过 | 命中 1 条；首条： # 自检样本（部署自检专用，非交付资料） ## ZJ-001 滤芯更换周期 滤芯更换周期为每 500 工作小时或 12 |
| S5.2 | 检索问答（带引用） | 通过 | 首字 4902ms / 总 22858ms / 答案 703 字 / 引用 6 条 |
| S6.1 | 客观三项落库 | **不通过** | FA/KC/CL = 1/5/None（来源 auto） |
| S6.2 | 主观回执 + 评价汇总 | 通过 | 回执 ok=True；汇总键 diagnostic,no_hit,objective,reviewed,subjected,total |
| S6.3 | 评价反馈与覆盖缺口 | 通过 | 反馈 ok=True；缺口清单 79 条 |
| S7.1 | 健康探针 | 通过 | 探针 6 项，异常 0 项 |
| S7.2 | 显存预算 | 通过 | 显存视图已返回（{'gpu': {'available': True, 'name': 'NVIDIA GeForce RTX 4060 Ti', 'memory_total_mb': 16380, 'memory_） |
| S7.3 | 进程 / 内核 / 图库 | 通过 | 进程 9 个；内核 {'gateway': 'ok', 'kernels': {'knowledge': {'ok': True, 'ali；图库 backend=neo4j reachable=True |
| S8 | 清理 | 通过 | 自检知识库已删除 |

## 2 逐项证据

**S0 环境**

```json
{
  "python": "3.13.9",
  "platform": "Windows-10-10.0.19045-SP0",
  "machine": "AMD64",
  "disk_free_gb": 42.8,
  "hostname": "USER-20260306FX"
}
```

**S1 登录**

```json
{
  "login": {
    "username": "admin",
    "display": "系统管理员",
    "role": "admin"
  },
  "me": {
    "username": "admin",
    "display": "系统管理员",
    "role": "admin"
  }
}
```

**S2.chat 模型连通 · 对话**

```json
{
  "role": "chat",
  "result": {
    "ok": true,
    "detail": "模型回复：",
    "elapsed_ms": 792,
    "config": {
      "provider": "deepseek",
      "name": "deepseek-flash",
      "base_url": "https://api.deepseek.com/v1",
      "api_key": "sk-5****293d",
      "max_tokens": "2048",
      "dim": "",
      "provider_id": "pv588b4e7c0d22452ab8c3cf2d45c6bd",
      "configured": true
    }
  }
}
```

**S2.embedding 模型连通 · 嵌入**

```json
{
  "role": "embedding",
  "result": {
    "ok": true,
    "detail": "嵌入维度 1024",
    "elapsed_ms": 22,
    "config": {
      "provider": "ollama",
      "name": "bge-m3",
      "base_url": "http://127.0.0.1:11434/v1",
      "api_key": "****",
      "max_tokens": "",
      "dim": "1024",
      "provider_id": "",
      "configured": true
    }
  }
}
```

**S2.rerank 模型连通 · 重排**

```json
{
  "role": "rerank",
  "result": {
    "ok": true,
    "detail": "重排可用：2 条打分，最高 0.941761（模型 bge-reranker-v2-m3）",
    "elapsed_ms": 29,
    "config": {
      "provider": "openai_compatible",
      "name": "bge-reranker-v2-m3",
      "base_url": "http://127.0.0.1:8196/v1",
      "api_key": "equi****ocal",
      "max_tokens": "",
      "dim": "",
      "provider_id": "",
      "configured": true
    }
  }
}
```

**S3 知识库构建**

```json
{
  "name": "自检知识库-20261009-195949",
  "dataset_id": "ds8dfc6902ba694b6c8bf6e35a9d6174"
}
```

**S4 资料入库**

```json
{
  "document_id": "doc4edb9c89d5b449548be0b1462091c",
  "status": "DONE",
  "chunk_count": 1
}
```

**S5.1 检索命中**

```json
{
  "hits": 1,
  "first": "\n# 自检样本（部署自检专用，非交付资料）\n## ZJ-001 滤芯更换周期\n滤芯更换周期为每 500 工作小时或 12",
  "mode": "hybrid+rerank"
}
```

**S5.2 检索问答（带引用）**

```json
{
  "ttft_ms": 4902,
  "total_ms": 22858,
  "chars": 703,
  "mode": "hybrid+rerank",
  "resources": [
    {
      "document_name": "自检样本.md",
      "doc_no": "",
      "version": "",
      "clause_no": ""
    },
    {
      "document_name": "02-某型液压举升系统操作规程.md",
      "doc_no": "",
      "version": "",
      "clause_no": ""
    },
    {
      "document_name": "05-装备技术资料清单与版本台账.md",
      "doc_no": "",
      "version": "",
      "clause_no": ""
    }
  ],
  "no_hit": false,
  "error": ""
}
```

**S6.1 客观三项落库**

```json
{
  "message_id": "msgb8e81bffa8e24a8884cd9b95447ab",
  "objective": {
    "fa": 1,
    "kc": 5,
    "re": 5,
    "source": "auto",
    "reason": "核心周期正确且片段可证，但引用了片段未载的§3.1.9等编号，按规则事实准确性记1。",
    "applicable": true
  },
  "no_hit": false,
  "gaps": 0
}
```

**S6.2 主观回执 + 评价汇总**

```json
{
  "ok": true,
  "summary": {
    "total": 143,
    "no_hit": 43,
    "subjected": {
      "satisfaction": 4.8,
      "usefulness": 4.9,
      "experience": 4.0
    },
    "objective": {
      "fa": 2.58,
      "kc": 3.6,
      "re": 5.0
    },
    "diagnostic": {
      "cl": 4.29
    },
    "reviewed": 30
  }
}
```

**S6.3 评价反馈与覆盖缺口**

```json
{
  "ok": true,
  "gaps": 79
}
```

**S7.1 健康探针**

```json
{
  "services": [
    {
      "name": "引擎内核 · knowledge",
      "up": true,
      "status": "在线",
      "error": "",
      "url": "E:\\llm-stack\\src\\ragflow-py"
    },
    {
      "name": "引擎内核 · orchestration",
      "up": true,
      "status": "在线",
      "error": "",
      "url": "E:\\llm-stack\\src\\dify\\api"
    },
    {
      "name": "嵌入模型",
      "up": true,
      "status": "bge-m3 就绪",
      "error": "",
      "latency_ms": 0
    },
    {
      "name": "对话模型",
      "up": true,
      "status": "deepseek-flash 就绪",
      "error": "",
      "latency_ms": 0
    },
    {
      "name": "产品数据面",
      "up": true,
      "status": "5 个知识库 / equipment.db",
      "error": "",
      "latency_ms": 26
    },
    {
      "name": "重排模型",
      "up": true,
      "status": "bge-reranker-v2-m3 就绪（2 条打分）",
      "error": "",
      "latency_ms": 27
    }
  ]
}
```

**S7.2 显存预算**

```json
{
  "vram": {
    "gpu": {
      "available": true,
      "name": "NVIDIA GeForce RTX 4060 Ti",
      "memory_total_mb": 16380,
      "memory_used_mb": 7378,
      "memory_free_mb": 8732,
      "memory_total_gb": 16.0,
      "memory_used_gb": 7.2,
      "utilization": 46,
      "temperature_c": 53
    },
    "ollama": {
      "reachable": true,
      "installed": [
        {
          "name": "qwen3-vl:8b",
          "size_mb": 5856
        },
        {
          "name": "qwen3:4b",
          "size_mb": 2382
        },
        {
          "name": "qwen3:8b",
          "size_mb": 4983
        },
        {
          "name": "bge-m3:latest",
          "size_mb": 1104
        }
      ],
      "loaded": [
        {
          "name": "bge-m3:latest",
          "size_vram_mb": 633
        }
      ]
    },
    "budget_rows": [
      {
        "model": "对话与生成模型（14B 级）",
        "precision": "INT8",
        "weights": "约 15 GB",
        "runtime": "KV 缓存与激活 2~4 GB",
        "total": "约 17~19 GB"
      },
      {
        "model": "嵌入模型",
        "precision": "FP16",
        "weights": "约 2.3 GB",
        "runtime": "0.5 GB",
        "total": "约 2.8 GB"
      },
      {
        "model": "重排模型",
        "precision": "FP16",
        "weights": "约 2.3 GB",
        "runtime": "0.5 GB",
        "total": "约 2.8 GB"
      },
      {
        "model": "合计（14B 方案，全部常驻显卡）",
        "precision": "—",
        "weights": "—",
        "runtime": "—",
        "total": "约 23~25 GB，余量 7~9 GB"
      },
      {
        "model": "合计（32B 级 INT4 方案，全部常驻显卡）",
        "precision": "—",
        "weights": "—",
        "runtime": "—",
        "total": "约 26~29 GB，余量 3~6 GB"
      }
    ],
    "plans": [
      {
        "key": "A",
        "name": "质量优先",
        "allocation": "对话 32B 级 INT4 + 嵌入 + 重排全部常驻",
        "peak_gb": [
          26,
          29
        ],
        "scene": "问答质量优先，并发中等",
        "cost": "上下文与并发预算较紧，首字延迟略高"
      },
      {
        "key": "B",
        "name": "余量优先（推荐起步）",
        "allocation": "对话 14B INT8 + 嵌入 + 重排全部常驻",
        "peak_gb": [
          23,
          25
        ],
        "scene": "并发与上下文优先",
        "cost": "对话能力较方案 A 低一档"
      }
    ],
    "fits": [],
    "verdict": "当前显卡 16.0 GB，低于表 46 任一方案的峰值下限 23 GB：按 16GB 档位裁剪对话模型规模与上下文预算，或更换 32GB 加速卡",
    "source": "docs/11 §3.10 表 45 / 表 46（32GB 单卡显存预算与部署组合方案）",
    "role_plan": [
      {
        "role": "对话与生成",
        "plan_a": "32B 级 INT4 常驻（约 19~21 GB）",
        "plan_b": "14B 级 INT8 常驻（约 17~19 GB）",
        "current": "deepseek-flash"
      },
      {
        "role": "嵌入",
        "plan_a": "FP16 常驻（约 2.8 GB）",
        "plan_b": "FP16 常驻（约 2.8 GB）",
        "current": "bge-m3"
      },
      {
        "role": "重排",
        "plan_a": "FP16 常驻（约 2.8 GB）",
        "plan_b": "FP16 常驻（约 2.8 GB）",
        "current": "bge-reranker-v2-m3"
      }
    ],
    "effect_knobs": [
      {
        "name": "检索 top_k 6 → 10",
        "where": "产品检索默认值（可改）",
        "effect": "真实文档 10 题：全集命中 50%→60%、至少命中一条 90%→100%",
        "status": "已落地"
      },
      {
        "name": "重排（rerank）",
        "where": "模型提供商 · rerank 角色",
        "effect": "把「第一条就是对的」概率拉起来（当前集首条命中 0/10）",
        "status": "待部署"
      },
      {
        "name": "混合检索权重（向量 + 词项）",
        "where": "检索测试页 vector_weight",
        "effect": "条款编号、代号类问题提高词项权重更稳",
        "status": "已落地"
      },
      {
        "name": "嵌入批量与常驻",
        "where": "OLLAMA_KEEP_ALIVE / 批量 16",
        "effect": "嵌入吞吐提升约 40 倍，避免每轮重载模型",
        "status": "已落地"
      },
      {
        "name": "解析并行",
        "where": "知识内核并发（单进程串行，可多开）",
        "effect": "真实交付文档 11 份 / 2490 切片可在数分钟内建索引",
        "status": "已落地"
      }
    ]
  }
}
```

**S7.3 进程 / 内核 / 图库**

```json
{
  "processes": 9,
  "kernels": {
    "gateway": "ok",
    "kernels": {
      "knowledge": {
        "ok": true,
        "alive": true,
        "restarts": 0,
        "data": {
          "ok": true,
          "source": "E:\\llm-stack\\src\\ragflow-py",
          "python": "3.12.13",
          "parsers": [
            "book",
            "email",
            "laws",
            "manual",
            "naive",
            "one",
            "paper",
            "picture",
            "presentation",
            "qa",
            "table",
            "tag"
          ],
          "tokenizer": "rag.nlp.rag_tokenizer"
        },
        "error": null
      },
      "orchestration": {
        "ok": true,
        "alive": true,
        "restarts": 0,
        "data": {
          "ok": true,
          "engine": "graphon",
          "engine_version": "unknown",
          "package_path": "E:\\llm-stack\\src\\dify\\api\\.venv\\Lib\\site-packages\\graphon",
          "source": "E:\\llm-stack\\src\\dify\\api",
          "python": "3.12.13",
          "credentials": [
            "code",
            "model_credentials",
            "slim"
          ]
        },
        "error": null
      }
    }
  },
  "graph": {
    "backend": "neo4j",
    "reachable": true,
    "uri": "http://127.0.0.1:7485",
    "database": "neo4j",
    "version": "2026.06.0",
    "edition": "community",
    "nodes": 327,
    "relationships": 728,
    "composition": {
      "by_label": [],
      "by_relationship_type": []
    }
  }
}
```

**S8 清理**

```json
{
  "dataset_id": "ds8dfc6902ba694b6c8bf6e35a9d6174"
}
```

## 3 处置

- 以下项未通过，**先解决再继续**：
  - `S6.1 客观三项落库`：FA/KC/CL = 1/5/None（来源 auto）
- 若失败项属「模型未切换 / 权重未摆渡 / 目标机未装」，这是**部署问题**，不是产品缺陷；修完重跑本脚本。

> 判据来源：`docs/19` §4 六期 ③、`docs/16` ADR-D65；口径不在这里定义，脚本只做取证。

