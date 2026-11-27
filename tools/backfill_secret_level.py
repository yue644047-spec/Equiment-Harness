"""存量资料密级回填（docs/16 ADR-D71）。

新上传的资料在解析时由 `product/ingest.py` 自动定级；**本次改造之前入库的文档**
`meta` 里没有 `secret_level`，检索侧按「内部」兜底。若存量里本来就有「秘密 / 机密」，
需要先把密级补进 meta，否则它们会被当成内部资料。

本工具从原件正文前 3000 字抓「密级：X」（兼容 Markdown 表格行、全角空格），
默认 **dry-run 只报告**，加 `--apply` 才写库；`secret_source=manual` 的文档一律跳过。

用法：
  python tools/backfill_secret_level.py                 # 只报告
  python tools/backfill_secret_level.py --apply         # 写库
  python tools/backfill_secret_level.py --db path.db    # 指定 SQLite 库
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "platform"))

from product import secret  # noqa: E402

#: 可直接按文本读取的后缀（docx 走 python-docx）
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".csv", ".json", ".html", ".htm"}


def read_head(path: Path, limit: int = 3000) -> str:
    """读原件前 limit 字；读不了返回空串（由调用方标注跳过）。"""
    if not path or not path.exists():
        return ""
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        try:
            return path.read_text(encoding="utf-8", errors="ignore")[:limit]
        except OSError:
            return ""
    if suffix == ".docx":
        try:
            from docx import Document  # noqa: PLC0415

            document = Document(str(path))
            lines = [p.text for p in document.paragraphs if p.text]
            for table in document.tables:
                for row in table.rows:
                    lines.append(" ".join(cell.text.strip() for cell in row.cells))
            return "\n".join(lines)[:limit]
        except Exception:  # noqa: BLE001
            return ""
    return ""


def main() -> int:
    parser = argparse.ArgumentParser(description="存量资料密级回填（默认 dry-run）")
    parser.add_argument("--db", default=str(ROOT / "platform" / "data" / "equipment.db"))
    parser.add_argument("--apply", action="store_true", help="真正写库（默认只报告）")
    args = parser.parse_args()

    db = Path(args.db)
    if not db.exists():
        print(f"数据库不存在：{db}")
        return 2
    con = sqlite3.connect(f"file:{db}?mode={'rw' if args.apply else 'ro'}", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT id,name,stored_path,meta FROM documents ORDER BY name").fetchall()

    stats = {"total": len(rows), "manual": 0, "detected": 0, "default": 0, "unreadable": 0, "written": 0}
    print(f"{'文档':<44} {'当前':<6} {'提取':<6} {'处理':<10}")
    print("-" * 86)
    for row in rows:
        meta = json.loads(row["meta"] or "{}")
        current = str(meta.get("secret_level") or "")
        if meta.get("secret_source") == "manual" and current:
            stats["manual"] += 1
            continue
        text = read_head(Path(row["stored_path"] or ""))
        if not text:
            stats["unreadable"] += 1
            level, action = "", "原件不可读"
            if args.apply:
                continue
        else:
            level = secret.detect_from_text(text)
            action = "按文档头定级" if level else "取不到→内部"
            stats["detected" if level else "default"] += 1
            if args.apply:
                meta["secret_level"] = level or secret.DEFAULT_DOC_LEVEL
                meta["secret_source"] = "document" if level else "default"
                con.execute("UPDATE documents SET meta=?, updated_at=datetime('now') WHERE id=?",
                            (json.dumps(meta, ensure_ascii=False), row["id"]))
                stats["written"] += 1
        style = "→" if level and level != current else "="
        print(f"{row['name'][:42]:<44} {current or '未定级':<6} {level or '—':<6} "
              f"{action:<10} {style if level else ''}")
    if args.apply:
        con.commit()
    con.close()

    print("-" * 86)
    print(f"共 {stats['total']} 份：人工已定级 {stats['manual']} / 抓到 {stats['detected']} / "
          f"取不到 {stats['default']} / 原件不可读 {stats['unreadable']}"
          + (f"；已写库 {stats['written']} 份" if args.apply else "（dry-run，未写库；确认后加 --apply）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
