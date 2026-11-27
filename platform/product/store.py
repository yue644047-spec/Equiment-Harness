"""产品数据面（SQLite / MySQL 双后端）：数据集 / 文档 / 切片 / 向量 / 标注 / 工作流 / 运行 / 模型提供商 / 长期记忆。

后端由配置决定（ADR-D27）：
  * sqlite（默认兜底）：单文件 platform/data/equipment.db，随产品搬走即可，离线零运维；
  * mysql（正式部署）：库 equipment_governance（utf8mb4），与自研图数据库（Graph）配合使用。

两种后端共用同一份建表语句与同一套方法：DDL 采用两边都认的类型（VARCHAR/INT/DOUBLE/LONGTEXT），
SQL 方言差异（占位符、INSERT OR REPLACE、CREATE INDEX IF NOT EXISTS、information_schema）
统一由下面的 SqlConnection 适配，业务方法一行都不用改。
向量以 float32 二进制存在切片行里，检索时由 `RetrievalIndex` 常驻内存
（归一化矩阵 + 预建词项集合 + 密级秩，见 ADR-D91）：10 万片单题约 235 ms，
而逐题「全量载入 + 重建矩阵 + 逐行分词」在同样规模要 5 秒。
切片数超过 `RETRIEVAL_INDEX_MAX_CHUNKS`（默认 20 万）时不建索引，退回逐题路径。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import numpy as np

from .secret import RANK, row_level
from .textutil import terms

HOME = Path(__file__).resolve().parents[1]
DEFAULT_DB = HOME / "data" / "equipment.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    description VARCHAR(1000) DEFAULT '',
    chunk_method VARCHAR(32) DEFAULT 'naive',
    parser_config LONGTEXT,
    embedding_model VARCHAR(128) DEFAULT '',
    created_at VARCHAR(32), updated_at VARCHAR(32)
);
CREATE TABLE IF NOT EXISTS documents (
    id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(64) NOT NULL,
    name VARCHAR(255) NOT NULL,
    stored_path VARCHAR(1000) DEFAULT '',
    size INTEGER DEFAULT 0,
    status VARCHAR(16) DEFAULT 'UNSTART',
    progress DOUBLE DEFAULT 0,
    message VARCHAR(1000) DEFAULT '',
    chunk_count INTEGER DEFAULT 0,
    meta LONGTEXT,
    enabled INTEGER DEFAULT 1,
    created_at VARCHAR(32), updated_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_documents_dataset ON documents(dataset_id);
CREATE TABLE IF NOT EXISTS chunks (
    id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(64) NOT NULL,
    document_id VARCHAR(64) NOT NULL,
    seq INTEGER DEFAULT 0,
    content LONGTEXT NOT NULL,
    tokens LONGTEXT,
    keywords VARCHAR(1000) DEFAULT '[]',
    embedding LONGBLOB,
    dim INTEGER DEFAULT 0,
    available INTEGER DEFAULT 1,
    clause_no VARCHAR(64) DEFAULT '',
    title_path VARCHAR(500) DEFAULT '',
    doc_no VARCHAR(128) DEFAULT '',
    version VARCHAR(32) DEFAULT '',
    part_index INTEGER DEFAULT 1,
    part_total INTEGER DEFAULT 1,
    slice_meta LONGTEXT,
    created_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_chunks_dataset ON chunks(dataset_id);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id);
CREATE TABLE IF NOT EXISTS preprocess_docs (
  id VARCHAR(64) PRIMARY KEY,
  dataset_id VARCHAR(64) DEFAULT '',
  document_id VARCHAR(64) DEFAULT '',
  name VARCHAR(512) DEFAULT '',
  suffix VARCHAR(16) DEFAULT '',
  blocks LONGTEXT,
  outline LONGTEXT,
  meta LONGTEXT,
  source_hash VARCHAR(64) DEFAULT '',
  created_at VARCHAR(32) DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_preprocess_doc ON preprocess_docs(document_id);
CREATE TABLE IF NOT EXISTS chunk_batches (
  id VARCHAR(64) PRIMARY KEY,
  dataset_id VARCHAR(64) DEFAULT '',
  document_id VARCHAR(64) DEFAULT '',
  doc_id VARCHAR(64) DEFAULT '',
  rule LONGTEXT,
  status VARCHAR(16) DEFAULT 'draft',
  chunk_count INTEGER DEFAULT 0,
  meta LONGTEXT,
  created_at VARCHAR(32) DEFAULT '',
  committed_at VARCHAR(32) DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_batches_doc ON chunk_batches(doc_id);
CREATE TABLE IF NOT EXISTS graph_nodes (
    dataset_id VARCHAR(64) NOT NULL,
    id VARCHAR(255) NOT NULL,
    name VARCHAR(255) NOT NULL,
    weight DOUBLE DEFAULT 0,
    category VARCHAR(32) DEFAULT '术语',
    PRIMARY KEY (dataset_id, id)
);
CREATE TABLE IF NOT EXISTS graph_edges (
    dataset_id VARCHAR(64) NOT NULL,
    source VARCHAR(255) NOT NULL,
    target VARCHAR(255) NOT NULL,
    relation VARCHAR(32) DEFAULT '共现',
    weight DOUBLE DEFAULT 0,
    PRIMARY KEY (dataset_id, source, target)
);
CREATE TABLE IF NOT EXISTS anno_tasks (
    id VARCHAR(64) PRIMARY KEY, name VARCHAR(255), dataset_id VARCHAR(64), note VARCHAR(1000) DEFAULT '',
    created_by VARCHAR(64), created_at VARCHAR(32)
);
CREATE TABLE IF NOT EXISTS anno_items (
    id VARCHAR(64) PRIMARY KEY, task_id VARCHAR(64) NOT NULL, chunk_id VARCHAR(64), document_id VARCHAR(64),
    doc_name VARCHAR(255), dataset_id VARCHAR(64), content LONGTEXT, status VARCHAR(16) DEFAULT 'pending',
    labels VARCHAR(4000) DEFAULT '{}', comment VARCHAR(2000) DEFAULT '', annotator VARCHAR(64), updated_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_anno_task ON anno_items(task_id, status);
-- 应用 = 一条 workflows 记录（ADR-D78 双端分离）。
-- status：draft 草稿（仅管理端可见）/ published 已发布（用户端可见）
-- roles：可见角色 JSON 数组；空串表示不限角色（历史数据按「不限」处理）
-- config：问答型应用的附加设定 JSON：dataset_ids 绑定的知识库、system_prompt 系统提示词、greeting 开场白
CREATE TABLE IF NOT EXISTS workflows (
    id VARCHAR(64) PRIMARY KEY, name VARCHAR(255), mode VARCHAR(32) DEFAULT 'workflow', note VARCHAR(1000) DEFAULT '',
    dsl LONGTEXT, created_at VARCHAR(32), updated_at VARCHAR(32),
    status VARCHAR(16) DEFAULT 'published', roles VARCHAR(500) DEFAULT '', config LONGTEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id VARCHAR(64) PRIMARY KEY, workflow_id VARCHAR(64), status VARCHAR(32), inputs LONGTEXT, outputs LONGTEXT,
    events LONGTEXT, error VARCHAR(2000) DEFAULT '', elapsed_ms INTEGER DEFAULT 0, created_at VARCHAR(32)
);
-- 模型提供商：一条记录 = 一份接入配置（厂商 + base_url + api_key + 模型名），不按角色划分。
-- role 列是历史遗留（旧库迁移用），新记录一律写空串，取值请走 model_roles 绑定。
CREATE TABLE IF NOT EXISTS providers (
    id VARCHAR(64) PRIMARY KEY, role VARCHAR(32) DEFAULT '', provider VARCHAR(64), name VARCHAR(255), base_url VARCHAR(500),
    api_key VARCHAR(500), extra VARCHAR(4000) DEFAULT '{}', enabled INTEGER DEFAULT 1,
    created_at VARCHAR(32), updated_at VARCHAR(32)
);
-- 模型角色 → 提供商绑定；角色级参数（chat.max_tokens / embedding.dim）放 extra
CREATE TABLE IF NOT EXISTS model_roles (
    role VARCHAR(32) PRIMARY KEY, provider_id VARCHAR(64) DEFAULT '',
    extra VARCHAR(4000) DEFAULT '{}', updated_at VARCHAR(32)
);
CREATE TABLE IF NOT EXISTS embed_cache (
    hash VARCHAR(64) PRIMARY KEY, model VARCHAR(128), dim INTEGER, vector LONGBLOB
);
CREATE TABLE IF NOT EXISTS conversations (
    id VARCHAR(64) PRIMARY KEY, name VARCHAR(255), user VARCHAR(64), created_at VARCHAR(32), updated_at VARCHAR(32)
);
CREATE TABLE IF NOT EXISTS messages (
    id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64), role VARCHAR(16), content LONGTEXT,
    resources LONGTEXT, feedback VARCHAR(16) DEFAULT '', created_at VARCHAR(32),
    -- 主观三项（docs/01：满意度 / 有用性 / 体验感），1–5，未评价为 NULL
    us_satisfaction INTEGER, us_usefulness INTEGER, us_experience INTEGER,
    -- 客观三项（docs/01 V2.2：FA 事实准确性 / KC 知识完备性 / RE 相关性），自动算，可人工覆盖
    obj_fa INTEGER, obj_kc INTEGER, obj_re INTEGER,
    -- 诊断项（不进综合指数）：CL 表达清晰度
    obj_cl INTEGER,
    obj_source VARCHAR(16) DEFAULT '',   -- auto / human
    obj_reason VARCHAR(2000) DEFAULT '', -- 判据（可追溯到命中片段）
    no_hit INTEGER DEFAULT 0,            -- 1 = 本次没检索到资料（客观三项不参与均值）
    gap_json LONGTEXT,                   -- 缺口要素
    review_by VARCHAR(64) DEFAULT '', review_at VARCHAR(32) DEFAULT '', review_note VARCHAR(1000) DEFAULT '',
    -- 本次实际注入提示词的长期记忆（JSON 数组，只留 id/标题/范围/截断标记）：
    -- 回答归因用——用户能问"这句话是照哪条记忆说的"（docs/21 P0 回显）
    memories LONGTEXT,
    -- 作答链路：rule=规则链直出 / llm=大模型归纳；routed_by=fallback 表示规则未命中回落。
    -- 回看历史会话时也要能看出这条结论是哪条链给的，不能只有实时流里才有。
    chain VARCHAR(8) DEFAULT '', routed_by VARCHAR(16) DEFAULT '',
    rule_items INTEGER DEFAULT 0, route_reason VARCHAR(200) DEFAULT ''
);
CREATE TABLE IF NOT EXISTS gaps (
    id VARCHAR(64) PRIMARY KEY, dataset_id VARCHAR(64), question LONGTEXT, keywords VARCHAR(1000),
    missing LONGTEXT, suggestion LONGTEXT, dimension VARCHAR(8) DEFAULT 'D1',
    message_id VARCHAR(64), status VARCHAR(16) DEFAULT '待整改', owner VARCHAR(64) DEFAULT '',
    -- 归因：资料（资料没写/没入库） vs 系统（资料有但规则链/抽取没拿到，属能力缺陷）
    blame VARCHAR(16) DEFAULT '文档',
    -- 同一要素重复命中时累加，清单只留一行（原按问答逐条新增，110 条实为同因 2 类）
    occurrences INTEGER DEFAULT 1,
    last_question LONGTEXT,
    created_at VARCHAR(32), updated_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_gaps_status ON gaps(status);
-- 缺陷整改处置：覆盖「覆盖缺口(gaps)」与「人工标注(anno_items)」两类来源的整改状态
CREATE TABLE IF NOT EXISTS defect_states (
    defect_id VARCHAR(64) PRIMARY KEY, status VARCHAR(16) DEFAULT '待整改',
    owner VARCHAR(64) DEFAULT '', due_date VARCHAR(32) DEFAULT '', updated_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id);
CREATE TABLE IF NOT EXISTS receipts (
    id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64), message_id VARCHAR(64), score DOUBLE,
    comment VARCHAR(2000), created_at VARCHAR(32)
);
-- 引用资料反馈三问（docs/19 §4 四期工作项①）：针对「本次引用的资料」而不是「这次回答」。
-- 三问取值三态：1 有问题 / 0 没问题 / NULL 用户未填（NULL 不得当作「否」）。
CREATE TABLE IF NOT EXISTS doc_feedback (
    id VARCHAR(64) PRIMARY KEY,
    message_id VARCHAR(64), conversation_id VARCHAR(64),
    question LONGTEXT,
    clause_missing INTEGER,      -- 一问：资料缺少应有条款
    version_conflict INTEGER,    -- 二问：引用过期版本或版本冲突
    safety_compliance INTEGER,   -- 三问：缺少安全警示 / 不符合密级合规
    detail VARCHAR(2000) DEFAULT '',
    source VARCHAR(16) DEFAULT 'portal',
    user VARCHAR(64) DEFAULT '', created_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_docfb_message ON doc_feedback(message_id);
CREATE TABLE IF NOT EXISTS memories (
    id VARCHAR(64) PRIMARY KEY, scope VARCHAR(16) DEFAULT 'global', project VARCHAR(128) DEFAULT '',
    title VARCHAR(255) DEFAULT '', content LONGTEXT, tags VARCHAR(500) DEFAULT '',
    enabled INTEGER DEFAULT 1, source VARCHAR(16) DEFAULT 'manual',
    created_at VARCHAR(32), updated_at VARCHAR(32),
    owner_id VARCHAR(64) DEFAULT '', dataset_id VARCHAR(64) DEFAULT '',
    content_hash VARCHAR(64) DEFAULT '', status VARCHAR(16) DEFAULT 'active',
    deleted INTEGER DEFAULT 0, expires_at VARCHAR(32) DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope, project);
-- 四层分管的检索索引（ADR-D72）在 `_migrate()` 里补列**之后**建：
-- 旧库的 memories 表已存在，`CREATE TABLE IF NOT EXISTS` 不会补列，
-- 若把索引写在这里，升级时会因 owner_id 不存在直接起不来（实测 OperationalError）。
-- 记忆使用与变更留痕（ADR-D72 ⑧）：只记「谁在哪个会话用了哪条」，**不记正文**
CREATE TABLE IF NOT EXISTS memory_logs (
    id VARCHAR(64) PRIMARY KEY, at VARCHAR(32),
    memory_id VARCHAR(64) DEFAULT '', scope VARCHAR(16) DEFAULT '', owner_id VARCHAR(64) DEFAULT '',
    action VARCHAR(16) DEFAULT '', user VARCHAR(64) DEFAULT '',
    conversation_id VARCHAR(64) DEFAULT '', detail VARCHAR(500) DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_memory_logs_at ON memory_logs(at);
-- 业务库查询审计（v2.0 五期）：每次查询一条，**被拒的也留**。
-- 依据 docs/11 表 31「审计层：记录每次查询的原始问题、生成语句、返回行数，保留不少于 6 个月」。
CREATE TABLE IF NOT EXISTS biz_query_logs (
    id VARCHAR(64) PRIMARY KEY,
    at VARCHAR(32), user VARCHAR(64) DEFAULT '', role VARCHAR(32) DEFAULT '',
    question LONGTEXT, sql_text LONGTEXT,
    ok INTEGER DEFAULT 0, stage VARCHAR(32) DEFAULT '', code VARCHAR(64) DEFAULT '',
    message VARCHAR(1000) DEFAULT '', row_count INTEGER DEFAULT 0,
    tables VARCHAR(500) DEFAULT '', elapsed_ms INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_biz_query_at ON biz_query_logs(at);
-- 图片/视频资产登记（ADR-D73，docs/11 表 17 资产契约）。
-- **只登记、只检索、不理解**：这里没有任何"画面理解"结果列，检索靠图注/标签/章节/图号这些文本元数据。
-- 字段集合由 eval_service/asset_index.py 的 Asset 数据类唯一定义，本表只是它的落库形态
-- （源文件路径存 stored_path，避免 path 与 SQL 方言撞脸；契约字段名见 product/assets.py ROW_TO_ASSET）。
-- fingerprint = sha256 前 16 位，兼作幂等键：同一指纹不写第二行。
CREATE TABLE IF NOT EXISTS assets (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    asset_type VARCHAR(16) DEFAULT 'image',
    suffix VARCHAR(16) DEFAULT '',
    size INTEGER DEFAULT 0,
    fingerprint VARCHAR(64) DEFAULT '',
    doc_no VARCHAR(128) DEFAULT '',
    doc_version VARCHAR(32) DEFAULT '',
    section VARCHAR(255) DEFAULT '',
    page VARCHAR(32) DEFAULT '',
    figure_no VARCHAR(64) DEFAULT '',
    chunk_id VARCHAR(64) DEFAULT '',
    caption VARCHAR(500) DEFAULT '',
    tags VARCHAR(1000) DEFAULT '[]',
    thumb VARCHAR(1000) DEFAULT '',
    security VARCHAR(16) DEFAULT '内部',
    stored_path VARCHAR(1000) DEFAULT '',
    uploaded_by VARCHAR(64) DEFAULT '',
    created_at VARCHAR(32), updated_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_assets_fingerprint ON assets(fingerprint);
CREATE INDEX IF NOT EXISTS idx_assets_chunk ON assets(chunk_id);
CREATE INDEX IF NOT EXISTS idx_assets_doc ON assets(doc_no);
-- 精确查询规则（docs/18 §6.1.1 规则抽取链）：内置三类（参数/条款/清单）+ 管理员自建，内置不可删。
CREATE TABLE IF NOT EXISTS qa_rules (
    id VARCHAR(64) PRIMARY KEY, name VARCHAR(255), kind VARCHAR(32) DEFAULT 'param',
    enabled INTEGER DEFAULT 1, builtin INTEGER DEFAULT 0,
    config LONGTEXT, note VARCHAR(1000) DEFAULT '',
    created_at VARCHAR(32), updated_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_qa_rules_kind ON qa_rules(kind);
-- 规则变更留痕：谁改的、改了什么（before → after）、影响多少历史结果（docs/18 §6.1.1 第 6 条）。
CREATE TABLE IF NOT EXISTS qa_rule_audits (
    id VARCHAR(64) PRIMARY KEY, rule_id VARCHAR(64) DEFAULT '', action VARCHAR(16) DEFAULT '',
    before LONGTEXT, after LONGTEXT, by_user VARCHAR(64) DEFAULT '',
    at VARCHAR(32), affected INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_qa_audits_at ON qa_rule_audits(at);
-- 规则抽取留痕：问题 → 命中规则 → 命中的文件与位置 → 输出（docs/18 §6.1.1 五步的最后一步）。
CREATE TABLE IF NOT EXISTS qa_rule_logs (
    id VARCHAR(64) PRIMARY KEY, trace_id VARCHAR(64) DEFAULT '', at VARCHAR(32), day VARCHAR(16) DEFAULT '',
    user VARCHAR(64) DEFAULT '', question LONGTEXT, mode VARCHAR(32) DEFAULT '',
    routed_by VARCHAR(32) DEFAULT '', chain VARCHAR(16) DEFAULT '', kind VARCHAR(32) DEFAULT '',
    rules VARCHAR(500) DEFAULT '', hits LONGTEXT, output LONGTEXT, answer LONGTEXT,
    hit INTEGER DEFAULT 0, conflict INTEGER DEFAULT 0, miss_reason VARCHAR(500) DEFAULT '',
    elapsed_ms INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_qa_logs_day ON qa_rule_logs(day);
-- 对话日志（docs/18 §6.4.3）：每次问答逐条留痕，**只读**——没有编辑与删除接口，
-- 能改的只有两处：反馈处理状态、坏例标记。首答/运行/Tokens 每秒对齐 FastAGI 的列。
CREATE TABLE IF NOT EXISTS dialogue_logs (
    id VARCHAR(64) PRIMARY KEY, trace_id VARCHAR(64) DEFAULT '',
    at VARCHAR(32), day VARCHAR(16) DEFAULT '',
    user VARCHAR(64) DEFAULT '', app VARCHAR(128) DEFAULT '', source VARCHAR(32) DEFAULT 'web',
    conversation_id VARCHAR(64) DEFAULT '', message_id VARCHAR(64) DEFAULT '',
    chain VARCHAR(16) DEFAULT '', routed_by VARCHAR(32) DEFAULT '',
    status VARCHAR(16) DEFAULT 'succeeded', error VARCHAR(2000) DEFAULT '',
    hit_knowledge INTEGER DEFAULT 0,
    first_answer_ms INTEGER, run_ms INTEGER DEFAULT 0,
    tokens_per_s DOUBLE, prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0, total_tokens INTEGER DEFAULT 0,
    model VARCHAR(128) DEFAULT '', usage_source VARCHAR(32) DEFAULT 'unavailable',
    doc_count INTEGER DEFAULT 0, chunk_count INTEGER DEFAULT 0,
    feedback VARCHAR(16) DEFAULT '', feedback_score DOUBLE,
    feedback_status VARCHAR(16) DEFAULT '待处理', feedback_note VARCHAR(1000) DEFAULT '',
    feedback_by VARCHAR(64) DEFAULT '', bad_case INTEGER DEFAULT 0,
    truncated INTEGER DEFAULT 0,
    question LONGTEXT, answer LONGTEXT, resources LONGTEXT, retrieval LONGTEXT, steps LONGTEXT
);
CREATE INDEX IF NOT EXISTS idx_dialogue_day ON dialogue_logs(day);
CREATE INDEX IF NOT EXISTS idx_dialogue_message ON dialogue_logs(message_id);
CREATE INDEX IF NOT EXISTS idx_dialogue_trace ON dialogue_logs(trace_id);
-- 参数中心（ADR-D80 / docs/16 §2-14）：只存**被改过**的参数，默认值只写在 params.py 一份。
CREATE TABLE IF NOT EXISTS param_values (
    key VARCHAR(64) PRIMARY KEY, value LONGTEXT, effect VARCHAR(16) DEFAULT '',
    updated_by VARCHAR(64) DEFAULT '', updated_at VARCHAR(32), applied_at VARCHAR(32) DEFAULT ''
);
-- 参数变更留痕：前后取值 / 操作人 / 时间 / 生效方式 / 配置文件校验值 / 回滚来源。历史不可改。
CREATE TABLE IF NOT EXISTS param_changes (
    id VARCHAR(64) PRIMARY KEY, key VARCHAR(64), group_key VARCHAR(32) DEFAULT '',
    label VARCHAR(64) DEFAULT '', before_value LONGTEXT, after_value LONGTEXT,
    effect VARCHAR(16) DEFAULT '', changed_by VARCHAR(64) DEFAULT '', changed_at VARCHAR(32),
    applied_at VARCHAR(32) DEFAULT '', config_sha VARCHAR(64) DEFAULT '',
    rollback_of VARCHAR(64) DEFAULT '', note VARCHAR(500) DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_param_changes_key ON param_changes(key);
CREATE INDEX IF NOT EXISTS idx_param_changes_at ON param_changes(changed_at);
CREATE TABLE IF NOT EXISTS interface_checks (
    id VARCHAR(64) PRIMARY KEY, run_id VARCHAR(64) DEFAULT '', group_key VARCHAR(32) DEFAULT '',
    target VARCHAR(120) DEFAULT '', ok INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0,
    latency_ms INTEGER DEFAULT 0, detail VARCHAR(500) DEFAULT '',
    checked_by VARCHAR(64) DEFAULT '', checked_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_interface_checks_at ON interface_checks(checked_at);
-- 操作审计（ADR-D82 / docs/16 §2-16）：只记写操作与审计导出，七要素一条不少。
-- **不存正文、不存密钥**：改成了什么值去看 param_changes / dialogue_logs / biz_query_logs。
CREATE TABLE IF NOT EXISTS audit_logs (
    id VARCHAR(64) PRIMARY KEY, at VARCHAR(32),
    username VARCHAR(64) DEFAULT '', role VARCHAR(32) DEFAULT '', ip VARCHAR(64) DEFAULT '',
    method VARCHAR(8) DEFAULT '', route VARCHAR(200) DEFAULT '',
    target VARCHAR(120) DEFAULT '', result VARCHAR(16) DEFAULT '',
    status_code INTEGER DEFAULT 0, detail VARCHAR(200) DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_logs(at);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_logs(username);
CREATE INDEX IF NOT EXISTS idx_audit_result ON audit_logs(result);
-- 审计归档台账（ADR-D88 / docs/16 §2-16）：一天一个产物，`day` 是主键——同一天只可能有一份，
-- 再归档同一天只会被「同名不覆盖」挡回去，不会在台账里写出第二行。
-- verify_ok 用 -1 表示**没验过**（与 backup_records 同一条约定）：没验过 ≠ 验过但坏了。
CREATE TABLE IF NOT EXISTS audit_archives (
    day VARCHAR(16) PRIMARY KEY, count INTEGER DEFAULT 0, bytes INTEGER DEFAULT 0,
    sha256 VARCHAR(80) DEFAULT '', path VARCHAR(400) DEFAULT '',
    operator VARCHAR(64) DEFAULT '', created_at VARCHAR(32) DEFAULT '',
    verify_ok INTEGER DEFAULT -1, verified_at VARCHAR(32) DEFAULT '', verify_detail VARCHAR(200) DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_archive_created ON audit_archives(created_at);
-- 备份台账（ADR-D83 / docs/16 §2-17）：报告要求记「备份时间 / 对象范围 / 体积 / 校验值 / 存放位置」。
-- verify_ok / drill_ok 用 -1 表示**没做过**——「没验过」与「验过但坏了」是两回事，不能都记 0。
CREATE TABLE IF NOT EXISTS backup_records (
    id VARCHAR(64) PRIMARY KEY, kind VARCHAR(16) DEFAULT 'full',
    created_at VARCHAR(32), operator VARCHAR(64) DEFAULT '',
    objects VARCHAR(200) DEFAULT '', base VARCHAR(64) DEFAULT '',
    file_count INTEGER DEFAULT 0, size_bytes INTEGER DEFAULT 0,
    checksum VARCHAR(80) DEFAULT '', path VARCHAR(400) DEFAULT '',
    verified_at VARCHAR(32) DEFAULT '', verify_ok INTEGER DEFAULT -1,
    drill_at VARCHAR(32) DEFAULT '', drill_ok INTEGER DEFAULT -1,
    rotated INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_backup_created ON backup_records(created_at);
CREATE INDEX IF NOT EXISTS idx_backup_kind ON backup_records(kind);
-- 覆盖探针（ADR-D87 / docs/16 §2-21）：按条款设计的题，不是问答流水。
-- `probe_id` 由「资料编号 + 条款号 + 问句」取摘要（在 eval_service/probe.py 里算），
-- 同一条款同一问句重跑得到同一 ID —— 整改后复测才能对齐；重生成按 document_id 整份覆盖。
CREATE TABLE IF NOT EXISTS probe_items (
    probe_id VARCHAR(64) PRIMARY KEY,
    dataset_id VARCHAR(64) NOT NULL,
    document_id VARCHAR(64) NOT NULL,
    doc_no VARCHAR(128) DEFAULT '',
    version VARCHAR(32) DEFAULT '',
    clause_no VARCHAR(64) DEFAULT '',
    category VARCHAR(32) DEFAULT '',
    question LONGTEXT NOT NULL,
    variant_of VARCHAR(64) DEFAULT '',
    mandatory INTEGER DEFAULT 0,
    source VARCHAR(16) DEFAULT 'clause-scan',
    created_at VARCHAR(32)
);
CREATE INDEX IF NOT EXISTS idx_probe_items_doc ON probe_items(document_id);
CREATE INDEX IF NOT EXISTS idx_probe_items_clause ON probe_items(document_id, clause_no);
"""

_lock = threading.Lock()


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def new_id(prefix: str = "") -> str:
    return (prefix + uuid.uuid4().hex)[:32]


def _desc_recent(column: str = "created_at", *, backend: str = "sqlite") -> str:
    """时间倒序的**唯一**写法：同秒按写入次序（`rowid`）倒序。

    `now()` 只精确到秒，同一秒内写十几条很常见（离线自检把整条链压到毫秒级时尤其
    明显）。此时只按时间排序，SQLite 返回哪一行是未定义的；若拿 `id` 兜底更糟——
    `new_id()` 是 uuid4 十六进制，`id DESC` 等于**随机挑一行**，于是「取最近一条」
    的断言会忽红忽绿，且每次失败的成员都不一样（看起来像被测逻辑时好时坏，实际是
    取到了上一行）。ADR-D90。

    rowid 对现存行等价于写入先后：新行恒为「当前最大值 + 1」；即便删掉了最大值，
    下一条复用的也是那个最大值，仍大于所有现存行。故对「当前有哪些行」始终单调。

    **只实现 SQLite**：MySQL 没有 `rowid`，且 `id` 仍是 uuid（换回去等于换回随机）。
    真要用 MySQL，得先给这些表加自增序列列再按它排序。现在产品没有 MySQL 调用方
    （`server.py` 只构造 sqlite），故这里**显式拒绝**而不是悄悄退回 `id DESC`——
    排序错了不会报错，只会让「最近一条」时对时错，那种缺陷最难查。
    """
    if backend != "sqlite":
        raise ValueError(
            f"_desc_recent 只实现 sqlite 的 rowid 定序（当前 backend={backend}）；"
            "MySQL 需先加自增序列列，不能用 id 兜底（uuid 是随机值）。见 ADR-D90 ③")
    return f" ORDER BY {column} DESC, rowid DESC"


#: 会让检索索引失效的写操作（D91）：切片内容/可用性、文档启用状态与密级都在这两张表里。
#: 用正则识别，而不是让每处写入手工调一次失效——**漏一处就是「新资料搜不到」**，
#: 那种缺陷只在特定路径出现（比如只有走重解析才写库），最难查。
_INDEX_WRITE_RE = re.compile(r"\b(?:INSERT|REPLACE|UPDATE|DELETE)\b[\s\S]*\b(?:chunks|documents)\b",
                             re.IGNORECASE)


def normalize_matrix(matrix: Any) -> Any:
    """按行 L2 归一化（原地），把余弦退化为点积。

    **唯一实现**（D91）：索引构建与「超限时的逐题路径」都必须调它。两条路径若各写一遍，
    浮点运算顺序一有差别，`similarity` 的六位小数就会对不上，检索口径开始漂移。
    """
    norms = np.linalg.norm(matrix, axis=1)
    norms[norms == 0] = 1e-9
    matrix /= norms[:, None]
    return matrix


class RetrievalIndex:
    """检索用的常驻内存索引（ADR-D91）：把「与问句无关的结构」只算一次。

    四样东西都只随**库内数据**变、不随问句变：

      * ``rows``       —— 切片元数据（**不含 embedding**，省内存），字段与 ``vectors()`` 一致；
      * ``matrix``     —— ``(N, dim)`` float32，**已 L2 归一化**：余弦退化为点积，省掉每题重算范数；
      * ``token_sets`` —— 每片的词项集合，构建时按 ``textutil.terms`` 切一次，并用局部词表去重
        （不去重的话 10 万片会产生 1500 万个重复 str，白吃 800 MB）；
      * ``levels``     —— 每片密级秩（int16），密级过滤退化为一次 numpy 比较。

    **分数口径与逐题路径完全一致**：归一化后点积 ≡ 点积除以范数；词项仍用同一个
    ``textutil.terms`` 与同一个公式。它只是「同样的算式、更少的重复搬运」。
    """

    __slots__ = ("rows", "matrix", "token_sets", "levels", "version", "dataset_ids")

    def __init__(self, rows: List[Dict[str, Any]], matrix: Any, token_sets: List[frozenset],
                 levels: Any, version: tuple, dataset_ids: List[str]):
        self.rows = rows
        self.matrix = matrix
        self.token_sets = token_sets
        self.levels = levels
        self.version = version
        self.dataset_ids = dataset_ids

    def __len__(self) -> int:
        return len(self.rows)

    def visible(self, limit_rank: int, document_ids: Optional[List[str]] = None):
        """可见切片的**位置数组**（返回下标，不拷贝行/矩阵）+ 被密级裁掉的条数。

        密级在**打分之前**就裁掉，与逐题路径同序：被裁的切片不进候选池、不进重排、
        也不会被图谱回捞（docs/16 D71）。

        `dropped` 只统计**密级**裁掉的条数（口径与 `secret.filter_rows` 一致）：
        逐题路径是「先按文档过滤、再按密级过滤」，故这里的分母也是文档过滤后的行数，
        否则同一个 `secret.dropped` 在两条路径上会给出不同数字。
        """
        secret_mask = self.levels <= int(limit_rank)
        if document_ids:
            allowed = set(document_ids)
            doc_mask = np.fromiter((row["document_id"] in allowed for row in self.rows),
                                   dtype=bool, count=len(self.rows))
        else:
            doc_mask = np.ones(len(self.rows), dtype=bool)
        positions = np.flatnonzero(doc_mask & secret_mask)
        # 分母是「文档过滤后的总数」：逐题路径也是「先按文档过滤、再按密级过滤」。
        # 若分母写成 secret_mask 自己，dropped 恒为 0——而「低密用户检索不到高密资料」
        # 正是靠 dropped > 0 取证（离线自检会红）。
        return positions, int(doc_mask.sum()) - int(len(positions))


def _day_span(first_day: str, last_day: str) -> int:
    """两个日期之间共几天（含首尾）。只用来核对「归档校验日期是否连续」，不参与任何口径计算。"""
    try:
        first = datetime.strptime(str(first_day or "")[:10], "%Y-%m-%d").date()
        last = datetime.strptime(str(last_day or "")[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return 0
    return (last - first).days + 1


def _tri(value: Any) -> Optional[int]:
    """三问取值 → 三态入库：1 有问题 / 0 没问题 / NULL 未填（None 不得当作「否」）。"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return 1 if value else 0
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "是", "有"):
        return 1
    if text in ("0", "false", "no", "否", "无"):
        return 0
    return None


#: 对话日志字典（docs/18 §6.4.3，对齐 FastAGI 列）：来源与状态都用固定字典，不自由发挥。
SOURCE_LABELS = {"web": "网页聊天端", "dingtalk": "钉钉", "feishu": "飞书",
                 "wecom": "企业微信", "api": "API", "embed": "网站嵌入"}
STATUS_LABELS = {"succeeded": "成功", "no_hit": "未命中", "failed": "失败"}
#: 单条日志里回答最多存这么多字符，超出只存前段并在界面提示（完整内容靠导出）。
DIALOGUE_ANSWER_LIMIT = 100000

#: 记忆正文存储上限（docs/21 §7.5，按 Unicode 字符数）
MEMORY_STORE_CHARS = 2000
#: 长期记忆四层（ADR-D72），**顺序即优先级**：上层用满预算即停，不越层抢占
MEMORY_SCOPES = ("conversation", "user", "project", "global")
#: 每层单归属条数上限（docs/21 §5.7）：超限拒绝并提示先清理，不静默淘汰
MEMORY_QUOTA = {"global": 200, "project": 200, "user": 100, "conversation": 50}
#: 记忆注入单条上限（docs/21 §7.5；超出按句界截断并带标记）
MEMORY_INJECT_CHARS = 500
_MEMORY_BREAKS = ("。", "；", "！", "？", "\n")


def clip_memory(content: str, limit: int = MEMORY_INJECT_CHARS) -> tuple[str, bool]:
    """按句界截断记忆正文，返回 `(文本, 是否截断)`。

    修复 P0-B1：原实现 `content[:500]` 静默丢字，界面与日志都看不出来。
    现在截断必带 `……`，并回带 `truncated` 供前端提示「已截断，点击查看全文」。
    """
    text = str(content or "")
    if len(text) <= limit:
        return text, False
    head = text[:limit]
    cut = max(head.rfind(mark) for mark in _MEMORY_BREAKS)
    if cut >= limit // 2:  # 句界太靠前就硬截，避免只剩半句话
        head = head[: cut + 1]
    return head.rstrip() + "……", True


def chunk_citation(item: Dict[str, Any]) -> str:
    """引用定位串：`资料编号 版本号 §条款号`，与 kb_bridge 的引用契约同一口径。

    「引用可定位到具体条款」的落点：条款号为空时只给资料编号 + 版本号，不编造条款。
    """
    text = " ".join(part for part in (str(item.get("doc_no") or ""), str(item.get("version") or "")) if part)
    clause = str(item.get("clause_no") or "")
    if clause:
        text = f"{text} §{clause}".strip()
    total = int(item.get("part_total") or 1)
    if total > 1:
        text = f"{text} ({int(item.get('part_index') or 1)}/{total})"
    return text.strip()


class SqlConnection:
    """跨后端连接包装：把 SQLite 写法的 SQL 适配到 MySQL，业务代码零改动。

    适配项：
      * 占位符 ? → %s；
      * INSERT OR REPLACE → REPLACE；
      * CREATE INDEX IF NOT EXISTS → MySQL 不支持，去掉后忽略重名（1061）；
      * executescript → 按分号拆开逐条执行（MySQL 驱动不支持多语句）；
      * 行对象统一支持 row["col"] 取值（SQLite Row / pymysql DictCursor）。
    """

    def __init__(self, raw: Any, dialect: str):
        self.raw = raw
        self.dialect = dialect
        self._pending: List[str] = []
        #: 写 `chunks` / `documents` 时的回调（D91 让检索索引失效）。由 Store 在 connect 时挂上。
        self.on_write: Optional[Any] = None

    # ---- 方言翻译
    def _translate(self, sql: str) -> str:
        if self.dialect != "mysql":
            return sql
        text = sql.replace("INSERT OR REPLACE INTO", "REPLACE INTO")
        text = text.replace("INSERT OR IGNORE INTO", "INSERT IGNORE INTO")
        text = text.replace("?", "%s")
        return text

    def execute(self, sql: str, params: Any = None) -> Any:
        statement = self._translate(sql)
        if self.on_write is not None and _INDEX_WRITE_RE.search(statement):
            self.on_write()
        index_sql = statement.strip().upper().startswith("CREATE INDEX IF NOT EXISTS")
        if self.dialect == "mysql" and index_sql:
            statement = statement.replace("IF NOT EXISTS", "", 1)
            try:
                return self.raw.cursor().execute(statement, params)
            except Exception as exc:  # noqa: BLE001  1061 = 索引已存在
                if "1061" in str(exc) or "Duplicate key name" in str(exc):
                    return None
                raise
        cursor = self.raw.cursor()
        cursor.execute(statement, params) if params is not None else cursor.execute(statement)
        return cursor

    def executemany(self, sql: str, seq: Any) -> Any:
        statement = self._translate(sql)
        if self.on_write is not None and _INDEX_WRITE_RE.search(statement):
            self.on_write()
        cursor = self.raw.cursor()
        cursor.executemany(statement, list(seq))
        return cursor

    def executescript(self, script: str) -> None:
        if self.dialect != "mysql":
            self.raw.executescript(script)
            return
        for statement in [part.strip() for part in script.split(";")]:
            if statement:
                self.execute(statement)

    def commit(self) -> None:
        self.raw.commit()

    def close(self) -> None:
        try:
            self.raw.close()
        except Exception:  # noqa: BLE001
            pass

    def __enter__(self) -> "SqlConnection":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is None:
            self.raw.commit()
        else:
            try:
                self.raw.rollback()
            except Exception:  # noqa: BLE001
                pass


class Store:
    """产品数据面。线程内复用连接，跨线程各用各的（FastAPI 线程池）。"""

    def __init__(self, path: Optional[Path] = None, backend: str = "sqlite",
                 mysql: Optional[Dict[str, Any]] = None):
        self.backend = (backend or "sqlite").lower()
        self.mysql = mysql or {}
        self.path = Path(path or DEFAULT_DB)
        if self.backend == "sqlite":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        # ---- 检索索引缓存（ADR-D91）：键为数据集组合，版本为 (写计数, PRAGMA data_version)
        self._chunk_epoch = 0
        self._index_cache: Dict[tuple, "RetrievalIndex"] = {}
        self._index_lock = threading.Lock()
        #: 构建锁：缓存未命中时**串行**建索引。没有它，写库清缓存后的 N 个并发
        #: 会各自 vectors()+_build_index() 一份完整矩阵（10 万片约 800 MB/份），
        #: 32 并发就是 25 GB —— 那是 OOM，不是「慢一点」。
        self._build_lock = threading.Lock()
        #: 超过这么多片就不建索引：10 万片约 0.8 GB，宁可慢也不能把内存吃穿。
        #: **必须兜底**：现场把这个键写成非数字，`int()` 会在 `Store()` 构造时抛错，
        #: 结果是服务直接起不来——而它只是个性能开关，不该有这种权力。
        try:
            self.index_max_chunks = int(str(os.environ.get("RETRIEVAL_INDEX_MAX_CHUNKS", "200000")).strip() or "200000")
        except (TypeError, ValueError):
            print("[retrieval] RETRIEVAL_INDEX_MAX_CHUNKS 不是整数，按默认 200000 处理")
            self.index_max_chunks = 200000
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            conn.commit()

    #: 后加的列（旧库升级用）：CREATE TABLE IF NOT EXISTS 不会补列，必须显式 ALTER
    ADDED_COLUMNS = {
        "documents": [("enabled", "INTEGER DEFAULT 1")],
        # 条款级切片（docs/19 三期）：条款号、标题路径、资料编号 + 版本号随片固化
        "chunks": [("clause_no", "VARCHAR(64) DEFAULT ''"),
                   ("title_path", "VARCHAR(500) DEFAULT ''"),
                   ("doc_no", "VARCHAR(128) DEFAULT ''"),
                   ("version", "VARCHAR(32) DEFAULT ''"),
                   ("part_index", "INTEGER DEFAULT 1"),
                   ("part_total", "INTEGER DEFAULT 1"),
                   ("slice_meta", "LONGTEXT")],
        "graph_nodes": [("category", "VARCHAR(32) DEFAULT '术语'"),
                        ("community", "VARCHAR(8) DEFAULT ''")],
        # 双端分离（ADR-D78）：旧库补三列，旧应用一律视为「已发布、不限角色」，行为不变
        "workflows": [("status", "VARCHAR(16) DEFAULT 'published'"),
                      ("roles", "VARCHAR(500) DEFAULT ''"),
                      ("config", "LONGTEXT")],
        "messages": [
            ("us_satisfaction", "INTEGER"), ("us_usefulness", "INTEGER"), ("us_experience", "INTEGER"),
            ("obj_fa", "INTEGER"), ("obj_kc", "INTEGER"), ("obj_re", "INTEGER"), ("obj_cl", "INTEGER"),
            ("obj_source", "VARCHAR(16) DEFAULT ''"), ("obj_reason", "VARCHAR(2000) DEFAULT ''"),
            ("no_hit", "INTEGER DEFAULT 0"), ("gap_json", "LONGTEXT"),
            ("review_by", "VARCHAR(64) DEFAULT ''"), ("review_at", "VARCHAR(32) DEFAULT ''"),
            ("review_note", "VARCHAR(1000) DEFAULT ''"),
            ("chain", "VARCHAR(8) DEFAULT ''"), ("routed_by", "VARCHAR(16) DEFAULT ''"),
            ("rule_items", "INTEGER DEFAULT 0"), ("route_reason", "VARCHAR(200) DEFAULT ''"),
            # 记忆回显（docs/21 P0）：旧库补列，历史消息一律读成空数组，行为不变
            ("memories", "LONGTEXT"),
        ],
        "gaps": [("blame", "VARCHAR(16) DEFAULT '文档'"),
                 ("occurrences", "INTEGER DEFAULT 1"),
                 ("last_question", "LONGTEXT")],
        # 四层分管（ADR-D72）：旧库两范围的记忆一律补成「无归属」，注入时按
        # dataset_id 为空回退按 project 名匹配，迁移不丢行
        "memories": [("owner_id", "VARCHAR(64) DEFAULT ''"),
                     ("dataset_id", "VARCHAR(64) DEFAULT ''"),
                     ("content_hash", "VARCHAR(64) DEFAULT ''"),
                     ("status", "VARCHAR(16) DEFAULT 'active'"),
                     ("deleted", "INTEGER DEFAULT 0"),
                     ("expires_at", "VARCHAR(32) DEFAULT ''")],
    }

    def _columns(self, conn: SqlConnection, table: str) -> set:
        """取表的列名（两种后端统一）。"""
        if conn.dialect == "mysql":
            rows = conn.execute(
                "SELECT COLUMN_NAME AS name FROM information_schema.columns"
                " WHERE table_schema = DATABASE() AND table_name = %s", (table,)).fetchall()
        else:
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {row["name"] for row in rows}

    def _migrate(self, conn: SqlConnection) -> None:
        """就地升级旧库：缺失的列自动补上（数据不丢，重启即生效）。"""
        for table, columns in self.ADDED_COLUMNS.items():
            existing = self._columns(conn, table)
            if not existing:
                continue
            for name, ddl in columns:
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
        # 四层分管的索引（ADR-D72）必须在**补列之后**建：旧库 memories 没有 owner_id 时，
        # 把它写进 SCHEMA 会让服务在升级那一刻直接起不来（sqlite3.OperationalError）。
        for statement in (
            "CREATE INDEX IF NOT EXISTS idx_memories_owner ON memories(scope, owner_id, enabled, deleted)",
            "CREATE INDEX IF NOT EXISTS idx_memories_dataset ON memories(scope, dataset_id, enabled, deleted)",
        ):
            try:
                conn.execute(statement)
            except Exception as exc:  # noqa: BLE001  MySQL 的 IF NOT EXISTS 兼容由 SqlConnection 处理
                print(f"[migrate] 建记忆索引失败（可忽略，仅影响注入性能）：{exc}")
        self._migrate_providers(conn)

    def _migrate_providers(self, conn: SqlConnection) -> None:
        """providers 独立化：旧库以 role 为记录维度，升级为「提供商记录 + 角色绑定」。

        每个旧角色各绑定到它原来的那条记录（与旧 resolve 取首条的行为一致），
        角色级参数（max_tokens/dim）随 extra 一起搬到绑定上，随后清空 role 列。
        """
        if "role" not in self._columns(conn, "providers"):
            return
        rows = conn.execute(
            "SELECT id, role, extra FROM providers WHERE role IS NOT NULL AND role <> ''"
        ).fetchall()
        if not rows:
            return
        for row in rows:
            if conn.execute("SELECT role FROM model_roles WHERE role = ?", (row["role"],)).fetchone():
                continue
            conn.execute(
                "INSERT INTO model_roles (role, provider_id, extra, updated_at) VALUES (?,?,?,?)",
                (row["role"], row["id"], row["extra"] or "{}", now()),
            )
        conn.execute("UPDATE providers SET role = '' WHERE role IS NOT NULL AND role <> ''")

    def connect(self) -> SqlConnection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            if self.backend == "mysql":
                import pymysql
                import pymysql.cursors
                raw = pymysql.connect(
                    host=self.mysql.get("host", "127.0.0.1"),
                    port=int(self.mysql.get("port", 3306)),
                    user=self.mysql.get("user", "root"),
                    password=self.mysql.get("password", ""),
                    database=self.mysql.get("database", "equipment_governance"),
                    charset="utf8mb4",
                    cursorclass=pymysql.cursors.DictCursor,
                    autocommit=False,
                    connect_timeout=15,
                )
                conn = SqlConnection(raw, "mysql")
            else:
                raw = sqlite3.connect(self.path, timeout=30)
                raw.row_factory = sqlite3.Row
                raw.execute("PRAGMA journal_mode=WAL")
                conn = SqlConnection(raw, "sqlite")
            # 写 chunks/documents 一律让检索索引失效（D91）：靠 SQL 文本自动识别，
            # 不靠各处手工调用——漏一处就是「新资料搜不到」。
            conn.on_write = self._invalidate_index
            self._local.conn = conn
        return conn

    def close(self) -> None:
        """关闭**当前线程**的连接。服务进程不需要（连接随进程走），
        主要是自检/临时库：Windows 上连接不关，临时目录删不掉（WinError 32）。"""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            self._local.conn = None

    def describe(self) -> Dict[str, Any]:
        """数据面自述（页面/自检展示用）。"""
        if self.backend == "mysql":
            return {"backend": "mysql",
                    "target": f"{self.mysql.get('host')}:{self.mysql.get('port')}/{self.mysql.get('database')}",
                    "user": self.mysql.get("user")}
        return {"backend": "sqlite", "target": str(self.path)}

    # ------------------------------------------------------------ 数据集
    def create_dataset(self, name: str, description: str = "", chunk_method: str = "naive",
                       parser_config: Optional[Dict[str, Any]] = None,
                       embedding_model: str = "") -> Dict[str, Any]:
        dataset_id = new_id("ds")
        stamp = now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO datasets (id,name,description,chunk_method,parser_config,embedding_model,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (dataset_id, name, description, chunk_method, json.dumps(parser_config or {}, ensure_ascii=False),
                 embedding_model, stamp, stamp),
            )
            conn.commit()
        return self.get_dataset(dataset_id) or {}

    def get_dataset(self, dataset_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
        return self._dataset_row(row) if row else None

    def list_datasets(self, name: str = "") -> List[Dict[str, Any]]:
        sql = "SELECT * FROM datasets"
        params: List[Any] = []
        if name:
            sql += " WHERE name LIKE ?"
            params.append(f"%{name}%")
        sql += _desc_recent("created_at")
        return [self._dataset_row(row) for row in self.connect().execute(sql, params).fetchall()]

    def _dataset_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["parser_config"] = json.loads(item.get("parser_config") or "{}")
        counts = self.connect().execute(
            "SELECT (SELECT COUNT(*) FROM documents WHERE dataset_id = ?) AS document_count,"
            " (SELECT COUNT(*) FROM chunks WHERE dataset_id = ? AND available = 1) AS chunk_count",
            (row["id"], row["id"]),
        ).fetchone()
        item["document_count"] = int(counts["document_count"] or 0)
        item["chunk_count"] = int(counts["chunk_count"] or 0)
        return item

    def update_dataset(self, dataset_id: str, patch: Dict[str, Any]) -> bool:
        fields: List[str] = []
        values: List[Any] = []
        for key in ("name", "description", "chunk_method", "embedding_model"):
            if key in patch:
                fields.append(f"{key} = ?")
                values.append(patch[key])
        if "parser_config" in patch:
            fields.append("parser_config = ?")
            values.append(json.dumps(patch["parser_config"], ensure_ascii=False))
        if not fields:
            return False
        fields.append("updated_at = ?")
        values.extend([now(), dataset_id])
        with self.connect() as conn:
            conn.execute(f"UPDATE datasets SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()
        return True

    def delete_datasets(self, ids: Iterable[str]) -> int:
        ids = list(ids)
        with self.connect() as conn:
            for dataset_id in ids:
                # 缺陷来源（覆盖缺口 gaps / 人工标注 anno_items）随库删除，
                # 并清掉它们的整改处置记录（defect_states 仅按 defect_id 关联，必要时先取 id）
                defect_ids = [r[0] for r in conn.execute(
                    "SELECT id FROM gaps WHERE dataset_id = ?", (dataset_id,)).fetchall()]
                defect_ids += [r[0] for r in conn.execute(
                    "SELECT id FROM anno_items WHERE dataset_id = ?", (dataset_id,)).fetchall()]
                for defect_id in defect_ids:
                    conn.execute("DELETE FROM defect_states WHERE defect_id = ?", (defect_id,))
                conn.execute("DELETE FROM gaps WHERE dataset_id = ?", (dataset_id,))
                # 探针是「为这份资料设计的题」（ADR-D87），资料没了题就该跟着走——
                # 留着不但白占条目，还会让探针总览的母题数与实际可测条款对不上。
                conn.execute("DELETE FROM probe_items WHERE dataset_id = ?", (dataset_id,))
                conn.execute("DELETE FROM chunks WHERE dataset_id = ?", (dataset_id,))
                conn.execute("DELETE FROM documents WHERE dataset_id = ?", (dataset_id,))
                conn.execute("DELETE FROM graph_nodes WHERE dataset_id = ?", (dataset_id,))
                conn.execute("DELETE FROM graph_edges WHERE dataset_id = ?", (dataset_id,))
                conn.execute("DELETE FROM anno_items WHERE dataset_id = ?", (dataset_id,))
                conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
            conn.commit()
        return len(ids)

    # ------------------------------------------------------------ 文档
    def add_document(self, dataset_id: str, name: str, stored_path: str, size: int) -> Dict[str, Any]:
        doc_id = new_id("doc")
        stamp = now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO documents (id,dataset_id,name,stored_path,size,status,progress,message,created_at,updated_at)"
                " VALUES (?,?,?,?,?,'UNSTART',0,'',?,?)",
                (doc_id, dataset_id, name, stored_path, size, stamp, stamp),
            )
            conn.commit()
        return self.get_document(doc_id) or {}

    def get_document(self, document_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        return self._document_row(row) if row else None

    def list_documents(self, dataset_id: str, keywords: str = "") -> List[Dict[str, Any]]:
        sql = "SELECT * FROM documents WHERE dataset_id = ?"
        params: List[Any] = [dataset_id]
        if keywords:
            sql += " AND name LIKE ?"
            params.append(f"%{keywords}%")
        sql += _desc_recent("created_at")
        return [self._document_row(row) for row in self.connect().execute(sql, params).fetchall()]

    def _document_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["meta_fields"] = json.loads(item.get("meta") or "{}")
        dataset = self.get_dataset(item["dataset_id"]) or {}
        item["chunk_method"] = dataset.get("chunk_method", "naive")
        item["meta"] = item["meta_fields"]
        # 密级提升到顶层（docs/16 D71）：文档列表/详情直接可读，不必知道它在 meta 里；
        # 空值表示尚未定级，由调用方按「内部」兜底（secret.doc_level）。
        item["secret_level"] = item["meta_fields"].get("secret_level") or ""
        item["secret_source"] = item["meta_fields"].get("secret_source") or ""
        return item

    def update_document(self, document_id: str, patch: Dict[str, Any]) -> bool:
        fields: List[str] = []
        values: List[Any] = []
        for key in ("name", "status", "progress", "message", "chunk_count", "stored_path"):
            if key in patch:
                fields.append(f"{key} = ?")
                values.append(patch[key])
        if "enabled" in patch:
            fields.append("enabled = ?")
            values.append(1 if patch["enabled"] else 0)
        if "meta_fields" in patch:
            fields.append("meta = ?")
            values.append(json.dumps(patch["meta_fields"], ensure_ascii=False))
        if not fields:
            return False
        fields.append("updated_at = ?")
        values.extend([now(), document_id])
        with self.connect() as conn:
            conn.execute(f"UPDATE documents SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()
        return True

    def delete_documents(self, ids: Iterable[str]) -> int:
        ids = list(ids)
        with self.connect() as conn:
            for document_id in ids:
                conn.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
                # 同上：资料的探针随资料删，别留孤儿条目在总览里
                conn.execute("DELETE FROM probe_items WHERE document_id = ?", (document_id,))
                conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            conn.commit()
        return len(ids)

    # ------------------------------------------------------------ 切片与向量
    def replace_chunks(self, dataset_id: str, document_id: str, chunks: List[Dict[str, Any]]) -> int:
        with self.connect() as conn:
            conn.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
            stamp = now()
            for seq, chunk in enumerate(chunks):
                vector = chunk.get("embedding")
                blob = np.asarray(vector, dtype=np.float32).tobytes() if vector else None
                conn.execute(
                    "INSERT INTO chunks (id,dataset_id,document_id,seq,content,tokens,keywords,embedding,dim,"
                    "available,clause_no,title_path,doc_no,version,part_index,part_total,slice_meta,created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?)",
                    (chunk.get("id") or new_id("ck"), dataset_id, document_id, seq, chunk["content"],
                     chunk.get("tokens") or "", json.dumps(chunk.get("keywords") or [], ensure_ascii=False),
                     blob, len(vector) if vector else 0,
                     chunk.get("clause_no") or "", (chunk.get("title_path") or "")[:500],
                     chunk.get("doc_no") or "", chunk.get("version") or "",
                     int(chunk.get("part_index") or 1), int(chunk.get("part_total") or 1),
                     json.dumps(chunk.get("slice_meta") or {}, ensure_ascii=False), stamp),
                )
            conn.execute("UPDATE documents SET chunk_count = ?, updated_at = ? WHERE id = ?",
                          (len(chunks), stamp, document_id))
            conn.commit()
        return len(chunks)

    # ------------------------------------------------------------ 预处理文档与分片批次
    def save_preprocess_doc(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """落一份预处理文档（原件 → 块序列的产物）。同 doc_id 幂等覆盖。"""
        stamp = payload.get("created_at") or now()
        with self.connect() as conn:
            conn.execute("DELETE FROM preprocess_docs WHERE id = ?", (payload["id"],))
            conn.execute(
                "INSERT INTO preprocess_docs (id,dataset_id,document_id,name,suffix,blocks,outline,meta,"
                "source_hash,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (payload["id"], payload.get("dataset_id", ""), payload.get("document_id", ""),
                 payload.get("name", ""), payload.get("suffix", ""),
                 json.dumps(payload.get("blocks") or [], ensure_ascii=False),
                 json.dumps(payload.get("outline") or [], ensure_ascii=False),
                 json.dumps(payload.get("meta") or {}, ensure_ascii=False),
                 payload.get("source_hash", ""), stamp),
            )
            conn.commit()
        return self.get_preprocess_doc(payload["id"]) or {}

    def get_preprocess_doc(self, doc_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM preprocess_docs WHERE id = ?", (doc_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        for key, empty in (("blocks", []), ("outline", []), ("meta", {})):
            try:
                item[key] = json.loads(item.get(key) or json.dumps(empty))
            except ValueError:
                item[key] = empty
        return item

    def list_preprocess_docs(self, document_id: str = "") -> List[Dict[str, Any]]:
        sql = "SELECT id,name,document_id,source_hash,created_at FROM preprocess_docs"
        params: List[Any] = []
        if document_id:
            sql += " WHERE document_id = ?"
            params.append(document_id)
        sql += " ORDER BY created_at DESC"
        return [dict(row) for row in self.connect().execute(sql, params).fetchall()]

    def save_chunk_batch(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """落一个分片批次（草稿状态）。"""
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO chunk_batches (id,dataset_id,document_id,doc_id,rule,status,chunk_count,"
                "meta,created_at,committed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (payload["id"], payload.get("dataset_id", ""), payload.get("document_id", ""),
                 payload.get("doc_id", ""), json.dumps(payload.get("rule") or {}, ensure_ascii=False),
                 payload.get("status", "draft"), int(payload.get("chunk_count") or 0),
                 json.dumps(payload.get("meta") or {}, ensure_ascii=False), now(),
                 payload.get("committed_at", "")),
            )
            conn.commit()
        return self.get_chunk_batch(payload["id"]) or {}

    def get_chunk_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM chunk_batches WHERE id = ?", (batch_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        for key in ("rule", "meta"):
            try:
                item[key] = json.loads(item.get(key) or "{}")
            except ValueError:
                item[key] = {}
        return item

    def commit_chunk_batch(self, batch_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("UPDATE chunk_batches SET status='committed', committed_at=? WHERE id=?",
                         (now(), batch_id))
            conn.commit()
        return True

    def list_chunk_batches(self, document_id: str = "", doc_id: str = "",
                           status: str = "") -> List[Dict[str, Any]]:
        """列批次。按 `document_id`（产品文档 id）或 `doc_id`（预处理文档 id）过滤。

        带出文档名（批次列表里要显示"这是哪份文档的哪一版"），列名带 b. 前缀避免歧义。
        """
        sql = ("SELECT b.*, d.name AS document_name FROM chunk_batches b"
               " LEFT JOIN documents d ON d.id = b.document_id")
        params: List[Any] = []
        clauses = []
        if document_id:
            clauses.append("b.document_id = ?")
            params.append(document_id)
        if doc_id:
            clauses.append("b.doc_id = ?")
            params.append(doc_id)
        if status:
            clauses.append("b.status = ?")
            params.append(status)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY b.created_at DESC"
        out = []
        for row in self.connect().execute(sql, params).fetchall():
            item = dict(row)
            for key in ("rule", "meta"):
                try:
                    item[key] = json.loads(item.get(key) or "{}")
                except ValueError:
                    item[key] = {}
            out.append(item)
        return out

    def list_chunks(self, dataset_id: str = "", document_id: str = "", keywords: str = "",
                    limit: int = 200, offset: int = 0) -> List[Dict[str, Any]]:
        sql = ("SELECT id,dataset_id,document_id,seq,content,tokens,keywords,available,clause_no,"
               "title_path,doc_no,version,part_index,part_total,created_at FROM chunks WHERE 1=1")
        params: List[Any] = []
        if dataset_id:
            sql += " AND dataset_id = ?"
            params.append(dataset_id)
        if document_id:
            sql += " AND document_id = ?"
            params.append(document_id)
        if keywords:
            sql += " AND content LIKE ?"
            params.append(f"%{keywords}%")
        sql += " ORDER BY seq LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        rows = self.connect().execute(sql, params).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["important_keywords"] = json.loads(item.pop("keywords") or "[]")
            item["available"] = bool(item["available"])
            item["citation"] = chunk_citation(item)
            out.append(item)
        return out

    def get_chunk(self, chunk_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM chunks WHERE id = ?", (chunk_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["important_keywords"] = json.loads(item.pop("keywords") or "[]")
        item["citation"] = chunk_citation(item)
        return item

    def add_chunk(self, dataset_id: str, document_id: str, content: str, embedding: Optional[List[float]],
                  keywords: Optional[List[str]] = None, tokens: str = "") -> Dict[str, Any]:
        chunk_id = new_id("ck")
        seq_row = self.connect().execute(
            "SELECT COALESCE(MAX(seq), -1) + 1 AS next FROM chunks WHERE document_id = ?", (document_id,)
        ).fetchone()
        blob = np.asarray(embedding, dtype=np.float32).tobytes() if embedding else None
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO chunks (id,dataset_id,document_id,seq,content,tokens,keywords,embedding,dim,available,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,1,?)",
                (chunk_id, dataset_id, document_id, int(seq_row["next"] or 0), content, tokens,
                 json.dumps(keywords or [], ensure_ascii=False), blob, len(embedding) if embedding else 0, now()),
            )
            conn.execute("UPDATE documents SET chunk_count = chunk_count + 1, updated_at = ? WHERE id = ?",
                          (now(), document_id))
            conn.commit()
        return self.get_chunk(chunk_id) or {}

    def update_chunk(self, chunk_id: str, patch: Dict[str, Any]) -> bool:
        fields: List[str] = []
        values: List[Any] = []
        if "content" in patch:
            fields.append("content = ?")
            values.append(patch["content"])
        if "available" in patch:
            fields.append("available = ?")
            values.append(1 if patch["available"] else 0)
        if "important_keywords" in patch:
            fields.append("keywords = ?")
            values.append(json.dumps(patch["important_keywords"], ensure_ascii=False))
        if "embedding" in patch and patch["embedding"] is not None:
            fields.append("embedding = ?")
            values.append(np.asarray(patch["embedding"], dtype=np.float32).tobytes())
            fields.append("dim = ?")
            values.append(len(patch["embedding"]))
        if not fields:
            return False
        values.append(chunk_id)
        with self.connect() as conn:
            conn.execute(f"UPDATE chunks SET {', '.join(fields)} WHERE id = ?", values)
            conn.commit()
        return True

    def delete_chunks(self, ids: Iterable[str]) -> int:
        ids = list(ids)
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT document_id, COUNT(*) AS n FROM chunks WHERE id IN ({placeholders}) GROUP BY document_id",
                ids,
            ).fetchall()
            for chunk_id in ids:
                conn.execute("DELETE FROM chunks WHERE id = ?", (chunk_id,))
            for row in rows:
                conn.execute(
                    "UPDATE documents SET chunk_count = MAX(chunk_count - ?, 0), updated_at = ? WHERE id = ?",
                    (int(row["n"]), now(), row["document_id"]),
                )
            conn.commit()
        return len(ids)

    def vectors(self, dataset_ids: List[str]) -> List[Dict[str, Any]]:
        """把指定数据集的可用切片连同向量载入内存（检索用）。

        **用游标迭代而不是 `fetchall()`**（D91）：10 万片时 `fetchall()` 会先把
        10 万个 `sqlite3.Row` 全量攥住（约 700 MB），再逐行转 dict 又一份，
        峰值双份直接吃穿内存（实测 MemoryError）。逐行取、转完即丢，峰值只剩一份。
        """
        if not dataset_ids:
            return []
        placeholders = ",".join("?" for _ in dataset_ids)
        cursor = self.connect().execute(
            f"SELECT c.id, c.dataset_id, c.document_id, c.content, c.tokens, c.keywords, c.embedding, c.dim,"
            f" c.clause_no, c.title_path, c.doc_no, c.version, c.part_index, c.part_total,"
            f" d.name AS doc_name, d.meta AS doc_meta FROM chunks c JOIN documents d ON d.id = c.document_id"
            f" WHERE c.dataset_id IN ({placeholders}) AND c.available = 1"
            f" AND d.enabled = 1 AND c.embedding IS NOT NULL",
            dataset_ids,
        )
        out = []
        for row in cursor:
            item = dict(row)
            item["vector"] = np.frombuffer(item.pop("embedding"), dtype=np.float32)
            item["meta"] = json.loads(item.pop("doc_meta") or "{}")
            item["keywords"] = json.loads(item.pop("keywords") or "[]")
            out.append(item)
        return out

    # ------------------------------------------------------------ 检索索引（ADR-D91）
    def _invalidate_index(self) -> None:
        """写 `chunks` / `documents` 后让检索索引失效。

        由 `SqlConnection.on_write` 在识别到写这两张表时调用，因此**新增的写入路径
        无需记得调它**；写计数变了，缓存版本自然对不上。
        """
        self._chunk_epoch += 1
        if self._index_cache:
            with self._index_lock:
                self._index_cache.clear()

    def _data_version(self) -> int:
        """跨连接改动的版本号：另一个进程（迁移脚本、另一个实例）写了库也要重建。

        `PRAGMA data_version` 是 O(1)；SQLite 在**检测到其他连接提交**时递增，
        本连接自己的写不会让它变——那部分由 `_chunk_epoch` 覆盖。
        """
        if self.backend != "sqlite":
            return 0
        try:
            row = self.connect().execute("PRAGMA data_version").fetchone()
            return int(row[0] if row else 0)
        except Exception:  # noqa: BLE001  取不到就当作一直在变（宁可重建）
            return -1

    def count_vectors(self, dataset_ids: List[str]) -> int:
        """可用切片数（与 `vectors()` 的 WHERE 同口径），用于判断该不该建索引。"""
        if not dataset_ids:
            return 0
        placeholders = ",".join("?" for _ in dataset_ids)
        row = self.connect().execute(
            f"SELECT COUNT(*) AS n FROM chunks c JOIN documents d ON d.id = c.document_id"
            f" WHERE c.dataset_id IN ({placeholders}) AND c.available = 1"
            f" AND d.enabled = 1 AND c.embedding IS NOT NULL", dataset_ids).fetchone()
        return int(row["n"] if row else 0)

    def retrieval_index(self, dataset_ids: List[str]) -> Optional["RetrievalIndex"]:
        """取检索索引：命中缓存直接返回，否则重建。

        返回 **None** 表示「这次不该建索引」（切片数超过 `index_max_chunks`），
        调用方退回逐题路径——宁可慢，也不把内存吃穿。

        缓存键是**数据集组合**（排序后），所以「同样的几个库」共享一份索引；
        多库组合最多留 4 份，避免长期运行后按组合数无限增长。
        """
        if not dataset_ids:
            return None
        key = tuple(sorted(set(dataset_ids)))
        version = (self._chunk_epoch, self._data_version())
        cached = self._index_cache.get(key)
        if cached is not None and cached.version == version:
            return cached
        # 构建必须串行：等锁期间别的线程可能已经建好，所以进锁后**再查一次缓存**。
        # 超时兜底：排队超过 30 秒说明构建异常（或片数远超预期），本次直接走逐题路径——
        # 返回 None 的语义就是「这次不建」，调用方会退回原路径，不会阻塞请求。
        if not self._build_lock.acquire(timeout=30):
            print("[retrieval] 建索引排队超 30 秒，本次走逐题路径")
            return None
        try:
            cached = self._index_cache.get(key)
            if cached is not None and cached.version == version:
                return cached
            if self.index_max_chunks and self.count_vectors(list(key)) > self.index_max_chunks:
                with self._index_lock:
                    self._index_cache.pop(key, None)
                return None
            rows = self.vectors(list(key))
            if not rows:
                return None
            index = self._build_index(rows, version, list(key))
            with self._index_lock:
                while len(self._index_cache) >= 4:
                    self._index_cache.pop(next(iter(self._index_cache)))
                self._index_cache[key] = index
            return index
        finally:
            self._build_lock.release()

    def _build_index(self, rows: List[Dict[str, Any]], version: tuple,
                     dataset_ids: List[str]) -> "RetrievalIndex":
        """从 `vectors()` 的行构建索引。

        单循环完成「填矩阵 + 切词 + 记密级 + 丢向量」：预分配后逐行写，比
        `np.vstack([row["vector"] ...])` 少一次整块拷贝（10 万片就是 410 MB）。
        """
        matrix = np.empty((len(rows), int(rows[0]["vector"].shape[0])), dtype=np.float32)
        vocab: Dict[str, str] = {}        # 局部词表去重：10 万片约 1500 万次出现，只留唯一词
        token_sets: List[frozenset] = []
        levels = np.empty(len(rows), dtype=np.int16)
        for position, row in enumerate(rows):
            matrix[position] = row["vector"]
            text = row.get("tokens") or row.get("content") or ""
            token_sets.append(frozenset(vocab.setdefault(word, word) for word in terms(text)))
            levels[position] = RANK[row_level(row)]
            row.pop("vector", None)       # 矩阵已经有了，行里再留一份等于内存翻倍
        normalize_matrix(matrix)          # 余弦从此退化为点积，省掉每题重算范数
        return RetrievalIndex(rows, matrix, token_sets, levels, version, dataset_ids)

    # ------------------------------------------------------------ 图谱
    def replace_graph(self, dataset_id: str, nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM graph_nodes WHERE dataset_id = ?", (dataset_id,))
            conn.execute("DELETE FROM graph_edges WHERE dataset_id = ?", (dataset_id,))
            conn.executemany(
                "INSERT OR REPLACE INTO graph_nodes (dataset_id,id,name,weight,category,community)"
                " VALUES (?,?,?,?,?,?)",
                [(dataset_id, n["id"], n["name"], float(n.get("weight") or 0),
                  n.get("category") or "术语", n.get("community") or "") for n in nodes],
            )
            conn.executemany(
                "INSERT OR REPLACE INTO graph_edges (dataset_id,source,target,relation,weight) VALUES (?,?,?,?,?)",
                [(dataset_id, e["source"], e["target"], e.get("relation") or "共现", float(e.get("weight") or 0))
                 for e in edges],
            )
            conn.commit()

    def graph_counts(self, dataset_id: str) -> Dict[str, int]:
        """图谱规模（不带 LIMIT）。

        界面上的"实体/关系"数字必须走这里：get_graph 为了安全带了 LIMIT 256/128，
        拿它的数组长度当规模会少报（实测治理台显示"关系 128"、图谱页显示"关系 280"）。
        """
        conn = self.connect()
        nodes = conn.execute("SELECT COUNT(*) AS n FROM graph_nodes WHERE dataset_id = ?",
                             (dataset_id,)).fetchone()
        edges = conn.execute("SELECT COUNT(*) AS n FROM graph_edges WHERE dataset_id = ?",
                             (dataset_id,)).fetchone()
        return {"nodes": int(nodes["n"] if nodes else 0), "edges": int(edges["n"] if edges else 0)}

    def get_graph(self, dataset_id: str) -> Dict[str, Any]:
        nodes = [dict(r) for r in self.connect().execute(
            "SELECT id,name,weight,category,community FROM graph_nodes WHERE dataset_id = ?"
            " ORDER BY weight DESC LIMIT 256",
            (dataset_id,)).fetchall()]
        edges = [dict(r) for r in self.connect().execute(
            "SELECT source,target,relation,weight FROM graph_edges WHERE dataset_id = ? ORDER BY weight DESC LIMIT 128",
            (dataset_id,)).fetchall()]
        return {"nodes": nodes, "edges": edges}

    # ------------------------------------------------------------ 标注
    def create_anno_task(self, name: str, dataset_id: str, note: str, created_by: str) -> Dict[str, Any]:
        task_id = new_id("at")
        with self.connect() as conn:
            conn.execute("INSERT INTO anno_tasks (id,name,dataset_id,note,created_by,created_at) VALUES (?,?,?,?,?,?)",
                         (task_id, name, dataset_id, note, created_by, now()))
            conn.commit()
        return self.get_anno_task(task_id) or {}

    def get_anno_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM anno_tasks WHERE id = ?", (task_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item.update(self.anno_progress(task_id))
        return item

    def list_anno_tasks(self) -> List[Dict[str, Any]]:
        rows = self.connect().execute("SELECT * FROM anno_tasks" + _desc_recent("created_at")).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item.update(self.anno_progress(row["id"]))
            out.append(item)
        return out

    def anno_progress(self, task_id: str) -> Dict[str, Any]:
        row = self.connect().execute(
            "SELECT COUNT(*) AS total, SUM(status = 'done') AS done, SUM(status = 'pending') AS pending,"
            " SUM(status = 'skipped') AS skipped FROM anno_items WHERE task_id = ?", (task_id,)).fetchone()
        total = int(row["total"] or 0)
        done = int(row["done"] or 0)
        return {"total": total, "done": done, "pending": int(row["pending"] or 0),
                "skipped": int(row["skipped"] or 0), "progress": (done / total) if total else 0.0}

    def seed_anno_items(self, task_id: str, dataset_id: str, limit: int = 20) -> int:
        existing = {r["chunk_id"] for r in self.connect().execute(
            "SELECT chunk_id FROM anno_items WHERE task_id = ?", (task_id,)).fetchall()}
        rows = self.connect().execute(
            "SELECT c.id, c.document_id, c.content, d.name AS doc_name FROM chunks c"
            " JOIN documents d ON d.id = c.document_id WHERE c.dataset_id = ? AND c.available = 1"
            " ORDER BY c.document_id, c.seq LIMIT ?", (dataset_id, max(1, limit * 4))).fetchall()
        added = 0
        with self.connect() as conn:
            for row in rows:
                if added >= limit:
                    break
                if row["id"] in existing:
                    continue
                conn.execute(
                    "INSERT INTO anno_items (id,task_id,chunk_id,document_id,doc_name,dataset_id,content)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (new_id("ai"), task_id, row["id"], row["document_id"], row["doc_name"], dataset_id,
                     row["content"]),
                )
                added += 1
            conn.commit()
        return added

    def list_anno_items(self, task_id: str, status: str = "", limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
        # 关联 documents 取 meta，补齐前端契约字段（ref_type/ref_id/doc_id/doc_no/version）
        sql = ("SELECT a.*, d.meta AS doc_meta FROM anno_items a"
               " LEFT JOIN documents d ON d.id = a.document_id WHERE a.task_id = ?")
        params: List[Any] = [task_id]
        if status:
            sql += " AND a.status = ?"
            params.append(status)
        # rowid 是 SQLite 专有列，MySQL 没有；改用稳定主键排序（两种后端通用）
        sql += " ORDER BY a.doc_name, a.id LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        out = []
        for row in self.connect().execute(sql, params).fetchall():
            item = dict(row)
            meta = json.loads(item.pop("doc_meta") or "{}")
            item["labels"] = json.loads(item.get("labels") or "{}")
            item["ref_type"] = "chunk"
            item["ref_id"] = item.get("chunk_id") or ""
            item["doc_id"] = item.get("document_id") or ""
            item["doc_no"] = meta.get("doc_no") or ""
            item["version"] = meta.get("version") or ""
            out.append(item)
        return out

    def save_anno_item(self, item_id: str, status: str, labels: Dict[str, Any], comment: str,
                       annotator: str) -> bool:
        with self.connect() as conn:
            conn.execute(
                "UPDATE anno_items SET status = ?, labels = ?, comment = ?, annotator = ?, updated_at = ? WHERE id = ?",
                (status, json.dumps(labels, ensure_ascii=False), comment, annotator, now(), item_id),
            )
            conn.commit()
        return True

    def anno_stats(self, task_id: str) -> Dict[str, Any]:
        dims: Dict[str, int] = {}
        completeness: Dict[str, int] = {}
        compliance: Dict[str, int] = {}
        severity: Dict[str, int] = {}
        for row in self.connect().execute("SELECT labels FROM anno_items WHERE task_id = ?", (task_id,)).fetchall():
            labels = json.loads(row["labels"] or "{}")
            for code in labels.get("defect_dimensions") or []:
                dims[code] = dims.get(code, 0) + 1
            for key, sink in (("completeness", completeness), ("compliance", compliance), ("severity", severity)):
                value = labels.get(key)
                if value:
                    sink[value] = sink.get(value, 0) + 1
        return {"progress": self.anno_progress(task_id), "defect_dimensions": dims,
                "completeness": completeness, "compliance": compliance, "severity": severity}

    def anno_export_rows(self, task_id: str, only_done: bool = True) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM anno_items WHERE task_id = ?"
        if only_done:
            sql += " AND status = 'done'"
        out = []
        for row in self.connect().execute(sql, (task_id,)).fetchall():
            item = dict(row)
            item["labels"] = json.loads(item.get("labels") or "{}")
            out.append(item)
        return out

    def delete_anno_task(self, task_id: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM anno_items WHERE task_id = ?", (task_id,))
            conn.execute("DELETE FROM anno_tasks WHERE id = ?", (task_id,))
            conn.commit()

    # ------------------------------------------------------------ 工作流与运行
    @staticmethod
    def _workflow_item(row: Any) -> Dict[str, Any]:
        """统一解析应用行：DSL + 双端分离三列（status/roles/config）。

        roles 空 = 不限角色（历史数据缺列时也按不限处理，不能把老应用误判成「谁都不许用」）。
        """
        item = dict(row)
        item["dsl_parsed"] = json.loads(item.get("dsl") or "{}")
        raw_roles = item.get("roles") or ""
        if isinstance(raw_roles, str):
            try:
                parsed_roles = json.loads(raw_roles) if raw_roles.strip() else []
            except (TypeError, ValueError):
                parsed_roles = [part.strip() for part in raw_roles.split(",") if part.strip()]
        else:
            parsed_roles = list(raw_roles or [])
        item["roles"] = [str(role) for role in parsed_roles]
        raw_config = item.get("config") or "{}"
        if isinstance(raw_config, str):
            try:
                item["config"] = json.loads(raw_config) if raw_config.strip() else {}
            except (TypeError, ValueError):
                item["config"] = {}
        else:
            item["config"] = dict(raw_config or {})
        if not isinstance(item["config"], dict):
            item["config"] = {}
        item["status"] = (item.get("status") or "published").strip() or "published"
        return item

    def save_workflow(self, name: str, dsl: str, mode: str = "workflow", note: str = "",
                      workflow_id: str = "", status: Optional[str] = None,
                      roles: Optional[List[str]] = None, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """新建/更新应用。status/roles/config 为 None 时保持原值（新建时落草稿 + 不限角色）。"""
        stamp = now()
        with self.connect() as conn:
            if workflow_id:
                sets = ["name = ?", "dsl = ?", "mode = ?", "note = ?", "updated_at = ?"]
                params: List[Any] = [name, dsl, mode, note, stamp]
                if status is not None:
                    sets.append("status = ?")
                    params.append(status)
                if roles is not None:
                    sets.append("roles = ?")
                    params.append(json.dumps(roles, ensure_ascii=False))
                if config is not None:
                    sets.append("config = ?")
                    params.append(json.dumps(config, ensure_ascii=False))
                params.append(workflow_id)
                conn.execute(f"UPDATE workflows SET {', '.join(sets)} WHERE id = ?", tuple(params))
            else:
                workflow_id = new_id("wf")
                conn.execute(
                    "INSERT INTO workflows (id,name,mode,note,dsl,created_at,updated_at,status,roles,config)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (workflow_id, name, mode, note, dsl, stamp, stamp, status or "draft",
                     json.dumps(roles or [], ensure_ascii=False),
                     json.dumps(config or {}, ensure_ascii=False)),
                )
            conn.commit()
        return self.get_workflow(workflow_id) or {}

    def get_workflow(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
        if not row:
            return None
        return self._workflow_item(row)

    def list_workflows(self) -> List[Dict[str, Any]]:
        rows = self.connect().execute("SELECT * FROM workflows ORDER BY updated_at DESC").fetchall()
        return [self._workflow_item(row) for row in rows]

    def visible_workflows(self, role: str) -> List[Dict[str, Any]]:
        """用户端可见的应用：已发布 + 角色命中（roles 空 = 不限角色）。"""
        out = []
        for item in self.list_workflows():
            if item["status"] != "published":
                continue
            if item["roles"] and role not in item["roles"]:
                continue
            out.append(item)
        return out

    def set_workflow_status(self, workflow_id: str, status: str) -> Dict[str, Any]:
        with self.connect() as conn:
            conn.execute("UPDATE workflows SET status = ?, updated_at = ? WHERE id = ?",
                         (status, now(), workflow_id))
            conn.commit()
        return self.get_workflow(workflow_id) or {}

    def delete_workflow(self, workflow_id: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
            conn.execute("DELETE FROM runs WHERE workflow_id = ?", (workflow_id,))
            conn.commit()

    def add_run(self, workflow_id: str, status: str, inputs: Dict[str, Any], outputs: Dict[str, Any],
                events: List[Dict[str, Any]], error: str, elapsed_ms: int) -> Dict[str, Any]:
        run_id = new_id("run")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO runs (id,workflow_id,status,inputs,outputs,events,error,elapsed_ms,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (run_id, workflow_id, status, json.dumps(inputs, ensure_ascii=False),
                 json.dumps(outputs, ensure_ascii=False), json.dumps(events[-60:], ensure_ascii=False),
                 error, elapsed_ms, now()),
            )
            conn.commit()
        return {"id": run_id, "status": status, "outputs": outputs, "error": error, "elapsed_ms": elapsed_ms,
                "events": events[-60:]}

    def list_runs(self, workflow_id: str = "", limit: int = 20) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM runs"
        params: List[Any] = []
        if workflow_id:
            sql += " WHERE workflow_id = ?"
            params.append(workflow_id)
        sql += _desc_recent("created_at") + " LIMIT ?"
        params.append(limit)
        out = []
        for row in self.connect().execute(sql, params).fetchall():
            item = dict(row)
            for key in ("inputs", "outputs", "events"):
                try:
                    item[key] = json.loads(item[key] or "null")
                except ValueError:
                    item[key] = None
            out.append(item)
        return out

    # ------------------------------------------------------------ 模型提供商
    def upsert_provider(self, provider: str, name: str, base_url: str, api_key: str,
                        extra: Optional[Dict[str, Any]] = None, provider_id: str = "") -> Dict[str, Any]:
        """新建 / 更新一条模型提供商接入配置（不含角色）。"""
        stamp = now()
        with self.connect() as conn:
            if provider_id:
                current = conn.execute("SELECT api_key FROM providers WHERE id = ?", (provider_id,)).fetchone()
                # 前端加载时 api_key 一律留空，保存时若未重新填写则沿用旧密钥，避免误清空
                effective_key = api_key or (current["api_key"] if current else "") or ""
                conn.execute(
                    "UPDATE providers SET provider=?, name=?, base_url=?, api_key=?, extra=?, updated_at=? WHERE id=?",
                    (provider, name, base_url, effective_key, json.dumps(extra or {}, ensure_ascii=False), stamp, provider_id),
                )
            else:
                existing = conn.execute(
                    "SELECT id, api_key FROM providers WHERE provider = ? AND name = ?", (provider, name)
                ).fetchone()
                if existing:
                    provider_id = existing["id"]
                    effective_key = api_key or (existing["api_key"] or "")
                    conn.execute(
                        "UPDATE providers SET base_url=?, api_key=?, extra=?, updated_at=? WHERE id=?",
                        (base_url, effective_key, json.dumps(extra or {}, ensure_ascii=False), stamp, provider_id),
                    )
                else:
                    provider_id = new_id("pv")
                    conn.execute(
                        "INSERT INTO providers (id,role,provider,name,base_url,api_key,extra,enabled,created_at,updated_at)"
                        " VALUES (?,?,?,?,?,?,?,1,?,?)",
                        (provider_id, "", provider, name, base_url, api_key,
                         json.dumps(extra or {}, ensure_ascii=False), stamp, stamp),
                    )
            conn.commit()
        return self.get_provider(provider_id) or {}

    def get_provider(self, provider_id: str) -> Optional[Dict[str, Any]]:
        if not provider_id:
            return None
        row = self.connect().execute("SELECT * FROM providers WHERE id = ?", (provider_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["extra"] = json.loads(item.get("extra") or "{}")
        return item

    def list_providers(self) -> List[Dict[str, Any]]:
        out = []
        for row in self.connect().execute("SELECT * FROM providers ORDER BY provider, name").fetchall():
            item = dict(row)
            item["extra"] = json.loads(item.get("extra") or "{}")
            out.append(item)
        return out

    def delete_provider(self, provider_id: str) -> None:
        """删除接入配置，并解除引用它的角色绑定（角色回到配置文件默认值）。"""
        with self.connect() as conn:
            conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
            conn.execute("UPDATE model_roles SET provider_id = '', updated_at = ? WHERE provider_id = ?",
                         (now(), provider_id))
            conn.commit()

    # ------------------------------------------------------------ 模型角色绑定
    def get_role_binding(self, role: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM model_roles WHERE role = ?", (role,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["extra"] = json.loads(item.get("extra") or "{}")
        return item

    def list_role_bindings(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for row in self.connect().execute("SELECT * FROM model_roles ORDER BY role").fetchall():
            item = dict(row)
            item["extra"] = json.loads(item.get("extra") or "{}")
            out[item["role"]] = item
        return out

    def set_role_binding(self, role: str, provider_id: str,
                         extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """把角色绑定到某条提供商记录；extra 存角色级参数（max_tokens / dim）。"""
        stamp = now()
        payload = json.dumps(extra or {}, ensure_ascii=False)
        with self.connect() as conn:
            if conn.execute("SELECT role FROM model_roles WHERE role = ?", (role,)).fetchone():
                conn.execute("UPDATE model_roles SET provider_id=?, extra=?, updated_at=? WHERE role=?",
                             (provider_id, payload, stamp, role))
            else:
                conn.execute("INSERT INTO model_roles (role, provider_id, extra, updated_at) VALUES (?,?,?,?)",
                             (role, provider_id, payload, stamp))
            conn.commit()
        return self.get_role_binding(role) or {}

    # ------------------------------------------------------------ 会话与消息
    def ensure_conversation(self, conversation_id: str, user: str, question: str) -> str:
        stamp = now()
        with self.connect() as conn:
            row = conn.execute("SELECT id FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if row:
                conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (stamp, conversation_id))
            else:
                conn.execute(
                    "INSERT INTO conversations (id,name,user,created_at,updated_at) VALUES (?,?,?,?,?)",
                    (conversation_id, (question or "新会话")[:40], user, stamp, stamp))
            conn.commit()
        return conversation_id

    def get_conversation(self, conversation_id: str) -> Optional[Dict[str, Any]]:
        """取会话（含归属 `user`）。归属校验必须走它——直接按 id 读消息等于没有访问控制。"""
        if not str(conversation_id or "").strip():
            return None
        row = self.connect().execute(
            "SELECT * FROM conversations WHERE id = ?", (str(conversation_id).strip(),)).fetchone()
        return dict(row) if row else None

    def list_conversations(self, user: str = "", limit: int = 30) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM conversations"
        params: List[Any] = []
        if user:
            sql += " WHERE user = ?"
            params.append(user)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(limit)
        out = []
        for row in self.connect().execute(sql, params).fetchall():
            item = dict(row)
            count = self.connect().execute(
                "SELECT COUNT(*) AS n FROM messages WHERE conversation_id = ?", (row["id"],)).fetchone()
            item["message_count"] = int(count["n"] or 0)
            out.append(item)
        return out

    def add_message(self, conversation_id: str, role: str, content: str,
                    resources: Optional[List[Dict[str, Any]]] = None, message_id: str = "",
                    chain: str = "", routed_by: str = "", rule_items: int = 0,
                    route_reason: str = "",
                    memories: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        message_id = message_id or new_id("msg")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO messages (id,conversation_id,role,content,resources,created_at,"
                " chain,routed_by,rule_items,route_reason,memories) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (message_id, conversation_id, role, content, json.dumps(resources or [], ensure_ascii=False),
                 now(), chain, routed_by, int(rule_items or 0), (route_reason or "")[:200],
                 json.dumps(memories or [], ensure_ascii=False) if memories else "[]"),
            )
            conn.commit()
        return {"id": message_id}

    def list_messages(self, conversation_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.connect().execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at LIMIT ?",
            (conversation_id, limit)).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["resources"] = json.loads(item.get("resources") or "[]")
            # 记忆回显：历史消息没有这一列时读成空数组，前端不用判两套
            try:
                item["memories"] = json.loads(item.get("memories") or "[]")
            except (TypeError, json.JSONDecodeError):
                item["memories"] = []
            # 组装成前端直接可用的 route（历史会话与实时流标注一致）
            item["route"] = {"chain": item.get("chain") or "", "routed_by": item.get("routed_by") or "",
                             "rule_items": int(item.get("rule_items") or 0),
                             "reason": item.get("route_reason") or ""}
            out.append(item)
        return out

    # ------------------------------------------------------------ 评价（3 主观 + 3 客观）
    def save_subjective(self, message_id: str, satisfaction: Optional[int], usefulness: Optional[int],
                        experience: Optional[int], comment: str = "") -> bool:
        """主观三项落库（docs/01：US 缺失不补默认值，这里允许 NULL）。"""
        with self.connect() as conn:
            conn.execute(
                "UPDATE messages SET us_satisfaction = ?, us_usefulness = ?, us_experience = ? WHERE id = ?",
                (satisfaction, usefulness, experience, message_id),
            )
            conn.commit()
        if comment:
            self.add_receipt("", message_id, float(satisfaction or 0), comment)
        return True

    def save_objective(self, message_id: str, fa: Optional[int], kc: Optional[int], re_: Optional[int],
                       no_hit: bool, reason: str, source: str = "auto", cl: Optional[int] = None,
                       gaps: Optional[List[Dict[str, Any]]] = None) -> bool:
        """客观三项（FA/KC/RE）落库，另存诊断项 CL；no_hit=1 表示本次没检索到资料（三项不参与均值）。"""
        with self.connect() as conn:
            conn.execute(
                "UPDATE messages SET obj_fa = ?, obj_kc = ?, obj_re = ?, obj_cl = ?, obj_source = ?,"
                " obj_reason = ?, no_hit = ?, gap_json = ? WHERE id = ?",
                (fa, kc, re_, cl, source, reason[:2000], 1 if no_hit else 0,
                 json.dumps(gaps or [], ensure_ascii=False), message_id),
            )
            conn.commit()
        return True

    def override_objective(self, message_id: str, fa: Optional[int], kc: Optional[int], re_: Optional[int],
                           reviewer: str, note: str = "", cl: Optional[int] = None) -> bool:
        """人工复核覆盖自动客观分（ADR-D25：自动先算、人工可覆盖）。"""
        with self.connect() as conn:
            conn.execute(
                "UPDATE messages SET obj_fa = ?, obj_kc = ?, obj_re = ?,"
                " obj_cl = COALESCE(?, obj_cl), obj_source = 'human',"
                " review_by = ?, review_at = ?, review_note = ? WHERE id = ?",
                (fa, kc, re_, cl, reviewer, now(), note[:500], message_id),
            )
            conn.commit()
        return True

    def get_evaluation(self, message_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        # 回答行上没存问题（messages 表只有 content），取同会话里紧挨在上一条的用户问句，
        # 否则评价详情页的「问题」一栏永远是空的。
        if not item.get("question"):
            prev = self.connect().execute(
                "SELECT content FROM messages WHERE conversation_id = ? AND role = 'user'"
                " AND (created_at < ? OR (created_at = ? AND rowid < (SELECT rowid FROM messages WHERE id = ?)))"
                + _desc_recent("created_at") + " LIMIT 1",
                (item.get("conversation_id"), item.get("created_at"), item.get("created_at"), message_id),
            ).fetchone()
            item["question"] = (prev["content"] if prev else "") or ""
        item["gaps"] = json.loads(item.pop("gap_json") or "[]")
        item["no_hit"] = bool(item.get("no_hit"))
        return item

    def list_evaluations(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self.connect().execute(
            "SELECT * FROM messages WHERE role = 'assistant'" + _desc_recent("created_at") + " LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["gaps"] = json.loads(item.pop("gap_json") or "[]")
            item["no_hit"] = bool(item.get("no_hit"))
            out.append(item)
        return out

    def assistant_eval_rows(self) -> List[Dict[str, Any]]:
        """全部 assistant 消息的评价字段 + 引用片段（口径计算用：**只取数，不聚合**）。

        产品侧不再自己算均值/指数（ADR-D84）：汇总、CSI、四档、badcase 全部由
        `platform/product/evalstats.py` 调 `eval_service.metrics` 得出。这里只负责
        把散在 `messages` 里的列一次性取齐，避免调用方各写一条 SQL、各带一套过滤条件。
        """
        rows = self.connect().execute(
            "SELECT id, conversation_id, created_at, us_satisfaction, us_usefulness, us_experience,"
            " obj_fa, obj_kc, obj_re, obj_cl, obj_source, no_hit, gap_json, resources"
            " FROM messages WHERE role = 'assistant' ORDER BY created_at").fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["no_hit"] = bool(item.get("no_hit"))
            try:
                parsed = json.loads(item.get("gap_json") or "[]")
            except (TypeError, json.JSONDecodeError):
                parsed = []
            item["gaps"] = parsed if isinstance(parsed, list) else []
            out.append(item)
        return out

    # ------------------------------------------------------------ 覆盖缺口
    def add_gap(self, dataset_id: str, question: str, keywords: List[str], missing: str,
                suggestion: str, dimension: str = "D1", message_id: str = "",
                blame: str = "文档") -> Dict[str, Any]:
        """登记覆盖缺口。

        同一知识库下「同一要素 + 同维度 + 同归因」只保留一行，重复命中累加 occurrences。
        缺口语义是「这份资料缺什么」，不是「这次问答出了一次错」——按问答逐条新增会让
        一个因（例如某参数没入库）裂成上百条，整改清单不可读，也无法按频次排序优先级。
        """
        keyword = (keywords or [""])[0]
        stamp = now()
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT id, occurrences FROM gaps WHERE dataset_id = ? AND dimension = ?"
                " AND blame = ? AND keywords LIKE ? AND status <> '已关闭'"
                + _desc_recent("created_at") + " LIMIT 1",
                (dataset_id, dimension, blame, '%"' + keyword + '"%'),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE gaps SET occurrences = COALESCE(occurrences, 1) + 1,"
                    " last_question = ?, updated_at = ? WHERE id = ?",
                    (question, stamp, existing["id"]),
                )
                conn.commit()
                return {"id": existing["id"], "question": question, "keywords": keywords,
                        "missing": missing, "suggestion": suggestion, "dimension": dimension,
                        "status": "待整改", "dataset_id": dataset_id, "blame": blame,
                        "occurrences": int(existing["occurrences"] or 1) + 1, "created_at": stamp,
                        "deduped": True}
            gap_id = new_id("gp")
            conn.execute(
                "INSERT INTO gaps (id,dataset_id,question,keywords,missing,suggestion,dimension,message_id,"
                " status,owner,blame,occurrences,last_question,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,'待整改','',?,1,?,?,?)",
                (gap_id, dataset_id, question, json.dumps(keywords, ensure_ascii=False), missing,
                 suggestion, dimension, message_id, blame, question, stamp, stamp),
            )
            conn.commit()
        return {"id": gap_id, "question": question, "keywords": keywords, "missing": missing,
                "suggestion": suggestion, "dimension": dimension, "status": "待整改",
                "dataset_id": dataset_id, "blame": blame, "occurrences": 1,
                "created_at": stamp, "deduped": False}

    def list_gaps(self, status: str = "", limit: int = 200) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM gaps"
        params: List[Any] = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += _desc_recent("created_at") + " LIMIT ?"
        params.append(limit)
        out = []
        for row in self.connect().execute(sql, params).fetchall():
            item = dict(row)
            item["keywords"] = json.loads(item.get("keywords") or "[]")
            out.append(item)
        return out

    def update_gap(self, gap_id: str, status: str, owner: str = "") -> bool:
        with self.connect() as conn:
            conn.execute("UPDATE gaps SET status = ?, owner = ?, updated_at = ? WHERE id = ?",
                         (status, owner, now(), gap_id))
            conn.commit()
        return True

    # ------------------------------------------------------------ 引用资料反馈三问
    def add_doc_feedback(self, message_id: str, conversation_id: str, question: str,
                         clause_missing: Optional[bool], version_conflict: Optional[bool],
                         safety_compliance: Optional[bool], detail: str = "",
                         user: str = "", source: str = "portal") -> Dict[str, Any]:
        """落库一条三问反馈（三态：True/False/None=未填，None 不得当作「否」）。"""
        fid = new_id("df")
        stamp = now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO doc_feedback (id,message_id,conversation_id,question,clause_missing,"
                "version_conflict,safety_compliance,detail,source,user,created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (fid, message_id, conversation_id, question,
                 _tri(clause_missing), _tri(version_conflict), _tri(safety_compliance),
                 (detail or "")[:2000], source, user, stamp),
            )
            conn.commit()
        return {"id": fid, "message_id": message_id, "created_at": stamp}

    def list_doc_feedback(self, limit: int = 200) -> List[Dict[str, Any]]:
        """取三问反馈（时间倒序）。"""
        rows = self.connect().execute(
            "SELECT * FROM doc_feedback" + _desc_recent("created_at") + " LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in rows]

    def doc_feedback_summary(self) -> Dict[str, Any]:
        """三问的计数汇总（分别统计「有问题 / 没问题 / 未填」）。"""
        row = self.connect().execute(
            "SELECT COUNT(*) AS total,"
            " SUM(clause_missing = 1) AS cm_yes, SUM(clause_missing = 0) AS cm_no,"
            " SUM(version_conflict = 1) AS vc_yes, SUM(version_conflict = 0) AS vc_no,"
            " SUM(safety_compliance = 1) AS sc_yes, SUM(safety_compliance = 0) AS sc_no"
            " FROM doc_feedback").fetchone()

        def num(value: Any) -> int:
            return int(value or 0)

        total = num(row["total"])
        return {
            "total": total,
            "clause_missing": {"yes": num(row["cm_yes"]), "no": num(row["cm_no"]),
                               "unknown": total - num(row["cm_yes"]) - num(row["cm_no"])},
            "version_conflict": {"yes": num(row["vc_yes"]), "no": num(row["vc_no"]),
                                 "unknown": total - num(row["vc_yes"]) - num(row["vc_no"])},
            "safety_compliance": {"yes": num(row["sc_yes"]), "no": num(row["sc_no"]),
                                  "unknown": total - num(row["sc_yes"]) - num(row["sc_no"])},
        }

    def messages_for_feedback(self, message_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """按 message_id 取回答行（分歧复核队列用：拿系统的客观判定）。"""
        if not message_ids:
            return {}
        marks = ",".join("?" for _ in message_ids)
        rows = self.connect().execute(
            f"SELECT * FROM messages WHERE id IN ({marks})", tuple(message_ids)).fetchall()
        out: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            item = dict(row)
            item["no_hit"] = bool(item.get("no_hit"))
            out[str(item.get("id"))] = item
        return out

    def defect_states(self) -> Dict[str, Dict[str, str]]:
        """缺陷整改处置表：defect_id -> {status, owner, due_date}。"""
        out: Dict[str, Dict[str, str]] = {}
        for row in self.connect().execute(
                "SELECT defect_id, status, owner, due_date FROM defect_states").fetchall():
            item = dict(row)
            out[item["defect_id"]] = {"status": item["status"] or "待整改",
                                      "owner": item["owner"] or "",
                                      "due_date": item["due_date"] or ""}
        return out

    def upsert_defect_state(self, defect_id: str, status: str, owner: str = "",
                            due_date: str = "") -> bool:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO defect_states (defect_id, status, owner, due_date, updated_at)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(defect_id) DO UPDATE SET status = excluded.status,"
                " owner = excluded.owner, due_date = excluded.due_date, updated_at = excluded.updated_at",
                (defect_id, status, owner, due_date, now()))
            conn.commit()
        return True

    def set_feedback(self, message_id: str, feedback: str) -> bool:
        with self.connect() as conn:
            conn.execute("UPDATE messages SET feedback = ? WHERE id = ?", (feedback, message_id))
            conn.commit()
        return True

    # ------------------------------------------------------------ 回执
    def add_receipt(self, conversation_id: str, message_id: str, score: float, comment: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO receipts (id,conversation_id,message_id,score,comment,created_at) VALUES (?,?,?,?,?,?)",
                (new_id("rc"), conversation_id, message_id, score, comment, now()),
            )
            conn.commit()

    def receipt_rows(self) -> List[Dict[str, Any]]:
        """用户主观回执原文（`receipts` 表）。

        **不再从这里算 CSI**（ADR-D84）：回执只是「用户点了什么」的原文留档，
        评分口径（CSI / SSI / OSI / 四档）由 `evalstats` 从 `messages` 的六项分算出。
        此前 `AVG(receipts.score)` 被当成 CSI 均值显示在治理页，与评价页对不上账。
        """
        rows = self.connect().execute(
            "SELECT id, conversation_id, message_id, score, comment, created_at"
            " FROM receipts ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------ 嵌入缓存
    def cached_vectors(self, hashes: List[str], model: str) -> Dict[str, List[float]]:
        if not hashes:
            return {}
        placeholders = ",".join("?" for _ in hashes)
        rows = self.connect().execute(
            f"SELECT hash, vector, dim FROM embed_cache WHERE model = ? AND hash IN ({placeholders})",
            [model, *hashes],
        ).fetchall()
        return {row["hash"]: np.frombuffer(row["vector"], dtype=np.float32).tolist() for row in rows}

    def cache_vectors(self, items: List[Dict[str, Any]], model: str) -> None:
        if not items:
            return
        with self.connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO embed_cache (hash,model,dim,vector) VALUES (?,?,?,?)",
                [(item["hash"], model, len(item["vector"]),
                  np.asarray(item["vector"], dtype=np.float32).tobytes()) for item in items],
            )
            conn.commit()

    # ------------------------------------------------------------ 长期记忆（四层，ADR-D72）
    def list_memories(self, scope: str = "", project: str = "", keyword: str = "",
                      owner_id: str = "", dataset_id: str = "",
                      include_deleted: bool = False) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM memories"
        clauses: List[str] = []
        params: List[Any] = []
        if not include_deleted:
            clauses.append("deleted = 0")
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        if project:
            clauses.append("project = ?")
            params.append(project)
        if owner_id:
            clauses.append("owner_id = ?")
            params.append(owner_id)
        if dataset_id:
            clauses.append("dataset_id = ?")
            params.append(dataset_id)
        if keyword:
            clauses.append("(title LIKE ? OR content LIKE ? OR tags LIKE ?)")
            params.extend([f"%{keyword}%"] * 3)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY scope, updated_at DESC" + (", rowid DESC" if self.backend == "sqlite" else "")
        return [self._memory_row(row) for row in self.connect().execute(sql, params).fetchall()]

    def get_memory(self, memory_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        return self._memory_row(row) if row else None

    def count_memories(self, scope: str, owner_id: str = "", dataset_id: str = "") -> int:
        """某层某归属的**有效**条数（配额判据）。"""
        sql = "SELECT COUNT(*) AS n FROM memories WHERE deleted = 0 AND scope = ?"
        params: List[Any] = [scope]
        if owner_id:
            sql += " AND owner_id = ?"
            params.append(owner_id)
        if dataset_id:
            sql += " AND dataset_id = ?"
            params.append(dataset_id)
        row = self.connect().execute(sql, params).fetchone()
        return int(row["n"] if row else 0)

    def upsert_memory(self, scope: str, title: str, content: str, project: str = "",
                      tags: str = "", source: str = "manual", enabled: bool = True,
                      memory_id: str = "", owner_id: str = "", dataset_id: str = "",
                      status: str = "active", expires_at: str = "") -> Dict[str, Any]:
        stamp = now()
        digest = hashlib.sha256(str(content).encode("utf-8")).hexdigest()[:32]
        with self.connect() as conn:
            if memory_id:
                conn.execute(
                    "UPDATE memories SET scope=?, project=?, title=?, content=?, tags=?, enabled=?,"
                    " source=?, updated_at=?, owner_id=?, dataset_id=?, content_hash=?, status=?,"
                    " expires_at=?, deleted=0 WHERE id=?",
                    (scope, project, title, content, tags, 1 if enabled else 0, source, stamp,
                     owner_id, dataset_id, digest, status, expires_at, memory_id),
                )
            else:
                memory_id = new_id("mem")
                conn.execute(
                    "INSERT INTO memories (id,scope,project,title,content,tags,enabled,source,"
                    "created_at,updated_at,owner_id,dataset_id,content_hash,status,expires_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (memory_id, scope, project, title, content, tags, 1 if enabled else 0, source,
                     stamp, stamp, owner_id, dataset_id, digest, status, expires_at),
                )
            conn.commit()
        return self.get_memory(memory_id) or {}

    def delete_memory(self, memory_id: str, hard: bool = False) -> None:
        """默认**软删**（ADR-D72 ③）：清一次就没了，现场最容易后悔。"""
        with self.connect() as conn:
            if hard:
                conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            else:
                conn.execute("UPDATE memories SET deleted = 1, updated_at = ? WHERE id = ?",
                             (now(), memory_id))
            conn.commit()

    def restore_memory(self, memory_id: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE memories SET deleted = 0, updated_at = ? WHERE id = ?",
                         (now(), memory_id))
            conn.commit()

    def memories_for_chat(self, projects: List[str], user: str = "", conversation_id: str = "",
                          dataset_ids: Optional[List[str]] = None, limit: int = 20,
                          max_chars: int = 4000) -> List[Dict[str, Any]]:
        """问答时按**四层分管**取记忆（ADR-D72）：`conversation > user > project > global`。

        归属隔离是这里最要紧的一条：`user` 只取 `owner_id` 等于本人的、`conversation`
        只取本会话的——否则用户 A 的偏好会进用户 B 的提示词，那是数据泄漏，不是「召回不准」。

        `project` 优先按 `dataset_id` 匹配；`dataset_id` 为空的历史行回退按知识库名匹配
        （迁移前的老数据不丢）。过期只是**不注入**，行还在（软过期）。
        """
        names = {str(name) for name in projects if name}
        ids = {str(item) for item in (dataset_ids or []) if item}
        rows = self.connect().execute(
            "SELECT * FROM memories WHERE deleted = 0 AND enabled = 1 AND status = 'active'"
            + _desc_recent("updated_at", backend=self.backend)).fetchall()
        stamp = now()
        buckets: Dict[str, List[Dict[str, Any]]] = {scope: [] for scope in MEMORY_SCOPES}
        for row in rows:
            item = self._memory_row(row)
            scope = str(item.get("scope") or "")
            if scope not in buckets:
                continue
            expires = str(item.get("expires_at") or "")
            if expires and expires <= stamp:
                continue
            if scope == "conversation" and (not conversation_id
                                            or str(item.get("owner_id") or "") != conversation_id):
                continue
            if scope == "user" and (not user or str(item.get("owner_id") or "") != user):
                continue
            if scope == "project":
                owner_dataset = str(item.get("dataset_id") or "")
                if owner_dataset:
                    if owner_dataset not in ids:
                        continue
                elif str(item.get("project") or "") not in names:
                    continue
            buckets[scope].append(item)

        picked: List[Dict[str, Any]] = []
        used = 0
        for scope in MEMORY_SCOPES:
            for item in buckets[scope]:
                if len(picked) >= limit:
                    break
                body, truncated = clip_memory(str(item["content"]))
                if used + len(body) > max_chars:
                    continue
                used += len(body)
                picked.append({**item, "content": body, "truncated": truncated,
                               "chars": len(str(item["content"]))})
            if len(picked) >= limit:
                break
        return picked

    def log_memory(self, memory_id: str, scope: str, action: str, owner_id: str = "",
                   user: str = "", conversation_id: str = "", detail: str = "") -> None:
        """记一条使用/变更留痕（ADR-D72 ⑧）。**不记正文**：日志会被导出与归档。"""
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO memory_logs (id,at,memory_id,scope,owner_id,action,user,"
                "conversation_id,detail) VALUES (?,?,?,?,?,?,?,?,?)",
                (new_id("mlog"), now(), memory_id, scope, owner_id, action, user,
                 conversation_id, str(detail)[:500]),
            )
            conn.commit()

    def list_memory_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self.connect().execute(
            "SELECT * FROM memory_logs" + _desc_recent("at") + " LIMIT ?",
            (max(1, min(int(limit), 500)),)).fetchall()
        return [dict(row) for row in rows]

    def memory_stats(self, user: str = "", conversation_id: str = "") -> Dict[str, Any]:
        """四层计数（门户页头用）：每层「全部 / 有效」各一个数。"""
        rows = self.connect().execute(
            "SELECT scope, COUNT(*) AS n, SUM(CASE WHEN enabled = 1 AND deleted = 0"
            " AND status = 'active' THEN 1 ELSE 0 END) AS live FROM memories GROUP BY scope"
        ).fetchall()
        out = {scope: {"total": 0, "live": 0} for scope in MEMORY_SCOPES}
        for row in rows:
            scope = str(row["scope"] or "")
            if scope in out:
                out[scope] = {"total": int(row["n"] or 0), "live": int(row["live"] or 0)}
        return {"by_scope": out,
                # 旧字段保留（D40 时代的返回形状）：外部脚本与旧前端都读这三个，
                # 扩展成四层时不该顺手把它们删掉——删字段是破坏契约，不是「重构」。
                "total": sum(item["total"] for item in out.values()),
                "global": out["global"]["total"],
                "enabled": sum(item["live"] for item in out.values()),
                "mine": {"user": self.count_memories("user", owner_id=user) if user else 0,
                         "conversation": (self.count_memories("conversation", owner_id=conversation_id)
                                          if conversation_id else 0)},
                "quota": dict(MEMORY_QUOTA)}

    def _memory_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["enabled"] = bool(item.get("enabled"))
        item["deleted"] = bool(item.get("deleted"))
        item["project"] = item.get("project") or ""
        item["tags"] = item.get("tags") or ""
        item["owner_id"] = item.get("owner_id") or ""
        item["dataset_id"] = item.get("dataset_id") or ""
        item["status"] = item.get("status") or "active"
        item["expires_at"] = item.get("expires_at") or ""
        return item

    # ------------------------------------------------- 业务库查询审计（五期）
    def log_biz_query(self, record: Dict[str, Any]) -> str:
        """落一条查询审计。**成功与拒绝都落** —— 事后审计要能回答"谁试过查什么、被哪道防线拦了"。"""
        log_id = new_id("bq")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO biz_query_logs"
                " (id,at,user,role,question,sql_text,ok,stage,code,message,row_count,tables,elapsed_ms)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    log_id,
                    str(record.get("at") or now()),
                    str(record.get("user") or ""),
                    str(record.get("role") or ""),
                    str(record.get("question") or "")[:4000],
                    str(record.get("sql") or "")[:4000],
                    1 if record.get("ok") else 0,
                    str(record.get("stage") or ""),
                    str(record.get("code") or ""),
                    str(record.get("message") or "")[:1000],
                    int(record.get("row_count") or 0),
                    str(record.get("tables") or "")[:500],
                    int(record.get("elapsed_ms") or 0),
                ),
            )
            conn.commit()
        return log_id

    def list_biz_query_logs(self, limit: int = 50, only_rejected: bool = False) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM biz_query_logs"
        params: List[Any] = []
        if only_rejected:
            sql += " WHERE ok = 0"
        sql += _desc_recent("at") + " LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        rows = self.connect().execute(sql, tuple(params)).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["ok"] = bool(item.get("ok"))
            out.append(item)
        return out

    def biz_query_stats(self) -> Dict[str, Any]:
        """审计概览：总次数、拒绝次数、各防线拦截分布 —— 验收时"越权是否都被拦"看这里。"""
        row = self.connect().execute(
            "SELECT COUNT(*) AS total, SUM(ok = 0) AS rejected FROM biz_query_logs").fetchone()
        by_code = self.connect().execute(
            "SELECT code, COUNT(*) AS n FROM biz_query_logs WHERE ok = 0 GROUP BY code ORDER BY n DESC"
        ).fetchall()
        return {
            "total": int(row["total"] or 0),
            "rejected": int(row["rejected"] or 0),
            "rejected_by": {str(r["code"]): int(r["n"]) for r in by_code},
        }

    # ------------------------------------------------------------ 资产登记（ADR-D73）
    # 这里只做行级增删改查，**不做检索语义**：字段映射与匹配规则在 product/assets.py，
    # 由它把行还原成 eval_service 的 Asset 契约对象后统一处理（避免两套匹配口径）。

    @staticmethod
    def _asset_row(row: Any) -> Dict[str, Any]:
        item = dict(row)
        item["size"] = int(item.get("size") or 0)
        return item

    def add_asset(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        """登记一条资产。主键冲突说明 asset_id 撞了，交给调用方换号重试。"""
        columns = [key for key in fields if fields[key] is not None]
        placeholders = ",".join("?" for _ in columns)
        with self.connect() as conn:
            conn.execute(
                f"INSERT INTO assets ({','.join(columns)}) VALUES ({placeholders})",
                tuple(fields[key] for key in columns),
            )
            conn.commit()
        return self.get_asset(str(fields["id"])) or {}

    def get_asset(self, asset_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        return self._asset_row(row) if row else None

    def get_asset_by_fingerprint(self, fingerprint: str) -> Optional[Dict[str, Any]]:
        """按内容指纹查已登记资产 —— 幂等键，重复上传/换版同步都走这里。"""
        if not fingerprint:
            return None
        row = self.connect().execute(
            "SELECT * FROM assets WHERE fingerprint = ? ORDER BY created_at LIMIT 1", (fingerprint,)
        ).fetchone()
        return self._asset_row(row) if row else None

    def list_assets(self) -> List[Dict[str, Any]]:
        """全量列出行。资产规模是"几百条"量级，检索在内存里做，避免为每种过滤组合写 SQL。"""
        rows = self.connect().execute(
            "SELECT * FROM assets ORDER BY doc_no, figure_no, id").fetchall()
        return [self._asset_row(row) for row in rows]

    #: PATCH 只允许改这些列 —— 编号/指纹/大小/后缀是登记事实，不允许改（改了就破坏幂等键）
    ASSET_PATCHABLE = ("name", "doc_no", "doc_version", "section", "page", "figure_no",
                       "chunk_id", "caption", "tags", "security")

    def update_asset(self, asset_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        updates = {key: fields[key] for key in self.ASSET_PATCHABLE if key in fields}
        if not updates:
            return self.get_asset(asset_id)
        assignments = ",".join(f"{key} = ?" for key in updates)
        with self.connect() as conn:
            conn.execute(f"UPDATE assets SET {assignments} WHERE id = ?",
                         tuple(updates[key] for key in updates) + (asset_id,))
            conn.commit()
        return self.get_asset(asset_id)

    def delete_asset(self, asset_id: str) -> bool:
        with self.connect() as conn:
            cursor = conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
            conn.commit()
        return bool(cursor.rowcount)

    def assets_by_chunks(self, chunk_ids: Iterable[str]) -> Dict[str, List[Dict[str, Any]]]:
        """chunk_id → 资产行。答复里"随片段返回引用附件"就靠这一条批量查。"""
        ids = [str(item) for item in chunk_ids if item]
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        rows = self.connect().execute(
            f"SELECT * FROM assets WHERE chunk_id IN ({marks})", tuple(ids)).fetchall()
        mapping: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            item = self._asset_row(row)
            mapping.setdefault(str(item.get("chunk_id") or ""), []).append(item)
        return mapping


    # ------------------------------------------------------------ 精确查询规则（规则抽取链）
    @staticmethod
    def _rule_row(row: Any) -> Dict[str, Any]:
        item = dict(row)
        item["config"] = json.loads(item.get("config") or "{}")
        item["enabled"] = bool(item.get("enabled"))
        item["builtin"] = bool(item.get("builtin"))
        return item

    def list_rules(self, kind: str = "") -> List[Dict[str, Any]]:
        sql = "SELECT * FROM qa_rules"
        params: List[Any] = []
        if kind:
            sql += " WHERE kind = ?"
            params.append(kind)
        sql += " ORDER BY builtin DESC, kind, name"
        return [self._rule_row(row) for row in self.connect().execute(sql, params).fetchall()]

    def get_rule(self, rule_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM qa_rules WHERE id = ?", (rule_id,)).fetchone()
        return self._rule_row(row) if row else None

    def save_rule(self, rule: Dict[str, Any]) -> Dict[str, Any]:
        """新增或修改一条规则。内置标志不接受外部传入——只有初始化能写 builtin。"""
        rule_id = str(rule.get("id") or "")
        existing = self.get_rule(rule_id) if rule_id else None
        stamp = now()
        payload = (str(rule.get("name") or "").strip()[:255],
                   str(rule.get("kind") or "param")[:32],
                   1 if rule.get("enabled", True) else 0,
                   json.dumps(rule.get("config") or {}, ensure_ascii=False),
                   str(rule.get("note") or "")[:1000])
        with self.connect() as conn:
            if existing:
                conn.execute("UPDATE qa_rules SET name=?, kind=?, enabled=?, config=?, note=?, updated_at=?"
                             " WHERE id=?", payload + (stamp, rule_id))
            else:
                rule_id = rule_id or new_id("qr")
                conn.execute("INSERT INTO qa_rules (id,name,kind,enabled,config,note,builtin,created_at,updated_at)"
                             " VALUES (?,?,?,?,?,?,?,?,?)",
                             (rule_id,) + payload + (0, stamp, stamp))
            conn.commit()
        return self.get_rule(rule_id) or {}

    def seed_rule(self, rule: Dict[str, Any]) -> bool:
        """只播种内置规则，已存在就原样保留（管理员改过的关键词不能被重启覆盖）。"""
        if self.get_rule(str(rule["id"])):
            return False
        stamp = now()
        with self.connect() as conn:
            conn.execute("INSERT INTO qa_rules (id,name,kind,enabled,config,note,builtin,created_at,updated_at)"
                         " VALUES (?,?,?,?,?,?,?,?,?)",
                         (str(rule["id"]), str(rule.get("name") or "")[:255], str(rule.get("kind") or "param"),
                          1 if rule.get("enabled", True) else 0,
                          json.dumps(rule.get("config") or {}, ensure_ascii=False),
                          str(rule.get("note") or "")[:1000], 1 if rule.get("builtin") else 0, stamp, stamp))
            conn.commit()
        return True

    def delete_rule(self, rule_id: str) -> bool:
        with self.connect() as conn:
            cursor = conn.execute("DELETE FROM qa_rules WHERE id = ?", (rule_id,))
            conn.commit()
        return bool(cursor.rowcount)

    def add_rule_audit(self, rule_id: str, action: str, before: str = "", after: str = "",
                       by_user: str = "", affected: int = 0) -> Dict[str, Any]:
        """留痕带毫秒：同一次操作里连改两条时，秒级时间戳排不出先后。"""
        audit_id = new_id("qa")
        stamp = f"{now()}.{int(time.time() * 1000) % 1000:03d}"
        with self.connect() as conn:
            conn.execute("INSERT INTO qa_rule_audits (id,rule_id,action,before,after,by_user,at,affected)"
                         " VALUES (?,?,?,?,?,?,?,?)",
                         (audit_id, rule_id, action, before, after, by_user, stamp, int(affected)))
            conn.commit()
        return self.get_rule_audit(audit_id) or {}

    def get_rule_audit(self, audit_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM qa_rule_audits WHERE id = ?", (audit_id,)).fetchone()
        return self._audit_row(row) if row else None

    @staticmethod
    def _audit_row(row: Any) -> Dict[str, Any]:
        item = dict(row)
        item["by"] = item.pop("by_user", "")      # 前端字段就叫 by，列名避开 SQL 关键字
        item["affected"] = int(item.get("affected") or 0)
        return item

    def list_rule_audits(self, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self.connect().execute("SELECT * FROM qa_rule_audits" + _desc_recent("at") + " LIMIT ?",
                                      (max(1, min(int(limit), 500)),)).fetchall()
        return [self._audit_row(row) for row in rows]

    def count_rule_uses(self, rule_name: str) -> int:
        """这条规则影响过多少历史抽取（留痕里的「影响多少历史结果」）。"""
        like = f"%{rule_name}%"
        row = self.connect().execute(
            "SELECT COUNT(*) AS n FROM qa_rule_logs WHERE rules LIKE ?", (like,)).fetchone()
        return int(row["n"] or 0)

    def add_rule_log(self, record: Dict[str, Any]) -> str:
        log_id = new_id("ql")
        stamp = str(record.get("at") or now())
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO qa_rule_logs (id,trace_id,at,day,user,question,mode,routed_by,chain,kind,rules,"
                "hits,output,answer,hit,conflict,miss_reason,elapsed_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (log_id, str(record.get("trace_id") or ""), stamp, stamp[:10],
                 str(record.get("user") or ""), str(record.get("question") or ""),
                 str(record.get("mode") or ""), str(record.get("routed_by") or ""),
                 str(record.get("chain") or ""), str(record.get("kind") or ""),
                 str(record.get("rules") or "")[:500],
                 json.dumps(record.get("hits") or [], ensure_ascii=False),
                 json.dumps(record.get("output") or [], ensure_ascii=False),
                 str(record.get("answer") or ""), 1 if record.get("hit") else 0,
                 1 if record.get("conflict") else 0, str(record.get("miss_reason") or "")[:500],
                 int(record.get("elapsed_ms") or 0)))
            conn.commit()
        return log_id

    def list_rule_logs(self, limit: int = 50, day: str = "", only_hit: bool = False) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM qa_rule_logs"
        clauses: List[str] = []
        params: List[Any] = []
        if day:
            clauses.append("day = ?")
            params.append(day)
        if only_hit:
            clauses.append("hit = 1")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += _desc_recent("at") + " LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        out = []
        for row in self.connect().execute(sql, params).fetchall():
            item = dict(row)
            item["hits"] = json.loads(item.get("hits") or "[]")
            item["output"] = json.loads(item.get("output") or "[]")
            item["hit"] = bool(item.get("hit"))
            item["conflict"] = bool(item.get("conflict"))
            out.append(item)
        return out

    # ------------------------------------------------------------ 对话日志（docs/18 §6.4.3）
    @staticmethod
    def _dialogue_row(row: Any) -> Dict[str, Any]:
        item = dict(row)
        for key in ("resources", "retrieval", "steps"):
            item[key] = json.loads(item.get(key) or "[]")
        for key in ("hit_knowledge", "bad_case", "truncated"):
            item[key] = bool(item.get(key))
        item["source_label"] = SOURCE_LABELS.get(item.get("source") or "", item.get("source") or "")
        item["status_label"] = STATUS_LABELS.get(item.get("status") or "", item.get("status") or "")
        item["first_answer_ms"] = None if item.get("first_answer_ms") is None else int(item["first_answer_ms"])
        item["run_ms"] = int(item.get("run_ms") or 0)
        item["total_tokens"] = int(item.get("total_tokens") or 0)
        item["feedback_score"] = None if item.get("feedback_score") is None else float(item["feedback_score"])
        return item

    def add_dialogue_log(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """写一条问答留痕。只增不改（能改的只有反馈处理状态与坏例标记）。"""
        log_id = str(record.get("id") or new_id("dl"))
        stamp = str(record.get("at") or now())
        answer = str(record.get("answer") or "")
        truncated = len(answer) > DIALOGUE_ANSWER_LIMIT
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO dialogue_logs (id,trace_id,at,day,user,app,source,conversation_id,message_id,"
                "chain,routed_by,status,error,hit_knowledge,first_answer_ms,run_ms,tokens_per_s,prompt_tokens,"
                "completion_tokens,total_tokens,model,usage_source,doc_count,chunk_count,feedback,"
                "feedback_score,feedback_status,feedback_note,feedback_by,bad_case,truncated,question,answer,"
                "resources,retrieval,steps) VALUES " + "(" + ",".join(["?"] * 36) + ")",
                (log_id, str(record.get("trace_id") or ""), stamp, stamp[:10],
                 str(record.get("user") or ""), str(record.get("app") or ""), str(record.get("source") or "web"),
                 str(record.get("conversation_id") or ""), str(record.get("message_id") or ""),
                 str(record.get("chain") or ""), str(record.get("routed_by") or ""),
                 str(record.get("status") or "succeeded"), str(record.get("error") or "")[:2000],
                 1 if record.get("hit_knowledge") else 0,
                 record.get("first_answer_ms"), int(record.get("run_ms") or 0),
                 record.get("tokens_per_s"), int(record.get("prompt_tokens") or 0),
                 int(record.get("completion_tokens") or 0), int(record.get("total_tokens") or 0),
                 str(record.get("model") or ""), str(record.get("usage_source") or "unavailable"),
                 int(record.get("doc_count") or 0), int(record.get("chunk_count") or 0),
                 str(record.get("feedback") or ""), record.get("feedback_score"),
                 str(record.get("feedback_status") or "待处理"),
                 str(record.get("feedback_note") or "")[:1000], str(record.get("feedback_by") or ""),
                 1 if record.get("bad_case") else 0, 1 if truncated else 0,
                 str(record.get("question") or ""), answer[:DIALOGUE_ANSWER_LIMIT],
                 json.dumps(record.get("resources") or [], ensure_ascii=False),
                 json.dumps(record.get("retrieval") or {}, ensure_ascii=False),
                 json.dumps(record.get("steps") or [], ensure_ascii=False)))
            conn.commit()
        return self.get_dialogue_log(log_id) or {}

    def get_dialogue_log(self, log_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute("SELECT * FROM dialogue_logs WHERE id = ?", (log_id,)).fetchone()
        return self._dialogue_row(row) if row else None

    def list_dialogue_logs(self, *, day: str = "", date_from: str = "", date_to: str = "",
                           source: str = "", status: str = "", feedback: str = "",
                           feedback_status: str = "", keyword: str = "", only_bad_case: bool = False,
                           limit: int = 20, offset: int = 0) -> Dict[str, Any]:
        """筛选口径照 docs/18 §6.4.3：时间范围 / 来源 / 状态 / 反馈 / 处理状态 / 关键词 / 只看坏例。"""
        clauses: List[str] = []
        params: List[Any] = []
        if day:
            clauses.append("day = ?")
            params.append(day)
        if date_from:
            clauses.append("day >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("day <= ?")
            params.append(date_to)
        if source:
            clauses.append("source = ?")
            params.append(source)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if feedback == "none":
            clauses.append("feedback = ''")
        elif feedback:
            clauses.append("feedback = ?")
            params.append(feedback)
        if feedback_status:
            clauses.append("feedback_status = ?")
            params.append(feedback_status)
        if only_bad_case:
            clauses.append("bad_case = 1")
        if keyword:
            clauses.append("(question LIKE ? OR answer LIKE ?)")
            params.extend([f"%{keyword}%"] * 2)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        conn = self.connect()
        total = int(conn.execute("SELECT COUNT(*) AS n FROM dialogue_logs" + where, params).fetchone()["n"] or 0)
        rows = conn.execute("SELECT * FROM dialogue_logs" + where + _desc_recent("at") + " LIMIT ? OFFSET ?",
                            params + [max(1, min(int(limit), 1000)), max(0, int(offset))]).fetchall()
        return {"data": [self._dialogue_row(row) for row in rows], "total": total,
                "limit": int(limit), "offset": int(offset)}

    def dialogue_logs_for_export(self, **filters: Any) -> List[Dict[str, Any]]:
        filters["limit"] = max(1, min(int(filters.get("limit") or 50000), 200000))
        filters["offset"] = 0
        return self.list_dialogue_logs(**filters)["data"]

    def dialogue_logs_since(self, days: int = 14) -> List[Dict[str, Any]]:
        """统计用：取最近 N 天（含今天）的全部日志。"""
        cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - max(0, days - 1) * 86400))
        rows = self.connect().execute(
            "SELECT * FROM dialogue_logs WHERE day >= ? ORDER BY at", (cutoff,)).fetchall()
        return [self._dialogue_row(row) for row in rows]

    def set_dialogue_feedback(self, message_id: str, rating: str = "",
                              score: Optional[float] = None) -> int:
        """门户点了赞/踩（或交了主观三项回执）：回填到对应那条日志，日志本身仍不可改。

        只传评分时不碰「反馈」列——那列只认显式的赞/踩，不拿分数自行折算。
        """
        if not message_id:
            return 0
        fields: List[str] = []
        values: List[Any] = []
        if rating:
            fields.append("feedback = ?")
            values.append(rating)
        if score is not None:
            fields.append("feedback_score = ?")
            values.append(float(score))
        if not fields:
            return 0
        with self.connect() as conn:
            cursor = conn.execute("UPDATE dialogue_logs SET " + ", ".join(fields) + " WHERE message_id = ?",
                                  values + [message_id])
            conn.commit()
        return int(cursor.rowcount or 0)

    def set_dialogue_feedback_status(self, log_id: str, status: str, note: str = "",
                                     by_user: str = "") -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            conn.execute("UPDATE dialogue_logs SET feedback_status=?, feedback_note=?, feedback_by=? WHERE id=?",
                         (status, note[:1000], by_user, log_id))
            conn.commit()
        return self.get_dialogue_log(log_id)

    def set_dialogue_bad_case(self, log_id: str, flag: bool) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            conn.execute("UPDATE dialogue_logs SET bad_case=? WHERE id=?", (1 if flag else 0, log_id))
            conn.commit()
        return self.get_dialogue_log(log_id)

    def dialogue_stats(self, days: int = 14) -> Dict[str, Any]:
        """统计日志（docs/18 §6.4.4）：九块聚合一次算完；没有数据也返回零值结构，不返回 null。

        链路块把「问答日志」与「精确查询试跑留痕」合起来算：两条链都是这套产品给出的答案，
        分开统计会让「规则链占多少」看不出真实分工。
        """
        days = max(1, min(int(days or 14), 90))
        today = time.strftime("%Y-%m-%d")
        start = time.strftime("%Y-%m-%d", time.localtime(time.time() - (days - 1) * 86400))
        rows = self.dialogue_logs_since(days)

        total = len(rows)
        succeeded = sum(1 for row in rows if row["status"] == "succeeded")
        no_hit = sum(1 for row in rows if row["status"] == "no_hit")
        failed = sum(1 for row in rows if row["status"] == "failed")
        runs = [int(row["run_ms"]) for row in rows if row.get("run_ms")]
        histogram = {"<2s": 0, "2-5s": 0, "5-10s": 0, ">10s": 0}
        for value in runs:
            seconds = value / 1000
            key = "<2s" if seconds < 2 else "2-5s" if seconds < 5 else "5-10s" if seconds < 10 else ">10s"
            histogram[key] += 1

        apps: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            name = str(row.get("app") or "内置问答链")
            slot = apps.setdefault(name, {"app": name, "dialogues": 0, "total_ms": 0, "counted": 0})
            slot["dialogues"] += 1
            if row.get("run_ms"):
                slot["total_ms"] += int(row["run_ms"])
                slot["counted"] += 1

        reasons: Dict[str, int] = {}
        for row in rows:
            if row["status"] == "failed":
                reason = str(row.get("error") or "服务异常").strip().splitlines()[0][:60] or "服务异常"
                reasons[reason] = reasons.get(reason, 0) + 1
        if no_hit:
            reasons["未命中知识库"] = no_hit

        up = sum(1 for row in rows if row.get("feedback") == "up")
        down = sum(1 for row in rows if row.get("feedback") == "down")
        states = Counter(str(row.get("feedback_status") or "待处理") for row in rows)
        # 待处理只数「用户真给了反馈、还没处理」的那些；已处理/已忽略是人工动作，照实计数。
        pending = sum(1 for row in rows
                      if row.get("feedback") and str(row.get("feedback_status") or "待处理") == "待处理")

        documents: Dict[str, int] = {}
        chunks: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            for resource in row.get("resources") or []:
                name = str(resource.get("document_name") or resource.get("document_id") or "")
                if name:
                    documents[name] = documents.get(name, 0) + 1
                # 热门知识按「引用定位串」聚合；老的朴素切片没有条款号与资料编号，
                # 定位串就是文件名，这时退一步用正文开头当标题，免得两个排行榜长得一模一样。
                locate = str(resource.get("citation") or "").strip()
                if not locate or locate == name:
                    locate = (str(resource.get("content") or "").strip().replace("\n", " ")[:40]
                              or str(resource.get("title_path") or "") or name)
                if locate:
                    slot = chunks.setdefault(locate, {"title": locate, "document_name": name,
                                                      "chunk_id": "", "hits": 0})
                    slot["hits"] += 1

        costs: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            model = str(row.get("model") or "未标注模型")
            slot = costs.setdefault(model, {"model": model, "total_tokens": 0, "calls": 0})
            slot["total_tokens"] += int(row.get("total_tokens") or 0)
            slot["calls"] += 1

        chains = {"rule": 0, "llm": 0, "fallback": 0, "auto_routed": 0, "user_routed": 0}
        # 只统计**问答**走的链路：精确查询试跑有它自己的留痕页，混进来会让占比失真。
        for row in rows:
            if str(row.get("chain")) == "rule":
                chains["rule"] += 1
            elif str(row.get("chain")) == "llm":
                chains["llm"] += 1
            routed = str(row.get("routed_by") or "")
            if routed == "fallback":
                chains["fallback"] += 1
            elif routed == "auto":
                chains["auto_routed"] += 1
            elif routed == "user":
                chains["user_routed"] += 1

        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            by_day.setdefault(str(row.get("day") or ""), []).append(row)
        trend = []
        for offset in range(days):
            day = time.strftime("%Y-%m-%d", time.localtime(time.time() - (days - 1 - offset) * 86400))
            day_rows = by_day.get(day) or []
            if not day_rows:
                trend.append({"day": day, "dialogues": None, "success_rate": None,
                              "avg_run_ms": None, "source": "dialogue"})
                continue
            ok = sum(1 for row in day_rows if row["status"] == "succeeded")
            day_runs = [int(row["run_ms"]) for row in day_rows if row.get("run_ms")]
            trend.append({"day": day, "dialogues": len(day_rows),
                          "success_rate": round(ok / len(day_rows) * 100, 1),
                          "avg_run_ms": int(sum(day_runs) / len(day_runs)) if day_runs else None,
                          "source": "dialogue"})

        return {
            "day": today,
            "window": {"days": days, "from": start, "to": today},
            "overview": {
                "dialogues": total,
                "active_users": len({str(row.get("user") or "") for row in rows if row.get("user")}),
                "avg_run_ms": int(sum(runs) / len(runs)) if runs else None,
                "success_rate": round(succeeded / total * 100, 1) if total else None,
                "total_tokens": sum(int(row.get("total_tokens") or 0) for row in rows),
                "no_hit": no_hit,
                "failed": failed,
            },
            "duration_histogram": histogram,
            "apps": sorted(({"app": slot["app"], "dialogues": slot["dialogues"],
                             "avg_run_ms": int(slot["total_ms"] / slot["counted"]) if slot["counted"] else None}
                            for slot in apps.values()),
                           key=lambda item: -item["dialogues"]),
            "failures": {"total": failed + no_hit, "by_reason": reasons},
            "feedback": {"up": up, "down": down,
                         "good_rate": round(up / (up + down) * 100, 1) if (up + down) else None,
                         "down_ratio": round(down / total * 100, 1) if total else None,
                         "pending": states.get("待处理", 0), "handled": states.get("已处理", 0),
                         "ignored": states.get("已忽略", 0)},
            "hot_documents": [{"document_name": name, "hits": hits}
                              for name, hits in sorted(documents.items(), key=lambda kv: -kv[1])[:20]],
            "hot_chunks": sorted(chunks.values(), key=lambda item: -item["hits"])[:20],
            "cost": sorted(({"model": slot["model"], "total_tokens": slot["total_tokens"],
                             "calls": slot["calls"]} for slot in costs.values()),
                           key=lambda item: -item["total_tokens"]),
            "chains": chains,
            "trend": trend,
            "sources": {"today": "realtime"},
            "backfill": {"status": "统计只覆盖有日志的日期；日志之前的问答不在统计里。"},
        }


    # ------------------------------------------------------------ 参数中心（ADR-D80）
    def list_param_values(self) -> Dict[str, Any]:
        """只返回**被改过**的参数；默认值不落库（见 params.py 的说明）。"""
        rows = self.connect().execute("SELECT key, value FROM param_values").fetchall()
        out: Dict[str, Any] = {}
        for row in rows:
            try:
                out[str(row["key"])] = json.loads(row["value"])
            except (TypeError, ValueError):
                continue
        return out

    def set_param_value(self, key: str, value: Any, user: str, effect: str,
                        applied_at: Optional[str] = None) -> None:
        at = now()
        applied = applied_at if applied_at is not None else ("" if effect == "restart" else at)
        with self.connect() as conn:
            conn.execute("DELETE FROM param_values WHERE key = ?", (key,))
            conn.execute(
                "INSERT INTO param_values (key,value,effect,updated_by,updated_at,applied_at)"
                " VALUES (?,?,?,?,?,?)",
                (key, json.dumps(value, ensure_ascii=False), effect, user, at, applied))

    @staticmethod
    def _param_change_row(row: Any) -> Dict[str, Any]:
        def parse(raw: Any) -> Any:
            try:
                return json.loads(raw)
            except (TypeError, ValueError):
                return raw

        return {
            "id": str(row["id"]),
            "key": str(row["key"] or ""),
            "group_key": str(row["group_key"] or ""),
            "label": str(row["label"] or ""),
            "before": parse(row["before_value"]),
            "after": parse(row["after_value"]),
            "effect": str(row["effect"] or ""),
            "changed_by": str(row["changed_by"] or ""),
            "changed_at": str(row["changed_at"] or ""),
            "applied_at": str(row["applied_at"] or ""),
            "config_sha": str(row["config_sha"] or ""),
            "rollback_of": str(row["rollback_of"] or ""),
            "note": str(row["note"] or ""),
        }

    def add_param_change(self, *, key: str, group_key: str, label: str, before: Any, after: Any,
                         effect: str, changed_by: str, config_sha: str = "",
                         rollback_of: str = "", note: str = "") -> Dict[str, Any]:
        record_id = new_id("pch")
        at = now()
        applied = "" if effect == "restart" else at
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO param_changes"
                " (id,key,group_key,label,before_value,after_value,effect,changed_by,"
                "  changed_at,applied_at,config_sha,rollback_of,note)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record_id, key, group_key, label,
                 json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False),
                 effect, changed_by, at, applied, config_sha, rollback_of, note[:500]))
        return {
            "id": record_id, "key": key, "group_key": group_key, "label": label,
            "before": before, "after": after, "effect": effect, "changed_by": changed_by,
            "changed_at": at, "applied_at": applied, "config_sha": config_sha,
            "rollback_of": rollback_of, "note": note[:500],
        }

    def list_param_changes(self, key: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM param_changes"
        params: List[Any] = []
        if key:
            sql += " WHERE key = ?"
            params.append(key)
        sql += _desc_recent("changed_at") + " LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        rows = self.connect().execute(sql, params).fetchall()
        return [self._param_change_row(row) for row in rows]

    def get_param_change(self, change_id: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute(
            "SELECT * FROM param_changes WHERE id = ?", (change_id,)).fetchone()
        return self._param_change_row(row) if row else None

    # ---------------- 接口核验留痕（ADR-D81）：与参数变更分账，一个记「谁改了配置」，一个记「谁核验过链路」

    @staticmethod
    def _interface_check_row(row: Any) -> Dict[str, Any]:
        return {
            "id": str(row["id"]),
            "run_id": str(row["run_id"] or ""),
            "group_key": str(row["group_key"] or ""),
            "target": str(row["target"] or ""),
            "ok": bool(row["ok"]),
            "skipped": bool(row["skipped"]),
            "latency_ms": int(row["latency_ms"] or 0),
            "detail": str(row["detail"] or ""),
            "checked_by": str(row["checked_by"] or ""),
            "checked_at": str(row["checked_at"] or ""),
        }

    def add_interface_check(self, *, run_id: str, group_key: str, target: str, ok: bool,
                            skipped: bool, latency_ms: int, detail: str,
                            checked_by: str) -> Dict[str, Any]:
        record_id = new_id("ich")
        at = now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO interface_checks"
                " (id,run_id,group_key,target,ok,skipped,latency_ms,detail,checked_by,checked_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (record_id, run_id, group_key, target, 1 if ok else 0, 1 if skipped else 0,
                 int(latency_ms), str(detail)[:500], checked_by, at))
        return {"id": record_id, "run_id": run_id, "group_key": group_key, "target": target,
                "ok": bool(ok), "skipped": bool(skipped), "latency_ms": int(latency_ms),
                "detail": str(detail)[:500], "checked_by": checked_by, "checked_at": at}

    def list_interface_checks(self, limit: int = 30, run_id: str = "") -> List[Dict[str, Any]]:
        sql = "SELECT * FROM interface_checks"
        params: List[Any] = []
        if run_id:
            sql += " WHERE run_id = ?"
            params.append(run_id)
        sql += _desc_recent("checked_at") + " LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        rows = self.connect().execute(sql, params).fetchall()
        return [self._interface_check_row(row) for row in rows]

    # ---------------- 操作审计（ADR-D82）：写操作一律留痕，七要素一条不少
    # 与业务明细分账（审计查「谁动过」，明细查「改成什么」）；这张表只增不改，
    # 唯一的删除入口是 prune_audit，且它自己必须留一条记录。

    @staticmethod
    def _audit_log_row(row: Any) -> Dict[str, Any]:
        action = f"{str(row['method'] or '').upper()} {str(row['route'] or '')}".strip()
        return {
            "id": str(row["id"]),
            "at": str(row["at"] or ""),
            "username": str(row["username"] or ""),
            "role": str(row["role"] or ""),
            "ip": str(row["ip"] or ""),
            "method": str(row["method"] or ""),
            "route": str(row["route"] or ""),
            "action": action,
            "target": str(row["target"] or ""),
            "result": str(row["result"] or ""),
            "status_code": int(row["status_code"] or 0),
            "detail": str(row["detail"] or ""),
        }

    def add_audit(self, *, username: str, role: str, ip: str, method: str, route: str,
                  target: str, result: str, status_code: int, detail: str = "",
                  at: str = "") -> Dict[str, Any]:
        record_id = new_id("aud")
        stamp = at or now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO audit_logs"
                " (id,at,username,role,ip,method,route,target,result,status_code,detail)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (record_id, stamp, username, role, ip, method.upper(), route,
                 target, result, int(status_code), str(detail)[:200]))
        return {"id": record_id, "at": stamp, "username": username, "role": role, "ip": ip,
                "method": method.upper(), "route": route, "action": f"{method.upper()} {route}".strip(),
                "target": target, "result": result, "status_code": int(status_code),
                "detail": str(detail)[:200]}

    @staticmethod
    def _audit_where(start: str = "", end: str = "", username: str = "",
                     action: str = "", result: str = "") -> tuple[str, List[Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if start:
            clauses.append("at >= ?")
            params.append(start)
        if end:
            clauses.append("at <= ?")
            params.append(end)
        if username:
            clauses.append("username = ?")
            params.append(username)
        if result:
            clauses.append("result = ?")
            params.append(result)
        if action.strip():
            text = action.strip()
            if " " in text:
                verb, _, route = text.partition(" ")
                clauses.append("method = ? AND route = ?")
                params.extend([verb.upper(), route.strip()])
            else:
                clauses.append("route LIKE ?")
                params.append(text + "%")
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    def list_audit(self, *, start: str = "", end: str = "", username: str = "",
                   action: str = "", result: str = "", limit: int = 100,
                   offset: int = 0) -> List[Dict[str, Any]]:
        where, params = self._audit_where(start, end, username, action, result)
        sql = "SELECT * FROM audit_logs" + where + _desc_recent("at") + " LIMIT ? OFFSET ?"
        # 上限给到 5 万：导出走的就是这个方法（分页 500 的限制在接口层），别在这里把导出截断
        params = [*params, max(1, min(int(limit), 50000)), max(0, int(offset))]
        rows = self.connect().execute(sql, params).fetchall()
        return [self._audit_log_row(row) for row in rows]

    def count_audit(self, *, start: str = "", end: str = "", username: str = "",
                    action: str = "", result: str = "") -> int:
        where, params = self._audit_where(start, end, username, action, result)
        row = self.connect().execute("SELECT COUNT(*) AS n FROM audit_logs" + where, params).fetchone()
        return int(row["n"] if row else 0)

    def audit_facets(self) -> Dict[str, Any]:
        """筛选项与覆盖期：动作清单 / 账号清单 / 四档计数 / 最早最晚一条。"""
        conn = self.connect()
        actions = [{"action": f"{str(row['method'] or '').upper()} {str(row['route'] or '')}".strip(),
                    "count": int(row["n"] or 0)}
                   for row in conn.execute(
                       "SELECT method, route, COUNT(*) AS n FROM audit_logs"
                       " GROUP BY method, route ORDER BY n DESC, route").fetchall()]
        users = [{"username": str(row["username"] or ""), "count": int(row["n"] or 0)}
                 for row in conn.execute(
                     "SELECT username, COUNT(*) AS n FROM audit_logs"
                     " GROUP BY username ORDER BY n DESC").fetchall()]
        results = {str(row["result"] or ""): int(row["n"] or 0)
                   for row in conn.execute(
                       "SELECT result, COUNT(*) AS n FROM audit_logs GROUP BY result").fetchall()}
        bounds = conn.execute(
            "SELECT MIN(at) AS first_at, MAX(at) AS last_at, COUNT(*) AS total FROM audit_logs"
        ).fetchone()
        return {"actions": actions, "users": users, "results": results,
                "first_at": str((bounds["first_at"] if bounds else "") or ""),
                "last_at": str((bounds["last_at"] if bounds else "") or ""),
                "total": int((bounds["total"] if bounds else 0) or 0)}

    def prune_audit(self, cutoff: str, *, days: Optional[List[str]] = None,
                    by: str = "", role: str = "", ip: str = "") -> Dict[str, Any]:
        """删掉早于 `cutoff` 的记录，**并且自己留一条记录**（ADR-D82 ⑦）。

        留痕表一旦能被静默清空，「留痕」就是摆设——所以清理只在库里做，且删了多少、
        剩多少都写进那条 `audit.prune` 记录，事后可查。

        **D88 起多一道前置校验**：待删区间的**每一天**都必须已有归档台账，缺哪天就整批
        拒绝并列出日期（`ValueError`，一条都不删）。没有这道校验，「只增不删」只是口号。
        `days` 由调用方用 `audit.daily_ranges(最早一条, cutoff)` 切出来；这里还要自己核对
        「起止与待删区间**一致**、天数对得上」，免得调用方少传几天就把校验绕过去。
        """
        with self.connect() as conn:
            head = conn.execute(
                "SELECT MIN(at) AS first_at, COUNT(*) AS n FROM audit_logs WHERE at < ?",
                (cutoff,)).fetchone()
            before = int((head["n"] if head else 0) or 0)
            if before <= 0:
                remaining = int(conn.execute(
                    "SELECT COUNT(*) AS n FROM audit_logs").fetchone()["n"] or 0)
                # D82 ⑦「清理本身必须留一条记录」对**零条**同样成立：没有可删的不等于没有
                # 执行过清理。若这里直接 return，事后问「今天到底清过没有」就无从查证，
                # 「不许静默删」会退化成「删了也没人知道」的同义词。（离线自检抓到，D90 ⑤）
                record = self.add_audit(
                    username=by, role=role, ip=ip, method="POST", route="/api/audit/prune",
                    target=f"早于 {cutoff}", result="ok", status_code=200,
                    detail=f"清理 0 条，剩余 {remaining} 条（早于 {cutoff} 的记录为 0，未删任何记录）")
                return {"cutoff": cutoff, "deleted": 0, "remaining": remaining,
                        "days": [], "checked": 0, "record": record,
                        "note": "早于保留期的记录为 0 条，未做任何删除"}
            first_at = str((head["first_at"] if head else "") or "")[:10]
            last_at = str(cutoff or "")[:10]
            wanted = [str(day) for day in (days or [])]
            if not wanted:
                raise ValueError(
                    f"清理前必须先归档：待删区间 {first_at} ~ {last_at} 尚未归档（缺整天台账）")
            if wanted[0] != first_at or wanted[-1] != last_at:
                raise ValueError(
                    f"归档校验区间与待删区间不一致：给的是 {wanted[0]} ~ {wanted[-1]}，"
                    f"实际待删 {first_at} ~ {last_at}")
            if len(wanted) != _day_span(first_at, last_at):
                raise ValueError(
                    f"归档校验日期不连续：{first_at} ~ {last_at} 共 "
                    f"{_day_span(first_at, last_at)} 天，只给了 {len(wanted)} 天")
            covered = {str(row["day"] or "") for row in conn.execute(
                "SELECT day FROM audit_archives WHERE day >= ? AND day <= ?",
                (first_at, last_at)).fetchall()}
            missing = [day for day in wanted if day not in covered]
            if missing:
                raise ValueError(
                    f"清理被拒：{first_at} ~ {last_at} 中有 {len(missing)} 天没有归档产物，"
                    f"一条都不能删。缺：{'、'.join(missing)}")
            conn.execute("DELETE FROM audit_logs WHERE at < ?", (cutoff,))
            remaining = int(conn.execute(
                "SELECT COUNT(*) AS n FROM audit_logs").fetchone()["n"] or 0)
        record = self.add_audit(
            username=by, role=role, ip=ip, method="POST", route="/api/audit/prune",
            target=f"早于 {cutoff}", result="ok", status_code=200,
            detail=f"清理 {before} 条，剩余 {remaining} 条（{first_at}~{last_at} 已归档 {len(wanted)} 天）")
        return {"cutoff": cutoff, "deleted": before, "remaining": remaining,
                "days": [first_at, last_at] if first_at != last_at else [first_at],
                "checked": len(wanted), "record": record}

    # ------------------------------------------------------------------ 审计归档（D88）

    @staticmethod
    def _archive_row(row: Any) -> Dict[str, Any]:
        """`verify_ok` 的 -1 必须原样留到前端：「没验过」不能显示成「验过但坏了」。"""
        if row is None:
            return {}
        data = {key: row[key] for key in row.keys()}
        return {
            "day": str(data.get("day") or ""),
            "count": int(data.get("count") or 0),
            "bytes": int(data.get("bytes") or 0),
            "sha256": str(data.get("sha256") or ""),
            "path": str(data.get("path") or ""),
            "operator": str(data.get("operator") or ""),
            "created_at": str(data.get("created_at") or ""),
            "verify_ok": int(data.get("verify_ok", -1) if data.get("verify_ok") is not None else -1),
            "verified_at": str(data.get("verified_at") or ""),
            "verify_detail": str(data.get("verify_detail") or ""),
        }

    def get_audit_archive(self, day: str) -> Dict[str, Any]:
        row = self.connect().execute(
            "SELECT * FROM audit_archives WHERE day = ?", (str(day or ""),)).fetchone()
        return self._archive_row(row)

    def add_audit_archive(self, *, day: str, count: int, size: int, sha256: str, path: str,
                          operator: str = "", created_at: str = "", verify_ok: int = -1,
                          verify_detail: str = "") -> Dict[str, Any]:
        """登记一天产物。**同一天已有台账就原样返回**，不改写——产物没被重写，台账也不能变。"""
        key = str(day or "")
        existing = self.get_audit_archive(key)
        if existing:
            return existing
        stamp = created_at or now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO audit_archives"
                " (day,count,bytes,sha256,path,operator,created_at,verify_ok,verified_at,verify_detail)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (key, int(count), int(size), sha256, path, operator, stamp,
                 int(verify_ok), stamp if int(verify_ok) >= 0 else "", str(verify_detail)[:200]))
        return self.get_audit_archive(key)

    def list_audit_archives(self, *, start: str = "", end: str = "", limit: int = 120,
                            offset: int = 0) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if start:
            clauses.append("day >= ?")
            params.append(str(start)[:10])
        if end:
            clauses.append("day <= ?")
            params.append(str(end)[:10])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self.connect().execute(
            "SELECT * FROM audit_archives" + where + " ORDER BY day DESC LIMIT ? OFFSET ?",
            [*params, max(1, min(int(limit), 1000)), max(0, int(offset))]).fetchall()
        return [self._archive_row(row) for row in rows]

    def count_audit_archives(self, *, start: str = "", end: str = "") -> int:
        clauses: List[str] = []
        params: List[Any] = []
        if start:
            clauses.append("day >= ?")
            params.append(str(start)[:10])
        if end:
            clauses.append("day <= ?")
            params.append(str(end)[:10])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        row = self.connect().execute(
            "SELECT COUNT(*) AS n FROM audit_archives" + where, params).fetchone()
        return int(row["n"] if row else 0)

    def audit_archive_days(self, start: str, end: str) -> List[str]:
        """区间内已归档的日子（升序）——prune 的前置校验与界面提示都读它。"""
        rows = self.connect().execute(
            "SELECT day FROM audit_archives WHERE day >= ? AND day <= ? ORDER BY day",
            (str(start or "")[:10], str(end or "")[:10])).fetchall()
        return [str(row["day"] or "") for row in rows]

    def mark_audit_archive_verified(self, day: str, ok: bool, detail: str = "") -> Dict[str, Any]:
        """复验结果落台账：`verify_ok` 三态（-1 没验 / 1 通过 / 0 不符），与备份台账同一约定。"""
        with self.connect() as conn:
            conn.execute(
                "UPDATE audit_archives SET verify_ok = ?, verified_at = ?, verify_detail = ?"
                " WHERE day = ?",
                (1 if ok else 0, now(), str(detail)[:200], str(day or "")))
        return self.get_audit_archive(day)

    def audit_archive_summary(self) -> Dict[str, Any]:
        conn = self.connect()
        bounds = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(count),0) AS rows_archived,"
            " COALESCE(SUM(bytes),0) AS bytes, MIN(day) AS first_day, MAX(day) AS last_day"
            " FROM audit_archives").fetchone()
        states = {int(row["verify_ok"]): int(row["n"] or 0) for row in conn.execute(
            "SELECT verify_ok, COUNT(*) AS n FROM audit_archives GROUP BY verify_ok").fetchall()}
        return {
            "days": int((bounds["n"] if bounds else 0) or 0),
            "rows": int((bounds["rows_archived"] if bounds else 0) or 0),
            "bytes": int((bounds["bytes"] if bounds else 0) or 0),
            "first_day": str((bounds["first_day"] if bounds else "") or ""),
            "last_day": str((bounds["last_day"] if bounds else "") or ""),
            "verified": states.get(1, 0),
            "broken": states.get(0, 0),
            "unverified": states.get(-1, 0),
        }

    # ------------------------------------------------------------------ 备份台账（D83）

    @staticmethod
    def _backup_row(row: Any) -> Dict[str, Any]:
        """`verify_ok` / `drill_ok` 的 -1 必须原样留到前端：「没验过」不能显示成「验过且失败」。"""
        return {
            "id": str(row["id"]),
            "kind": str(row["kind"] or "full"),
            "created_at": str(row["created_at"] or ""),
            "operator": str(row["operator"] or ""),
            "objects": [item for item in str(row["objects"] or "").split(",") if item],
            "base": str(row["base"] or ""),
            "file_count": int(row["file_count"] or 0),
            "size_bytes": int(row["size_bytes"] or 0),
            "checksum": str(row["checksum"] or ""),
            "path": str(row["path"] or ""),
            "verified_at": str(row["verified_at"] or ""),
            "verify_ok": -1 if row["verify_ok"] is None else int(row["verify_ok"]),
            "drill_at": str(row["drill_at"] or ""),
            "drill_ok": -1 if row["drill_ok"] is None else int(row["drill_ok"]),
            "rotated": bool(int(row["rotated"] or 0)),
        }

    def add_backup(self, *, ident: str, kind: str, created_at: str, operator: str,
                   objects: Iterable[str], base: str, file_count: int, size_bytes: int,
                   checksum: str, path: str) -> Dict[str, Any]:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO backup_records"
                " (id,kind,created_at,operator,objects,base,file_count,size_bytes,checksum,path,"
                " verified_at,verify_ok,drill_at,drill_ok,rotated)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,'',-1,'',-1,0)",
                (ident, kind if kind in ("full", "incremental") else "full", created_at, operator,
                 ",".join(objects), base, int(file_count), int(size_bytes), checksum, path))
        return self.get_backup(ident) or {}

    def get_backup(self, ident: str) -> Optional[Dict[str, Any]]:
        row = self.connect().execute(
            "SELECT * FROM backup_records WHERE id = ?", (ident,)).fetchone()
        return self._backup_row(row) if row else None

    def list_backups(self, *, limit: int = 200, kind: str = "") -> List[Dict[str, Any]]:
        sql = "SELECT * FROM backup_records"
        params: List[Any] = []
        if kind:
            sql += " WHERE kind = ?"
            params.append(kind)
        sql += _desc_recent("created_at") + " LIMIT ?"
        params.append(max(1, min(int(limit), 1000)))
        return [self._backup_row(row) for row in self.connect().execute(sql, params).fetchall()]

    def mark_verified(self, ident: str, ok: bool, at: str = "") -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE backup_records SET verify_ok = ?, verified_at = ? WHERE id = ?",
                (1 if ok else 0, at or now(), ident))

    def mark_drill(self, ident: str, ok: bool, at: str = "") -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE backup_records SET drill_ok = ?, drill_at = ? WHERE id = ?",
                (1 if ok else 0, at or now(), ident))

    def mark_rotated(self, idents: Iterable[str]) -> int:
        """轮转只打标记不物理删——台账要能回答「这份备份去哪了」。"""
        rows = [str(item) for item in idents if item]
        if not rows:
            return 0
        marks = ",".join("?" for _ in rows)
        with self.connect() as conn:
            conn.execute(f"UPDATE backup_records SET rotated = 1 WHERE id IN ({marks})", rows)
        return len(rows)

    def backup_summary(self) -> Dict[str, Any]:
        """台账汇总：只算未轮转的（轮转掉的不该再计入「现在有几份可恢复」）。"""
        conn = self.connect()
        by_kind: Dict[str, Dict[str, int]] = {}
        for row in conn.execute(
                "SELECT kind, COUNT(*) AS n, SUM(size_bytes) AS bytes FROM backup_records"
                " WHERE rotated = 0 GROUP BY kind").fetchall():
            by_kind[str(row["kind"] or "")] = {"count": int(row["n"] or 0),
                                               "bytes": int(row["bytes"] or 0)}
        last_at: Dict[str, str] = {}
        for kind in ("full", "incremental"):
            row = conn.execute(
                "SELECT created_at FROM backup_records WHERE kind = ? AND rotated = 0"
                + _desc_recent("created_at") + " LIMIT 1", (kind,)).fetchone()
            last_at[kind] = str(row["created_at"] or "") if row else ""
        bad = conn.execute(
            "SELECT COUNT(*) AS n FROM backup_records"
            " WHERE rotated = 0 AND (verify_ok = 0 OR drill_ok = 0)").fetchone()
        unverified = conn.execute(
            "SELECT COUNT(*) AS n FROM backup_records"
            " WHERE rotated = 0 AND verify_ok = -1").fetchone()
        total = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(size_bytes),0) AS bytes FROM backup_records"
            " WHERE rotated = 0").fetchone()
        return {
            "by_kind": by_kind,
            "last_full": last_at["full"],
            "last_incremental": last_at["incremental"],
            "bad": int(bad["n"] or 0),
            "unverified": int(unverified["n"] or 0),
            "total": int(total["n"] or 0),
            "total_bytes": int(total["bytes"] or 0),
        }

    # ---------------------------------------------------------------- 覆盖探针（ADR-D87）
    @staticmethod
    def _probe_row(row: Any) -> Dict[str, Any]:
        return {
            "probe_id": row["probe_id"],
            "dataset_id": row["dataset_id"],
            "document_id": row["document_id"],
            "doc_no": row["doc_no"] or "",
            "version": row["version"] or "",
            "clause_no": row["clause_no"] or "",
            "category": row["category"] or "",
            "question": row["question"],
            "variant_of": row["variant_of"] or "",
            "mandatory": bool(row["mandatory"]),
            "source": row["source"] or "",
            "created_at": row["created_at"] or "",
        }

    def replace_probes(self, document_id: str, dataset_id: str,
                       items: Iterable[Dict[str, Any]]) -> int:
        """把一份资料的探针整份替换（先删后插）。

        探针是**设计物**不是流水：条款变了就该整份重来。按 `probe_id` 主键插，
        同一条款同一问句重跑仍是同一 ID，所以「重生成」不会被误读成「新增了一批题」。
        """
        rows = list(items)
        at = now()
        with self.connect() as conn:
            conn.execute("DELETE FROM probe_items WHERE document_id = ?", (document_id,))
            if rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO probe_items (probe_id, dataset_id, document_id, doc_no,"
                    " version, clause_no, category, question, variant_of, mandatory, source, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [
                        (item["probe_id"], dataset_id, document_id, item.get("doc_no", ""),
                         item.get("version", ""), item.get("clause_no", ""), item.get("category", ""),
                         item["question"], item.get("variant_of", ""),
                         1 if item.get("mandatory") else 0, item.get("source", "clause-scan"), at)
                        for item in rows
                    ],
                )
        return len(rows)

    def list_probes(self, document_id: str, *, category: str = "",
                    include_variants: bool = True, limit: int = 500) -> List[Dict[str, Any]]:
        """列一份资料的探针（母题在前）。"""
        where = ["document_id = ?"]
        args: List[Any] = [document_id]
        if category:
            where.append("category = ?")
            args.append(category)
        if not include_variants:
            where.append("variant_of = ''")
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM probe_items WHERE " + " AND ".join(where) +
                " ORDER BY mandatory DESC, clause_no, variant_of LIMIT " + str(int(limit)),
                tuple(args)).fetchall()
        return [self._probe_row(row) for row in rows]

    def probe_facets(self, document_id: str) -> Dict[str, Any]:
        """一份资料的探针统计：母题数 / 变体数 / 必抽数 / 类别分布。"""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT category, variant_of, mandatory, COUNT(*) AS n"
                " FROM probe_items WHERE document_id = ?"
                " GROUP BY category, variant_of, mandatory",
                (document_id,)).fetchall()
        masters = sum(int(r["n"]) for r in rows if not (r["variant_of"] or ""))
        variants = sum(int(r["n"]) for r in rows if (r["variant_of"] or ""))
        mandatory = sum(int(r["n"]) for r in rows if int(r["mandatory"] or 0))
        by_category: Dict[str, int] = {}
        for r in rows:
            key = str(r["category"] or "")
            by_category[key] = by_category.get(key, 0) + int(r["n"])
        return {"masters": masters, "variants": variants, "total": masters + variants,
                "mandatory": mandatory, "by_category": by_category}

    def probe_clause_counts(self, *, dataset_id: str = "",
                            document_id: str = "") -> Dict[str, Dict[str, Any]]:
        """按资料统计「条款总数 / 已探针条款数」，并带回 `doc_no` 与有效片数。

        分母口径（ADR-D87）：`available=1` 且 `clause_no` 非空，**按条款去重不按片数**——
        同一条款被二次切分成多片（`part_total>1`）只算一条，否则长条款会放大覆盖率。

        另带回一条 `chunks`（该资料的**有效片数**，不看条款号）：只给「无条款号」的资料用。
        界面对这类资料必须显「无条款号，需重解析 + N 片」而**不是覆盖率 0%**
        （`docs/16` §2-21 第 5 条）——不给片数，运营看不出是「没解析」还是「解析了个空」。

        `doc_no` 顺带取出来（`MIN(doc_no)`）是为了让界面能把「覆盖探针」与记分卡的
        「问答探针」按资料编号对上号；`documents` 表本身没有这一列，编号只存在于切片上。
        """
        where = ["available = 1", "clause_no <> ''"]
        args: List[Any] = []
        chunk_where = ["available = 1"]
        chunk_args: List[Any] = []
        for column, value in (("dataset_id", dataset_id), ("document_id", document_id)):
            if value:
                where.append(f"{column} = ?")
                args.append(value)
                chunk_where.append(f"{column} = ?")
                chunk_args.append(value)
        clause_sql = ("SELECT document_id, COUNT(DISTINCT clause_no) AS n,"
                      " COALESCE(MIN(doc_no), '') AS doc_no FROM chunks"
                      " WHERE " + " AND ".join(where) + " GROUP BY document_id")
        chunk_sql = ("SELECT document_id, COUNT(*) AS n FROM chunks"
                     " WHERE " + " AND ".join(chunk_where) + " GROUP BY document_id")
        covered_sql = ("SELECT document_id, COUNT(DISTINCT clause_no) AS n FROM probe_items"
                       " WHERE clause_no <> ''" +
                       (" AND dataset_id = ?" if dataset_id else "") +
                       (" AND document_id = ?" if document_id else "") +
                       " GROUP BY document_id")
        with self.connect() as conn:
            clause_rows = conn.execute(clause_sql, tuple(args)).fetchall()
            chunk_rows = conn.execute(chunk_sql, tuple(chunk_args)).fetchall()
            covered_rows = conn.execute(covered_sql, tuple(args)).fetchall()

        def blank() -> Dict[str, Any]:
            return {"clauses": 0, "covered": 0, "chunks": 0, "doc_no": ""}

        out: Dict[str, Dict[str, Any]] = {}
        for row in chunk_rows:
            item = out.setdefault(str(row["document_id"]), blank())
            item["chunks"] = int(row["n"] or 0)
        for row in clause_rows:
            item = out.setdefault(str(row["document_id"]), blank())
            item["clauses"] = int(row["n"] or 0)
            item["doc_no"] = str(row["doc_no"] or "")
        for row in covered_rows:
            item = out.setdefault(str(row["document_id"]), blank())
            item["covered"] = int(row["n"] or 0)
        return out

    def probe_summary(self) -> Dict[str, Any]:
        """全库探针概览（KPI 用）。"""
        with self.connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS n FROM probe_items").fetchone()
            masters = conn.execute(
                "SELECT COUNT(*) AS n FROM probe_items WHERE variant_of = ''").fetchone()
            mandatory = conn.execute(
                "SELECT COUNT(*) AS n FROM probe_items WHERE mandatory = 1").fetchone()
            docs = conn.execute(
                "SELECT COUNT(DISTINCT document_id) AS n FROM probe_items").fetchone()
        return {"documents": int(docs["n"] or 0), "total": int(total["n"] or 0),
                "masters": int(masters["n"] or 0), "mandatory": int(mandatory["n"] or 0)}

    def clause_texts(self, document_id: str) -> List[Dict[str, Any]]:
        """按条款汇总切片，给探针生成用（ADR-D87）。

        探针问句模板只用到「资料编号 + 版本 + 条款号」，所以这里**不需要拼整段正文**——
        只要一个能判类别的标题（`title_path` 为空时退回该条款正文前 80 字）。
        好处是不会碰到 MySQL `GROUP_CONCAT` 的 1024 字节截断，也不会把几千字正文搬进内存。
        """
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT clause_no,"
                " MIN(COALESCE(NULLIF(title_path,''), SUBSTR(content,1,80))) AS heading,"
                " MIN(doc_no) AS doc_no, MIN(version) AS version,"
                " COUNT(*) AS parts, MIN(seq) AS first_seq"
                " FROM chunks WHERE document_id = ? AND available = 1 AND clause_no <> ''"
                " GROUP BY clause_no ORDER BY MIN(seq)",
                (document_id,)).fetchall()
        return [
            {"clause_no": str(row["clause_no"] or ""), "heading": str(row["heading"] or ""),
             "doc_no": str(row["doc_no"] or ""), "version": str(row["version"] or ""),
             "parts": int(row["parts"] or 0)}
            for row in rows
        ]


def content_hash(model: str, text: str) -> str:
    return hashlib.sha1((model + "\u0000" + text).encode("utf-8")).hexdigest()
