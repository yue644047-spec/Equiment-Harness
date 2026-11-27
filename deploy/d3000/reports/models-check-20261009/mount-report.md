# 模型权重接入报告

| 项 | 内容 |
| --- | --- |
| 生成时间 | 2026-10-09T03:47:46 |
| 摆渡源 | `E:\llm-stack\data\models` |
| 目标目录 | `\opt\models` |
| 接入方式 | 只校验（未动文件） |
| 结论 | ****有缺失，未就绪**** |

## 逐项结果

| 权重 | 体积 | 结果 | 说明 |
| --- | --- | --- | --- |
| Qwen3-30B-A3B-W4A8 | 0.0 MB | **不通过** | 源目录不存在：E:\llm-stack\data\models\Qwen3-30B-A3B-W4A8 |
| bge-reranker-v2-m3 | 2187.0 MB | 通过 | 校验通过 |
| bge-m3 | 0.0 MB | **不通过** | 源目录不存在：E:\llm-stack\data\models\bge-m3 |

> 缺权重就是缺：本报告不通过时 **不要** 去改 equipment.env 假装就绪。

