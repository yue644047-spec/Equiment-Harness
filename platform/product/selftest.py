r"""产品端到端自检：一个进程、一套数据面、两个源码内核，全链路真实跑一遍。

用法：& $PRODUCT_PYTHON platform\product\selftest.py
"""
from __future__ import annotations

# 启动期环境修正：本机 NO_PROXY 里的 IPv6 回环写法会让 httpx 初始化即崩，
# 必须在任何网络库之前 import。详见 platform/envfix.py。
import os as _os
import sys as _sys

for _p in (_os.path.dirname(_os.path.abspath(__file__)),
           _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import envfix  # noqa: E402,F401

import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

HERE = Path(__file__).resolve().parent
HOME = HERE.parent
sys.path.insert(0, str(HOME))
sys.path.insert(0, str(HERE))

from fastapi.testclient import TestClient  # noqa: E402

from product import params  # noqa: E402
from product import audit  # noqa: E402
from product import backup as backuplib  # noqa: E402
from product import evalstats  # noqa: E402
from product import gates_api  # noqa: E402
from eval_service import gates as gate_lib  # noqa: E402
from eval_service import metrics as product_metrics  # noqa: E402
from product import server as product  # noqa: E402
from product.orchestrator import build_prompt  # noqa: E402
from product.store import Store, clip_memory, MEMORY_INJECT_CHARS, MEMORY_STORE_CHARS  # noqa: E402

REPO = Path(__file__).resolve().parents[2]  # D:\app\dify
# 样例文档：外部交付目录优先（开发机），缺失时回落到仓库内已入库的真实 docx；
# 两者都没有才跳过入库/问答链路（保持原有优雅降级）。
DOCX_CANDIDATES = [
    Path(r"D:\app\审价\1、385万（4号文）\交付成果\06_开发计划.docx"),
    *sorted(REPO.glob("platform/data/files/*/06_开发计划.docx")),
]
DOCX = next((path for path in DOCX_CANDIDATES if path.exists()), DOCX_CANDIDATES[0])
FAILS: list[str] = []
PASSED = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASSED
    print(("  [ok]   " if condition else "  [FAIL] ") + label + (" — " + str(detail) if detail else ""))
    if condition:
        PASSED += 1
    else:
        FAILS.append(label)


def ask_full(client, question: str, mode: str = ""):
    """跑一次问答链，返回 (答案, message_end metadata, message_id, conversation_id)。"""
    answer, metadata, message_id, conversation_id = "", {}, "", ""
    payload: dict = {"query": question}
    if mode:
        payload["inputs"] = {"mode": mode}
    with client.stream("POST", "/api/chat/stream", json=payload) as response:
        event = "message"
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if event == "message":
                    answer += data.get("answer") or ""
                elif event == "message_end":
                    metadata = data.get("metadata") or {}
                    message_id = str(data.get("message_id") or "")
                    conversation_id = str(data.get("conversation_id") or "")
    return answer, metadata, message_id, conversation_id


def ask_meta(client, question: str, mode: str = ""):
    """跑一次问答链，返回 (答案, message_end metadata)。"""
    answer, metadata, _, _ = ask_full(client, question, mode)
    return answer, metadata


def ask(client, question: str, mode: str = ""):
    """跑一次问答链，返回 (答案, 引用, 评价)。mode 非空时带上路由模式（auto/exact/smart）。"""
    answer, metadata = ask_meta(client, question, mode)
    return answer, metadata.get("retriever_resources") or [], metadata.get("evaluation")


def _tiny_pdf(text: str = "HYDRAULIC SYSTEM PRESSURE TEST 21 MPa") -> bytes:
    """自检用最小 PDF：单页、ASCII 文本层、约 600 字节，不依赖第三方库也不进交付树。

    走 `PlainParser`（pdfplumber 读文本层），与产品默认的 PDF 解析路径同一条；
    刻意不放图片/扫描页——「扫描件正文不进语义检索」是既定边界，自检不该反向要求 OCR。
    """
    stream = ("BT /F1 12 Tf 72 720 Td (%s) Tj ET" % text).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % index + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, xref_at))
    return bytes(out)


def _tiny_xlsx(sheets: dict) -> bytes:
    """自检用最小 OOXML 工作簿：`{工作表名: [[单元格...], ...]}`，不依赖 openpyxl。

    只写 inlineStr（不建 sharedStrings），够 openpyxl/内核读即可；列数上限 26（A..Z）。
    """
    def esc(text: str) -> str:
        return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    def one_sheet(rows):
        body = []
        for r, row in enumerate(rows, start=1):
            cells = "".join(
                f'<c r="{chr(65 + c)}{r}" t="inlineStr"><is><t>{esc(v)}</t></is></c>'
                for c, v in enumerate(row))
            body.append(f'<row r="{r}">{cells}</row>')
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheetData>' + "".join(body) + '</sheetData></worksheet>')

    names = list(sheets)
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.'
        f'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(names) + 1))
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.spreadsheetml.sheet.main+xml"/>' + overrides + '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets>' + "".join(
                    f'<sheet name="{esc(name)}" sheetId="{i}" r:id="rId{i}"/>'
                    for i, name in enumerate(names, start=1)) + '</sheets></workbook>')
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/'
            f'2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(names) + 1)) + '</Relationships>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for i, name in enumerate(names, start=1):
            archive.writestr(f"xl/worksheets/sheet{i}.xml", one_sheet(sheets[name]))
    return buffer.getvalue()


def main() -> int:
    client = TestClient(product.app)
    login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    check("登录", login.status_code == 200, login.text[:80])

    # 口令哈希与会话密钥（ADR-D93）：配置里不许再有明文口令，哈希往返可用、损坏格式不回落
    from product.credentials import (hash_password as _hash_pw,  # noqa: E402
                                     plaintext_accounts as _plain_accounts,
                                     verify_password as _verify_pw)
    _stored = _hash_pw("自检口令")
    check("口令哈希：往返校验（对的口令通过、错的口令拒绝）",
          _verify_pw("自检口令", _stored)[0] and not _verify_pw("自检口令x", _stored)[0])
    check("口令哈希：损坏格式拒绝，不回落明文比较",
          not _verify_pw("自检口令", "pbkdf2_sha256$bad$xx$yy")[0])
    check("口令哈希：明文条目仍兼容并标记需升级", _verify_pw("明文口令", "明文口令") == (True, True))
    check("口令哈希：哈希串不含会破坏 PRODUCT_USERS 切分的字符（, 与 :）",
          "," not in _stored and ":" not in _stored)
    _plain = _plain_accounts(product.ENV.get("PRODUCT_USERS", ""))
    check("口令哈希：运行配置里已无明文口令", not _plain, "、".join(_plain) or "全部已哈希")
    check("会话签名密钥：不是已知弱值（否则可伪造管理员会话）",
          str(product.ENV.get("PRODUCT_SECRET") or "").strip()
          not in ("", "equipment-governance-secret", "equipment-governance-2026-hys"))

    health = client.get("/api/health").json()
    kernels = {item["name"]: item for item in health["services"]}
    check("健康检查（内核 + 模型）", health["services"] and all(
        item["up"] for name, item in kernels.items() if name.startswith("引擎内核")),
        "；".join(f"{item['name']}={item['up']}" for item in health["services"][:5]))

    models = client.get("/api/models/providers").json()
    check("模型提供商目录", len(models["vendors"]) >= 10, f"{len(models['vendors'])} 个厂商 / 角色 " + ",".join(models["roles"]))
    test_emb = client.post("/api/models/test", json={"role": "embedding"}).json()
    check("嵌入模型连通", bool(test_emb.get("ok")), test_emb.get("detail", "")[:90])
    test_chat = client.post("/api/models/test", json={"role": "chat"}).json()
    check("对话模型连通", bool(test_chat.get("ok")), test_chat.get("detail", "")[:90])
    if product.GATEWAY.rerank_configured():
        test_rerank = client.post("/api/models/test", json={"role": "rerank"}).json()
        check("重排模型连通", bool(test_rerank.get("ok")), test_rerank.get("detail", "")[:90])
    else:
        print("  [skip] 重排角色未配置（MODEL_RERANK_* 为空）：检索走纯混合排序")

    dataset = client.post("/api/rf/datasets", json={"name": "产品自检库（可删）", "description": "端到端自检"}).json()["dataset"]
    dataset_id = dataset["id"]
    check("建知识库", bool(dataset_id), dataset_id)

    # 采集门禁（ADR-D79）：逐文件判定，坏文件不能连累同批的好文件
    def upload_batch(pairs):
        return client.post(f"/api/kb/datasets/{dataset_id}/upload", params={"parse": "false"},
                           files=[("files", (name, content, "application/octet-stream"))
                                  for name, content in pairs]).json()

    good_md = "资料编号：HYS-CJ-001\n版本号：V1.0\n# 采集门禁自检\n正文。".encode("utf-8")
    mixed = upload_batch([("空文件.md", b""), ("采集门禁-正常.md", good_md)])
    codes = {item["code"] for item in mixed.get("failed") or []}
    check("采集门禁：坏文件不连累同批好文件",
          len(mixed.get("uploaded") or []) == 1 and codes == {"empty"},
          f"收录 {len(mixed.get('uploaded') or [])} / 拒收 {sorted(codes)}")
    # 这份"好文件"只为验证同批不被连累，留着会污染后面的分片总览断言（0 片的文档排在最前）
    gate_ids = [item["id"] for item in mixed.get("uploaded") or [] if item.get("id")]
    if gate_ids:
        client.request("DELETE", f"/api/rf/datasets/{dataset_id}/documents",
                       json={"document_ids": gate_ids})

    exe = upload_batch([("工具.exe", b"MZ" + b"\x00" * 64)])
    check("采集门禁：扩展名白名单外拒收",
          (exe.get("failed") or [{}])[0].get("code") == "suffix",
          (exe.get("failed") or [{}])[0].get("error", "")[:80])

    sheet_renamed = io.BytesIO()
    with zipfile.ZipFile(sheet_renamed, "w") as archive:
        archive.writestr("xl/workbook.xml", "<workbook/>")
    fake = upload_batch([("表格改名.docx", sheet_renamed.getvalue())])
    check("采集门禁：xlsx 改名成 docx 被认出（校验包内路径）",
          (fake.get("failed") or [{}])[0].get("code") == "mismatch",
          (fake.get("failed") or [{}])[0].get("error", "")[:80])

    broken = upload_batch([("损坏.docx", b"PK\x03\x04" + b"\x00" * 128)])
    check("采集门禁：结构损坏的压缩包被拒",
          (broken.get("failed") or [{}])[0].get("code") == "corrupt",
          (broken.get("failed") or [{}])[0].get("error", "")[:80])

    gbk = upload_batch([("旧编码.md", "资料编号：HYS-CJ-002\n密级：内部".encode("gb18030"))])
    check("采集门禁：非 UTF-8 文本被拒（不静默转码）",
          (gbk.get("failed") or [{}])[0].get("code") == "encoding",
          (gbk.get("failed") or [{}])[0].get("error", "")[:80])

    traversal = upload_batch([("../../逃逸.md", good_md)])
    escaped = (traversal.get("uploaded") or [{}])[0]
    check("采集门禁：路径穿越文件名被清洗成 basename",
          escaped.get("name") == "逃逸.md", f"落库名={escaped.get('name')}")
    if escaped.get("id"):
        client.request("DELETE", f"/api/rf/datasets/{dataset_id}/documents",
                       json={"document_ids": [escaped["id"]]})

    # 参数中心（ADR-D80 / docs/16 §2-14）：注册表口径 + 拒绝码 + 回滚语义。
    # 写操作只在临时库里做（变更记录是 append-only，自检不该往业务库塞噪声）。
    catalog = client.get("/api/params").json()
    shape = {group["key"]: len(group["items"]) for group in catalog["groups"]}
    flat = {row["key"]: row for group in catalog["groups"] for row in group["items"]}
    check("参数中心：五组 17 项，10 项可改",
          list(shape) == ["chunk", "retrieval", "generation", "resources", "providers"]
          and sum(shape.values()) == 17 and len(catalog.get("editable") or []) == 10,
          f"{shape} / 可改 {len(catalog.get('editable') or [])}")
    check("参数中心：只读项都写明了原因",
          not [key for key, row in flat.items() if not row["editable"] and not row.get("reason")],
          "、".join(key for key, row in flat.items() if not row["editable"] and not row.get("reason")))
    baseline = {
        "chunk.token_num": 512, "chunk.overlap": 0, "chunk.index_mode": "hybrid",
        "retrieval.top_k": 10, "retrieval.threshold": 0.2, "retrieval.vector_weight": 0.3,
        "retrieval.rerank": "auto",
        "generation.max_tokens": 2048, "generation.temperature": 0.2, "generation.thinking_tokens": 0,
        "resources.model_concurrency": 32, "resources.model_timeout_s": 300.0,
        "resources.biz_max_rows": 200,
        "providers.chat": "", "providers.embedding": "", "providers.rerank": "",
        "providers.embedding_dim": 0,
    }
    drifted = {key: flat[key]["default"] for key, want in baseline.items()
               if key not in flat or flat[key]["default"] != want}
    check("参数中心：默认值与改造前一致（改默认值等于改口径，要登记 ADR）",
          not drifted and set(flat) == set(baseline), f"{drifted or '17 项全对'}")
    providers_rows = next(group for group in catalog["groups"] if group["key"] == "providers")["items"]
    check("参数中心：接入组只读且带当前绑定",
          all(not row["editable"] and row.get("connection", {}).get("base_url") for row in providers_rows)
          and len(providers_rows) == 4,
          f"{len(providers_rows)} 项 / 首项 {providers_rows[0].get('value')}")

    rejections = {
        "越界": client.patch("/api/params", json={"key": "retrieval.top_k", "value": 999}),
        "类型错": client.patch("/api/params", json={"key": "chunk.token_num", "value": "五百"}),
        "只读项": client.patch("/api/params", json={"key": "chunk.overlap", "value": 64}),
        "未知键": client.patch("/api/params", json={"key": "retrieval.top_kk", "value": 5}),
    }
    check("参数中心：越界 / 类型错 / 只读 / 未知键分别被拒（400/400/409/404）",
          [item.status_code for item in rejections.values()] == [400, 400, 409, 404]
          and "不能大于 50" in rejections["越界"].json().get("detail", ""),
          "；".join(f"{name}={item.status_code}" for name, item in rejections.items()))
    guest = TestClient(product.app)
    guest.post("/api/auth/login", json={"username": "guest", "password": "guest123"})
    check("参数中心：业务用户看不了也改不了（403）",
          guest.get("/api/params").status_code == 403
          and guest.patch("/api/params", json={"key": "retrieval.top_k", "value": 12}).status_code == 403)

    with tempfile.TemporaryDirectory() as tmp:
        probe = Store(Path(tmp) / "params-selftest.db")
        first = params.change(probe, "retrieval.top_k", 12, "selftest", "自检改值")
        live_after = params.effective(probe)["retrieval.top_k"]
        same_value_rejected = False
        try:
            params.change(probe, "retrieval.top_k", 12, "selftest", "")
        except ValueError:
            same_value_rejected = True
        params.rollback(probe, first["change"]["id"], "selftest")
        history = probe.list_param_changes(limit=10)
        rolled = [row for row in history if row["rollback_of"]]
        original = next((row for row in history if row["id"] == first["change"]["id"]), {})
        check("参数中心：改值立即生效，回滚=再记一条且不改历史",
              live_after == 12 and same_value_rejected
              and params.effective(probe)["retrieval.top_k"] == 10
              and len(history) == 2 and rolled and rolled[0]["before"] == 12
              and original.get("before") == 10 and original.get("after") == 12,
              f"12→10 / {len(history)} 条记录 / rollback_of={rolled[0]['rollback_of'] if rolled else '缺失'}")
        check("参数中心：只存覆盖项（回滚后库里留有覆盖值，默认值只在注册表里）",
              probe.list_param_values() == {"retrieval.top_k": 10}
              and "chunk.token_num" not in probe.list_param_values(),
              str(probe.list_param_values()))
        probe.close()  # Windows 上连接不关，临时目录删不掉（WinError 32）

    # 接口管理（ADR-D81 / docs/16 §2-15）：清单由路由表生成 + 鉴权档从依赖树判定 +
    # 核验必须真打 + 六码五档。清单条数不写死——直接从 app.routes 数一遍来对，这样
    # 「新加接口忘了登记」和「清单漏了路由」都会被这条断言抓住。
    inventory = client.get("/api/interfaces")
    data = inventory.json()
    expected = sum(1 for route in product.app.routes
                   if str(getattr(route, "path", "")).startswith("/api/")
                   for method in (getattr(route, "methods", None) or set())
                   if method.upper() not in ("HEAD", "OPTIONS"))
    check("接口管理：门户接口清单与 app.routes 逐条对齐（清单不手写）",
          inventory.status_code == 200 and data["portal"]["total"] == expected
          and len(data["portal"]["modules"]) >= 15,
          f"清单 {data['portal']['total']} 条 / 路由表 {expected} 条 / {len(data['portal']['modules'])} 个模块")
    levels = data["portal"]["levels"]
    check("接口管理：没有未登记鉴权的裸奔路由",
          not data["unregistered"] and not levels.get("unregistered")
          and set(levels) <= {"public", "user", "admin", "superadmin"},
          f"{levels} / 未登记 {data['unregistered']}")
    manual = sorted(f"{row['method']} {row['path']}" for module in data["portal"]["modules"]
                    for row in module["routes"] if row["auth"] == "superadmin")
    # superadmin 档 = 改运行参数 + 审计清理/归档/复验 + 备份三动作（D88 起归档也归这一档：
    # 归档是写盘、复验会改台账，与「清理」同级，只给系统管理员）
    check("接口管理：鉴权档从依赖树判出（superadmin 档只有参数写、审计清理与归档、备份）",
          manual == ["PATCH /api/params", "POST /api/audit/archives",
                     "POST /api/audit/archives/verify", "POST /api/audit/prune", "POST /api/backup",
                     "POST /api/backup/drill", "POST /api/backup/verify",
                     "POST /api/params/rollback"],
          str(manual))
    check("接口管理：清单含三类接口（门户 / 模型端点 / 业务库）",
          data["portal"]["total"] > 0 and len(data["models"]) == 3
          and data["biz"]["kind"] in ("sqlite", "mysql")
          and set(data["biz"]["limits"]) == {"max_rows", "timeout_ms"},
          f"模型 {[m['role'] for m in data['models']]} / 业务库 {data['biz']['kind']}")
    check("接口管理：模型端点清单不含密钥字段",
          not [key for model in data["models"] for key in model
               if key in ("api_key", "key", "secret", "token")],
          "、".join(sorted({key for model in data["models"] for key in model}))[:100])

    checked = client.post("/api/interfaces/check", json={})
    outcome = checked.json()
    targets = {item["target"]: item for item in outcome.get("items") or []}
    check("接口管理：核验六类目标逐个真打并回耗时与说明",
          checked.status_code == 200 and len(targets) == 6
          and set(targets) == {"产品数据面", "前端产物", "对话模型", "嵌入模型", "重排模型", "只读查询"}
          and all(item["detail"] and "latency_ms" in item for item in targets.values()),
          f"{outcome.get('summary')}")
    check("接口管理：六项核验全部打通（任一不通这里就红，不做「跳过即通过」）",
          all(item["ok"] for item in targets.values()),
          "；".join(f"{item['target']}={item['ok']} {item['latency_ms']}ms" for item in targets.values()))
    after_check = client.get("/api/params").json()
    check("接口管理：核验只读，不改任何配置",
          after_check["config_sha"] == catalog["config_sha"]
          and after_check["editable"] == catalog["editable"],
          f"config_sha {catalog['config_sha']} → {after_check['config_sha']}")
    traces = client.get(f"/api/interfaces/checks?run_id={outcome.get('run_id', '')}").json()["checks"]
    check("接口管理：一次核验落 6 条留痕（谁 / 何时 / 分组 / 结果 / 耗时）",
          len(traces) == 6 and all(row["run_id"] == outcome["run_id"] and row["checked_by"]
                                   and row["checked_at"] and row["group_key"] in ("portal", "models", "biz")
                                   for row in traces),
          f"{len(traces)} 条 / run_id={outcome.get('run_id')}")
    auditor = TestClient(product.app)
    auditor.post("/api/auth/login", json={"username": "auditor", "password": "audit123"})
    check("接口管理：清单的鉴权档与真实拦截一致（审核员能看能核，不能改参数）",
          auditor.get("/api/interfaces").status_code == 200
          and auditor.get("/api/interfaces/checks?limit=1").status_code == 200
          and auditor.post("/api/interfaces/check", json={"groups": ["portal"]}).status_code == 200
          and auditor.patch("/api/params", json={"key": "retrieval.top_k", "value": 10}).status_code == 403)

    errors = {
        "缺参数": client.post("/api/auth/login", json={"username": "admin"}),
        "未登录": TestClient(product.app).get("/api/interfaces"),
        "业务用户": guest.get("/api/interfaces"),
        "越权改参数": guest.patch("/api/params", json={"key": "retrieval.top_k", "value": 12}),
        "不存在": client.patch("/api/params", json={"key": "no.such.key", "value": 1}),
    }
    codes = {name: (item.status_code, item.json().get("code"), item.json().get("detail"))
             for name, item in errors.items()}
    check("接口管理：错误码六码分档且响应体统一带 code / detail / status",
          [codes[n][0] for n in ("缺参数", "未登录", "业务用户", "不存在")] == [400, 401, 403, 404]
          and codes["缺参数"][1] == "param_missing" and codes["未登录"][1] == "unauthenticated"
          and codes["业务用户"][1] == "forbidden" and codes["不存在"][1] == "not_found"
          and all(item[2] for item in codes.values())
          and all(item.json().get("status") == item.status_code for item in errors.values()),
          "；".join(f"{name}={status}/{code}" for name, (status, code, _d) in codes.items()))

    health_rows = {row["name"]: row for row in client.get("/api/health").json()["services"]}
    soft = [row for name, row in health_rows.items() if name in ("对话模型", "嵌入模型")]
    check("接口管理：health 把「配置」与「实测」分开标（配置项不许写成就绪）",
          len(soft) == 2 and all(row.get("probe") == "config" and "未实测" in row["status"]
                                 and "就绪" not in row["status"] for row in soft)
          and all(row.get("probe") == "live" for name, row in health_rows.items()
                  if name in ("产品数据面", "重排模型")),
          "；".join(f"{row['name']}={row.get('probe')}/{row['status']}" for row in soft))

    # 操作审计（ADR-D82 / docs/16 §2-16）：写操作一律留痕、七要素、路径模板归一、四档结果。
    # 断言里**不制造真实 500**：`error` 档由纯函数覆盖（`audit.result_of(500)`）——在自检里
    # 故意打崩一个接口只能证明「能崩」，证明不了留痕。
    probe_memory = client.post("/api/memory", json={"title": "审计自检（可删）",
                                                   "content": "审计自检写入的正文不该进审计表"}).json()
    memory_id = (probe_memory.get("memory") or {}).get("id", "")
    client.delete(f"/api/memory/{memory_id}")
    client.post("/api/interfaces/check", json={"groups": ["portal"]})
    audit_page = client.get("/api/audit", params={"limit": 50}).json()
    rows = audit_page["items"]
    actions = [row["action"] for row in rows]
    check("操作审计：写操作自动留痕（新接口不用改代码，中间件全覆盖）",
          "POST /api/memory" in actions and "POST /api/interfaces/check" in actions
          and audit.is_audited("POST", "/api/还没写的接口") and audit.is_audited("PATCH", "/api/x/y"),
          f"{len(rows)} 条；未登记的新写接口默认记（不是默认放）")
    check("操作审计：动作标识由路径模板归一（不把原始 id 当动作）",
          f"DELETE /api/memory/{{memory_id}}" in actions
          and not [action for action in actions if memory_id and memory_id in action],
          f"memory_id={memory_id} 未出现在任何动作里")
    check("操作审计：七要素一条不少（时间/账号/角色/来源地址/动作/对象/结果）",
          all(row["at"] and row["username"] and row["role"] and row["ip"]
              and row["action"] and row["result"] in audit.RESULTS for row in rows),
          "；".join(sorted({row["role"] for row in rows})))
    check("操作审计：不存正文（审计只回答「谁动过」，改成了什么看业务明细）",
          not [row for row in rows if "审计自检写入的正文" in json.dumps(row, ensure_ascii=False)])
    check("操作审计：不记 GET（轮询会淹没真事件），只记写操作与敏感导出",
          not [row for row in rows
               if row["method"] == "GET" and row["action"] != "GET /api/audit/export"]
          and not audit.is_audited("GET", "/api/kb/datasets")
          and audit.is_audited("GET", "/api/audit/export"),
          f"{len([row for row in rows if row['method'] == 'GET'])} 条 GET（全部是审计导出）")
    by_user = client.get("/api/audit", params={"username": "guest", "limit": 20}).json()
    by_result = client.get("/api/audit", params={"result": "denied", "limit": 20}).json()
    by_action = client.get("/api/audit", params={"action": "PATCH /api/params"}).json()
    today = time.strftime("%Y-%m-%d")
    by_day = client.get("/api/audit", params={"start": today, "end": today, "limit": 5}).json()
    check("操作审计：四条件（时间/账号/动作/结果）可组合检索",
          by_user["total"] >= 1 and all(row["username"] == "guest" for row in by_user["items"])
          and by_result["total"] >= 1 and all(row["result"] == "denied" for row in by_result["items"])
          and by_action["total"] >= 1
          and all(row["action"] == "PATCH /api/params" for row in by_action["items"])
          and by_day["total"] >= 1,
          f"账号 guest {by_user['total']} / 被拒 {by_result['total']} / "
          f"PATCH 参数 {by_action['total']} / 只写日期也查得到 {by_day['total']}")
    ok_rows = client.get("/api/audit", params={"result": "ok", "limit": 1}).json()
    failed_rows = client.get("/api/audit", params={"result": "failed", "limit": 5}).json()
    check("操作审计：四档结果真的都在（被闸门挡下的 403 也留痕，那是安全信号）",
          ok_rows["total"] >= 1 and by_result["total"] >= 1 and failed_rows["total"] >= 1
          and any(row["status_code"] == 403 for row in by_result["items"])
          and audit.result_of(500) == "error" and audit.result_of(0) == "error",
          f"成功 {ok_rows['total']} / 被拒 {by_result['total']} / 失败 {failed_rows['total']} "
          f"/ 异常档由纯函数覆盖")
    exported = client.get("/api/audit/export")
    body = exported.text
    check("操作审计：导出 CSV 列序=七要素（带 BOM，Excel 直接开不乱码）",
          exported.status_code == 200 and "text/csv" in exported.headers.get("content-type", "")
          and body.startswith("\ufeff时间,账号,角色,来源地址,动作,对象标识,结果,状态码,说明")
          and len(body.strip().splitlines()) >= 2,
          f"{exported.headers.get('x-audit-total')} 条 / {len(body.strip().splitlines())} 行")
    exports = client.get("/api/audit", params={"action": "GET /api/audit/export"}).json()
    check("操作审计：导出本身也留痕（把「谁干了什么」整包带走要能查）",
          exports["total"] >= 1 and exports["items"][0]["username"] == "admin",
          f"{exports['total']} 次导出")
    check("操作审计：审核员能查能导、不能清理；业务用户 403",
          auditor.get("/api/audit", params={"limit": 1}).status_code == 200
          and auditor.get("/api/audit/export").status_code == 200
          and auditor.post("/api/audit/prune").status_code == 403
          and guest.get("/api/audit").status_code == 403
          and guest.get("/api/audit/export").status_code == 403)
    pruned = client.post("/api/audit/prune").json()
    prune_rows = client.get("/api/audit", params={"action": "POST /api/audit/prune"}).json()
    check("操作审计：清理只删过期记录且**必留一条清理记录**（不许静默删）",
          pruned["deleted"] == 0 and pruned["remaining"] >= 1
          and pruned["retention_days"] >= audit.MIN_RETENTION_DAYS
          and prune_rows["total"] >= 1
          and "清理 0 条" in prune_rows["items"][0]["detail"],
          f"删 {pruned['deleted']} / 剩 {pruned['remaining']} / 保留 {pruned['retention_days']} 天")
    check("操作审计：保留期不少于 6 个月，未到期不清",
          audit_page["retention"]["days"] >= 180
          and audit_page["retention"]["cutoff"] < time.strftime("%Y-%m-%d %H:%M:%S")
          and audit_page["retention"]["overdue"] is False,
          f"{audit_page['retention']['days']} 天 / 到期线 {audit_page['retention']['cutoff']}")

    # 审计按日归档 + 清理前置校验（ADR-D88 / docs/16 §2-16）：
    # 「日志只增不删、按日归档、产物不可就地修改」。文件级语义（只读 / 不覆盖 / 复算校验）
    # 用**临时目录 + 临时库**跑，不碰产品库与真产物；端到端只测今天的产物与四档鉴权——
    # 那些是幂等的，重跑只会「补缺的日子」。
    arc_root = Path(tempfile.mkdtemp(prefix="selftest-audit-"))
    arc_store = Store(arc_root / "probe.db")
    old_day = "2025-03-01"
    for seq in range(2):
        arc_store.add_audit(username="ops", role="admin", ip="10.0.0.9", method="POST",
                            route="/api/params", target="", result="ok", status_code=200,
                            detail="归档自检用旧记录", at=f"{old_day} 1{seq}:00:00")
    day, day_lo, day_hi = audit.daily_ranges(old_day, old_day)[0]
    day_rows = arc_store.list_audit(start=day_lo, end=day_hi, limit=100, offset=0)
    arc_file = arc_root / "archive" / audit.archive_name(day)
    written = audit.write_archive(arc_file, audit.archive_csv(day_rows))
    check("审计归档：按日一个产物、写入即只读、校验值是磁盘回读实算",
          written["skipped"] is False and written["readonly"] is True
          and audit.is_readonly(arc_file) and written["bytes"] > 0
          and written["sha256"] == audit.sha256_file(arc_file) and len(day_rows) == 2,
          f"{arc_file.name} / {written['bytes']} 字节 / {written['sha256'][:10]}")
    again = audit.write_archive(arc_file, audit.archive_csv(day_rows + day_rows))
    check("审计归档：同名一律不覆盖（内容不同也不重写，重跑只补缺的日子）",
          again["skipped"] is True and again["sha256"] == written["sha256"]
          and again["bytes"] == written["bytes"],
          "第二次给的是双倍内容，落盘仍是原样")
    os.chmod(arc_file, 0o644)
    original_bytes = arc_file.read_bytes()
    arc_file.write_bytes(original_bytes[:-1] + b"X")
    broken = audit.verify_archive(arc_file, written["sha256"])
    check("审计归档：改一个字节就校验不过（复算磁盘 sha256，不拿台账里的值糊弄）",
          broken["ok"] is False and broken["reason"] == "mismatch", broken["detail"][:48])
    arc_file.write_bytes(original_bytes)
    os.chmod(arc_file, 0o444)
    check("审计归档：还原后复验通过；文件被移走要报 missing 而不是通过",
          audit.verify_archive(arc_file, written["sha256"])["ok"] is True
          and audit.verify_archive(arc_root / "gone.csv", "abc")["reason"] == "missing")
    bad_ranges = 0
    for pair in (("2026-10-22", "2026-10-20"), ("", ""), ("2026-10-01", "2027-12-31")):
        try:
            audit.daily_ranges(*pair)
        except ValueError:
            bad_ranges += 1
    check("审计归档：非法区间一律拒绝（反向 / 空 / 超 366 天），不静默截断", bad_ranges == 3)
    cutoff_old = f"{old_day} 23:59:59"
    need_days = [item for item, _lo, _hi in audit.daily_ranges(old_day, cutoff_old)]
    refused = ""
    try:
        arc_store.prune_audit(cutoff_old, days=need_days)
    except ValueError as exc:
        refused = str(exc)
    check("审计清理：待删区间没有归档就整批拒绝，并列出缺哪几天（一条都不删）",
          "没有归档产物" in refused and old_day in refused
          and arc_store.count_audit(action="POST /api/params") == 2,
          refused[:64])
    arc_store.add_audit_archive(day=day, count=len(day_rows), size=written["bytes"],
                                sha256=written["sha256"], path=str(arc_file),
                                operator="selftest", verify_ok=1)
    duplicate = arc_store.add_audit_archive(day=day, count=999, size=1, sha256="deadbeef",
                                            path="/nowhere")
    check("审计归档台账：同一天只一行（再归档不改写已登记的校验值）",
          duplicate["count"] == len(day_rows) and duplicate["sha256"] == written["sha256"]
          and arc_store.count_audit_archives() == 1)
    done = arc_store.prune_audit(cutoff_old, days=need_days, by="selftest",
                                 role="superadmin", ip="10.0.0.9")
    prune_rows = arc_store.list_audit(action="POST /api/audit/prune", limit=5, offset=0)
    check("审计清理：区间每天都有归档才删，删完留一条带条数与归档天数的记录",
          done["deleted"] == 2 and arc_store.count_audit() == 1 and prune_rows
          and "清理 2 条" in prune_rows[0]["detail"] and "已归档 1 天" in prune_rows[0]["detail"],
          f"删 {done['deleted']} / 剩 1（那条是 audit.prune 自己）")
    today = time.strftime("%Y-%m-%d")
    made = client.post("/api/audit/archives", json={"start": today, "end": today})
    ledger = client.get("/api/audit/archives", params={"limit": 5}).json()
    today_file = product.AUDIT_ARCHIVE_DIR / audit.archive_name(today)
    check("审计归档：接口按日落盘并登记台账（重跑幂等：created 或 exists 都算对）",
          made.status_code == 200 and made.json()["days"] == 1
          and made.json()["created"] + made.json()["existing"] == 1
          and today_file.exists() and audit.is_readonly(today_file)
          and any(item["day"] == today for item in ledger["items"])
          and ledger["summary"]["required"] >= 0,
          f"{today_file.name} / {made.json()['created']} 新建 / 台账 {ledger['total']} 天")
    checked = client.post("/api/audit/archives/verify", json={"start": today, "end": today})
    check("审计归档：复验接口真读磁盘（今天这份必须通过）",
          checked.status_code == 200 and checked.json()["ok"] is True
          and checked.json()["passed"] == 1 and checked.json()["items"][0]["bytes"] > 0,
          f"{checked.json()['checked']} 份 / 通过 {checked.json()['passed']}")
    anon_arc = TestClient(product.app)
    check("审计归档：看台账=审核员及以上，归档与复验=系统管理员，业务用户 403、未登录 401",
          auditor.get("/api/audit/archives").status_code == 200
          and auditor.post("/api/audit/archives",
                           json={"start": today, "end": today}).status_code == 403
          and auditor.post("/api/audit/archives/verify", json={"start": today}).status_code == 403
          and guest.get("/api/audit/archives").status_code == 403
          and anon_arc.get("/api/audit/archives").status_code == 401)
    shutil.rmtree(arc_root, ignore_errors=True)

    # 备份与恢复（ADR-D83 / docs/16 §2-17）：四类对象、manifest 校验值、增量叠加、隔离演练。
    # **模块层用临时小库跑**（不备产品库）：自检要快、要干净，真库备份由运维在页面上触发。
    probe_root = Path(tempfile.mkdtemp(prefix="selftest-bkp-"))
    try:
        probe_db = probe_root / "src" / "equipment.db"
        probe_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(probe_db))
        conn.executescript(
            "CREATE TABLE datasets (id VARCHAR(64));"
            "CREATE TABLE chunks (id VARCHAR(64), content LONGTEXT, doc_no VARCHAR(64),"
            " clause_no VARCHAR(64), title_path VARCHAR(200));")
        conn.execute("INSERT INTO datasets (id) VALUES ('ds-1')")
        for seq in range(3):
            conn.execute("INSERT INTO chunks VALUES (?,?,?,?,?)",
                         (f"c-{seq}", f"第{seq}条 巡检与缺陷处置", "GB-1", f"{seq}.1", "第一层"))
        conn.commit()
        conn.close()
        probe_files = probe_root / "src" / "files"
        probe_files.mkdir(parents=True)
        (probe_files / "a.md").write_text("巡检原文", encoding="utf-8")
        (probe_files / "b.md").write_text("缺陷原文", encoding="utf-8")
        probe_cfg = probe_root / "src" / "equipment.env"
        probe_cfg.write_text("KEY=1\n", encoding="utf-8")
        dest = probe_root / "bkps"

        full = backuplib.create_backup(
            dest_root=dest, db_path=probe_db, files_dir=probe_files,
            assets_dir=probe_root / "src" / "assets", configs=[probe_cfg], kind="full",
            operator="selftest", sampler=lambda: backuplib.sample_hits(probe_db))
        check("备份：一次备份 = 目录 + manifest，四类对象齐全（向量索引明确标可重建、不备）",
              (dest / full["id"] / backuplib.MANIFEST_NAME).exists()
              and full["objects"]["config"]["files"] and full["objects"]["db"]["files"]
              and full["objects"]["files"]["files"]
              and full["objects"]["vector"]["files"] == []
              and full["objects"]["vector"]["rebuildable"] is True,
              f"{full['file_count']} 文件 / {full['size_bytes']} 字节 / "
              f"校验值 {full['checksum'][:10]}")

        verified = backuplib.verify_backup(dest / full["id"])
        check("备份：校验值可复算（逐文件 sha256 + 整体校验值一次算出）",
              verified["ok"] and verified["checksum_match"]
              and verified["checked_files"] == full["file_count"],
              f"{verified['checked_files']} 文件全对 / 校验值 {verified['checksum'][:10]}")

        tampered = dest / full["id"] / full["objects"]["config"]["files"][0]["path"]
        original = tampered.read_bytes()
        tampered.write_bytes(b"KEY=2\n")
        broken = backuplib.verify_backup(dest / full["id"])
        tampered.write_bytes(original)
        check("备份：文件被改就校验不过（复算用磁盘实算值，不是拿记录值糊弄）",
              not broken["ok"] and broken["changed"] and not broken["checksum_match"],
              f"changed={broken['changed']}")

        restored = backuplib.restore_to(dest / full["id"], probe_root / "restore")
        counts = backuplib.compare_counts(full["objects"]["db"]["counts"], restored["db_path"])
        sample = backuplib.compare_sample(full["sample"], backuplib.sample_hits(restored["db_path"]))
        check("备份：还原到临时目录后，关键表条数与抽样检索结果都与备份时一致",
              restored["restored"] == full["file_count"] and counts["ok"] and counts["key_ok"]
              and sample["ok"] and sample["questions"] == len(backuplib.SAMPLE_QUESTIONS),
              f"还原 {restored['restored']} 文件 / datasets·chunks 一致 / "
              f"抽样 {sample['questions']} 问句")

        base_manifest = backuplib.read_manifest(dest / full["id"])
        (probe_files / "c.md").write_text("新增原文", encoding="utf-8")
        inc = backuplib.create_backup(
            dest_root=dest, db_path=probe_db, files_dir=probe_files,
            assets_dir=probe_root / "src" / "assets", configs=[probe_cfg], kind="incremental",
            base=base_manifest, operator="selftest",
            sampler=lambda: backuplib.sample_hits(probe_db))
        inc_restore = backuplib.restore_to(dest / inc["id"], probe_root / "restore-inc",
                                           base_folder=dest / full["id"])
        check("备份：增量只拷变化文件但仍完整备库，还原靠基线补齐",
              inc["base"] == full["id"] and inc["objects"]["db"]["files"]
              and inc["objects"]["files"]["skipped"] == 2
              and inc["objects"]["files"]["inherited"]
              and not inc_restore["missing_inherited"] and inc_restore["base_restored"] > 0,
              f"跳过 {inc['objects']['files']['skipped']} / 继承 "
              f"{len(inc['objects']['files']['inherited'])} / 自备 {inc['file_count']}")
        refused = False
        try:
            backuplib.restore_to(dest / inc["id"], probe_root / "restore-bad")
        except FileNotFoundError:
            refused = True
        check("备份：增量缺基线时明确报错（不给「看起来还原成功」的半份数据）", refused)
        twin = backuplib.create_backup(
            dest_root=dest, db_path=probe_db, files_dir=probe_files,
            assets_dir=probe_root / "src" / "assets", configs=[probe_cfg], kind="full",
            operator="selftest", sampler=lambda: backuplib.sample_hits(probe_db))
        check("备份：同一秒内连做两次不撞同一个目录（id 到秒，撞了加序号不覆盖）",
              twin["id"] != full["id"] and (dest / twin["id"]).exists()
              and (dest / full["id"]).exists(),
              f"{full['id']} / {twin['id']}")
        pinned = backuplib.keep_plan(
            [{"id": full["id"], "kind": "full", "created_at": "2026-10-01 00:00:00",
              "rotated": False},
             {"id": "bkp-older", "kind": "full", "created_at": "2026-09-01 00:00:00",
              "rotated": False},
             {"id": inc["id"], "kind": "incremental", "created_at": "2026-10-02 00:00:00",
              "rotated": False, "base": full["id"]}], 1, "full")
        check("备份：轮转不轮掉仍被增量引用的基线（轮掉就成了孤链）",
              full["id"] not in pinned, f"该轮转 {pinned}")
    finally:
        shutil.rmtree(probe_root, ignore_errors=True)

    overview = client.get("/api/backup").json()
    check("备份：台账页给出策略、四类对象与恢复优先序（配置→库→原文→向量）",
          [row["key"] for row in overview["objects"]] == ["config", "db", "files", "vector"]
          and overview["policy"]["restore_order"] == ["config", "db", "files", "vector"]
          and overview["policy"]["keep"] >= 1 and overview["policy"]["full_days"] >= 1
          and isinstance(overview["policy"]["configured"], bool)
          and [col["key"] for col in overview["columns"]]
          == ["created_at", "kind", "objects", "size_bytes", "checksum", "path"],
          f"目录 {overview['policy']['dir']} / 同盘={not overview['policy']['separated']} / "
          f"保留 {overview['policy']['keep']} 份 / 全量周期 {overview['policy']['full_days']} 天")
    check("备份：台账五项一条不少（时间/对象范围/体积/校验值/存放位置）",
          {col["label"] for col in overview["columns"]}
          == {"备份时间", "类型", "对象范围", "体积", "校验值", "存放位置"},
          "、".join(col["label"] for col in overview["columns"]))
    check("备份：审核员可看台账，业务用户 403；发起/校验/演练**仅系统管理员**",
          auditor.get("/api/backup").status_code == 200
          and guest.get("/api/backup").status_code == 403
          and guest.post("/api/backup", json={"kind": "full"}).status_code == 403
          and auditor.post("/api/backup", json={"kind": "full"}).status_code == 403
          and auditor.post("/api/backup/verify", json={"id": "bkp-nope"}).status_code == 403)
    bad_kind = client.post("/api/backup", json={"kind": "weekly"})
    check("备份：非法类型与不存在的备份都明确报错（不静默当全量、不假装成功）",
          bad_kind.status_code == 400 and "param_invalid" in bad_kind.text
          and client.post("/api/backup/verify", json={"id": "bkp-nope"}).status_code == 404
          and client.post("/api/backup/drill", json={"id": "bkp-nope"}).status_code == 404,
          bad_kind.text[:90])

    graph_status: dict = {}
    if DOCX.exists():
        with DOCX.open("rb") as handle:
            upload = client.post(f"/api/kb/datasets/{dataset_id}/upload?parse=true",
                                 files=[("files", (DOCX.name, handle.read(), "application/octet-stream"))])
        check("上传并解析", upload.status_code == 200 and upload.json()["uploaded"], upload.text[:120])
        document_id = upload.json()["uploaded"][0]["id"]
        deadline = time.time() + 900
        status = {}
        while time.time() < deadline:
            status = client.get(f"/api/rf/datasets/{dataset_id}/documents/{document_id}").json()["document"]
            if status["run"] in ("DONE", "FAIL"):
                break
            time.sleep(3)
        check("解析完成并建立向量索引", status.get("run") == "DONE",
              f"run={status.get('run')} 切片={status.get('chunk_count')} 消息={str(status.get('progress_msg'))[:70]}")

        chunks = client.get(f"/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks", params={"page_size": 5}).json()
        check("切片可查", len(chunks.get("chunks") or []) > 0, f"共 {chunks.get('total')} 片")

        retrieval = client.post("/api/rf/retrieval", json={"question": "本开发计划的文档编号是什么？",
                                                           "dataset_ids": [dataset_id], "page_size": 5}).json()
        check("检索命中", bool(retrieval.get("chunks")),
              f"命中 {retrieval.get('total')} 条 / {retrieval.get('elapsed')} ms / mode={retrieval.get('mode')} / "
              f"首条 {str((retrieval.get('chunks') or [{}])[0].get('content'))[:40]}")

        # 密级过滤（docs/16 ADR-D71）：低密用户在**打分之前**就被裁掉高密切片，
        # 不是"检索出来再藏起来"——所以 total、候选池、图谱回捞、重排候选全都看不到。
        locked = client.patch(f"/api/kb/documents/{document_id}/secret", json={"secret_level": "机密"})
        check("文档人工定密", locked.status_code == 200 and locked.json().get("secret_level") == "机密",
              locked.text[:90])
        saved_secrets = product.ENV.get("PRODUCT_USER_SECRETS", "")
        try:
            product.ENV["PRODUCT_USER_SECRETS"] = "auditor:内部"
            low = TestClient(product.app)
            low.post("/api/auth/login", json={"username": "auditor", "password": "audit123"})
            probe = low.post("/api/rf/retrieval", json={
                "question": "本开发计划的文档编号是什么？", "dataset_ids": [dataset_id],
                "page_size": 5}).json()
            check("低密用户检索不到高密资料",
                  int(probe.get("total") or 0) == 0
                  and int((probe.get("secret") or {}).get("dropped") or 0) > 0,
                  f"命中 {probe.get('total')} / 裁掉 {(probe.get('secret') or {}).get('dropped')} 片 / "
                  f"上限 {(probe.get('secret') or {}).get('limit')}")
            product.ENV["PRODUCT_USER_SECRETS"] = "auditor:机密"
            high = low.post("/api/rf/retrieval", json={
                "question": "本开发计划的文档编号是什么？", "dataset_ids": [dataset_id],
                "page_size": 5}).json()
            check("提权后同一问题可见", int(high.get("total") or 0) > 0,
                  f"命中 {high.get('total')} 片 / 上限 {(high.get('secret') or {}).get('limit')}")
        finally:
            product.ENV["PRODUCT_USER_SECRETS"] = saved_secrets
        client.patch(f"/api/kb/documents/{document_id}/secret", json={"secret_level": "内部"})

        # 重排（docs/16 D53）：配了重排角色就必须真的接进检索，且能一键关掉做对照
        if product.GATEWAY.rerank_configured():
            reranked = client.post("/api/rf/retrieval", json={"question": "本开发计划的文档编号是什么？",
                                                              "dataset_ids": [dataset_id], "page_size": 5,
                                                              "use_rerank": True}).json()
            top = (reranked.get("chunks") or [{}])[0]
            check("重排接入检索（use_rerank=true）", "+rerank" in str(reranked.get("mode")),
                  f"mode={reranked.get('mode')} 重排 {reranked.get('reranked')} 条 / "
                  f"首条重排分 {top.get('rerank_score')}")
            plain = client.post("/api/rf/retrieval", json={"question": "本开发计划的文档编号是什么？",
                                                           "dataset_ids": [dataset_id], "page_size": 5,
                                                           "use_rerank": False}).json()
            check("重排可关（use_rerank=false 回纯混合）", "+rerank" not in str(plain.get("mode")),
                  f"mode={plain.get('mode')}")

        before_count = client.get(f"/api/rf/datasets/{dataset_id}/documents/{document_id}").json()["document"]["chunk_count"]
        manual = client.post(f"/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks",
                             json={"content": "产品自检人工切片：代号 ZJ-PRODUCT-001。", "important_keywords": ["自检代号"]}).json()
        chunk_id = (manual.get("chunk") or {}).get("id")
        check("人工新增切片（即时向量化）", bool(chunk_id))
        after_add = client.get(f"/api/rf/datasets/{dataset_id}/documents/{document_id}").json()["document"]["chunk_count"]
        check("新增切片后文档切片数 +1", after_add == before_count + 1, f"{before_count} -> {after_add}")
        if chunk_id:
            check("停用切片", client.put(f"/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks/{chunk_id}",
                                     json={"available": False}).status_code == 200)
            check("删除切片", client.request("DELETE", f"/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks",
                                        json={"chunk_ids": [chunk_id]}).status_code == 200)
            after_del = client.get(f"/api/rf/datasets/{dataset_id}/documents/{document_id}").json()["document"]["chunk_count"]
            check("删除切片后文档切片数同步（回归：曾只删切片不更新 chunk_count）", after_del == before_count,
                  f"{before_count} -> {after_add} -> {after_del}")

        # 预处理 / 分片总览与批量操作（数据治理台「预处理与分片」页签）
        overview = client.get(f"/api/kb/datasets/{dataset_id}/chunk-overview").json()
        check("分片总览（文档 × 规则 × 分片数 × 状态）",
              overview["total"] >= 1 and overview["items"][0]["chunk_count"] > 0
              and bool(overview["dataset"]["chunk_method"]),
              f"{overview['total']} 份 / 首行 {overview['items'][0]['name']} "
              f"{overview['items'][0]['chunk_count']} 片 {overview['items'][0]['rule_state']}")
        removed = client.post(f"/api/kb/datasets/{dataset_id}/chunks/ops",
                              json={"action": "remove", "document_ids": [document_id]}).json()
        check("批量移除分片（文档与预处理版本保留）",
              removed["succeeded"] == 1 and removed["results"][0]["removed"] is True)
        after_remove = client.get(f"/api/kb/datasets/{dataset_id}/chunk-overview").json()["items"][0]
        check("移除后分片数归零、文档还在",
              after_remove["chunk_count"] == 0 and after_remove["document_id"] == document_id,
              f"{after_remove['chunk_count']} 片 / {after_remove['name']}")
        prepared = client.post(f"/api/kb/datasets/{dataset_id}/chunks/ops",
                               json={"action": "repreprocess", "document_ids": [document_id]}).json()
        pre_row = (prepared.get("results") or [{}])[0]
        block_count = int((pre_row.get("preprocess") or {}).get("block_count") or 0)
        check("「重新预处理」重出块序列（不落分片、不嵌向量）",
              prepared["succeeded"] == 1 and block_count > 0 and not pre_row.get("chunks"),
              f"{block_count} 块")
        versions = client.get(f"/api/kb/documents/{document_id}/preprocess").json()["items"]
        check("预处理版本可列（同一份原件可反复出块序列）", len(versions) >= 1, f"{len(versions)} 版")
        detail = client.get(f"/api/kb/preprocess/{versions[0]['id']}",
                            params={"limit": 5, "offset": 0}).json()
        check("预处理详情：概览 + 标题树 + 分页块序列",
              detail["total"] == block_count and len(detail["blocks"]) <= 5
              and isinstance(detail["overview"].get("block_count"), int),
              f"{detail['total']} 块 / 本次返回 {len(detail['blocks'])}")
        edited = client.patch(f"/api/kb/preprocess/{versions[0]['id']}/blocks/0",
                              json={"action": "update", "text": "（校对后的标题）",
                                    "note": "自检"}).json()
        check("块校对：改文本并留痕（谁改的、改前改后）",
              edited.get("ok") is True and bool(edited.get("edited_by")) and bool(edited.get("edits")),
              f"by {edited.get('edited_by')}")
        page_meta = client.get(f"/api/kb/documents/{document_id}/page-meta").json()
        check("页信息如实（非 PDF 不给可渲染，并说明原因）",
              page_meta.get("renderable") is False and bool(page_meta.get("reason")),
              str(page_meta.get("reason"))[:40])
        restored = client.post(f"/api/kb/datasets/{dataset_id}/chunks/ops",
                               json={"action": "oneclick", "document_ids": [document_id]}).json()
        check("重切并提交（一键更新）把分片重新切回来",
              restored["succeeded"] == 1 and int(restored["results"][0].get("chunks") or 0) > 0,
              f"{restored['results'][0].get('chunks')} 片")
        batches = client.get("/api/kb/batches", params={"document_id": document_id}).json()["batches"]
        check("分片批次可列（草稿 / 已提交两态）",
              len(batches) >= 1 and any(str(row.get("status")) == "committed" for row in batches),
              f"{len(batches)} 批 / {[row.get('status') for row in batches][:3]}")
        overview_after = client.get(f"/api/kb/datasets/{dataset_id}/chunk-overview").json()["items"][0]
        check("总览统计与两阶段一致（预处理版本 / 已提交批次）",
              overview_after["preprocess_count"] >= 1 and overview_after["committed_count"] >= 1,
              f"预处理 {overview_after['preprocess_count']} 版 / 已提交 "
              f"{overview_after['committed_count']} 批")

        # 文档级 启用/禁用：禁用必须落库并让该文档退出检索（回归：曾因 update_document 忽略 enabled 而假成功）
        client.put(f"/api/rf/datasets/{dataset_id}/documents/{document_id}", json={"enabled": 0})
        disabled = client.get(f"/api/rf/datasets/{dataset_id}/documents/{document_id}").json()["document"]
        check("禁用文档（状态落库）", disabled.get("status") == "0", f"status={disabled.get('status')}")
        blocked = client.post("/api/rf/retrieval", json={"question": "本开发计划的文档编号是什么？",
                                                        "dataset_ids": [dataset_id], "page_size": 5}).json()
        check("禁用文档退出检索",
              not any(item.get("document_id") == document_id for item in (blocked.get("chunks") or [])),
              f"命中 {len(blocked.get('chunks') or [])} 条")
        client.put(f"/api/rf/datasets/{dataset_id}/documents/{document_id}", json={"enabled": 1})
        enabled = client.get(f"/api/rf/datasets/{dataset_id}/documents/{document_id}").json()["document"]
        check("恢复启用文档", enabled.get("status") == "1", f"status={enabled.get('status')}")

        graph = client.post(f"/api/kb/datasets/{dataset_id}/graph/build").json()
        check("构建知识图谱", graph.get("entity_count", 0) > 0,
              f"实体 {graph.get('entity_count')} / 关系 {graph.get('relation_count')}")
        nodes = graph.get("nodes") or []
        check("图谱实体带类别", all(node.get("category") for node in nodes),
              json.dumps((graph.get("stats") or {}).get("categories") or {}, ensure_ascii=False))
        bad = [node["name"] for node in nodes if any(ch in node["name"] for ch in "_<>=(){};")]
        check("图谱已过滤代码标识", not bad, f"残留：{bad[:5]}" if bad else "无代码标识")
        check("图谱稀疏化（每点≤3 条边）", graph.get("relation_count", 0) <= len(nodes) * 3,
              f"{graph.get('relation_count')} 边 / {len(nodes)} 点")

        # 图数据库（自研 Rust 图库）：构图入库 + Cypher 查询
        graph_status = client.get("/api/graph/status").json()
        check("图数据库可达", graph_status.get("backend") == "graph" and graph_status.get("reachable"),
              f"{graph_status.get('version')} · {graph_status.get('storage')} @ {graph_status.get('uri')}")
        db = (graph.get("graphdb") or {})
        check("构图写入图数据库", db.get("ok") and (db.get("nodes") or 0) > 0,
              f"图库 {db.get('nodes')} 实体 / {db.get('relationships')} 关系")
        entities = client.get("/api/graph/entities", params={"dataset_id": dataset_id, "limit": 10}).json()
        check("图库实体检索（Cypher）", len(entities.get("entities") or []) > 0,
              "、".join(item["name"] for item in (entities.get("entities") or [])[:5]))
        if entities.get("entities"):
            top = entities["entities"][0]["name"]
            neighbours = client.get("/api/graph/neighbours",
                                    params={"dataset_id": dataset_id, "entity": top}).json()
            check("图库邻居查询（Cypher）", bool(neighbours.get("neighbours")),
                  f"{top} → " + "、".join(item["name"] for item in (neighbours.get("neighbours") or [])[:4]))
        model = client.get("/api/graph/model").json()
        check("图模型自述（标签/关系类型/索引）",
              bool(model.get("labels")) and bool(model.get("relationship_types"))
              and bool(model.get("indexes")),
              "标签 " + "/".join(model.get("labels") or []) +
              "；类型 " + "/".join(model.get("relationship_types") or []))
        central = client.get("/api/graph/central",
                             params={"dataset_id": dataset_id, "limit": 5}).json()
        check("图库中心度排名", len(central.get("entities") or []) > 0,
              "、".join(f"{item['name']}({item['degree']})" for item in (central.get("entities") or [])[:3]))
        board = client.get("/api/graph/versions", params={"dataset_id": dataset_id}).json()
        check("图库版本看板", isinstance(board.get("rows"), list),
              f"{len(board.get('rows') or [])} 份资料带版本关系")

        # 点节点看「它从哪来」：图库答不了「这句话写在哪」，出处一律回产品库切片查
        spot = client.get(f"/api/kb/datasets/{dataset_id}/documents/{document_id}/chunks").json()
        listed = (spot.get("data") or {}).get("chunks") or []
        body = (listed[0].get("content") if listed else "") or ""
        words = re.findall(r"[\u4e00-\u9fa5]{4}", body)
        graph_nodes = [item["name"] for item in (graph.get("nodes") or [])]
        subject = (graph_nodes[0] if graph_nodes else "") or (words[0] if words else "")
        detail = client.get("/api/graph/node",
                            params={"dataset_id": dataset_id, "name": subject}).json()["data"]
        if not detail["refs"] and words:
            # 实体名是别名或概括词时命中不到是允许的（要如实给提示），
            # 但命中路径本身必须通——拿切片里确实出现的词再跑一次。
            subject = words[0]
            detail = client.get("/api/graph/node",
                                params={"dataset_id": dataset_id, "name": subject}).json()["data"]
        refs = detail["refs"]
        check("图谱节点看出处（逐条带定位串）", bool(refs),
              f"{subject} → {detail['ref_count']} 条 / " + (refs[0]["locate"] if refs else detail["hint"]))
        if refs:
            first = refs[0]
            check("出处命中区间可用（前端按 hit 区间高亮）",
                  first["hit_end"] > first["hit_start"] >= 0 and bool(first["snippet"]),
                  f"{first['document_name']} 命中 {first['hit_start']}-{first['hit_end']} / {first['chunk_id']}")
            check("切片清单带 id 与字符区间（图谱「跳到原文」按 id 定位）",
                  bool(listed) and bool(listed[0].get("id")) and listed[0].get("char_end", 0) > 0,
                  f"{len(listed)} 片 / 末片 char_end={listed[-1].get('char_end') if listed else 0}")
        missing = client.get("/api/graph/node",
                             params={"dataset_id": dataset_id, "name": "自检库里没有的实体ZZZ"}).json()["data"]
        check("出处查不到时如实返回 0 条 + 提示（不是 404）",
              missing["ref_count"] == 0 and bool(missing["hint"]), missing["hint"][:70])

        # 精确查询规则（docs/18 §6.1.1 规则抽取链）：规则增改留痕 + 试跑 + 抽取留痕
        rules = client.get("/api/qa/rules").json()
        builtins = [item for item in rules["data"] if item["builtin"]]
        check("规则清单（内置三类 + 四类字典）",
              len(builtins) >= 3 and set(rules["kinds"]) == {"param", "clause", "table", "list"},
              "、".join(item["name"] for item in builtins))
        if builtins:
            refused = client.delete(f"/api/qa/rules/{builtins[0]['id']}")
            check("内置规则不可删（400）", refused.status_code == 400, refused.text[:80])
        made = client.post("/api/qa/rules", json={"name": "自检规则", "kind": "list", "enabled": True,
                                                  "config": {"list_words": ["自检"]},
                                                  "note": "自检建，用完删"}).json()
        check("新增规则并留痕", bool(made.get("rule", {}).get("id")) and (made.get("audits") or [{}])[0].get("action") == "create",
              f"{made.get('rule', {}).get('id')} / 留痕 {(made.get('audits') or [{}])[0].get('after')}")
        stopped = client.post("/api/qa/rules", json={"id": made["rule"]["id"], "name": "自检规则", "kind": "list",
                                                     "enabled": False, "config": {"list_words": ["自检"]},
                                                     "note": "自检停用"}).json()
        check("改规则（停用）留痕 before → after",
              (stopped.get("rule") or {}).get("enabled") is False and len(stopped.get("audits") or []) >= 2,
              str((stopped.get("audits") or [{}])[0].get("before"))[:60] + " → "
              + str((stopped.get("audits") or [{}])[0].get("after"))[:60])
        extract = client.post("/api/qa/extract", json={"query": "本开发计划的文档编号是多少",
                                                       "mode": "exact", "top_k": 5,
                                                       "threshold": 0.2}).json()["data"]
        check("规则链试跑（出结构化结果或如实未命中，不报错）",
              extract.get("chain") == "rule" and "items" in extract and "route_reason" in extract,
              f"kind={extract.get('kind')} 条目 {len(extract.get('items') or [])} / "
              f"{extract.get('elapsed_ms')} ms / {str(extract.get('route_reason'))[:50]}")
        logs = client.get("/api/qa/rule-logs", params={"limit": 5}).json()
        check("抽取留痕落库（问题 → 规则 → 命中位置 → 输出）",
              bool(logs.get("data")) and bool(logs["data"][0].get("question")),
              f"{len(logs.get('data') or [])} 条，最近：{str((logs.get('data') or [{}])[0].get('question'))[:30]}")
        if made.get("rule", {}).get("id"):
            client.delete(f"/api/qa/rules/{made['rule']['id']}")

        # 问答链（检索 → 生成 → 引用）+ 三主观三客观
        answer, resources, evaluation = ask(client, "本开发计划的文档编号是什么？")
        check("问答链返回带引用答案", bool(answer.strip()) and bool(resources),
              f"答案 {len(answer)} 字 / 引用 {len(resources)} 条")
        objective = (evaluation or {}).get("objective") or {}
        check("命中：客观三项自动计算（FA/KC/RE，docs/01 V2.2）",
              all(objective.get(key) for key in ("fa", "kc", "re")),
              json.dumps(objective, ensure_ascii=False)[:110])
        check("命中：no_hit=False", (evaluation or {}).get("no_hit") is False)

        # 对话日志（docs/18 §6.4.3）：只读留痕，能改的只有反馈处理状态与坏例标记
        logs_meta = client.get("/api/logs/dialogue/meta").json()
        check("日志筛选项字典（来源 / 处理状态 / 状态标签）",
              len(logs_meta["sources"]) >= 5
              and set(logs_meta["statuses"]) == {"succeeded", "no_hit", "failed"}
              and "待处理" in logs_meta["feedback_states"],
              "、".join(item["label"] for item in logs_meta["sources"][:3]) + " …")
        journal = client.get("/api/logs/dialogue", params={"limit": 5}).json()
        check("问答后自动落一条对话日志", journal["total"] >= 1 and bool(journal["data"][0]["question"]),
              f"共 {journal['total']} 条，最近：{str((journal['data'] or [{}])[0].get('question'))[:26]}")
        if journal["data"]:
            row = journal["data"][0]
            check("日志列齐（首答 / 运行 / 词元 + 用量来源 / 引用片数）",
                  row["run_ms"] > 0 and row["status"] in ("succeeded", "no_hit", "failed")
                  and row["usage_source"] in ("estimated", "unavailable"),
                  f"{row['status']} 首答 {row['first_answer_ms']}ms / 运行 {row['run_ms']}ms / "
                  f"词元 {row['total_tokens']}（{row['usage_source']}）/ 引用 {row['chunk_count']} 片")
            detail = client.get(f"/api/logs/dialogue/{row['id']}").json()["data"]
            check("日志详情（执行步骤 + 引用资料 + 检索口径）",
                  bool(detail["steps"]) and isinstance(detail["resources"], list) and bool(detail["retrieval"]),
                  f"{len(detail['steps'])} 步 / 引用 {len(detail['resources'])} 条")
            marked = client.post(f"/api/logs/dialogue/{row['id']}/bad-case", json={"bad_case": True}).json()["data"]
            check("标记坏例（允许改的两处之一）", marked["bad_case"] is True)
            handled = client.post(f"/api/logs/dialogue/{row['id']}/feedback-status",
                                  json={"status": "已处理", "note": "自检"}).json()["data"]
            check("反馈处理状态（允许改的另一处）", handled["feedback_status"] == "已处理"
                  and handled["feedback_by"] == "admin", f"{handled['feedback_status']} / {handled['feedback_by']}")
            export = client.get("/api/logs/dialogue/export", params={"format": "csv", "limit": 10})
            check("日志导出（只读日志唯一的取全量方式）",
                  export.status_code == 200 and export.text.startswith("\ufeff时间"), f"{len(export.text)} 字")
            stats = client.get("/api/logs/stats", params={"days": 7}).json()["data"]
            check("统计日志九块齐（没有数据也返回零值结构）",
                  {"overview", "duration_histogram", "apps", "failures", "feedback",
                   "hot_documents", "hot_chunks", "cost", "chains", "trend"} <= set(stats),
                  f"问答 {stats['overview']['dialogues']} 条 / 成功率 {stats['overview']['success_rate']}% / "
                  f"词元 {stats['overview']['total_tokens']}")
            check("统计口径自洽（趋势天数=窗口天数，耗时分布不超过问答总数）",
                  len(stats["trend"]) == stats["window"]["days"]
                  and sum(stats["duration_histogram"].values()) <= stats["overview"]["dialogues"],
                  f"{stats['window']['days']} 天 / 分布 " + json.dumps(stats["duration_histogram"], ensure_ascii=False))

            # 问答链路的三条路由（docs/18 §6.1.1）：用户显式选 / 按强信号自动判 / 抽不到回落并标注
            rules_now = client.get("/api/qa/rules").json()["data"]
            route = product.qachain.route_question
            d_exact = route("随便问点什么", rules_now, "exact")
            d_smart = route("随便问点什么", rules_now, "smart")
            d_signal = route("HYS-WX-003 的额定压力是多少", rules_now, "auto")
            d_llm = route("这两份手册的处理方式有什么区别", rules_now, "auto")
            check("路由判定：用户显式选 → 按他选的走，不用猜",
                  d_exact["chain"] == "rule" and d_exact["routed_by"] == "user"
                  and d_smart["chain"] == "llm" and d_smart["routed_by"] == "user",
                  f"exact→{d_exact['chain']} / smart→{d_smart['chain']}")
            check("路由判定：强信号走规则链、归纳类问句走大模型链",
                  d_signal["chain"] == "rule" and d_signal.get("kind") == "param" and d_llm["chain"] == "llm",
                  f"「额定压力是多少」→{d_signal['chain']}({d_signal.get('kind')}) / "
                  f"「有什么区别」→{d_llm['chain']}")
            exact_answer, _, _ = ask(client, "本开发计划有多少个模块", "exact")
            exact_row = client.get("/api/logs/dialogue", params={"limit": 1}).json()["data"][0]
            # exact 模式的硬要求是「绝不回落大模型」：三种合法结果——规则链抽取结果 /
            # 「规则链未命中」说明 / 覆盖判定未命中（资料未收录）。出现「模型归纳」就是偷偷回落了。
            check("exact 模式不回落大模型（要么规则链抽取、要么如实说未命中）",
                  exact_row["routed_by"] == "user" and "以下为模型归纳" not in exact_answer
                  and ("抽取结果" in exact_answer or "未命中" in exact_answer
                       or exact_answer.startswith("**资料中未收录**")),
                  f"{(exact_row['chain'] or '未跑链')}/{exact_row['routed_by']} · {exact_answer[:40]}")
            smart_answer, _, _ = ask(client, "本开发计划的文档编号是什么？", "smart")
            smart_row = client.get("/api/logs/dialogue", params={"limit": 1}).json()["data"][0]
            check("smart 模式整条链走大模型链",
                  smart_row["chain"] == "llm" and smart_row["routed_by"] == "user" and bool(smart_answer.strip()),
                  f"{smart_row['chain']}/{smart_row['routed_by']} · {smart_answer[:30]}")
            auto_answer, _, _ = ask(client, "本开发计划有多少个模块", "auto")
            auto_row = client.get("/api/logs/dialogue", params={"limit": 1}).json()["data"][0]
            check("auto 模式的链路与答案自洽（走规则链就一定是结构化抽取结果）",
                  auto_row["chain"] == "llm" or "抽取结果" in auto_answer,
                  f"{auto_row['chain']}/{auto_row['routed_by']} · {auto_answer[:40]}")
            if auto_row["chain"] == "rule":
                rule_row = client.get("/api/qa/rule-logs", params={"limit": 1}).json()["data"][0]
                check("问答里走规则链也进抽取留痕（与试跑同一张表）",
                      rule_row["hit"] is True and rule_row["chain"] == "rule",
                      f"{rule_row['kind']} · 输出 {len(rule_row['output'])} 条")

        # 未命中：主客观一致地"未检索"，并给出缺口（甲方 2026-09-27 要求）
        # 用例要用语料里**确实没有**的要素：原先用「溢流阀调定压力/蓄能器充氮压力」，
        # 这两项在语料里有原文，要素抽取修好后会正确判为命中，用例随之失效。
        miss_answer_text, miss_resources, miss_eval = ask(client, "本计划规定的安全阀整定压力与爆破片型号分别是多少？")
        check("未命中：客观三项判不适用", bool(miss_eval) and miss_eval["no_hit"] is True
              and miss_eval["objective"]["fa"] is None,
              json.dumps((miss_eval or {}).get("objective"), ensure_ascii=False)[:110])
        check("未命中：回答明确说明未收录", ("未收录" in miss_answer_text) or ("未检索" in miss_answer_text),
              miss_answer_text[:50].replace(chr(10), " "))
        check("未命中：给出缺口要素与建议", "缺口要素" in miss_answer_text and "建议补充" in miss_answer_text)
        miss_gaps = (miss_eval or {}).get("gaps") or []
        check("未命中：回执带缺口清单", len(miss_gaps) > 0, "；".join(item["term"] for item in miss_gaps[:4]))

        # 统一入口四类分流（W1 / V8.3 G1）：其他、澄清不检索；业务库查询走只读 SQL
        other_answer, other_meta = ask_meta(client, "你好")
        check("统一入口：其他意图不检索",
              (other_meta.get("retrieval") or {}).get("chain") == "other" and "装备资料" in other_answer,
              other_answer[:40])
        clarify_answer, clarify_meta = ask_meta(client, "这个怎么弄")
        check("统一入口：模糊问题发起澄清",
              (clarify_meta.get("retrieval") or {}).get("chain") == "clarify" and "补充" in clarify_answer,
              clarify_answer[:40])
        biz_answer, biz_meta = ask_meta(client, "今年检修了几次")
        check("统一入口：业务库查询分流并返回统计口径",
              (biz_meta.get("retrieval") or {}).get("chain") == "biz" and bool(biz_answer.strip()),
              biz_answer[:60].replace(chr(10), " "))

        # 主观三项 + 人工复核覆盖 + 汇总
        evaluations = client.get("/api/eval/evaluations").json()["evaluations"]
        if evaluations:
            target_id = evaluations[0]["message_id"]
            saved = client.post("/api/eval/receipt", json={"message_id": target_id, "conversation_id": "",
                                                           "satisfaction": 4, "usefulness": 5,
                                                           "experience": 3, "comment": "自检"}).json()
            check("主观三项落库", (saved.get("evaluation") or {}).get("subjective", {}).get("usefulness") == 5,
                  json.dumps((saved.get("evaluation") or {}).get("subjective"), ensure_ascii=False))
            overridden = client.put(f"/api/eval/dimensions/{target_id}",
                                    json={"fa": 5, "kc": 4, "re": 4, "note": "自检人工复核"}).json()
            check("人工复核覆盖客观三项", overridden["objective"]["source"] == "human",
                  json.dumps(overridden["objective"], ensure_ascii=False)[:110])
            # 引用资料反馈三问（v2.0 四期）：三态落库 + 分歧复核队列
            fb = client.post(f"/api/messages/{target_id}/doc-feedback",
                             json={"clause_missing": True, "version_conflict": False,
                                   "detail": "自检三问"}).json()
            check("三问反馈落库", bool((fb.get("feedback") or {}).get("id")),
                  json.dumps(fb.get("summary"), ensure_ascii=False)[:110])
            fb_sum = client.get("/api/gov/doc-feedback").json()
            check("三问汇总计数（一问=有问题 1 条）",
                  fb_sum["summary"]["clause_missing"]["yes"] >= 1 and fb_sum["items"],
                  json.dumps(fb_sum["summary"], ensure_ascii=False)[:110])
            check("三问未填与「否」分开计数",
                  fb_sum["summary"]["safety_compliance"]["unknown"] >= 1, True)
            divergence = client.get("/api/gov/doc-feedback/divergence").json()
            check("分歧复核队列可用", isinstance(divergence.get("items"), list)
                  and "counts" in divergence, json.dumps(divergence.get("counts"), ensure_ascii=False)[:110])
        summary = client.get("/api/eval/summary").json()
        check("3+3 汇总（未命中单列）", summary["no_hit"] >= 1 and summary["objective"]["fa"] is not None,
              json.dumps(summary, ensure_ascii=False)[:130])
        # ---------------- 评价口径单一化（ADR-D84）----------------
        # 这组断言盯的是「一套算法」：CSI 由 eval_service.metrics 出、分母只算可算 CSI 的样本、
        # 治理页与评价页同一个数、记分卡的 DQI 与探针口径来自同一份实现。
        csi = summary.get("csi") or {}
        check("评价汇总出 CSI（不是只有 6 项维度均值）",
              isinstance(csi.get("mean"), (int, float)) and 0 <= csi["mean"] <= 5,
              json.dumps(csi, ensure_ascii=False)[:110])
        check("口径出处可追溯（eval_service.metrics）",
              summary.get("metric_source") == "eval_service.metrics"
              and summary.get("scored", 0) + summary.get("no_hit", 0) + summary.get("unjudged", 0)
              == summary.get("total", -1),
              f"total={summary.get('total')} scored={summary.get('scored')} "
              f"no_hit={summary.get('no_hit')} unjudged={summary.get('unjudged')}")
        verdicts = set((summary.get("verdict_distribution") or {}).keys())
        check("四档分布只含四档（没有第五种判定）",
              bool(verdicts) and verdicts <= {"优秀", "良好", "待改进", "不合格"},
              ",".join(sorted(verdicts)))
        gov = client.get("/api/gov/summary").json()
        check("评价页与治理页的 CSI 是同一个数",
              gov.get("csi_mean") == csi.get("mean"),
              f"gov={gov.get('csi_mean')} eval={csi.get('mean')}")
        check("治理页评价样本按可算 CSI 口径计数",
              gov.get("evaluations") == summary.get("scored")
              and gov.get("evaluations_total") == summary.get("total"),
              f"evaluations={gov.get('evaluations')} total={gov.get('evaluations_total')}")
        # 纯函数口径：样本不足不出 DQI、加权与密度按 docs/10 §6
        check("DQI 样本门槛：8 条探针出分、7 条不出分",
              evalstats.dqi_from_counts(1, 0, 0, 8) == 37.5
              and evalstats.dqi_from_counts(1, 0, 0, 7) is None,
              f"8→{evalstats.dqi_from_counts(1, 0, 0, 8)} 7→{evalstats.dqi_from_counts(1, 0, 0, 7)}")
        check("DQI 零缺陷满分、缺样本不给满分",
              evalstats.dqi_from_counts(0, 0, 0, 8) == 100.0
              and evalstats.dqi_from_counts(0, 0, 0, 0) is None,
              f"8 探针={evalstats.dqi_from_counts(0, 0, 0, 8)} 0 探针={evalstats.dqi_from_counts(0, 0, 0, 0)}")
        check("DQI 权重与样本门槛来自共享包（P0=5/P1=2/P2=1、MIN_SAMPLES=8）",
              evalstats.SEV_WEIGHT == {"P0": 5, "P1": 2, "P2": 1} and evalstats.MIN_SAMPLES == 8,
              json.dumps(evalstats.SEV_WEIGHT, ensure_ascii=False))
        # 反证：csi=None 时 decide_verdict 会给「不合格」，所以这类行绝不能进分母
        ghost = evalstats.summary([
            {"id": "ghost-1", "no_hit": True, "us_satisfaction": 5,
             "obj_fa": 5, "obj_kc": 5, "obj_re": 5},
        ])
        check("未命中即使有客观分也不进任何分母（不产出「不合格」）",
              ghost["scored"] == 0 and ghost["no_hit"] == 1
              and not ghost.get("verdict_distribution"),
              json.dumps({k: ghost[k] for k in ("scored", "no_hit", "verdict_distribution")},
                         ensure_ascii=False)[:110])
        cards = client.get("/api/gov/scorecard").json()
        rows = cards.get("rows") or []
        probed = [row for row in rows if int(row.get("probes") or 0) > 0]
        check("记分卡探针来自问答条数（不是缺陷数、不是切片数）",
              bool(probed) and cards.get("min_samples") == 8,
              f"{len(probed)}/{len(rows)} 份有探针，最大 {max([int(r['probes']) for r in rows] or [0])} 条")
        check("样本不足的记分卡行不给 DQI（显示「—」而不是 100 分）",
              all((row.get("dqi") is None) == (int(row.get("probes") or 0) < 8) for row in rows),
              json.dumps([(r["doc_no"], r["probes"], r["dqi"]) for r in rows[:3]], ensure_ascii=False)[:140])
        check("记分卡比例给 Wilson 区间（有探针就有区间、无探针为 null）",
              all((row.get("ci95") is None) == (int(row.get("probes") or 0) == 0) for row in rows)
              and all(row["ci95"][0] <= row["ci95"][1] for row in rows if row.get("ci95")),
              json.dumps([r.get("ci95") for r in rows[:3]], ensure_ascii=False)[:110])
        doc_stub = {"id": "doc-A", "name": "07_用户手册.docx"}
        check("缺陷归属按 document_id 认（跨库同名资料不重复背同一条缺陷）",
              product._defect_on_document({"document_id": "doc-A", "doc_no": "07_用户手册.docx"},
                                          doc_stub, "ds-1")
              and not product._defect_on_document({"document_id": "doc-B", "doc_no": "07_用户手册.docx"},
                                                  doc_stub, "ds-1")
              and not product._defect_on_document({"doc_no": "07_用户手册.docx", "dataset_id": "ds-2"},
                                                  doc_stub, "ds-1"),
              "id 优先 / 库+名兜底 / 跨库同名不误记")
        # ---------------- 日报告警线（ADR-D85）----------------
        # 三条线出自报告表 78；阈值只在 eval_service.metrics 里出现一次，
        # 报表与产品侧都 import 同一份。这组断言盯「谁都不许自己写 3.5 / 10% / 0」。
        check("告警线阈值来自共享包（三条 code 齐全且是同一个对象）",
              evalstats.ALERT_LINES is product_metrics.ALERT_LINES
              and set(evalstats.ALERT_LINES) == {"csi_low", "fail_ratio_high", "p0_exists"},
              ",".join(sorted(evalstats.ALERT_LINES)))
        alerts = summary.get("alerts") or []
        check("评价汇总带三条告警线的判定（含 hit / insufficient / rule）",
              len(alerts) == 3
              and all({"code", "hit", "insufficient", "value", "rule"} <= set(item) for item in alerts),
              json.dumps([(a["code"], a["hit"], a["insufficient"]) for a in alerts], ensure_ascii=False)[:140])
        check("治理页与评价页的告警判定是同一份（同周期同数）",
              (gov.get("alerts") or []) == alerts,
              f"gov {len(gov.get('alerts') or [])} 条 / eval {len(alerts)} 条")
        # 反证：P0 这条线曾经是「结构上不可能命中」——产品行没算 severity 列，
        # severity_distribution 恒空 → P0 恒 0 → 告警永远显示「未命中」。这条断言专堵这个。
        sev = summary.get("severity_distribution") or {}
        check("badcase 分级非空且合计等于 badcase 数（P0 告警线不是死的）",
              set(sev) <= {"P0", "P1", "P2"}
              and (not summary.get("badcase_count") or bool(sev))
              and sum(sev.values()) <= (summary.get("badcase_count") or 0),
              f"severity={json.dumps(sev, ensure_ascii=False)} badcase={summary.get('badcase_count')}")
        p0_hit = next(a for a in alerts if a["code"] == "p0_exists")
        check("P0 告警与 P0 条数一致（有 P0 就命中，不是恒 False）",
              p0_hit["hit"] == ((sev.get("P0") or 0) > 0),
              f"P0={sev.get('P0')} hit={p0_hit['hit']} value={p0_hit['value']}")
        # 纯函数边界：比率类受样本门槛、计数类不受；阈值是严格大于/小于
        low = evalstats.evaluate_alerts({"count": 3, "csi": {"mean": 1.0},
                                        "verdict_ratio": {"不合格": 0.9},
                                        "severity_distribution": {}})
        check("样本不足时比率类不判定（hit=null，不是绿灯）",
              all(item["hit"] is None and item["insufficient"] for item in low
                  if item["code"] in ("csi_low", "fail_ratio_high")),
              json.dumps([(a["code"], a["hit"], a["insufficient"]) for a in low], ensure_ascii=False)[:140])
        p0 = evalstats.evaluate_alerts({"count": 1, "csi": {"mean": 4.5},
                                        "verdict_ratio": {"优秀": 1.0},
                                        "severity_distribution": {"P0": 1}})
        check("P0 是计数红线：1 条样本、1 条 P0 也告警",
              next(a for a in p0 if a["code"] == "p0_exists")["hit"] is True,
              json.dumps([(a["code"], a["hit"]) for a in p0], ensure_ascii=False)[:140])
        edge = evalstats.evaluate_alerts({"count": 20, "csi": {"mean": 3.5},
                                         "verdict_ratio": {"不合格": 0.10},
                                         "severity_distribution": {"P1": 3}})
        check("阈值边界：CSI=3.5、不合格=10% 都不算命中（严格不等号）",
              all(item["hit"] is False for item in edge),
              json.dumps([(a["code"], a["value"], a["hit"]) for a in edge], ensure_ascii=False)[:140])
        # 周期：只认可算样本；旧样本必须被「今天」剔掉
        scoped_day = client.get("/api/eval/summary?period=day").json()
        scoped_all = client.get("/api/eval/summary?period=all").json()
        # 本机数据都在近 24 小时内，两个周期条数应当相等；不等时至少要求 day ≤ all，别的都不猜
        same_window = scoped_day.get("total") == scoped_all.get("total")
        csi_same = (scoped_day.get("csi") or {}).get("mean") == (scoped_all.get("csi") or {}).get("mean")
        check("周期参数生效：day ≤ all、period_start 只给滚动窗口、同窗口 CSI 同数",
              scoped_day.get("total", 0) <= scoped_all.get("total", -1)
              and bool(scoped_day.get("period_start"))
              and scoped_all.get("period_start") is None
              and (csi_same if same_window else True),
              f"day={scoped_day.get('total')} all={scoped_all.get('total')} "
              f"start={scoped_day.get('period_start')} csi={csi_same}")
        stale = {"id": "stale-1", "created_at": "2026-01-01 10:00:00", "obj_fa": 5, "obj_kc": 5,
                 "obj_re": 5, "us_satisfaction": 5, "no_hit": 0}
        stale_all = evalstats.summary([stale], "all")
        stale_day = evalstats.summary([stale], "day")
        check("半年前的样本不进「今天」（周期过滤真在筛，不是回显参数）",
              stale_all["total"] == 1 and stale_day["total"] == 0,
              f"all={stale_all['total']} day={stale_day['total']}")
        bad_period = client.get("/api/eval/summary?period=quarter")
        check("未知周期返回 400 而不是静默当 all",
              bad_period.status_code == 400 and bad_period.json().get("code") == "param_invalid",
              f"{bad_period.status_code} {bad_period.text[:100]}")
        gaps = client.get("/api/eval/gaps").json()["gaps"]
        check("覆盖缺口已登记", len(gaps) > 0, f"{len(gaps)} 项")

        # ------------------------------------------------ 发布卡点（G12 / ADR-D86）
        check("卡点定义七条，code 与报告原文一一对应",
              [g["code"] for g in gate_lib.RELEASE_GATES] == [
                  "golden_no_severe", "corpus_clean", "safety_redline", "version_ratio",
                  "terminology_mean", "gap_not_worse", "manual_sample"],
              "、".join(g["code"] for g in gate_lib.RELEASE_GATES))
        check("装备域专项三条（安全 / 版本 / 术语），其余四条通用",
              list(gate_lib.EQUIPMENT_CODES) == ["safety_redline", "version_ratio", "terminology_mean"],
              "、".join(gate_lib.EQUIPMENT_CODES))
        # 与告警线刻意相反的语义：缺证据 = 阻断，不是「不判定」
        blank = gate_lib.evaluate_gates({})
        blank_agg = gate_lib.aggregate_gates(blank)
        check("缺证据一律判证据不足并阻断（七条里 0 条通过）",
              all(x["verdict"] == "insufficient" and x["blocked"] for x in blank)
              and blank_agg["decision"] == "block",
              blank_agg["statement"])
        reg_base = gate_lib.facts_from_regression(
            [{"id": "g01", "severity": "P0", "csi": 3.0}, {"id": "g02", "severity": "P2", "csi": 3.0}],
            baseline_p0=["g01"])
        check("基线已有的 P0 不算「新增」（报告说的是新增严重坏例）",
              reg_base["new_p0"] == 0 and reg_base["baseline_p0_known"],
              f"new_p0={reg_base['new_p0']} p0={reg_base['p0']}")
        reg_old = gate_lib.facts_from_regression(
            [{"id": "g01", "severity": "P0", "csi": 3.0}], baseline_p0=None)
        check("基线未记录分级时按全部 P0 算新增（宁可误阻断，不可漏放）",
              reg_old["new_p0"] == 1 and not reg_old["baseline_p0_known"],
              f"new_p0={reg_old['new_p0']} known={reg_old['baseline_p0_known']}")

        def gate_of(code: str, facts: dict) -> dict:
            return next(x for x in gate_lib.evaluate_gates(facts) if x["code"] == code)

        check("版本占比 3% 边界：1/34 通过（2.9%）、1/33 不通过（3.0%）",
              gate_of("version_ratio", {"domain": {"version_probes": 34, "version_hits": 1}})["verdict"] == "pass"
              and gate_of("version_ratio", {"domain": {"version_probes": 33, "version_hits": 1}})["verdict"] == "fail",
              "1/34 与 1/33")
        check("版本占比分母只算 VC>0 的样本（VC=0 是「不涉及版本引用」）",
              gate_of("version_ratio", {"domain": {"version_probes": 0, "version_hits": 0}})["verdict"] == "insufficient",
              "probes=0")
        check("安全类 0 条样本判证据不足（没安全样本 ≠ 安全）",
              gate_of("safety_redline", {"domain": {"safety_probes": 0, "safety_hits": 0}})["verdict"] == "insufficient",
              "probes=0")
        check("安全红线 1 条命中即不通过（0 条是硬要求）",
              gate_of("safety_redline", {"domain": {"safety_probes": 6, "safety_hits": 1}})["verdict"] == "fail",
              "1/6")
        check("术语均值 4.0 恰好通过（>= 不是 >）、3.99 不通过",
              gate_of("terminology_mean", {"domain": {"terminology_probes": 5, "terminology_mean": 4.0}})["verdict"] == "pass"
              and gate_of("terminology_mean", {"domain": {"terminology_probes": 5, "terminology_mean": 3.99}})["verdict"] == "fail",
              "4.0 / 3.99")
        check("缺口率无基线判证据不足、等于基线判通过、上升判不通过",
              gate_of("gap_not_worse", {"gap": {"probes": 15, "rate": 0.2, "baseline_rate": None}})["verdict"] == "insufficient"
              and gate_of("gap_not_worse", {"gap": {"probes": 15, "rate": 0.2, "baseline_rate": 0.2}})["verdict"] == "pass"
              and gate_of("gap_not_worse", {"gap": {"probes": 15, "rate": 0.3, "baseline_rate": 0.2}})["verdict"] == "fail",
              "无基线 / 持平 / 上升")
        check("人工抽样 9 条与 16 条都不算数（报告要求 10~15 条）",
              gate_of("manual_sample", {"manual": {"sample_size": 9, "conclusion": "pass"}})["verdict"] == "insufficient"
              and gate_of("manual_sample", {"manual": {"sample_size": 16, "conclusion": "pass"}})["verdict"] == "insufficient",
              "9 / 16")
        check("人工抽样 10 条与 15 条都算通过、结论 fail 判不通过",
              gate_of("manual_sample", {"manual": {"sample_size": 10, "conclusion": "pass"}})["verdict"] == "pass"
              and gate_of("manual_sample", {"manual": {"sample_size": 15, "conclusion": "pass"}})["verdict"] == "pass"
              and gate_of("manual_sample", {"manual": {"sample_size": 12, "conclusion": "fail"}})["verdict"] == "fail",
              "10 / 15 / fail")
        eq = gate_lib.aggregate_gates(gate_lib.evaluate_gates({
            "golden": {"scored": 12, "new_p0": 0, "errors": []},
            "corpus": {"errors": 0, "warnings": 0},
            "domain": {"safety_probes": 6, "safety_hits": 0, "version_probes": 33,
                       "version_hits": 0, "terminology_probes": 15, "terminology_mean": 4.2},
            "gap": {"probes": 15, "rate": 0.1, "baseline_rate": 0.1},
            "manual": {"sample_size": 12, "conclusion": "pass", "reviewer": "自检"},
        }))
        check("七条全满足时判可发布；装备域三项全过时不单独标阻断",
              eq["decision"] == "release" and not eq["equipment_blocked"] and eq["passed"] == 7,
              eq["statement"])
        eq2 = gate_lib.aggregate_gates(gate_lib.evaluate_gates({
            "golden": {"scored": 12, "new_p0": 0, "errors": []},
            "corpus": {"errors": 0, "warnings": 0},
            "domain": {"safety_probes": 6, "safety_hits": 0, "version_probes": 33,
                       "version_hits": 2, "terminology_probes": 15, "terminology_mean": 4.2},
            "gap": {"probes": 15, "rate": 0.1, "baseline_rate": 0.1},
            "manual": {"sample_size": 12, "conclusion": "pass", "reviewer": "自检"},
        }))
        check("装备域专项卡点未过时单独标记（报告：任一项不过即阻断）",
              eq2["decision"] == "block" and eq2["equipment_blocked"]
              and eq2["equipment_blocked_codes"] == ["version_ratio"],
              f"{eq2['equipment_blocked_codes']} / {eq2['statement']}")

        # ---------------------------------------------------------- 基线只认「已放行」的快照
        # 若把被阻断的评估也算「上一批次」，同一批数据评估第二次就拿自己当基线，
        # rate <= rate 恒成立，缺口率这条卡点从此永远绿 —— 用临时库钉住这个口径。
        import tempfile as _tempfile
        from pathlib import Path as _Path

        with _tempfile.TemporaryDirectory() as _td:
            gdb = _Path(_td) / "gates-baseline.db"
            gate_lib.ensure_schema(gdb)

            gate_lib.store_gate_run(gdb, {"gap": {"rate": 0.2, "probes": 15}},
                                    [], {"decision": "block"})
            only_block = gate_lib._baseline_gap_from_history(gdb)

            gate_lib.store_gate_run(gdb, {"gap": {"rate": 0.15, "probes": 15}},
                                    [], {"decision": "release"})
            after_release = gate_lib._baseline_gap_from_history(gdb)

            check("缺口率基线只继承「已放行」的快照，被阻断的评估不构成上一批次",
                  only_block is None and after_release == 0.15,
                  f"仅 block → {only_block}；有 release(0.15) → {after_release}")

            gate_lib.store_gate_run(gdb, {"gap": {"rate": 0.4, "probes": 15}},
                                    [], {"decision": "block"})
            still_015 = gate_lib._baseline_gap_from_history(gdb)
            check("更晚的阻断快照不会顶掉已放行的基线",
                  still_015 == 0.15, f"仍是 {still_015}")

        gate_view = client.get("/api/gov/gates").json()
        check("卡点接口返回七条定义与口径出处（前端不抄阈值）",
              len(gate_view.get("gates") or []) == 7
              and gate_view.get("metric_source") == "eval_service.gates"
              and gate_view.get("manual_range") == {"min": 10, "max": 15},
              f"{len(gate_view.get('gates') or [])} 条 / {gate_view.get('metric_source')}")
        check("证据来源带生成时间（拿旧回归当今天依据要能看出来）",
              set((gate_view.get("sources") or {}).keys()) == {"regression", "corpus", "eval_db"}
              and all("age_days" in (gate_view["sources"][k] or {}) for k in ("regression", "corpus")),
              json.dumps({k: (gate_view.get("sources") or {}).get(k, {}).get("age_days")
                          for k in ("regression", "corpus")}, ensure_ascii=False))
        bad_sign = client.post("/api/gov/gates/signoff",
                               json={"sample_size": 12, "conclusion": "pass", "reviewer": ""})
        check("签核缺签核人返回 400（签核要留人名）",
              bad_sign.status_code == 400 and bad_sign.json().get("code") == "param_invalid",
              f"{bad_sign.status_code} {bad_sign.text[:90]}")
        # 自检自己产生的快照要在结尾删掉，不能留在交付库里冒充当过真实评估
        ev1 = client.post("/api/gov/gates/evaluate", json={}).json()
        sg1 = client.post("/api/gov/gates/signoff",
                          json={"sample_size": 12, "conclusion": "pass",
                                "reviewer": "自检", "note": "自检用，结束即删"}).json()
        after = client.get("/api/gov/gates").json()
        check("签核生成新快照且 supersedes 指向前一份（旧快照保留）",
              after["latest"]["run_id"] == sg1["run_id"]
              and after["latest"]["supersedes"] == ev1["run_id"]
              and len(after["history"]) >= 2,
              f"{after['latest']['run_id']} ← {after['latest']['supersedes']}")
        signed = next(x for x in sg1["results"] if x["code"] == "manual_sample")
        check("签核后第七条卡点由证据不足转通过",
              signed["verdict"] == "pass" and signed["detail"].find("自检") >= 0,
              signed["detail"])
        _gdb = sqlite3.connect(str(gates_api.eval_db_path()))
        try:
            _gdb.execute("DELETE FROM release_gate_runs WHERE run_id IN (?, ?)",
                         (ev1.get("run_id"), sg1.get("run_id")))
            _gdb.commit()
        finally:
            _gdb.close()
        check("自检产生的卡点快照已清理（不留在交付库里冒充真实评估）",
              gate_lib.latest_gate_run(gates_api.eval_db_path()) is None
              or gate_lib.latest_gate_run(gates_api.eval_db_path())["run_id"] not in
              (ev1.get("run_id"), sg1.get("run_id")),
              "清理完成")
    else:
        print("  [skip] 样例 docx 不存在，跳过入库与问答")

    # ---------------------------------------------------------------- 条款级切片
    # docs/19 三期：解析期以业务条款编号为边界，clause_no 当场落地；引用可定位到具体条款。
    clause_dataset_id = ""
    if DOCX.exists():
        clause_ds = client.post("/api/rf/datasets", json={
            "name": "产品自检库·条款切片（可删）", "description": "条款级切片自检",
            "chunk_method": "clause",
            "parser_config": {"max_token_size": 2048, "embed_max_chars": 6000}}).json()["dataset"]
        clause_dataset_id = clause_ds["id"]
        check("建库时可选条款级切片（chunk_method=clause）",
              clause_ds["chunk_method"] == "clause", clause_ds["chunk_method"])
        check("建库 parser_config 落库（不再被静默丢弃）",
              int((clause_ds.get("parser_config") or {}).get("max_token_size") or 0) == 2048,
              json.dumps(clause_ds.get("parser_config"), ensure_ascii=False)[:110])
        with DOCX.open("rb") as handle:
            upload = client.post(f"/api/kb/datasets/{clause_dataset_id}/upload?parse=true",
                                 files=[("files", (DOCX.name, handle.read(), "application/octet-stream"))])
        clause_doc_id = (upload.json().get("uploaded") or [{}])[0].get("id") if upload.status_code == 200 else ""
        check("条款库上传并解析", bool(clause_doc_id), upload.text[:120])
        state = {}
        deadline = time.time() + 900
        while clause_doc_id and time.time() < deadline:
            state = client.get(f"/api/rf/datasets/{clause_dataset_id}/documents/{clause_doc_id}").json()["document"]
            if state["run"] in ("DONE", "FAIL"):
                break
            time.sleep(3)
        check("条款级切片完成", state.get("run") == "DONE",
              f"run={state.get('run')} 切片={state.get('chunk_count')} 消息={str(state.get('progress_msg'))[:70]}")

        rows = client.get(f"/api/rf/datasets/{clause_dataset_id}/documents/{clause_doc_id}/chunks",
                          params={"page_size": 2000}).json()["chunks"]
        with_no = [row for row in rows if str(row.get("clause_no") or "").strip()]
        dotted = [row for row in with_no if re.match(r"^\d+(\.\d+)+$", str(row["clause_no"]))]
        coverage = len(with_no) / max(len(rows), 1)
        check("真实文档切片带非空 clause_no", len(rows) > 0 and coverage >= 0.9,
              f"{len(with_no)}/{len(rows)} 带条款号（{coverage:.1%}），"
              f"样例 " + "、".join(str(row["clause_no"]) for row in with_no[:5]))
        check("条款号是业务编号（多级数字）", len(dotted) > 0,
              f"{len(dotted)} 片形如 3.2.1；样例 " + "、".join(str(row["clause_no"]) for row in dotted[:5]))
        check("切片内固化资料编号 + 版本号",
              all("【" in str(row["content"]) and "V" in str(row["content"])[:40] for row in rows[:20]),
              str(rows[0]["content"])[:60] if rows else "无切片")
        citations = [str(row.get("citation") or "") for row in with_no[:20]]
        check("引用串可定位到具体条款",
              bool(citations) and all("§" in text and text.split(" ")[0] for text in citations),
              "；".join(citations[:3]))
        check("标题路径随片固化",
              any("›" in str(row.get("title_path") or "") for row in rows),
              str(next((row["title_path"] for row in rows if "›" in str(row.get("title_path") or "")), ""))[:80])

        clause_hit = client.post("/api/rf/retrieval", json={
            "question": "本开发计划的文档编号是什么？", "dataset_ids": [clause_dataset_id],
            "page_size": 5}).json()
        hits = clause_hit.get("chunks") or []
        # 封面 / 修订记录这类片本来就没有条款号，因此判「命中里至少有一条带条款号」，
        # 而不是要求首条带号。
        check("条款库检索命中且带条款号",
              bool(hits) and any(str(item.get("clause_no") or "").strip() for item in hits),
              "；".join(f"{item.get('citation')}" for item in hits[:4]))
        prompt = build_prompt("本开发计划的文档编号是什么？", clause_hit.get("chunks") or [])
        check("进模型的提示词里引用带 §条款号", "§" in prompt,
              prompt.split("\n")[0][:80] if prompt else "空提示词")

        # ---------------------------------------------------------------- 覆盖探针（ADR-D87）
        # 生成规则只有一处（`eval_service.probe`），产品侧只做 chunk → Clause 适配。
        # 这里逐条钉住契约：稳定 ID、必抽全量、变体成对、分母按条款去重、无条款号不报 0%。
        from eval_service import probe as _probe_lib

        _clauses = [
            _probe_lib.Clause(clause_no="4.1", text="安全注意事项：检修前必须断电挂牌",
                              chapter="安全注意事项", category=_probe_lib.CATEGORY_SAFETY),
            _probe_lib.Clause(clause_no="4.2", text="操作步骤：按下启动按钮",
                              chapter="操作步骤", category=_probe_lib.CATEGORY_OPERATION),
            _probe_lib.Clause(clause_no="4.3", text="版本说明：适用 V2.0 及以后",
                              chapter="版本说明", category=_probe_lib.CATEGORY_VERSION),
        ]
        _built = _probe_lib.build_probes_from_clauses(_clauses, "DOC-1", "V2.0")
        _again = _probe_lib.build_probes_from_clauses(_clauses, "DOC-1", "V2.0")
        check("探针生成是幂等的（同一输入出同一批稳定 ID）",
              [p.probe_id for p in _built] == [p.probe_id for p in _again] and len(_built) > 0,
              f"{len(_built)} 条，首条 {_built[0].probe_id if _built else '—'}")
        _safety = [p for p in _built if p.category == _probe_lib.CATEGORY_SAFETY and not p.variant_of]
        _version = [p for p in _built if p.category == _probe_lib.CATEGORY_VERSION and not p.variant_of]
        check("必抽类条款全部入册（安全 / 版本，不是「抽几条」）",
              len(_safety) >= 1 and len(_version) >= 1,
              f"安全 {len(_safety)} / 版本 {len(_version)}")
        _masters = [p for p in _built if not p.variant_of]
        _variants = [p for p in _built if p.variant_of]
        check("每条母题另生成一条变体问法（防背题）",
              len(_variants) == len(_masters) and len(_masters) >= len(_clauses),
              f"母题 {len(_masters)} / 变体 {len(_variants)}")

        _probe_view = client.get("/api/gov/probes").json()
        _probe_row = next((row for row in _probe_view["documents"]
                           if row["document_id"] == clause_doc_id), None)
        check("条款库资料出现在探针总览且可探针",
              _probe_row is not None and _probe_row["clauses"] > 0
              and _probe_row["state"] in ("pending", "ready", "thin"),
              f"{(_probe_row or {}).get('clauses')} 条款 / 状态 {(_probe_row or {}).get('state')}")
        check("探针总览先算分母再报覆盖率（没生成时覆盖率 0 但可测）",
              _probe_view["summary"]["clauses"] > 0
              and _probe_view["source"] == "eval_service.probe",
              f"条款 {_probe_view['summary']['clauses']} / 覆盖 {_probe_view['summary']['covered']}")

        _gen = client.post("/api/gov/probes/generate",
                           json={"document_ids": [clause_doc_id]}).json()
        _gen_row = (_gen.get("generated") or [{}])[0]
        check("按资料生成探针并落库",
              _gen["totals"]["documents"] == 1 and _gen_row.get("written", 0) > 0,
              f"{_gen_row.get('masters')} 母题 + {_gen_row.get('variants')} 变体")
        check("生成后母题数不少于 8 条（报告 3.13.2 第一条硬约束）",
              _gen_row.get("masters", 0) >= 8 or _gen_row.get("thin") is True,
              f"母题 {_gen_row.get('masters')}，thin={_gen_row.get('thin')}")

        _detail = client.get(f"/api/gov/probes/{clause_doc_id}").json()
        _checks = {item["code"]: item for item in _detail["checks"]}
        check("明细带三条硬约束的当场结论（三态：满足 / 不满足 / 不适用）",
              {"min_masters", "safety", "version"} <= set(_checks)
              and all("applicable" in item for item in _detail["checks"]),
              json.dumps({k: (v["applicable"], v["passed"]) for k, v in _checks.items()},
                         ensure_ascii=False))
        check("覆盖率与 Wilson 区间一并给出且分母按条款去重",
              _detail["coverage"]["rate"] is not None
              and _detail["coverage"]["low"] <= _detail["coverage"]["rate"]
              <= _detail["coverage"]["high"]
              and _detail["document"]["covered"] <= _detail["document"]["clauses"],
              f"{_detail['coverage']}")
        check("明细列出探针且标注母题 / 变体",
              len(_detail["probes"]) > 0
              and any(not item["variant_of"] for item in _detail["probes"])
              and any(item["variant_of"] for item in _detail["probes"]),
              f"{len(_detail['probes'])} 条")
        _no_var = client.get(f"/api/gov/probes/{clause_doc_id}",
                             params={"include_variants": "false"}).json()
        check("可只看母题（变体隐藏）",
              all(not item["variant_of"] for item in _no_var["probes"])
              and len(_no_var["probes"]) < len(_detail["probes"]),
              f"{len(_no_var['probes'])} / {len(_detail['probes'])}")

        # 无条款号的资料（samples 库那批早期入库）必须显「需重解析」，不能给「覆盖率 0%」
        _plain = [row for row in _probe_view["documents"]
                  if row["document_id"] != clause_doc_id and row["clauses"] == 0]
        if _plain:
            _plain_row = _plain[0]
            _plain_detail = client.get(f"/api/gov/probes/{_plain_row['document_id']}").json()
            check("无条款号资料：状态是需重解析、覆盖率为 None（不是 0%）、给出片数",
                  _plain_row["state"] == "no_clause"
                  and _plain_row["coverage"]["rate"] is None
                  and _plain_row["chunks"] > 0
                  and _plain_detail["document"]["state"] == "no_clause",
                  f"{_plain_row['name']}：{_plain_row['chunks']} 片 / rate={_plain_row['coverage']['rate']}")
            _skip = client.post("/api/gov/probes/generate",
                                json={"document_ids": [_plain_row["document_id"]]}).json()
            check("对无条款号资料生成探针被跳过并说明原因（不静默成功）",
                  _skip["totals"]["documents"] == 0
                  and (_skip["skipped"] or [{}])[0].get("reason") == "no_clause",
                  json.dumps(_skip["skipped"], ensure_ascii=False)[:120])
        else:
            print("  [skip] 库里没有「无条款号」的资料，跳过该口径断言")

        check("探针接口口径出处写死在返回里（前端不另算）",
              _probe_view["min_masters"] == 8 and _detail["min_masters"] == 8,
              f"{_probe_view['min_masters']} / {_detail['min_masters']}")

        _missing = client.get("/api/gov/probes/probe-does-not-exist")
        check("探针明细查不存在的资料返回 404（不是 500）",
              _missing.status_code == 404 and _missing.json().get("code") == "not_found",
              f"{_missing.status_code} {_missing.text[:80]}")
        _anon = TestClient(product.app).get("/api/gov/probes")
        check("未登录看不了探针（401）",
              _anon.status_code == 401, f"{_anon.status_code}")

    # ---------------------------------------------------------------- 按章节切分（max_level）
    # docs/18 §6.5.1.2 A.2 的 maxLevel：只在指定层级及更浅的标题处开新片。
    # 0=切到最细标题（历史口径），1=按章，2=章+节，3=章+节+条。
    from product.clause import clause_chunks as _clause_chunks

    outline = ("第一章 总则\n1.1 目的\n本文件规定开发计划。\n1.2 范围\n适用于本期建设。\n"
               "第二章 术语\n2.1 术语\n术语定义如下。\n")
    fine = _clause_chunks(text=outline, name="outline.md")
    chapter = _clause_chunks(text=outline, name="outline.md", parser_config={"max_level": 1})
    check("按章节切分：max_level=1 只按章开片",
          fine["count"] == 3 and chapter["count"] == 2,
          f"max_level=0 → {fine['count']} 片；max_level=1 → {chapter['count']} 片")
    check("按章节切分：片的条款号落到章",
          [item["clause_no"] for item in chapter["chunks"]] == ["第一章", "第二章"],
          "、".join(str(item["clause_no"]) for item in chapter["chunks"]))
    check("按章节切分：统计回带 max_level",
          chapter["stats"].get("max_level") == 1 and chapter["stats"].get("clauses") == 2,
          json.dumps(chapter["stats"], ensure_ascii=False))

    anno = client.post("/api/anno/tasks", json={"name": "产品自检标注（可删）", "dataset_id": dataset_id}).json()["task"]
    added = client.post(f"/api/anno/tasks/{anno['id']}/seed", json={"limit": 3}).json()
    if DOCX.exists():
        check("标注任务抽样", added.get("added", 0) > 0, f"导入 {added.get('added')} 条")
    else:
        print("  [skip] 样例 docx 不存在，跳过标注任务抽样（无源切片）")
    items = client.get(f"/api/anno/tasks/{anno['id']}/items", params={"status": "pending"}).json()["items"]
    if items:
        saved = client.put(f"/api/anno/items/{items[0]['id']}", json={
            "status": "done", "defect_dimensions": ["D1", "D6"], "severity": "P1",
            "completeness": "partial", "compliance": "doubtful", "comment": "自检：安全前置条件缺失"}).json()
        check("保存标注", saved.get("ok"), json.dumps(saved.get("labels"), ensure_ascii=False))
        stats = client.get(f"/api/anno/tasks/{anno['id']}/stats").json()
        check("标注统计", stats["defect_dimensions"].get("D1") == 1, json.dumps(stats["compliance"], ensure_ascii=False))
        exported = client.get(f"/api/anno/tasks/{anno['id']}/export").text.strip().splitlines()
        check("导出 JSONL", len(exported) == 1, f"{len(exported)} 行")
        defects = client.get("/api/gov/defects").json()["defects"]
        check("缺陷整改单联动（标注 + 覆盖缺口）",
              any(item["defect_id"] == items[0]["id"] for item in defects)
              and any(str(item["defect_label"]).startswith("覆盖缺口") for item in defects),
              f"{len(defects)} 条缺陷")

    # 缺陷整改：状态保存必须落库（回归：曾因 /api/gov/defects/{id}/status 只回显不落库而假成功）
    defects = client.get("/api/gov/defects").json()["defects"]
    if defects:
        target = defects[0]
        original = {"status": target["status"], "owner": target["owner"],
                    "due_date": target.get("due_date") or ""}
        client.post(f"/api/gov/defects/{target['defect_id']}/status",
                    json={"status": "整改中", "owner": "自检责任单位", "due_date": "2026-12-31"})
        again = {item["defect_id"]: item
                 for item in client.get("/api/gov/defects").json()["defects"]}
        row = again.get(target["defect_id"]) or {}
        check("缺陷状态落库",
              row.get("status") == "整改中" and row.get("owner") == "自检责任单位"
              and row.get("due_date") == "2026-12-31",
              f"status={row.get('status')} owner={row.get('owner')} due={row.get('due_date')}")
        client.post(f"/api/gov/defects/{target['defect_id']}/status", json=original)
        restored = {item["defect_id"]: item
                    for item in client.get("/api/gov/defects").json()["defects"]}
        check("缺陷状态可回滚", (restored.get(target["defect_id"]) or {}).get("status")
              == original["status"], f"status={(restored.get(target['defect_id']) or {}).get('status')}")

    apps = client.get("/api/orchestration/apps").json()["apps"]
    check("编排工作流列表", len(apps) >= 1, apps[0]["name"] if apps else "无")
    if apps:
        # 不能假设列表第一个就是多节点示例：列表按 updated_at 倒序，管理员在页面上随手建的
        # 两节点应用（start→answer）也会排到最前。回归：曾因此把「图可渲染」误判成失败。
        target = max(apps, key=lambda item: item.get("nodes") or 0)
        graph = client.get(f"/api/orchestration/apps/{target['id']}/graph").json()
        check("编排图可渲染", len(graph["nodes"]) >= 3,
              f"{target['name']}：{len(graph['nodes'])} 节点 / {len(graph['edges'])} 边")
        run = client.post(f"/api/orchestration/apps/{target['id']}/run",
                          json={"inputs": {"question": "产品自检"}}).json()
        check("运行编排（Dify graphon 引擎）", run.get("status") == "succeeded",
              json.dumps(run.get("outputs"), ensure_ascii=False)[:100])

    # 诉求四：外部 Dify DSL（.yml）导入 —— 严格校验（解析 + graphon inspect 通过才落库）
    yaml_dsl = """kind: app
app:
  mode: workflow
  name: 自检导入工作流（可删）
  description: 自检专用
workflow:
  graph:
    nodes:
      - id: start
        type: custom
        data:
          type: start
          title: 开始
          variables:
            - variable: question
              label: 问题
              type: text-input
              required: true
      - id: end
        type: custom
        data:
          type: end
          title: 结束
          outputs:
            - variable: answer
              value_selector: [start, question]
    edges:
      - id: e1
        source: start
        target: end
"""
    imp = client.post("/api/orchestration/workflows/import", json={"content": yaml_dsl})
    body = imp.json()
    imported_id = (body.get("workflow") or {}).get("id")
    check("导入外部 YAML 工作流（解析 + 校验）",
          imp.status_code == 200 and bool(imported_id)
          and str((body.get("inspect") or {}).get("load_status") or "").strip().lower() == "loadable"
          and (body.get("inspect") or {}).get("mode") == "workflow",
          json.dumps(body.get("inspect") or body.get("detail"), ensure_ascii=False)[:120])
    check("导入的工作流进入应用列表",
          any(item["id"] == imported_id for item in client.get("/api/orchestration/apps").json()["apps"]),
          str(imported_id))
    bad = client.post("/api/orchestration/workflows/import",
                      json={"content": "kind: app\napp:\n  mode: chat\n  name: 自检非法DSL（可删）\n"})
    check("非法 DSL 拒收且不落库",
          bad.status_code == 422
          and not [item for item in client.get("/api/orchestration/apps").json()["apps"]
                   if item["name"] == "自检非法DSL（可删）"],
          f"HTTP {bad.status_code}")
    if imported_id:
        client.delete(f"/api/orchestration/workflows/{imported_id}")
        check("清理导入的自检工作流",
              not [item for item in client.get("/api/orchestration/apps").json()["apps"]
                   if item["id"] == imported_id])

    # 双端分离（ADR-D69）：管理端发布 + 按角色授权，用户端只看已发布且角色命中的应用；
    # 业务用户直敲管理接口必须 403，不能只靠前端藏菜单。
    viewer = TestClient(product.app)
    vlogin = viewer.post("/api/auth/login", json={"username": "guest", "password": "guest123"})
    check("业务用户登录（双端分流的前提）",
          vlogin.status_code == 200 and (vlogin.json() or {}).get("role") == "user", vlogin.text[:80])
    published_app = client.post("/api/orchestration/workflows", json={
        "name": "自检用户端问答应用（可删）", "mode": "chat", "note": "自检专用",
        "status": "published", "roles": ["user"],
        "config": {"dataset_ids": [], "system_prompt": ""}}).json()["workflow"]
    check("应用发布 + 角色授权落库",
          published_app.get("status") == "published" and published_app.get("roles") == ["user"],
          f"status={published_app.get('status')} roles={published_app.get('roles')}")
    draft_app = client.post("/api/orchestration/workflows", json={
        "name": "自检未发布应用（可删）", "mode": "chat", "note": "自检专用",
        "status": "draft", "roles": ["user"]}).json()["workflow"]
    admin_only_app = client.post("/api/orchestration/workflows", json={
        "name": "自检仅管理员可见（可删）", "mode": "chat", "note": "自检专用",
        "status": "published", "roles": ["admin"]}).json()["workflow"]
    workflow_app = client.post("/api/orchestration/workflows", json={
        "name": "自检工作流应用（可删）", "mode": "workflow", "note": "自检专用",
        "status": "published", "roles": ["user"]}).json()["workflow"]

    visible = viewer.get("/api/orchestration/apps").json()["apps"]
    visible_ids = {item["id"] for item in visible}
    check("用户端只看到已发布且授权给自己的应用",
          published_app["id"] in visible_ids
          and draft_app["id"] not in visible_ids
          and admin_only_app["id"] not in visible_ids,
          f"{len(visible)} 个可见")
    check("用户端列表不暴露草稿与可见角色配置以外的应用",
          all(item.get("publish_status") == "published" for item in visible),
          str(sorted({item.get("publish_status") for item in visible})))
    check("业务用户访问管理接口被拒（日志统计）",
          viewer.get("/api/logs/stats").status_code == 403)
    check("业务用户访问知识库接口被拒",
          viewer.get("/api/kb/datasets").status_code == 403)
    check("业务用户访问覆盖探针被拒（总览 / 明细 / 生成三处）",
          viewer.get("/api/gov/probes").status_code == 403
          and viewer.get("/api/gov/probes/probe-selftest-none").status_code == 403
          and viewer.post("/api/gov/probes/generate", json={}).status_code == 403)
    check("业务用户打开草稿应用被拒",
          viewer.get(f"/api/orchestration/apps/{draft_app['id']}").status_code == 403)
    check("业务用户打开他人角色的应用被拒",
          viewer.get(f"/api/orchestration/apps/{admin_only_app['id']}").status_code == 403)
    bypass = viewer.post("/api/chat/stream", json={"query": "绕过应用直接问"})
    check("业务用户不能绕过应用直接问答", bypass.status_code == 403, f"HTTP {bypass.status_code}")
    wrong_mode = viewer.post("/api/chat/stream", json={
        "query": "工作流应用不该走问答入口", "app_id": workflow_app["id"]})
    check("工作流应用不能走问答入口", wrong_mode.status_code == 422,
          f"HTTP {wrong_mode.status_code}")
    client.post(f"/api/orchestration/apps/{draft_app['id']}/publish", json={"status": "published"})
    after_publish = {item["id"] for item in viewer.get("/api/orchestration/apps").json()["apps"]}
    check("管理端发布后用户端立即可见", draft_app["id"] in after_publish)
    client.post(f"/api/orchestration/apps/{draft_app['id']}/publish", json={"status": "draft"})
    after_stop = {item["id"] for item in viewer.get("/api/orchestration/apps").json()["apps"]}
    check("管理端停用后用户端立即消失", draft_app["id"] not in after_stop)
    for app_id in (published_app["id"], draft_app["id"], admin_only_app["id"], workflow_app["id"]):
        client.delete(f"/api/orchestration/workflows/{app_id}")
    check("清理双端分离自检应用",
          not [item for item in client.get("/api/orchestration/apps").json()["apps"]
               if item["id"] in {published_app["id"], draft_app["id"], admin_only_app["id"], workflow_app["id"]}])

    vram = client.get("/api/platform/vram").json()
    check("模型与显存视图", "verdict" in vram and vram["plans"], vram["verdict"][:80])

    # 进程资源管理器（Trae 进程管理器同款：进程快照 + 阈值告警 + 重启内核 + 结束进程 + 导出）
    procs = client.get("/api/platform/processes").json()
    kinds = {item["kind"] for item in procs["processes"]}
    check("进程列表（内核 / 产品服务 / 依赖服务）",
          procs["count"] == len(procs["processes"]) and {"kernel", "product"} <= kinds,
          f"{procs['count']} 个进程，归属 {sorted(kinds)}")
    check("进程列表含产品服务自身 PID",
          any(item["pid"] == os.getpid() for item in procs["processes"]), f"自身 PID={os.getpid()}")
    check("阈值与告警结构",
          "cpu_percent" in procs["thresholds"] and isinstance(procs["alerts"], list),
          f"阈值 CPU={procs['thresholds']['cpu_percent']}% / 内存={procs['thresholds']['mem_mb']}MB"
          f" · 告警 {len(procs['alerts'])} 条 · 来源 {procs['thresholds']['source']}")
    csv_body = client.get("/api/platform/processes/export", params={"format": "csv"}).text.strip().splitlines()
    check("快照导出 CSV", len(csv_body) >= 2 and csv_body[0].startswith("pid,"), f"{len(csv_body)} 行（含表头）")
    json_export = client.get("/api/platform/processes/export", params={"format": "json"}).json()
    check("快照导出 JSON", json_export.get("count") == procs["count"], f"{json_export.get('count')} 个进程")

    kernel_name = "orchestration"
    before_pid = next((item["pid"] for item in procs["processes"] if item.get("kernel") == kernel_name), None)
    restarted = client.post(f"/api/platform/kernels/{kernel_name}/restart").json()
    check("一键重启内核（新旧 PID 回显）",
          restarted.get("ok") and restarted.get("pid") is not None and restarted.get("pid") != restarted.get("old_pid"),
          f"{kernel_name} PID {restarted.get('old_pid')} → {restarted.get('pid')}（累计 {restarted.get('restarts')} 次）")
    after = client.get("/api/platform/processes").json()
    check("重启后进程表 PID 已更新",
          any(item.get("kernel") == kernel_name and item["pid"] == restarted.get("pid") for item in after["processes"]),
          f"原 PID {before_pid} → 新 PID {restarted.get('pid')}")

    check("结束进程：白名单外 PID 拒绝", client.post("/api/platform/processes/999999/kill").status_code == 403)
    check("结束进程：禁止自身进程", client.post(f"/api/platform/processes/{os.getpid()}/kill").status_code == 400)

    mem = client.post("/api/memory", json={
        "scope": "global", "title": "自检记忆（可删）",
        "content": "自检：回答需带引用编号", "tags": "自检"}).json()["memory"]
    listed = client.get("/api/memory", params={"keyword": "自检记忆"}).json()
    check("长期记忆落库", any(item["id"] == mem["id"] for item in listed["memories"]),
          f"{listed['stats']['total']} 条命中 / 全局 {listed['stats']['global']}")
    client.delete(f"/api/memory/{mem['id']}")
    check("长期记忆删除", not [item for item in client.get("/api/memory", params={"keyword": "自检记忆"}).json()["memories"]
                          if item["id"] == mem["id"]])

    # ---- 四层分管（ADR-D72）：归属隔离、优先级、软删、过期
    mine = client.post("/api/memory/mine", json={
        "scope": "user", "title": "自检记忆-我的（可删）",
        "content": "只对本人生效", "owner_id": "someone-else"}).json()["memory"]
    check("记忆四层：本人端归属由服务端强制（客户端传的 owner_id 被忽略）",
          mine["scope"] == "user" and mine["owner_id"] == "admin",
          f"scope={mine['scope']} owner_id={mine['owner_id']}（请求里传的是 someone-else）")

    # 会话记忆的归属现在由服务端核验（ADR-D93 越权修复）：必须先有**本人的**会话，
    # 否则 404。这是契约收紧，断言补前置数据，不是放宽。
    product.STORE.ensure_conversation("conv-selftest-1", "admin", "自检会话")
    conv = client.post("/api/memory/mine", json={
        "scope": "conversation", "project": "conv-selftest-1",
        "title": "自检记忆-会话（可删）", "content": "只在本会话生效"}).json()["memory"]
    check("记忆四层：会话记忆按会话 id 归属", conv["owner_id"] == "conv-selftest-1",
          f"owner_id={conv['owner_id']}")

    def _mem_titles(**kwargs):
        return [item["title"] for item in product.STORE.memories_for_chat([], **kwargs)]

    order = _mem_titles(user="admin", conversation_id="conv-selftest-1", dataset_ids=[])
    ranked = ("自检记忆-会话（可删）" in order and "自检记忆-我的（可删）" in order
              and order.index("自检记忆-会话（可删）") < order.index("自检记忆-我的（可删）"))
    check("记忆四层：注入优先级 会话 > 我的 > 项目 > 全局", ranked,
          " → ".join(order[:6]))

    other = _mem_titles(user="auditor", conversation_id="conv-other", dataset_ids=[])
    check("记忆四层：别人的 user / conversation 记忆不注入（跨用户隔离）",
          "自检记忆-我的（可删）" not in other and "自检记忆-会话（可删）" not in other,
          " → ".join(other[:6]))

    client.delete(f"/api/memory/{mine['id']}")
    soft = (product.STORE.get_memory(mine["id"]) or {}).get("deleted")
    check("记忆四层：删除是软删（行还在，deleted=1）", soft is True, f"deleted={soft}")
    client.post(f"/api/memory/{mine['id']}/restore")
    check("记忆四层：恢复后重新生效",
          (product.STORE.get_memory(mine["id"]) or {}).get("deleted") is False)
    client.delete(f"/api/memory/{mine['id']}")
    client.delete(f"/api/memory/{conv['id']}")

    expired = client.post("/api/memory/mine", json={
        "scope": "user", "title": "自检记忆-过期（可删）", "content": "已过期",
        "expires_at": "2020-01-01 00:00:00"}).json()["memory"]
    check("记忆四层：过期记忆不注入（软过期，行还在）",
          "自检记忆-过期（可删）" not in _mem_titles(user="admin", dataset_ids=[])
          and (product.STORE.get_memory(expired["id"]) or {}).get("deleted") is False,
          f"行仍在={bool(product.STORE.get_memory(expired['id']))}")
    client.delete(f"/api/memory/{expired['id']}")

    # ---- 越权（上线前全检已取证的三处，ADR-D93）：归属必须由服务端核验
    admin_conv = "conv-authz-admin"
    guest_conv = "conv-authz-guest"
    product.STORE.ensure_conversation(admin_conv, "admin", "越权自检用会话")
    product.STORE.ensure_conversation(guest_conv, "guest", "越权自检用会话")

    _guest = TestClient(product.app)
    _guest.post("/api/auth/login", json={"username": "guest", "password": "guest123"})
    check("越权：业务用户读他人会话被拒",
          _guest.get(f"/api/conversations/{admin_conv}/messages").status_code == 403)
    check("越权：业务用户读自己的会话放行",
          _guest.get(f"/api/conversations/{guest_conv}/messages").status_code == 200)

    _admin_mem = client.post("/api/memory/mine", json={
        "scope": "user", "title": "越权自检-管理员（可删）", "content": "原内容"}).json()["memory"]
    _auditor = TestClient(product.app)
    _auditor.post("/api/auth/login", json={"username": "auditor", "password": "audit123"})
    _hijack = _auditor.post("/api/memory/mine", json={
        "id": _admin_mem["id"], "scope": "user", "title": "被改写", "content": "篡改内容"})
    check("越权：改他人 user 层记忆被拒", _hijack.status_code == 403,
          f"HTTP {_hijack.status_code}")
    _inject = _auditor.post("/api/memory/mine", json={
        "scope": "conversation", "project": admin_conv, "title": "注入", "content": "往他人会话塞记忆"})
    check("越权：给他人会话写记忆被拒", _inject.status_code == 403,
          f"HTTP {_inject.status_code}")
    _ghost = _auditor.post("/api/memory/mine", json={
        "scope": "conversation", "project": "conv-does-not-exist", "title": "x", "content": "y"})
    check("越权：不存在的会话被拒", _ghost.status_code == 404, f"HTTP {_ghost.status_code}")
    client.delete(f"/api/memory/{_admin_mem['id']}")

    # ---- 业务用户的记忆边界（ADR-D95）：能读自己的清单、能写本人两层；
    #      但**绝不能**碰管理端写接口——两者同前缀，是放宽范围时最容易越权的地方。
    check("业务用户：可读记忆清单", _guest.get("/api/memory").status_code == 200)
    check("业务用户：不能写管理端记忆（global/project）",
          _guest.post("/api/memory", json={"scope": "global", "title": "x", "content": "y"}).status_code == 403)
    _mine = _guest.post("/api/memory/mine", json={
        "scope": "user", "title": "业务用户自己的记忆（可删）", "content": "偏好先结论后依据"})
    check("业务用户：可写本人 user 层记忆", _mine.status_code == 200, f"HTTP {_mine.status_code}")
    if _mine.status_code == 200:
        _mine_id = _mine.json()["memory"]["id"]
        check("业务用户：清单里看得到自己的记忆",
              any(item["id"] == _mine_id for item in _guest.get("/api/memory").json()["memories"]))
        product.STORE.delete_memory(_mine_id, hard=True)
    check("业务用户：仍不能删记忆（DELETE 未放行，界面也没有入口）",
          _guest.delete("/api/memory/whatever").status_code == 403)

    # 记忆 P0 止血（docs/21 §13）：写入上限、句界截断、预算跳过不中断
    edge = client.post("/api/memory", json={
        "scope": "global", "title": "自检记忆-边界（可删）",
        "content": "记" * MEMORY_STORE_CHARS, "tags": "自检"}).json()["memory"]
    check("记忆写入 2000 字边界通过", len(edge["content"]) == MEMORY_STORE_CHARS,
          f"{len(edge['content'])} 字")
    too_long = client.post("/api/memory", json={
        "scope": "global", "title": "自检记忆-超限（可删）",
        "content": "记" * (MEMORY_STORE_CHARS + 1), "tags": "自检"})
    check("记忆写入超 2000 字拒绝", too_long.status_code == 400,
          f"HTTP {too_long.status_code}：{too_long.json().get('detail', '')}")

    clipped, truncated = clip_memory("甲" * 300 + "。" + "乙" * 300)
    check("记忆注入按句界截断并带标记",
          truncated and clipped.endswith("……") and "乙" not in clipped
          and len(clipped) <= MEMORY_INJECT_CHARS + 1,
          f"{len(clipped)} 字（含省略号）")

    short = client.post("/api/memory", json={
        "scope": "global", "title": "自检记忆-短（可删）",
        "content": "短记忆", "tags": "自检"}).json()["memory"]
    time.sleep(1.1)  # updated_at 精确到秒，让长记忆排在短记忆前
    long = client.post("/api/memory", json={
        "scope": "global", "title": "自检记忆-长（可删）",
        "content": "长" * 800, "tags": "自检"}).json()["memory"]
    picked = product.STORE.memories_for_chat([], limit=20, max_chars=100)
    picked_ids = {item["id"] for item in picked}
    check("记忆预算不足跳过当前条继续下一条",
          short["id"] in picked_ids and long["id"] not in picked_ids,
          f"预算 100 字：短记忆入选={short['id'] in picked_ids} / 长记忆跳过={long['id'] not in picked_ids}")
    for item in (edge, short, long):
        client.delete(f"/api/memory/{item['id']}")

    # 记忆回显（docs/21 P0）：回答里要能看到"用了哪几条记忆、哪条被截断"。
    # 造一条必被注入的全局记忆，问一个知识库问题，检查流式元数据与落库消息两边一致。
    echo_mem = client.post("/api/memory", json={
        "scope": "global", "title": "自检记忆-回显（可删）",
        "content": "回答装备资料问题时，先给安全前置条件再给步骤。", "tags": "自检"}).json()["memory"]
    echo_answer, echo_meta, echo_msg_id, echo_conv_id = ask_full(client, "本开发计划的文档编号是什么？")
    echoed = echo_meta.get("memories") or []
    check("记忆回显：message_end 带本次用到的记忆",
          any(item.get("id") == echo_mem["id"] for item in echoed)
          and all({"title", "scope", "chars"} <= set(item) for item in echoed),
          f"回显 {len(echoed)} 条：{[item.get('title') for item in echoed]}")
    check("记忆回显：只带定位信息不带正文（正文在记忆表里维护）",
          all("content" not in item for item in echoed), f"字段：{sorted(echoed[0]) if echoed else []}")
    history = client.get(f"/api/conversations/{echo_conv_id}/messages", params={"limit": 5}).json()["data"]
    stored = next((item for item in history if item["id"] == echo_msg_id), {})
    check("记忆回显：落库消息与流式回显一致（历史会话也能追溯）",
          [item.get("id") for item in (stored.get("memories") or [])]
          == [item.get("id") for item in echoed],
          f"落库 {(stored.get('memories') or [])!r}")
    client.delete(f"/api/memory/{echo_mem['id']}")

    # 图片/视频资产（ADR-D73 / docs/11 表 17）：只登记、只检索、不理解。
    # 走真实 HTTP + 真实落盘：格式校验 → 幂等 → 检索 → 补录 → 挂到切片 → 答复事件里的 attachments → 密级 → 清理。
    tiny_png = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")
    bad_format = client.post("/api/assets",
                             files={"file": ("payload.exe", b"MZ" + b"\x00" * 32, "application/octet-stream")})
    check("资产：非图片/视频格式被拒（不做通用文件盘）", bad_format.status_code == 400,
          f"HTTP {bad_format.status_code}：{bad_format.json().get('detail', '')[:50]}")
    first = client.post("/api/assets", data={"name": "自检液压原理图", "doc_no": "ZJ-ZL-001",
                                             "doc_version": "V2.0", "section": "第3章 液压系统",
                                             "page": "12", "figure_no": "图3-1"},
                        files={"file": ("zj-hydraulic.png", tiny_png, "application/png")})
    body = first.json()
    registered = body.get("asset") or {}
    asset_id = registered.get("asset_id") or ""
    check("资产：登记成功（落盘 + 指纹 + 缩略图）",
          first.status_code == 200 and bool(asset_id) and registered.get("has_file")
          and bool(registered.get("thumb_url")) and not body.get("duplicated"),
          f"{asset_id} / {registered.get('asset_type')} / {registered.get('size')} 字节 / "
          f"密级 {registered.get('security')}")
    check("资产：对外视图不暴露源文件路径",
          "path" not in registered and "stored_path" not in registered,
          f"字段：{sorted(registered)}")
    again = client.post("/api/assets", data={"name": "自检液压原理图（重传）"},
                        files={"file": ("zj-hydraulic.png", tiny_png, "application/png")}).json()
    check("资产：同内容指纹幂等（不写第二行）",
          again.get("duplicated") is True
          and (again.get("asset") or {}).get("asset_id") == asset_id,
          f"duplicated={again.get('duplicated')} id={(again.get('asset') or {}).get('asset_id')}")
    found = client.get("/api/assets", params={"keyword": "液压原理"}).json()
    check("资产：按元数据检索命中 + 概览与支持格式",
          any(item["asset_id"] == asset_id for item in found["assets"])
          and found["summary"]["total"] >= 1 and ".png" in found["suffixes"],
          f"命中 {found['total']} 条 / 共 {found['summary']['total']} 个（图片 {found['summary']['images']}）")
    check("资产：未标注的单独计数（对应提示补录）",
          found["summary"]["unlabeled"] >= 1
          and any(item["asset_id"] == asset_id for item in found["summary"]["unlabeled_items"]),
          f"已标注 {found['summary']['labeled']} / 未标注 {found['summary']['unlabeled']}")

    # 视频资产（V8.3 表 9：格式校验 + 属性标记 + 可播放性验证；仍不抽帧、不做画面理解）
    def _mp4_box(kind: bytes, payload: bytes) -> bytes:
        return (8 + len(payload)).to_bytes(4, "big") + kind + payload

    tiny_mp4 = (_mp4_box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2")
                + _mp4_box(b"moov", _mp4_box(b"mvhd", b"\x00" * 100) + _mp4_box(b"trak", b"\x00" * 8))
                + _mp4_box(b"mdat", b"\x00" * 64))
    video = client.post("/api/assets", data={"name": "自检拆装演示", "doc_no": "ZJ-ZL-002",
                                             "caption": "液压泵拆装顺序"},
                        files={"file": ("zj-assembly.mp4", tiny_mp4, "video/mp4")})
    video_asset = video.json().get("asset") or {}
    check("资产：视频登记（容器结构校验通过）",
          video.status_code == 200 and video_asset.get("asset_type") == "video"
          and video_asset.get("has_file") is True,
          f"{video_asset.get('asset_id')} / {video_asset.get('suffix')} / "
          f"{video_asset.get('size')} 字节")
    check("资产：视频不抽帧（无缩略图）", not video_asset.get("thumb_url"),
          f"thumb_url={video_asset.get('thumb_url') or '（空，符合 ADR-D73）'}")
    fake_video = client.post("/api/assets", data={"name": "改后缀的假视频"},
                             files={"file": ("fake.mp4", b"MZ" + b"\x00" * 64, "video/mp4")})
    check("资产：改后缀的假视频被拒（可播放性验证）",
          fake_video.status_code == 400 and "MP4" in str(fake_video.json().get("detail") or ""),
          f"HTTP {fake_video.status_code}：{str(fake_video.json().get('detail'))[:60]}")
    fake_png = client.post("/api/assets", data={"name": "改后缀的假图片"},
                           files={"file": ("fake.png", b"<html>x</html>", "image/png")})
    check("资产：后缀 .png 但文件头不符被拒（格式校验）",
          fake_png.status_code == 400 and "文件头" in str(fake_png.json().get("detail") or ""),
          f"HTTP {fake_png.status_code}：{str(fake_png.json().get('detail'))[:60]}")

    # 挂到真实切片上，答复事件里就能看到 attachments（docs/11 §3.4.4(3)）
    live_chunk = ""
    if DOCX.exists():
        probe = client.post("/api/rf/retrieval", json={"question": "本开发计划的文档编号是什么？",
                                                       "dataset_ids": [dataset_id], "page_size": 5}).json()
        live_chunk = str(((probe.get("chunks") or [{}])[0] or {}).get("id") or "")
    patched = client.patch(f"/api/assets/{asset_id}", json={
        "caption": "溢流阀结构示意", "tags": "液压,溢流阀", "chunk_id": live_chunk}).json()["asset"]
    check("资产：补录图注/标签后标记为已标注",
          patched.get("labeled") is True and patched.get("tags") == ["液压", "溢流阀"],
          f"labeled={patched.get('labeled')} tags={patched.get('tags')} 关联片段={live_chunk or '未关联'}")
    check("资产：关联不存在的切片被拒",
          client.patch(f"/api/assets/{asset_id}", json={"chunk_id": "chunk-not-exist"}).status_code == 400)
    if live_chunk:
        _, attached_meta = ask_meta(client, "本开发计划的文档编号是什么？")
        holders = [item for item in (attached_meta.get("retriever_resources") or [])
                   if item.get("chunk_id") == live_chunk]
        check("资产：命中切片所在引用带 attachments",
              bool(holders) and any(item["asset_id"] == asset_id
                                    for item in ((holders[0].get("attachments") or []) if holders else [])),
              f"{live_chunk} → " + ("、".join(a["name"] for a in ((holders[0].get("attachments") or [])
                                                               if holders else [])) or "未挂上"))
        check("资产：答复附件只给定位锚点（不解释画面内容）",
              bool(holders) and not ({"path", "stored_path", "thumb", "content"}
                                     & set((holders[0].get("attachments") or [{}])[0]))
              and bool(((holders[0].get("attachments") or [{}])[0] or {}).get("figure_no")),
              str(((holders[0].get("attachments") or [{}])[0] if holders else {}).get("section")))

    thumb = client.get(f"/api/assets/{asset_id}/thumb")
    check("资产：缩略图鉴权后可读（图片生成、视频不抽帧）",
          thumb.status_code == 200 and thumb.headers.get("content-type", "").startswith("image/png")
          and len(thumb.content) > 0, f"HTTP {thumb.status_code} / {len(thumb.content)} 字节")
    client.patch(f"/api/assets/{asset_id}", json={"security": "机密"})
    check("资产：提密后低密用户取不到缩略图（403/404 同话术，不泄露存在性）",
          viewer.get(f"/api/assets/{asset_id}/thumb").status_code == 404
          and client.get(f"/api/assets/{asset_id}/thumb").status_code == 200)
    check("资产：业务用户仍不能列举资产台账（ADR-D78 只放开缩略图）",
          viewer.get("/api/assets").status_code == 403)
    check("资产：删除登记",
          client.delete(f"/api/assets/{asset_id}").json().get("ok") is True
          and client.get(f"/api/assets/{asset_id}/thumb").status_code == 404)

    settings = client.get("/api/settings").json()
    check("系统设置页数据", settings["portal"]["name"] == "装备数据治理",
          f"数据集 {settings.get('datasets')} / 模型 {settings['models']['chat']}")

    # ---------------------------------------------------------------- PDF 解析（F1 / 表 9）
    # 2026-10-27 修复回归：此前 PDF 落到 RAGFlow `by_plaintext` 的视觉分支，缺 tenant_id
    # 直接 `KeyError`，整份资料必 FAIL（上传→解析→切片全断）。现在 PDF 默认走
    # `Plain Text`（只读文本层、不做 OCR，与「扫描件正文不进语义检索」的边界一致），
    # `DeepDOC` 保留为显式选项（版面分析，能带出表格边界）并在失败时自动降一级。
    pdf_ds = client.post("/api/rf/datasets", json={
        "name": "产品自检库·PDF（可删）", "description": "PDF 解析回归"}).json()["dataset"]
    pdf_dataset_id = pdf_ds["id"]
    pdf_upload = client.post(
        f"/api/kb/datasets/{pdf_dataset_id}/upload?parse=true",
        files=[("files", ("液压系统压力试验记录.pdf", _tiny_pdf(), "application/pdf"))])
    pdf_doc_id = (pdf_upload.json().get("uploaded") or [{}])[0].get("id") if pdf_upload.status_code == 200 else ""
    check("PDF 上传", bool(pdf_doc_id), pdf_upload.text[:120])
    pdf_state: dict = {}
    deadline = time.time() + 300
    while pdf_doc_id and time.time() < deadline:
        pdf_state = client.get(
            f"/api/rf/datasets/{pdf_dataset_id}/documents/{pdf_doc_id}").json()["document"]
        if pdf_state["run"] in ("DONE", "FAIL"):
            break
        time.sleep(2)
    check("PDF 解析完成（默认 Plain Text，不做 OCR）", pdf_state.get("run") == "DONE",
          f"run={pdf_state.get('run')} 切片={pdf_state.get('chunk_count')} "
          f"消息={str(pdf_state.get('progress_msg'))[:80]}")
    pdf_rows = client.get(f"/api/rf/datasets/{pdf_dataset_id}/documents/{pdf_doc_id}/chunks",
                          params={"page_size": 20}).json().get("chunks") or []
    check("PDF 切片正文可读（文本层）",
          any("HYDRAULIC" in str(row.get("content") or "").upper() for row in pdf_rows),
          str(pdf_rows[0].get("content") if pdf_rows else "")[:80])
    pdf_hit = client.post("/api/rf/retrieval", json={
        "question": "HYDRAULIC SYSTEM PRESSURE TEST", "dataset_ids": [pdf_dataset_id],
        "page_size": 5}).json()
    check("PDF 检索命中", bool(pdf_hit.get("chunks")),
          f"命中 {pdf_hit.get('total')} 条 / {pdf_hit.get('elapsed')} ms")
    client.request("DELETE", "/api/rf/datasets", json={"ids": [pdf_dataset_id]})
    check("清理 PDF 自检库", not [item for item in client.get("/api/rf/datasets").json()["datasets"]
                                if item["id"] == pdf_dataset_id])

    # ---------------------------------------------------------------- XLSX 表格切片（F1 / 表 9 / 表 64）
    # 修前 RAGFlow 把整本工作簿拼成一段（301 行 → 首片 14,520 字符、超 6000 被截断），
    # 且多工作表会并进同一个 <table>（caption 只写第一张）。现在按 sheet 切、每片重复表头、
    # 字符与词元双上限，正文是「表名 + 行区间 + 表头 + 行」的文本。
    ledger = [["装备编号", "型号", "所属单位", "状态", "累计运行小时"]]
    for i in range(300):
        ledger.append([f"EQ-{1000 + i}", f"HYS-{i % 5 + 1}", f"某部{i % 9 + 1}营", "在用", str(100 + i)])
    repairs = [["装备编号", "检修项目", "下次到期日期"]]
    for i in range(10):
        repairs.append([f"EQ-{1000 + i}", "年度检修", "2027-03-01"])
    xlsx_ds = client.post("/api/rf/datasets", json={
        "name": "产品自检库·XLSX（可删）", "description": "表格切片回归"}).json()["dataset"]
    xlsx_dataset_id = xlsx_ds["id"]
    xlsx_upload = client.post(
        f"/api/kb/datasets/{xlsx_dataset_id}/upload?parse=true",
        files=[("files", ("装备台账与检修记录.xlsx",
                          _tiny_xlsx({"装备台账": ledger, "检修记录": repairs}), "application/octet-stream"))])
    xlsx_doc_id = (xlsx_upload.json().get("uploaded") or [{}])[0].get("id") if xlsx_upload.status_code == 200 else ""
    check("XLSX 上传", bool(xlsx_doc_id), xlsx_upload.text[:120])
    xlsx_state: dict = {}
    deadline = time.time() + 300
    while xlsx_doc_id and time.time() < deadline:
        xlsx_state = client.get(
            f"/api/rf/datasets/{xlsx_dataset_id}/documents/{xlsx_doc_id}").json()["document"]
        if xlsx_state["run"] in ("DONE", "FAIL"):
            break
        time.sleep(2)
    check("XLSX 解析完成（按工作表切分）", xlsx_state.get("run") == "DONE",
          f"run={xlsx_state.get('run')} 切片={xlsx_state.get('chunk_count')} "
          f"消息={str(xlsx_state.get('progress_msg'))[:80]}")
    xlsx_rows = client.get(f"/api/rf/datasets/{xlsx_dataset_id}/documents/{xlsx_doc_id}/chunks",
                           params={"page_size": 100}).json().get("chunks") or []
    ledger_chunks = [row for row in xlsx_rows if "表：装备台账" in str(row.get("content") or "")]
    repair_chunks = [row for row in xlsx_rows if "表：检修记录" in str(row.get("content") or "")]
    check("XLSX 大表按行拆片（301 行 ≥ 2 片）", len(ledger_chunks) >= 2,
          f"台账 {len(ledger_chunks)} 片 / 共 {len(xlsx_rows)} 片")
    check("XLSX 每片重复表头且不超 6000 字符",
          bool(ledger_chunks) and all("装备编号 | 型号 | 所属单位 | 状态 | 累计运行小时"
                                      in str(row.get("content") or "") for row in ledger_chunks)
          and all(len(str(row.get("content") or "")) <= 6000 for row in ledger_chunks),
          "；".join(f"{len(str(row.get('content') or ''))}字" for row in ledger_chunks[:4]))
    check("XLSX 两张表不串片（caption 与内容一致）",
          bool(repair_chunks)
          and all("累计运行小时" not in str(row.get("content") or "") for row in repair_chunks)
          and all("年度检修" not in str(row.get("content") or "") for row in ledger_chunks),
          f"检修 {len(repair_chunks)} 片 / 台账 {len(ledger_chunks)} 片")
    xlsx_hit = client.post("/api/rf/retrieval", json={
        "question": "年度检修 下次到期日期", "dataset_ids": [xlsx_dataset_id],
        "page_size": 5}).json()
    check("XLSX 检索命中检修记录", bool(xlsx_hit.get("chunks")),
          f"命中 {xlsx_hit.get('total')} 条 / {xlsx_hit.get('elapsed')} ms")
    client.request("DELETE", "/api/rf/datasets", json={"ids": [xlsx_dataset_id]})
    check("清理 XLSX 自检库", not [item for item in client.get("/api/rf/datasets").json()["datasets"]
                                 if item["id"] == xlsx_dataset_id])

    # 清理
    client.delete(f"/api/anno/tasks/{anno['id']}")
    if clause_dataset_id:
        client.request("DELETE", "/api/rf/datasets", json={"ids": [clause_dataset_id]})
        check("清理条款切片自检库",
              not [item for item in client.get("/api/rf/datasets").json()["datasets"]
                   if item["id"] == clause_dataset_id])
    client.request("DELETE", "/api/rf/datasets", json={"ids": [dataset_id]})
    check("清理自检数据", not [item for item in client.get("/api/rf/datasets").json()["datasets"]
                            if item["id"] == dataset_id])
    if graph_status.get("backend") == "graph":
        left = client.get("/api/graph/entities", params={"dataset_id": dataset_id}).json()
        check("删库级联清理图库", len(left.get("entities") or []) == 0,
              f"残留 {len(left.get('entities') or [])} 个实体")

    print()
    print(f"产品自检：{PASSED} 项通过，" + ("全部通过" if not FAILS else ("失败：" + "、".join(FAILS))))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
