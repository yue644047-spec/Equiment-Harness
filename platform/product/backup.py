"""数据备份与恢复（ADR-D83 / docs/16 §2-17）：四类对象、校验值台账、隔离环境演练。

设计要点（别改回去）：

1. **一次备份 = 一个目录 + 一份 manifest**。四类对象里有目录树、有单文件、有需要一致性快照的
   SQLite，散着拷没法回答「这一份备份完整吗」。manifest 逐文件记 `sha256` + 体积 + 关键表条数，
   备份完把整体校验值一次算出并登记台账；**验备份就是重算校验值**，不靠人记得上次备了哪些。
2. **向量索引不备份**（报告原文就是「属可重建对象」）。切片向量与图谱落盘都能从关系库 + 原文
   重建，把它们塞进备份只会让体积翻几倍、恢复更慢。台账里照样列这一类并标 `rebuildable`——
   **列出来是为了说清「它不需要备」，不是假装备了**。
3. **增量仍完整备数据库**。数据库才几十 MB，增量省的是大文件的重复拷贝；数据库只备变化部分
   会让「半份备份」看起来像一份完整的，恢复时才炸。故增量 = 完整 DB + 自基线以来变化的原始文件，
   且必须叠加在基线全量上才能恢复。
4. **恢复演练只还原到临时目录**。演练是证明「备出来的东西能还原、还原后数对得上」，不是真恢复。
   演练动生产数据，等于把「有没有备份」的风险换成「演练会不会搞坏」的风险。
5. **抽样检索结果进 manifest**。报告判据里有「抽样检索结果与备份前一致」，没有基线就无从比对；
   故备份时把固定问句的命中片段 id 存进 manifest，演练还原后重跑同样问句比对。

本模块**不 import server，也不 import fastapi**：目录、库路径、抽样回调都由调用方传进来。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

#: 四类对象，顺序 = 报告的**恢复优先级**（配置 → 关系数据库 → 原始文件 → 向量索引）
OBJECTS: List[Dict[str, Any]] = [
    {"key": "config", "label": "配置", "order": 1, "rebuildable": False,
     "hint": "产品配置（含模型接入配置片段）；恢复优先级最高——配置不对，数据对了也起不来"},
    {"key": "db", "label": "关系数据库", "order": 2, "rebuildable": False,
     "hint": "资料台账 / 文档与切片元数据 / 会话与消息 / 评价 / 缺陷与探针 / 参数与模型配置"},
    {"key": "files", "label": "原始文件", "order": 3, "rebuildable": False,
     "hint": "资料原文、解析产物与图片视频预览图；按 sha256 判重，增量只拷变化的部分"},
    {"key": "vector", "label": "向量索引", "order": 4, "rebuildable": True,
     "hint": "切片向量与图谱落盘属可重建对象：元数据随关系库备份，恢复时按前两项重建而非直接还原"},
]

#: 台账要比对的关键表（缺表记 0，老库不报错）。前两项是报告点名的判据：资料台账条数、切片数
COUNT_TABLES = ("datasets", "documents", "chunks", "conversations", "messages",
                "dialogue_logs", "param_values", "param_changes", "audit_logs",
                "assets", "interface_checks", "biz_query_logs", "memories",
                "gaps", "defect_states", "receipts", "qa_rules")

MANIFEST_NAME = "manifest.json"
KINDS = ("full", "incremental")

#: 抽样问句：固定问句 + 固定排序，结果只取决于库内容，与模型是否在线无关
SAMPLE_QUESTIONS = ("巡检", "缺陷", "参数", "试验", "报告")


def now_stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def db_counts(db_path: Path) -> Dict[str, int]:
    """关键表条数。读不到的表记 0——老库缺表不该让备份失败，但也不该装作有。

    路径不存在时**直接返回全 0，绝不 connect**：sqlite3 连一个不存在的路径会顺手建个空库，
    演练时那等于在临时目录里造出一个「看起来还原成功」的空库。
    """
    out: Dict[str, int] = {table: 0 for table in COUNT_TABLES}
    path = Path(db_path)
    if not path.exists():
        return out
    conn = sqlite3.connect(str(path))
    try:
        names = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for table in COUNT_TABLES:
            if table not in names:
                out[table] = 0
                continue
            out[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] or 0)
    finally:
        conn.close()
    return out


def sample_hits(db_path: Path, questions: Iterable[str] = SAMPLE_QUESTIONS,
                limit: int = 5) -> List[Dict[str, Any]]:
    """确定性「抽样检索」：SQL 关键词匹配 + 按 id 排序，记录命中的切片 id。

    **不调模型**：备份与演练不该因为 embedding 服务没起就失败；这里验的是「数据在不在、
    一不一样」，不是「模型排得好不好」。库还没切片时返回各问句的空命中，照样进校验值。
    """
    out: List[Dict[str, Any]] = []
    path = Path(db_path)
    if not path.exists():
        return out
    conn = sqlite3.connect(str(path))
    try:
        names = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "chunks" not in names:
            return out
        for question in questions:
            rows = conn.execute(
                "SELECT id, doc_no, clause_no, title_path FROM chunks"
                " WHERE content LIKE ? ORDER BY id LIMIT ?",
                (f"%{question}%", int(limit))).fetchall()
            hits = [str(row[0]) for row in rows]
            # `cited` = 命中里带引用元数据（标准号 / 条款号 / 标题路径任一）的条数：
            # 演练用它证明「还原后引用还能装得起来」，不调模型也能判。
            cited = sum(1 for row in rows
                        if str(row[1] or "").strip() or str(row[2] or "").strip()
                        or str(row[3] or "").strip())
            out.append({"question": question, "hits": hits, "cited": cited})
    finally:
        conn.close()
    return out


def _copy_one(src: Path, dst: Path, rel: str) -> Dict[str, Any]:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return {"path": rel, "size": dst.stat().st_size, "sha256": sha256_file(dst)}


def copy_tree(src: Path, root: Path, prefix: str,
              known: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """把一棵树拷进备份目录，逐文件记 sha256。

    `known` 是基线 manifest 里的「相对路径 → sha256」，给了就只拷**内容变了的**文件
    （增量）；没变的不拷但也不算丢——恢复时从基线取。返回值里 `skipped` 记跳过几个，
    `skipped_paths` 记具体哪些（恢复靠它从基线补齐；**源里已删的文件不会出现在这里**，
    否则恢复时会把它复活）。
    """
    files: List[Dict[str, Any]] = []
    bytes_total = 0
    skipped = 0
    skipped_paths: List[str] = []
    if not src.exists():
        return {"files": files, "bytes": 0, "skipped": 0, "skipped_paths": skipped_paths}
    for item in sorted(src.rglob("*")):
        if not item.is_file():
            continue
        rel = f"{prefix}/{item.relative_to(src).as_posix()}"
        if known is not None:
            digest = sha256_file(item)
            if known.get(rel) == digest:
                skipped += 1          # 与基线同一个文件：不拷，恢复时从基线取
                skipped_paths.append(rel)
                continue
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dst)
            size = item.stat().st_size
            files.append({"path": rel, "size": size, "sha256": digest})
            bytes_total += size
        else:
            entry = _copy_one(item, root / rel, rel)
            files.append(entry)
            bytes_total += entry["size"]
    return {"files": files, "bytes": bytes_total, "skipped": skipped,
            "skipped_paths": skipped_paths}


def backup_sqlite(src: Path, dst: Path) -> Dict[str, Any]:
    """用 SQLite 自己的 backup API 落一份一致性快照——直接拷文件会把 WAL 拷成半截。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    source = sqlite3.connect(str(src))
    target = sqlite3.connect(str(dst))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return {"path": dst.name, "size": dst.stat().st_size, "sha256": sha256_file(dst)}


def canonical(objects: Dict[str, Any], sample: Sequence[Dict[str, Any]]) -> str:
    """整体校验值的规范化输入：文件清单（按路径排序）+ 继承清单 + 抽样检索结果。

    抽样结果**必须进校验值**——不然「还原后检索结果与备份前一致」没有可比对的基线。
    `inherited`（增量从基线继承的文件）也要进：它不进就改了继承清单也查不出来。
    """
    payload = {
        "objects": {
            key: {
                "files": sorted(value.get("files") or [], key=lambda row: row["path"]),
                "inherited": sorted((value.get("inherited") or {}).items()),
            }
            for key, value in sorted(objects.items())
        },
        "sample": sorted(sample, key=lambda row: row.get("question", "")),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def create_backup(*, dest_root: Path, db_path: Path, files_dir: Path, assets_dir: Path,
                  configs: Sequence[Path], eval_db: Optional[Path] = None,
                  kind: str = "full", base: Optional[Dict[str, Any]] = None,
                  operator: str = "", sampler: Optional[Callable[[], List[Dict[str, Any]]]] = None,
                  backup_id: str = "") -> Dict[str, Any]:
    """跑一次备份，返回台账记录（落库由调用方做）。

    `base` 是基线全量的 manifest：给了就是增量，只拷内容变了的原始文件；
    `sampler` 由调用方提供（要读运行库），备份时把抽样检索结果一起钉进 manifest。
    """
    kind = kind if kind in KINDS else "full"
    stamp = now_stamp()
    ident = str(backup_id or f"bkp-{stamp}")
    folder = Path(dest_root) / ident
    # id 只精确到秒：同一秒里连做两次（全量+增量、自检、点快了两次）会撞同一个目录，
    # 后一次把前一次覆盖掉，台账上就成了「基线指向自己」。撞了就加序号，别覆盖。
    if not backup_id:
        suffix = 1
        while folder.exists() and any(folder.iterdir()):
            suffix += 1
            ident = f"bkp-{stamp}-{suffix}"
            folder = Path(dest_root) / ident
    folder.mkdir(parents=True, exist_ok=True)

    known_files: Optional[Dict[str, str]] = None
    base_files: Dict[str, Any] = {}
    if kind == "incremental" and base:
        base_files = (base.get("objects") or {}).get("files") or {}
        known_files = {row["path"]: row["sha256"] for row in (base_files.get("files") or [])}
        # 基线自己也可能是个增量 → 把它的继承清单一起带上，才是完整的文件全集
        for rel, digest in (base_files.get("inherited") or {}).items():
            known_files.setdefault(rel, digest)

    objects: Dict[str, Any] = {}

    # ① 配置（恢复优先级第一）
    config_rows = [_copy_one(path, folder / "config" / path.name, f"config/{path.name}")
                   for path in configs if Path(path).exists()]
    objects["config"] = {"files": config_rows, "bytes": sum(row["size"] for row in config_rows),
                         "missing": [str(path) for path in configs if not Path(path).exists()]}

    # ② 关系数据库（含评测服务库，若存在）
    db_rows: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    entries = [("db/equipment.db", Path(db_path))]
    if eval_db and Path(eval_db).exists():
        entries.append(("db/eval.db", Path(eval_db)))
    for rel, src in entries:
        if not src.exists():
            continue
        entry = backup_sqlite(src, folder / rel)
        entry["path"] = rel
        db_rows.append(entry)
        if rel.endswith("equipment.db"):
            counts = db_counts(src)          # 计数取**源库**（快照刚落地，值一致）
    objects["db"] = {"files": db_rows, "bytes": sum(row["size"] for row in db_rows),
                     "counts": counts}

    # ③ 原始文件（原文 + 解析产物 + 预览图），增量只拷变化的；没拷的记进 inherited
    files_part = copy_tree(Path(files_dir), folder, "files", known_files)
    assets_part = copy_tree(Path(assets_dir), folder, "assets", known_files)
    skipped_paths = files_part["skipped_paths"] + assets_part["skipped_paths"]
    inherited = ({rel: (known_files or {})[rel] for rel in skipped_paths}
                 if known_files is not None else {})
    objects["files"] = {"files": files_part["files"] + assets_part["files"],
                        "bytes": files_part["bytes"] + assets_part["bytes"],
                        "skipped": len(skipped_paths),
                        # 恢复时必须能从基线补齐这些；台账据此判断「这份增量单独能不能恢复」
                        "inherited": inherited}

    # ④ 向量索引：不备，但要写清为什么不备
    objects["vector"] = {"files": [], "bytes": 0, "rebuildable": True,
                         "note": "可重建：切片向量与图谱落盘由关系库 + 原文重建，恢复时不直接还原"}

    sample = list(sampler() if sampler else [])
    manifest: Dict[str, Any] = {
        "id": ident, "kind": kind, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "operator": operator, "base": (base or {}).get("id", ""),
        "objects": objects, "sample": sample,
        "checksum": sha256_text(canonical(objects, sample)),
        "size_bytes": sum(int(value.get("bytes") or 0) for value in objects.values()),
        "file_count": sum(len(value.get("files") or []) for value in objects.values()),
    }
    (folder / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["path"] = str(folder)
    return manifest


def read_manifest(folder: Path) -> Dict[str, Any]:
    return json.loads((Path(folder) / MANIFEST_NAME).read_text(encoding="utf-8"))


def verify_backup(folder: Path) -> Dict[str, Any]:
    """重算校验值：逐文件 sha256 对比 + 整体校验值复算。**验备份只有这一个办法**。

    注意复算用的是**磁盘上实算的** sha256，不是 manifest 里记的那个：拿记录值去复算，
    文件被改了校验值也不会变，等于什么都没验。
    """
    folder = Path(folder)
    manifest = read_manifest(folder)
    actual_objects: Dict[str, Any] = {}
    missing: List[str] = []
    changed: List[str] = []
    checked = 0
    for key, value in (manifest.get("objects") or {}).items():
        rows: List[Dict[str, Any]] = []
        for row in value.get("files") or []:
            target = folder / row["path"]
            if not target.exists():
                missing.append(row["path"])
                continue
            checked += 1
            size = target.stat().st_size
            digest = sha256_file(target)
            if size != row["size"] or digest != row["sha256"]:
                changed.append(row["path"])
            rows.append({"path": row["path"], "size": size, "sha256": digest})
        # inherited 原样保留：那些文件在基线里，由基线自己那次的校验负责
        actual_objects[key] = {**value, "files": rows}
    recalced = sha256_text(canonical(actual_objects, manifest.get("sample") or []))
    return {
        "ok": not missing and not changed and recalced == manifest.get("checksum"),
        "checked_files": checked,
        "missing": missing[:20],
        "changed": changed[:20],
        "checksum": manifest.get("checksum", ""),
        "recalculated": recalced,
        "checksum_match": recalced == manifest.get("checksum"),
        "verified_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def restore_to(folder: Path, target_dir: Path,
               base_folder: Optional[Path] = None) -> Dict[str, Any]:
    """把备份还原到**临时目录**（演练用，绝不覆盖运行数据）。

    增量必须叠加在基线全量上：先还原基线，再用本份自己的文件覆盖上去，最后按 `inherited`
    确认继承的文件确实都在——少一个就说明基线选错了或基线已被轮转掉，此时**明确报错**，
    不给一个「看起来还原成功」的半份数据。
    """
    folder = Path(folder)
    target_dir = Path(target_dir)
    manifest = read_manifest(folder)
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    base_id = str(manifest.get("base") or "")
    base_restored = 0
    if base_id:
        if base_id == str(manifest.get("id") or ""):
            raise ValueError(f"备份 {base_id} 的基线指向自己：manifest 已损坏，不能用来恢复。")
        if not base_folder or not Path(base_folder).exists():
            raise FileNotFoundError(
                f"增量备份 {manifest.get('id')} 依赖基线全量 {base_id}，但基线目录不存在："
                f"{base_folder or '未提供'}——增量不能单独恢复。")
        base = read_manifest(Path(base_folder))
        for _key, value in (base.get("objects") or {}).items():
            for row in value.get("files") or []:
                src = Path(base_folder) / row["path"]
                if not src.exists():
                    continue
                dst = target_dir / row["path"]
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                base_restored += 1
    restored = 0
    for _key, value in (manifest.get("objects") or {}).items():
        for row in value.get("files") or []:
            dst = target_dir / row["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(folder / row["path"], dst)
            restored += 1
    missing_inherited = [rel for rel in ((manifest.get("objects") or {}).get("files") or {})
                         .get("inherited") or {} if not (target_dir / rel).exists()]
    return {"folder": str(folder), "target": str(target_dir), "manifest": manifest,
            "restored": restored, "base_id": base_id, "base_restored": base_restored,
            "missing_inherited": missing_inherited[:20],
            "db_path": target_dir / "db" / "equipment.db"}


def compare_counts(expect: Dict[str, int], db_path: Path) -> Dict[str, Any]:
    """还原库的条数 vs 备份时的条数。报告点名的两条判据是 datasets 与 chunks。"""
    actual = db_counts(Path(db_path))
    rows = {name: {"backup": int(expect.get(name) or 0), "restored": int(actual.get(name) or 0)}
            for name in sorted(set(expect) | set(actual))}
    bad = [name for name, row in rows.items() if row["backup"] != row["restored"]]
    return {"rows": rows, "mismatched": bad,
            "ok": not bad,
            "key_ok": all(rows.get(name, {}).get("backup") == rows.get(name, {}).get("restored")
                          for name in ("datasets", "chunks"))}


def compare_sample(expect: Sequence[Dict[str, Any]],
                   actual: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """演练判据三：还原后抽样检索命中与备份时一致，且引用元数据没丢。"""
    def pack(rows: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        return {str(row.get("question") or ""): {"hits": list(row.get("hits") or []),
                                                 "cited": int(row.get("cited") or 0)}
                for row in (rows or [])}

    want, got = pack(expect), pack(actual)
    diff = [{"question": key, "backup": want.get(key, {}), "restored": got.get(key, {})}
            for key in sorted(set(want) | set(got)) if want.get(key) != got.get(key)]
    return {"ok": not diff, "diffs": diff[:10], "questions": len(want)}


def keep_plan(records: Iterable[Dict[str, Any]], keep: int, kind: str = "full") -> List[str]:
    """轮转：同类备份只留最近 `keep` 份，返回该标记 `rotated` 的 id（记录不物理删）。

    **仍被未轮转增量引用的全量不轮转**：轮掉基线，那些增量就成了孤链——台账上还在，
    实际恢复不了，比没有备份更糟。
    """
    rows = list(records)
    pinned = {str(row.get("base") or "") for row in rows
              if row.get("kind") == "incremental" and not row.get("rotated")}
    same = [row for row in rows
            if row.get("kind") == kind and not row.get("rotated")
            and str(row.get("id") or "") not in pinned]
    same.sort(key=lambda row: (row.get("created_at") or "", row.get("id") or ""), reverse=True)
    return [row["id"] for row in same[max(1, int(keep)):]]


def policy(dest_root: Path, full_days: int, keep: int, configured: bool,
           last_full: str = "", last_incremental: str = "") -> Dict[str, Any]:
    """备份策略概览与到期判断（界面上那张「策略」卡 + 是否该补跑一次）。"""
    today = time.strftime("%Y-%m-%d")
    due_full = (not last_full) or (last_full[:10] <= _days_ago(full_days))
    due_incremental = (not last_incremental) or (last_incremental[:10] < today)
    return {
        "dir": str(dest_root),
        "configured": bool(configured),
        "separated": bool(configured),
        "full_days": max(1, int(full_days)),
        "keep": max(1, int(keep)),
        "last_full": last_full,
        "last_incremental": last_incremental,
        "due_full": due_full,
        "due_incremental": due_incremental and not due_full,
        "objects": OBJECTS,
        "restore_order": [row["key"] for row in sorted(OBJECTS, key=lambda item: item["order"])],
    }


def _days_ago(days: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(time.time() - max(1, int(days)) * 86400))
