"""图片与视频资产：**只登记、只检索、不理解**（ADR-D73 / docs/11 表 17）。

契约字段的**唯一来源**是 `eval_service/asset_index.py` 的 `Asset` 数据类 —— 本模块只做三件事：
把上传文件落盘并算指纹、把 `Asset` 映射到产品库的 `assets` 行、把行还原成 `Asset` 供检索。
任何"再加一个资产字段"的念头都应该改那边，不要在这里另立一套（`tools/check_drift.py` 会比对两侧字段）。

刻意不做（docs/11 §3.4.1，与表 19 的"视频首帧封面"冲突时以此为准）：
不 OCR、不做画面语义理解、**不抽帧**、不转写。资产的唯一被检索途径是文本型元数据
（名称 / 图注 / 人工标签 / 所属章节 / 图序号 / 资料编号），因此图注与标签的完整度直接决定召回。

缩略图只对图片生成（复用 `asset_index.make_thumbnail`，纯标准库）；视频封面留空，界面用占位图。
"""

from __future__ import annotations

import hashlib
import json
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

# 产品侧被以 `product.assets` / `assets` 两种方式导入过（serve.py 两种路径都加过），
# 所以不能依赖调用方先把仓库根放进 sys.path —— 这里自己补，保证 `eval_service` 可导入。
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:  # pragma: no cover - 路径准备，无分支价值
    sys.path.insert(0, str(_ROOT))

from eval_service.asset_index import (  # noqa: E402
    IMAGE_SUFFIXES,
    THUMB_SUFFIXES,
    VIDEO_SUFFIXES,
    Asset,
    make_thumbnail,
)

#: 资产契约字段（与 `Asset` 数据类逐字对齐；`tools/check_drift.py` 用它做断言）
ASSET_FIELDS: tuple = (
    "asset_id", "name", "asset_type", "suffix", "size", "fingerprint",
    "doc_no", "doc_version", "section", "page", "figure_no", "chunk_id",
    "caption", "tags", "thumb", "security", "path",
)

#: 单文件上限：200 MB。视频文件大但不做转码，只落盘与登记，故按"够用且不至于写满盘"取值。
MAX_ASSET_BYTES = 200 * 1024 * 1024

SUFFIXES = IMAGE_SUFFIXES | VIDEO_SUFFIXES

#: 契约字段 → 产品库列：只有两处不同名（主键叫 `id`；源文件路径叫 `stored_path`，避开 SQL 关键字）。
#: 方向是「契约字段 → 列名」，`row_to_asset` 与 `check_drift` 都按这个方向查。
ROW_TO_ASSET = {"asset_id": "id", "path": "stored_path"}


def asset_type_of(suffix: str) -> str:
    """按后缀判资产类型；不在约定范围内返回空串（调用方据此拒绝登记）。"""
    low = (suffix or "").lower()
    if low in IMAGE_SUFFIXES:
        return "image"
    if low in VIDEO_SUFFIXES:
        return "video"
    return ""


def allowed_suffixes() -> List[str]:
    return sorted(SUFFIXES)


#: 图片/图片型 PDF 的文件头（只认魔数，不读画面、不做文字识别）
_IMAGE_MAGIC = {
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".pdf": b"%PDF-",
}


def _mp4_boxes(content: bytes, limit: int = 64) -> Dict[str, tuple]:
    """扫顶层 box（不解析编码）。结构不合法即返回空——半截文件与改后缀都走这里挡下。"""
    boxes: Dict[str, tuple] = {}
    offset, total = 0, len(content)
    for _ in range(limit):
        if offset + 8 > total:
            break
        size = int.from_bytes(content[offset:offset + 4], "big")
        kind = content[offset + 4:offset + 8].decode("latin-1", "replace")
        header = 8
        if size == 1:                      # 64 位 largesize
            if offset + 16 > total:
                return {}
            size = int.from_bytes(content[offset + 8:offset + 16], "big")
            header = 16
        elif size == 0:                    # 延伸到文件尾
            size = total - offset
        if size < header or offset + size > total:
            return {}
        boxes.setdefault(kind, (offset + header, offset + size))
        offset += size
    return boxes


def verify_media(content: bytes, suffix: str) -> tuple:
    """资产文件校验：图片认文件头，视频认容器骨架。返回 `(ok, 说明)`。

    边界（ADR-D73）：**只判结构，不解码、不抽帧、不做画面/语音理解**。
    视频这条对应 V8.3 表 9 的「可播放性验证」——能挡住的是一改后缀就上传的假文件、
    没写完的半截文件、以及自相矛盾的容器；至于编码能否真的解码，只有播放器说了算，
    这里不做承诺（也不为此引入音视频转码/探测的命令行工具）。
    """
    low = (suffix or "").lower()
    if low in VIDEO_SUFFIXES:
        if low in (".mp4", ".m4v", ".mov"):
            boxes = _mp4_boxes(content)
            if "ftyp" not in boxes:
                return False, "不是可识别的 MP4：缺少 ftyp 头（改后缀的文件会被挡在这里）"
            if "moov" not in boxes:
                return False, "MP4 缺少 moov 头（文件可能未写完或已截断）"
            if "mdat" not in boxes and "moof" not in boxes:
                return False, "MP4 缺少媒体数据（mdat/moof），无法播放"
            start, end = boxes["moov"]
            payload = content[start:end]
            if b"mvhd" not in payload:
                return False, "MP4 的 moov 缺少 mvhd（没有时长头）"
            if b"trak" not in payload:
                return False, "MP4 的 moov 缺少 trak（没有轨道）"
            return True, "MP4 容器结构完整（未解码）"
        if low == ".avi":
            if content[:4] != b"RIFF":
                return False, "不是可识别的 AVI：缺少 RIFF 头"
            if content[8:12] != b"AVI ":
                return False, "RIFF 类型不是 'AVI '（可能是别的 RIFF 文件改了后缀）"
            if b"hdrl" not in content:
                return False, "AVI 缺少 hdrl 头信息块"
            if b"movi" not in content:
                return False, "AVI 缺少 movi 数据块，无法播放"
            return True, "AVI 容器结构完整（未解码）"
        return True, "未识别的视频后缀，跳过结构校验"

    magic = _IMAGE_MAGIC.get(low)
    if magic is None:
        return True, "未识别的图片后缀，跳过文件头校验"
    if not content.startswith(magic):
        return False, f"文件头与后缀不符：{low} 应以 {magic!r} 开头"
    return True, "文件头校验通过"


def fingerprint_bytes(raw: bytes) -> str:
    """内容指纹：sha256 前 16 位，兼作幂等键。"""
    return hashlib.sha256(raw).hexdigest()[:16]


def fingerprint_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()[:16]


def new_asset_id() -> str:
    """资产编号：`as` + 30 位十六进制，全局唯一（`Asset.asset_id` 要求唯一）。"""
    return "as" + uuid.uuid4().hex[:30]


def unique_name(directory: Path, name: str) -> Path:
    """同名文件不覆盖：重名时追加 `-1`、`-2`…，指纹仍是内容指纹。"""
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for index in range(1, 1000):
        candidate = directory / f"{stem}-{index}{suffix}"
        if not candidate.exists():
            return candidate
    return directory / f"{stem}-{uuid.uuid4().hex[:8]}{suffix}"


def thumb_path_for(directory: Path, asset_id: str) -> Path:
    return directory / "thumbs" / f"{asset_id}.png"


def make_thumb(source: Path, directory: Path, asset_id: str) -> str:
    """生成缩略图，返回路径字符串；视频/PDF 或失败返回空串（界面用占位图）。"""
    destination = thumb_path_for(directory, asset_id)
    if source.suffix.lower() not in THUMB_SUFFIXES:
        return ""
    try:
        result = make_thumbnail(source, destination)
    except Exception:  # noqa: BLE001 - 缩略图失败不该挡住登记
        return ""
    return str(result) if result else ""


def row_to_asset(row: Dict[str, Any]) -> Asset:
    """产品库行 → 契约对象。`tags` 在库里是 JSON 文本。"""
    def pick(name: str) -> Any:
        return row.get(ROW_TO_ASSET.get(name, name))

    raw_tags = pick("tags")
    if isinstance(raw_tags, str):
        try:
            tags = json.loads(raw_tags or "[]")
        except json.JSONDecodeError:
            tags = []
    else:
        tags = list(raw_tags or [])
    return Asset(
        asset_id=str(pick("asset_id") or ""),
        name=str(pick("name") or ""),
        asset_type=str(pick("asset_type") or "image"),
        suffix=str(pick("suffix") or ""),
        size=int(pick("size") or 0),
        fingerprint=str(pick("fingerprint") or ""),
        doc_no=str(pick("doc_no") or ""),
        doc_version=str(pick("doc_version") or ""),
        section=str(pick("section") or ""),
        page=str(pick("page") or ""),
        figure_no=str(pick("figure_no") or ""),
        chunk_id=str(pick("chunk_id") or ""),
        caption=str(pick("caption") or ""),
        tags=[str(item) for item in tags],
        thumb=str(pick("thumb") or ""),
        security=str(pick("security") or "内部"),
        path=str(pick("path") or ""),
    )


def asset_to_row(asset: Asset, *, uploaded_by: str = "", at: str = "") -> Dict[str, Any]:
    """契约对象 → 产品库行。**这是两侧字段的唯一映射点**。"""
    return {
        "id": asset.asset_id,
        "name": asset.name,
        "asset_type": asset.asset_type,
        "suffix": asset.suffix,
        "size": asset.size,
        "fingerprint": asset.fingerprint,
        "doc_no": asset.doc_no,
        "doc_version": asset.doc_version,
        "section": asset.section,
        "page": asset.page,
        "figure_no": asset.figure_no,
        "chunk_id": asset.chunk_id,
        "caption": asset.caption,
        "tags": json.dumps(list(asset.tags), ensure_ascii=False),
        "thumb": asset.thumb,
        "security": asset.security,
        "stored_path": asset.path,
        "uploaded_by": uploaded_by,
        "created_at": at,
        "updated_at": at,
    }


def is_labeled(asset: Asset) -> bool:
    """已标注 = 有图注或有人工标签。两者皆空即视为"未标注"，列表里单列提示补录。"""
    return bool((asset.caption or "").strip() or asset.tags)


def search(assets: Iterable[Asset], *, keyword: str = "", asset_type: str = "",
           doc_no: str = "", section: str = "", page: str = "", tags: Optional[Sequence[str]] = None,
           chunk_id: str = "") -> List[Asset]:
    """按元数据检索。**复用 `Asset.match` / `searchable_text`**，不在这里另写一套匹配规则。"""
    wanted_tags = {str(item) for item in (tags or []) if str(item).strip()}
    out: List[Asset] = []
    for asset in assets:
        if asset_type and asset.asset_type != asset_type:
            continue
        if doc_no and asset.doc_no != doc_no:
            continue
        if section and section not in asset.section:
            continue
        if page and str(asset.page) != str(page):
            continue
        if chunk_id and asset.chunk_id != chunk_id:
            continue
        if wanted_tags and not wanted_tags.issubset(set(asset.tags)):
            continue
        if not asset.match(keyword):
            continue
        out.append(asset)
    out.sort(key=lambda item: (item.doc_no, item.figure_no, item.asset_id))
    return out


def public_view(asset: Asset, *, has_file: bool = False) -> Dict[str, Any]:
    """对外视图：**不给源文件绝对路径**，只给是否可预览与缩略图地址。"""
    return {
        "asset_id": asset.asset_id,
        "name": asset.name,
        "asset_type": asset.asset_type,
        "suffix": asset.suffix,
        "size": asset.size,
        "fingerprint": asset.fingerprint,
        "doc_no": asset.doc_no,
        "doc_version": asset.doc_version,
        "section": asset.section,
        "page": asset.page,
        "figure_no": asset.figure_no,
        "chunk_id": asset.chunk_id,
        "caption": asset.caption,
        "tags": list(asset.tags),
        "security": asset.security,
        "has_file": bool(has_file),
        "labeled": is_labeled(asset),
        "thumb_url": f"/api/assets/{asset.asset_id}/thumb" if asset.thumb else "",
    }


def attachment_view(asset: Asset) -> Dict[str, Any]:
    """答复里的引用附件：只给定位锚点与预览地址，**不解释内容**（docs/11 §3.4.4(3)）。"""
    return {
        "asset_id": asset.asset_id,
        "name": asset.name,
        "asset_type": asset.asset_type,
        "suffix": asset.suffix,
        "caption": asset.caption,
        "tags": list(asset.tags),
        "doc_no": asset.doc_no,
        "doc_version": asset.doc_version,
        "section": asset.section,
        "page": asset.page,
        "figure_no": asset.figure_no,
        "security": asset.security,
        "thumb_url": f"/api/assets/{asset.asset_id}/thumb" if asset.thumb else "",
    }


def attach_to_resources(resources: Iterable[Dict[str, Any]], store: Any,
                        *, visible: Any = None) -> None:
    """给引用资源**就地**挂上 `attachments`（docs/11 §3.4.4(3)）。

    按 `chunk_id` 一次批量取，不做 N 次查询；密级判定由调用方传入 `visible(security) -> bool`，
    避免本模块反过来依赖上下文的密级实现（同一套 D71 口径，只在 server 侧组合）。
    没有 chunk_id 或该片段没挂资产时也写 `attachments: []`，**前端不用判空两套逻辑**。
    """
    items = list(resources)
    chunk_ids = [str(item.get("chunk_id") or "") for item in items]
    mapping = store.assets_by_chunks([cid for cid in chunk_ids if cid])
    for item in items:
        rows = mapping.get(str(item.get("chunk_id") or ""), [])
        attached = [row_to_asset(row) for row in rows]
        if visible is not None:
            attached = [asset for asset in attached if visible(asset.security)]
        item["attachments"] = [attachment_view(asset) for asset in attached]


def summarize(assets: Sequence[Asset]) -> Dict[str, Any]:
    """资产概览：总数 / 各模态 / 已标注覆盖 / 未标注清单（对应"醒目标记并提示补录"）。"""
    images = sum(1 for item in assets if item.asset_type == "image")
    videos = sum(1 for item in assets if item.asset_type == "video")
    labeled = [item for item in assets if is_labeled(item)]
    unlabeled = [item for item in assets if not is_labeled(item)]
    return {
        "total": len(assets),
        "images": images,
        "videos": videos,
        "labeled": len(labeled),
        "unlabeled": len(unlabeled),
        "coverage": round(len(labeled) / len(assets), 3) if assets else None,
        "unlabeled_items": [
            {"asset_id": item.asset_id, "name": item.name, "doc_no": item.doc_no,
             "section": item.section, "figure_no": item.figure_no}
            for item in unlabeled[:50]
        ],
    }
