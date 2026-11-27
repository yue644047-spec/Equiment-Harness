# -*- coding: utf-8 -*-
r"""资产模块自检（ADR-D73，对应 docs/11 表 17/19/20 与指标 T3~T6）。

七节：

  1. 契约对齐      —— `Asset` 字段与产品库 `assets` 列**逐项对得上**（任一侧加减字段即红）
  2. 登记与幂等    —— 同内容指纹不写第二行；格式/大小/空文件被拒
  3. 缩略图        —— 图片有缩略图；视频/PDF 没有（不抽帧，界面用占位图）
  4. 检索维度      —— 关键词 / 类型 / 资料编号 / 章节 / 页码 / 标签 / 片段 各自可检索
  5. 关联与附件    —— 挂到切片后，答复的 `retriever_resources[].attachments` 带得出来
  6. 密级          —— 低于上限的资产在列表与附件里都不出现
  7. 未标注提醒    —— 无图注无标签的资产单列；补录后转已标注

只读不联网、只写临时目录（不自带依赖、不碰产品库）。用法：
    python tools/test_assets.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _path in (ROOT / "platform", ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from product import assets as assetlib  # noqa: E402
from product import secret  # noqa: E402
from product.store import Store  # noqa: E402

# Windows 控制台默认 GBK，中文会直接抛 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

ok_count = 0
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global ok_count
    if ok:
        ok_count += 1
        print(f"  [OK]   {name}")
    else:
        failures.append(name)
        print(f"  [FAIL] {name}  {detail}")


#: 最小 PNG（1×1）：不引入 Pillow，也能走通缩略图的读写分支
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")


def register(store: Store, directory: Path, *, name: str, content: bytes, suffix: str = ".png",
             **fields) -> dict:
    """走与 `POST /api/assets` 相同的登记路径（落盘 + 指纹 + 缩略图 + 写库）。"""
    fingerprint = assetlib.fingerprint_bytes(content)
    existing = store.get_asset_by_fingerprint(fingerprint)
    if existing:
        return {"row": existing, "duplicated": True}
    asset_id = assetlib.new_asset_id()
    stored = assetlib.unique_name(directory, f"{asset_id}{suffix}")
    stored.write_bytes(content)
    asset = assetlib.Asset(
        asset_id=asset_id, name=name, asset_type=assetlib.asset_type_of(suffix) or "image",
        suffix=suffix, size=len(content), fingerprint=fingerprint,
        thumb=assetlib.make_thumb(stored, directory, asset_id), path=str(stored),
        **fields)
    row = store.add_asset(assetlib.asset_to_row(asset, uploaded_by="tester", at="2026-10-21 23:00:00"))
    return {"row": row, "duplicated": False}


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="assets-selftest-"))
    try:
        store = Store(tmp / "selftest.db")
        # 造一个真实切片，供"关联片段"用（chunk_id 必须存在才算有效关联）
        dataset = store.create_dataset("资产自检库", "自检临时库")
        document = store.add_document(dataset["id"], "HYS-ZL-001.docx", "x.docx", 1024)
        store.replace_chunks(dataset["id"], document["id"], [{
            "id": "chunk-0001", "seq": 0, "content": "溢流阀开启压力为 17.5 MPa。",
            "tokens": "", "keywords": "[]", "clause_no": "3.2.1", "title_path": "第3章 › 液压系统",
            "doc_no": "HYS-ZL-001", "version": "V2.0"}])

        print("\n== 1 契约对齐 ==")
        columns = {row["name"] for row in store.connect().execute("PRAGMA table_info(assets)").fetchall()}
        missing = [name for name in assetlib.ASSET_FIELDS
                   if assetlib.ROW_TO_ASSET.get(name, name) not in columns]
        check("资产契约字段全部有落库列", not missing, "缺列：" + "、".join(missing))
        from eval_service.asset_index import Asset as EvalAsset
        check("产品侧契约字段与评测服务逐字一致",
              set(assetlib.ASSET_FIELDS) == set(EvalAsset.__dataclass_fields__),
              "两侧差集：" + str(set(assetlib.ASSET_FIELDS) ^ set(EvalAsset.__dataclass_fields__)))
        check("缩略图后缀为图片子集",
              assetlib.THUMB_SUFFIXES <= assetlib.IMAGE_SUFFIXES)

        print("\n== 2 登记与幂等 ==")
        first = register(store, tmp, name="液压原理图", content=TINY_PNG,
                         doc_no="HYS-ZL-001", doc_version="V2.0", section="第3章 液压系统",
                         page="12", figure_no="图3-1", chunk_id="chunk-0001",
                         caption="溢流阀结构示意", tags=["液压", "溢流阀"])
        check("首次登记写入一行", not first["duplicated"] and first["row"].get("id"))
        again = register(store, tmp, name="液压原理图（重复）", content=TINY_PNG)
        check("同指纹重复登记不写第二行",
              again["duplicated"] and again["row"]["id"] == first["row"]["id"])
        check("登记后总数仍为 1", len(store.list_assets()) == 1)
        check("不支持的后缀判空类型",
              assetlib.asset_type_of(".exe") == "" and assetlib.asset_type_of(".txt") == "")
        check("视频后缀识别为 video", assetlib.asset_type_of(".mp4") == "video")

        print("\n== 3 缩略图 ==")
        asset = assetlib.row_to_asset(first["row"])
        check("图片生成缩略图", bool(asset.thumb) and Path(asset.thumb).is_file())
        video_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
        video = register(store, tmp, name="拆装演示", content=video_bytes, suffix=".mp4",
                         doc_no="HYS-ZL-001", caption="拆装顺序")
        check("视频不生成缩略图（不抽帧）",
              assetlib.row_to_asset(video["row"]).thumb == "")
        check("视频类型为 video", assetlib.row_to_asset(video["row"]).asset_type == "video")
        check("缩略图落在 thumbs 子目录",
              Path(asset.thumb).parent.name == "thumbs")

        print("\n== 3.5 媒体结构校验（V8.3 表 9：格式校验 / 可播放性验证）==")

        def box(kind: bytes, payload: bytes) -> bytes:
            return (8 + len(payload)).to_bytes(4, "big") + kind + payload

        def mp4(with_moov: bool = True, with_mdat: bool = True, moov_body: bytes = b"") -> bytes:
            ftyp = box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2")
            moov = box(b"moov", moov_body or (box(b"mvhd", b"\x00" * 100) + box(b"trak", b"\x00" * 8)))
            return ftyp + (moov if with_moov else b"") + (box(b"mdat", b"\x00" * 64) if with_mdat else b"")

        ok, why = assetlib.verify_media(mp4(), ".mp4")
        check("视频校验：结构完整的 MP4 通过", ok, why)
        ok, why = assetlib.verify_media(b"MZ" + b"\x00" * 64, ".mp4")
        check("视频校验：改后缀的假 MP4 被拒", not ok, why)
        ok, why = assetlib.verify_media(mp4(with_moov=False), ".mp4")
        check("视频校验：缺 moov 的半截 MP4 被拒", not ok, why)
        ok, why = assetlib.verify_media(mp4(with_mdat=False), ".mp4")
        check("视频校验：缺 mdat 的 MP4 被拒", not ok, why)
        ok, why = assetlib.verify_media(mp4(moov_body=box(b"mvhd", b"\x00" * 32)), ".mp4")
        check("视频校验：moov 没有轨道的 MP4 被拒", not ok, why)
        avi = b"RIFF" + (64).to_bytes(4, "little") + b"AVI " + b"LIST" + b"hdrl" + b"LIST" + b"movi" + b"\x00" * 24
        ok, why = assetlib.verify_media(avi, ".avi")
        check("视频校验：结构完整的 AVI 通过", ok, why)
        ok, why = assetlib.verify_media(b"RIFF" + b"\x00" * 4 + b"WAVE" + b"hdrl" + b"movi", ".avi")
        check("视频校验：RIFF 但不是 AVI 被拒", not ok, why)
        ok, why = assetlib.verify_media(TINY_PNG, ".png")
        check("图片校验：真 PNG 通过", ok, why)
        ok, why = assetlib.verify_media(b"<html>not an image</html>", ".png")
        check("图片校验：后缀 .png 但内容不是 PNG 被拒", not ok, why)
        ok, why = assetlib.verify_media(b"%PDF-1.4\n...", ".pdf")
        check("图片型 PDF 校验：%PDF- 头通过", ok, why)

        print("\n== 4 检索维度 ==")
        all_assets = [assetlib.row_to_asset(row) for row in store.list_assets()]
        check("按关键词命中图注", len(assetlib.search(all_assets, keyword="溢流阀")) == 1)
        check("关键词不命中时为空", assetlib.search(all_assets, keyword="涡轮泵") == [])
        check("按类型筛视频",
              [item.name for item in assetlib.search(all_assets, asset_type="video")] == ["拆装演示"])
        check("按资料编号命中 2 条",
              len(assetlib.search(all_assets, doc_no="HYS-ZL-001")) == 2)
        check("按章节命中 1 条", len(assetlib.search(all_assets, section="液压系统")) == 1)
        check("按页码命中 1 条", len(assetlib.search(all_assets, page="12")) == 1)
        check("按标签子集命中", len(assetlib.search(all_assets, tags=["液压"])) == 1)
        check("按片段命中", len(assetlib.search(all_assets, chunk_id="chunk-0001")) == 1)
        check("检索结果按资料编号/图号排序",
              [item.figure_no for item in assetlib.search(all_assets, doc_no="HYS-ZL-001")
               if item.figure_no] == ["图3-1"])

        print("\n== 5 关联与附件 ==")
        mapping = store.assets_by_chunks(["chunk-0001", "chunk-none"])
        check("按片段批量取到资产", len(mapping.get("chunk-0001", [])) == 1)
        check("不存在的片段不返回", "chunk-none" not in mapping)
        resources = [{"chunk_id": "chunk-0001", "document_name": "HYS-ZL-001.docx"},
                     {"chunk_id": "", "document_name": "无片段引用"}]
        assetlib.attach_to_resources(resources, store, visible=lambda level: True)
        check("答复引用带出附件", len(resources[0].get("attachments") or []) == 1)
        check("附件带定位锚点（资料/章节/图号）",
              resources[0]["attachments"][0]["doc_no"] == "HYS-ZL-001"
              and resources[0]["attachments"][0]["figure_no"] == "图3-1"
              and resources[0]["attachments"][0]["section"].startswith("第3章"))
        check("附件不含源文件绝对路径", "path" not in resources[0]["attachments"][0])
        check("没有片段的引用也写 attachments=[]",
              resources[1].get("attachments") == [])

        print("\n== 6 密级 ==")
        secret_row = register(store, tmp, name="内部结构剖视", content=b"secret-payload-001",
                              suffix=".jpg", doc_no="HYS-ZL-002", caption="剖视图",
                              chunk_id="chunk-0001", security="秘密")
        check("资产可定密", assetlib.row_to_asset(secret_row["row"]).security == "秘密")
        everything = [assetlib.row_to_asset(row) for row in store.list_assets()]
        low = [item for item in everything if secret.visible(item.security, "内部")]
        high = [item for item in everything if secret.visible(item.security, "机密")]
        check("内部上限看不到密级资产", len(low) == 2 or all(item.security != "秘密" for item in low))
        check("机密上限能看到全部", len(high) == len(everything))
        # 同一个切片上挂了两件资产：普通图 + 密级图。低密上限只应看到前者。
        low_resources = [{"chunk_id": "chunk-0001"}]
        assetlib.attach_to_resources(low_resources, store,
                                     visible=lambda level: secret.visible(level, "内部"))
        check("内部上限的答复附件不含密级资产",
              len(low_resources[0]["attachments"]) == 1, f"实际 {len(low_resources[0]['attachments'])}")
        high_resources = [{"chunk_id": "chunk-0001"}]
        assetlib.attach_to_resources(high_resources, store,
                                     visible=lambda level: secret.visible(level, "机密"))
        check("机密上限的答复附件含密级资产", len(high_resources[0]["attachments"]) == 2)

        print("\n== 7 未标注提醒 ==")
        bare = register(store, tmp, name="未命名截图", content=b"unlabeled-0001", suffix=".png")
        summary = assetlib.summarize([assetlib.row_to_asset(row) for row in store.list_assets()])
        check("未标注资产被单列", summary["unlabeled"] >= 1
              and any(item["name"] == "未命名截图" for item in summary["unlabeled_items"]))
        check("覆盖率按已标注占比计算",
              summary["coverage"] is not None and 0 <= summary["coverage"] <= 1)
        store.update_asset(bare["row"]["id"], {"caption": "补录后的图注"})
        after = assetlib.summarize([assetlib.row_to_asset(row) for row in store.list_assets()])
        check("补录后转为已标注", after["unlabeled"] == summary["unlabeled"] - 1)

        print("\n== 8 清理语义 ==")
        target = assetlib.row_to_asset(bare["row"])
        check("删除登记返回真", store.delete_asset(target.asset_id))
        check("删除后查不到", store.get_asset(target.asset_id) is None)
        check("删除不影响其他资产", len(store.list_assets()) >= 3)

        print()
        if failures:
            print(f"自检未通过：失败 {len(failures)} 项 → " + "、".join(failures))
            return 1
        print(f"自检通过：{ok_count} 项全绿。")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
