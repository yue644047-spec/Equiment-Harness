# -*- coding: utf-8 -*-
r"""漂移检查：防止文档/代码/线上工作流之间出现"说一套做一套"。

检查四件事（离线即可跑，不需要凭据）：
  1. 文档中引用的 DSL 文件名必须真实存在（历史上出现过 README/测试引用旧文件名导致整条自检跑不起来）；
  2. 禁止再引用 dsl/_v1-原始备份/ 里的旧文件名（只能显式写全路径）；
  3. 代码里 load_dsl("xxx.yml") / 直接打开 dsl/xxx.yml 的文件名必须存在；
  4. 模型接口本地化不变量（v2.0 二期）：配置模板逐键对齐、三类模型统一走 MODEL_*_BASE_URL、
     除模型端点外无公网出站目标（详见 tools/check_model_offline.py）；
  5. 业务库查询加固不变量（v2.0 五期）：语义层自洽、独立只读账号、行数上限与超时、越权必拒
     （详见 tools/test_bizquery.py）；
  6. 图片/视频资产契约不变量（v2.0 资产模块，ADR-D73）：契约字段两侧一致、每个字段都落得到列、
     对外视图不泄露源文件路径、不越"不做图像视频理解"的边界（详见 tools/test_assets.py）；
    7. 采集门禁不变量（v2.0 · ADR-D79）：体积上限与资产模块同口径、上传入口必须过门禁、
     落盘函数必须做目录内断言、白名单里每一类都有对应校验实现（详见 platform/product/intake.py）；
    8. 参数中心不变量（v2.0 · ADR-D80）：注册表键真被实现代码引用、默认值与改造前一致、
     只读项必须写明原因、变更记录只增不改、四个接口都要鉴权（详见 platform/product/params.py）。

可选（--online）：比对线上 Dify 草稿与本地 DSL 的 code / prompt_template 是否一致，
用于确认"改了本地 DSL 但忘了发布"。需要 E:\llm-stack\setup\dify_bootstrap.py 可用。

用法：
    python tools/check_drift.py            # 离线检查
    python tools/check_drift.py --online   # 追加线上一致性检查（需要 Dify 控制台可用）
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DSL_DIR = ROOT / "dsl"
BACKUP = "_v1-原始备份"

#: 形如 dsl/xxx.yml 或 dsl\xxx.yml 的引用
DSL_REF_RE = re.compile(r"dsl[\\/]([^\\/\s\`\"')]+\.ya?ml)")
#: 代码里 load_dsl("xxx.yml") / "dsl" / "xxx.yml"
LOAD_DSL_RE = re.compile(r"load_dsl\(\s*[\"']([^\"']+\.ya?ml)[\"']\s*\)")

failures: list[str] = []
checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if ok:
        print(f"  [OK]   {name}")
    else:
        print(f"  [FAIL] {name}  {detail}")
        failures.append(name)


def imports_of(src: str) -> set[str]:
    """抽出顶层 import 的模块名（只看 import 行，不做语法分析）。"""
    names: set[str] = set()
    for line in src.splitlines():
        match = re.match(r"\s*(?:from\s+([A-Za-z_][\w.]*)\s+import|import\s+([A-Za-z_][\w.]*))", line)
        if match:
            names.add((match.group(1) or match.group(2)).split(".")[0])
    return names


#: 文档里的通配符/占位写法（dsl/*.yml、xxx.yml）不算引用
PLACEHOLDER_RE = re.compile(r"[*?]|^x+\.ya?ml$", re.I)


def _is_placeholder(name: str) -> bool:
    return bool(PLACEHOLDER_RE.search(name))


def real_dsl_names() -> set[str]:
    return {p.name for p in DSL_DIR.glob("*.y*ml")}


def backup_dsl_names() -> set[str]:
    backup = DSL_DIR / BACKUP
    if not backup.exists():
        return set()
    return {p.name for p in backup.glob("*.y*ml")}


def doc_files() -> list[Path]:
    files = [ROOT / "README.md", ROOT / "AGENTS.md"]
    files += sorted((ROOT / "docs").glob("*.md"))
    files += sorted((ROOT / "deploy").glob("*.md")) if (ROOT / "deploy").exists() else []
    return [f for f in files if f.exists()]


def code_files() -> list[Path]:
    files: list[Path] = []
    for sub in ("tools", "eval_service", "kb_bridge"):
        base = ROOT / sub
        if base.exists():
            files += [p for p in base.rglob("*.py") if "__pycache__" not in p.parts]
    return files


def check_doc_refs() -> None:
    print("\n=== 1. 文档中的 DSL 引用 ===")
    real, backup = real_dsl_names(), backup_dsl_names()
    for path in doc_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name in sorted(set(DSL_REF_RE.findall(text))):
            rel = path.relative_to(ROOT)
            if name in real or _is_placeholder(name):
                continue
            if name in backup:
                check(f"{rel} 不得引用旧版 DSL（{name} 已归档到 {BACKUP}/）", False,
                      "请改用当前文件名")
            else:
                check(f"{rel} 引用的 {name} 不存在", False, f"现有：{sorted(real)}")


def check_code_refs() -> None:
    print("\n=== 2. 代码中的 DSL 文件名 ===")
    real = real_dsl_names()
    for path in code_files():
        if path.name == Path(__file__).name:  # 跳过本文件里的示例字符串
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name in sorted(set(LOAD_DSL_RE.findall(text))):
            if _is_placeholder(name):
                continue
            check(f"{path.relative_to(ROOT)} 引用的 {name} 存在", name in real,
                  f"现有：{sorted(real)}")


def check_dsl_set() -> None:
    print("\n=== 3. DSL 文件集合 ===")
    real = real_dsl_names()
    expected = {
        "01-多模态智能问答-Chatflow.yml",
        "02-满意度评价-Workflow.yml",
        "03-多模态语料标注-Workflow.yml",
    }
    check("当前 DSL 集合与基线一致", real == expected,
          f"实际={sorted(real)} 期望={sorted(expected)}")


def check_model_offline_config() -> None:
    """v2.0 二期：模型接口本地化（三类模型统一走 MODEL_*_BASE_URL + 出站白名单）。

    实现在同目录的 `check_model_offline.py`（纯标准库，可被外部独立调用），
    这里只做门禁复核三条不变量：配置模板逐键对齐、三角色就位且模型调用只有一个出口、
    除模型端点外没有公网出站目标。运行期的切换与断网实测在 `--switch`（需 httpx）。
    """
    print("\n=== 4. 模型接口本地化（v2.0 二期，docs/19 §4）===")
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        from check_model_offline import egress_audit, env_alignment, role_gaps  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("二期自检工具可导入", False, f"{type(exc).__name__}: {exc}")
        return

    aligned, detail = env_alignment()
    check(f"配置模板与 equipment.env 逐键对齐（{detail['count']} 键）", aligned, detail["message"])

    gaps = role_gaps()
    check("三类模型统一走 MODEL_*_BASE_URL（唯一出口 ModelGateway）", not gaps, "；".join(gaps))

    _hosts, rows, _exempt, violations = egress_audit()
    check("出站白名单：除模型端点外无公网目标", not violations,
          "；".join(f"{row[1]} → {row[2]}" for row in violations[:4]) if violations
          else f"共 {len(rows)} 个出站目标，均为模型端点或本机回环")


def check_biz_query() -> None:
    """v2.0 五期：业务库查询加固（docs/19 §4 五期）。

    行为级自检在 `tools/test_bizquery.py`（72 项，含样例逐条可跑、越权逐条被拒、只读账号实测写不进去）；
    门禁里只守**改了会静默失效**的四条不变量，全部离线、只读（审计写内存，不碰产品库）：
      1. 语义层自洽——白名单 ⊆ 注解表，注解表都有字段与业务含义；
      2. 业务库必须是**独立只读账号**（MySQL 场景账号名合规且与 DSN 一致；SQLite 走 mode=ro）；
      3. 行数上限与执行超时是正整数且在合理区间（被改成 0 或超大就等于没设）；
      4. 最小行为门禁——典型样例放行、写操作 / 多语句 / 白名单外 / 角色越界一律拒绝。
    """
    print("\n=== 5. 业务库查询加固（v2.0 五期，docs/19 §4）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import bizquery  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("五期模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    # --- 1 语义层自洽
    read_env = _env_map()
    try:
        schema = bizquery.load_schema(read_env.get("BIZ_SCHEMA_PATH") or None)
    except Exception as exc:  # noqa: BLE001
        check("Schema 语义层可加载", False, f"{type(exc).__name__}: {exc}")
        return
    check("Schema 语义层可加载", bool(schema.whitelist and schema.tables),
          f"白名单 {len(schema.whitelist)} 张 / 注解表 {len(schema.tables)} 张")
    unannotated = [t for t in schema.whitelist if not schema.columns_of(t)]
    check("白名单里的每张表都有字段级语义注解", not unannotated, f"缺注解：{unannotated}")
    naked = [f"{t}.{c}" for t in schema.tables for c, meta in schema.columns_of(t).items()
             if not (meta or {}).get("semantics")]
    check("每个字段都写了业务含义（模型靠它选字段）", not naked, f"缺语义：{naked[:6]}")
    check(f"典型问题样例已备（{len(schema.samples)} 条，兼作少样本示例与自检夹具）",
          len(schema.samples) >= 5, f"仅 {len(schema.samples)} 条")

    # --- 2 独立只读账号
    dsn = read_env.get("BIZ_DB_DSN") or bizquery.DEFAULT_DSN
    readonly_user = str(read_env.get("BIZ_DB_READONLY_USER") or "").strip()
    forbidden = {"root", "admin", "administrator", "sa", "dba", "mysql"}
    check("已显式登记独立只读账号名", bool(readonly_user), "BIZ_DB_READONLY_USER 为空")
    check("登记的只读账号不是高权限账号", readonly_user.lower() not in forbidden,
          f"{readonly_user} 属高权限账号名")
    try:
        info = bizquery.parse_dsn(dsn)
    except Exception as exc:  # noqa: BLE001
        check("业务库连接串可解析", False, f"{type(exc).__name__}: {exc}")
        return
    if info["kind"] == "mysql":
        check("MySQL 场景：连接串账号与登记的只读账号一致",
              str(info.get("user") or "") == readonly_user,
              f"DSN 账号 {info.get('user')} ≠ 登记 {readonly_user}")
        check("MySQL 场景：连接串账号本身不是高权限账号",
              str(info.get("user") or "").lower() not in forbidden, str(info.get("user")))
    else:
        import inspect  # noqa: PLC0415
        source = inspect.getsource(bizquery.execute)
        check("SQLite 场景：连接层以 mode=ro + PRAGMA query_only 打开",
              "mode=ro" in source and "query_only=ON" in source,
              "execute() 里没有同时用 mode=ro 与 PRAGMA query_only")
        print(f"  业务库连接串：{dsn}（文件级只读；账号由只读 URI 代替）")

    # --- 3 资源层边界
    for key, low, high in (("BIZ_QUERY_MAX_ROWS", 1, 10000), ("BIZ_QUERY_TIMEOUT_MS", 100, 600000)):
        raw = str(read_env.get(key) or "").strip()
        try:
            value = int(raw)
        except ValueError:
            check(f"{key} 是正整数", False, f"实际值：{raw!r}")
            continue
        check(f"{key} 在合理区间 [{low}, {high}]", low <= value <= high, f"实际值：{value}")

    # --- 4 最小行为门禁（不执行数据库，只跑校验层；审计写内存）
    logs: list[dict] = []
    sample_bad = [s["question"] for s in schema.samples
                  if not bizquery.validate(s["sql"], "admin", schema)["ok"]]
    check(f"典型样例全部通过四道校验（{len(schema.samples)} 条）", not sample_bad,
          f"被误拦：{sample_bad}")

    must_reject = [
        ("写操作 DROP", "DROP TABLE equipment", "admin", "syntax"),
        ("写操作 DELETE", "DELETE FROM service_history WHERE id = 1", "admin", "syntax"),
        ("多语句", "SELECT equipment_no FROM equipment; DROP TABLE equipment", "admin", "syntax"),
        ("通配符取列", "SELECT * FROM equipment", "admin", "readonly"),
        ("白名单外", "SELECT equipment_no FROM _readme", "admin", "whitelist"),
        ("角色越界", "SELECT operator FROM service_history", "user", "permission"),
    ]
    missed = []
    for label, sql, role, stage in must_reject:
        verdict = bizquery.validate(sql, role, schema)
        if verdict["ok"] or verdict["stage"] != stage:
            missed.append(f"{label}({verdict['stage']}/{verdict['code']})")
        bizquery.run(label, role=role, sql=sql, schema=schema, dsn=dsn, sink=logs.append)
    check("越权 / 写操作 / 多语句 / 跨表越界一律被拒（且拦在预期防线）", not missed,
          "；".join(missed))
    check("每次拒绝都留了审计（含被哪道防线拦下）",
          len(logs) == len(must_reject) and all(not item["ok"] and item["stage"] and item["code"]
                                                for item in logs),
          f"审计 {len(logs)} 条 / 用例 {len(must_reject)} 条")


def check_assets() -> None:
    """v2.0 资产模块（ADR-D73 / docs/16 §2-12）：守四条"改了会静默失效"的不变量。

    行为级自检在 `tools/test_assets.py`（38 项，含真文件落盘、缩略图、幂等、密级、清理）；
    门禁里只守契约与边界，全部离线、只读、不建库：
      1. 契约字段两侧一致——`assets.ASSET_FIELDS` 必须与 `eval_service.asset_index.Asset` 逐字对齐，
         否则"文档说 17 个字段、代码只存 15 个"这类漂移会一直没人发现；
      2. 每个契约字段都能落到 `assets` 表的真实列（拼错列名时 INSERT 直接抛，但读路径会静默给空）；
      3. 映射方向正确——`ROW_TO_ASSET` 是「契约字段 → 列名」，写反了 id 会静默变空串（真的踩过）；
      4. 边界不越——图片/视频后缀不相交、缩略图只对图片（不抽帧）、对外视图不含绝对路径、
         源码里不出现 OCR/视频理解类依赖。
    """
    print("\n=== 6. 图片/视频资产契约（ADR-D73，docs/16 §2-12）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import assets as assetlib  # noqa: PLC0415
        from product import secret  # noqa: PLC0415
        from eval_service.asset_index import Asset as EvalAsset  # noqa: PLC0415
        from eval_service.asset_index import IMAGE_SUFFIXES, THUMB_SUFFIXES, VIDEO_SUFFIXES  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("资产模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    # --- 1 契约字段两侧一致（顺序也一致：两次顺序不同往往意味着有人手工抄了一份）
    contract = list(getattr(EvalAsset, "__dataclass_fields__", {}) or {})
    check(f"契约字段两侧一致（{len(assetlib.ASSET_FIELDS)} 个，来源 eval_service.asset_index.Asset）",
          list(assetlib.ASSET_FIELDS) == contract,
          f"资产模块多出 {sorted(set(assetlib.ASSET_FIELDS) - set(contract))} / "
          f"缺少 {sorted(set(contract) - set(assetlib.ASSET_FIELDS))}")

    # --- 2 字段都能落到真实列（直接读 DDL 文本，不建库）
    source = (ROOT / "platform" / "product" / "store.py").read_text(encoding="utf-8")
    block = re.search(r"CREATE TABLE IF NOT EXISTS assets\s*\((.*?)\);", source, re.S)
    if not block:
        check("产品库有 assets 建表语句", False, "store.py 里找不到 CREATE TABLE IF NOT EXISTS assets")
        return
    columns = {part.strip().split()[0] for part in block.group(1).replace("\n", " ").split(",")
               if part.strip()}
    missing = [name for name in assetlib.ASSET_FIELDS
               if assetlib.ROW_TO_ASSET.get(name, name) not in columns]
    check(f"契约字段全部有落库列（{len(columns)} 列）", not missing, f"缺列：{missing}")

    # --- 3 映射方向（写反了 row_to_asset 会静默产出空 id）
    sample = {column: f"v-{column}" for column in columns}
    sample["id"], sample["stored_path"] = "as-selfcheck", "/tmp/selfcheck.png"
    sample["size"], sample["tags"] = 12, '["标签A"]'
    restored = assetlib.row_to_asset(sample)
    check("行 → 契约对象 的映射方向正确（主键与路径改过名）",
          restored.asset_id == "as-selfcheck" and restored.path == "/tmp/selfcheck.png"
          and restored.tags == ["标签A"] and restored.size == 12,
          f"asset_id={restored.asset_id!r} path={restored.path!r} tags={restored.tags!r}")
    back = assetlib.asset_to_row(restored)
    check("契约对象 → 行 可往返（唯一映射点自洽）",
          back["id"] == restored.asset_id and back["stored_path"] == restored.path
          and json.loads(back["tags"]) == restored.tags,
          f"{ {k: back[k] for k in ('id', 'stored_path', 'tags')} }")

    # --- 4 边界：模态不相交、缩略图只对图片、不外泄路径、不引入理解类依赖
    check("图片与视频后缀不相交（同一个后缀不会被判成两种模态）",
          not (set(IMAGE_SUFFIXES) & set(VIDEO_SUFFIXES)),
          str(sorted(set(IMAGE_SUFFIXES) & set(VIDEO_SUFFIXES))))
    check("缩略图只对图片生成（视频不抽帧，守 docs/11 §3.4.1 边界）",
          set(THUMB_SUFFIXES) <= set(IMAGE_SUFFIXES),
          f"混入视频后缀：{sorted(set(THUMB_SUFFIXES) - set(IMAGE_SUFFIXES))}")
    view = assetlib.public_view(restored)
    attachment = assetlib.attachment_view(restored)
    check("对外视图不含源文件路径（只有 has_file 与缩略图地址）",
          "path" not in view and "stored_path" not in view
          and "path" not in attachment and "stored_path" not in attachment,
          f"多余键：{sorted(set(view) & {'path', 'stored_path'})}")
    check("答复附件只给定位锚点 + 预览地址（不在正文解释内容）",
          not ({"path", "stored_path", "thumb", "content", "ocr"} & set(attachment))
          and {"doc_no", "section", "figure_no", "page"} <= set(attachment),
          f"字段：{sorted(attachment)}")
    forbidden = ("pytesseract", "easyocr", "paddleocr", "import cv2", "from PIL", "import PIL",
                 "ffmpeg", "moviepy", "whisper", "decord", "torchvision")
    hit = [word for word in forbidden if word in source_of(assetlib)]
    check("资产模块不引入 OCR / 抽帧 / 视频理解依赖", not hit, f"命中：{hit}")

    # --- 5 密级默认值落在四档之内（写错一个字整批资产就都变成不可见/全可见）
    check("资产默认密级是四档之一",
          assetlib.Asset.__dataclass_fields__["security"].default in secret.LEVELS,
          f"默认值 {assetlib.Asset.__dataclass_fields__['security'].default!r}")
    declared = re.search(r"security VARCHAR\(\d+\) DEFAULT '([^']*)'", block.group(1))
    check("建表语句的密级默认值与契约一致",
          bool(declared) and declared.group(1) == assetlib.Asset.__dataclass_fields__["security"].default,
          f"DDL 默认 {declared.group(1) if declared else '缺失'!r}")


def source_of(module) -> str:
    """读模块源文件文本（用于"源码里不许出现某类依赖"的静态断言）。"""
    try:
        path = Path(module.__file__)
    except (AttributeError, TypeError):  # pragma: no cover - 模块没有源文件
        return ""
    return path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""


def _env_map() -> dict[str, str]:
    out: dict[str, str] = {}
    env_file = ROOT / "platform" / "config" / "equipment.env"
    if not env_file.exists():
        return out
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip()
    return out


def check_online() -> None:
    print("\n=== 5. 线上草稿 vs 本地 DSL（--online）===")
    sys.path.insert(0, r"E:\llm-stack\setup")
    try:
        import yaml  # noqa: PLC0415
        from dify_bootstrap import Console  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("线上检查依赖可用", False, f"{type(exc).__name__}: {exc}")
        return

    targets = [
        ("02-满意度评价-Workflow.yml", "满意度评价"),
        ("03-多模态语料标注-Workflow.yml", "语料标注"),
    ]
    console = Console()
    if not console.login():
        check("控制台登录", False, "登录失败，跳过线上一致性检查")
        return
    apps = console.get("/console/api/apps", params={"page": 1, "limit": 50}).json().get("data") or []
    for filename, keyword in targets:
        app = next((a for a in apps if keyword in str(a.get("name"))), None)
        if not app:
            check(f"{filename} 对应的线上应用存在", False, f"未找到含「{keyword}」的应用")
            continue
        local = yaml.safe_load((DSL_DIR / filename).read_text(encoding="utf-8"))
        local_nodes = {n["id"]: (n.get("data") or {})
                       for n in local["workflow"]["graph"]["nodes"]}
        draft = console.get(f"/console/api/apps/{app['id']}/workflows/draft").json()
        gaps = []
        for node in (draft.get("graph") or {}).get("nodes") or []:
            node_id = node.get("id")
            here, there = local_nodes.get(node_id), (node.get("data") or {})
            if not here:
                continue
            for field in ("code", "prompt_template", "variables", "outputs"):
                if field in here and here[field] != there.get(field):
                    gaps.append(f"{node_id}.{field}")
        check(f"{filename} 线上草稿与本地一致", not gaps, f"有差异：{gaps[:6]}")


def _function_body(source: str, name: str) -> str:
    """截出某个顶层函数的函数体（到下一个顶格 def 为止）。门禁只做文本级断言，不引 AST 也能守。"""
    match = re.search(rf"^(?:async )?def {name}\(", source, re.M)
    if not match:
        return ""
    tail = source[match.end():]
    end = re.search(r"^(?:async )?def ", tail, re.M)
    return tail[: end.start()] if end else tail


def check_intake() -> None:
    """采集门禁（ADR-D79 / docs/16 §2-13）：守四条「改了会静默失效」的不变量。

    行为级断言在产品自检里（空文件 / 非法后缀 / 改名 docx / 坏 zip / 非 UTF-8 / 路径穿越）；
    门禁只守结构与口径，全部离线、只读：
      1. 体积上限与资产模块同口径（两条口径写成两个常量，最容易一边改一边忘）；
      2. 所有上传入口都过门禁——`kb_upload` 里必须调 `inspect_upload`，`rf_document_upload` 必须转调 `kb_upload`
         （将来新增第三个上传入口而忘了接门禁，会在这里红）；
      3. 落盘必须再判一次「仍在数据目录内」（文件名清洗是第一道，不能是唯一一道）；
      4. 白名单里每一类都要有校验实现——否则新加的后缀会掉进 else 分支被当纯文本判。
    """
    print("\n=== 7. 采集门禁（ADR-D79，docs/16 §2-13）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import assets as assetlib  # noqa: PLC0415
        from product import ingest  # noqa: PLC0415
        from product import intake  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("采集门禁模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    check("采集门禁：体积上限与资产模块同口径（ADR-D73/D79）",
          intake.MAX_BYTES == assetlib.MAX_ASSET_BYTES,
          f"intake={intake.MAX_BYTES} / assets={assetlib.MAX_ASSET_BYTES}")

    # 直接读源文件：import product.server 会起应用（建库、拉图库、起调度），门禁必须保持只读轻量
    server_src = (ROOT / "platform" / "product" / "server.py").read_text(encoding="utf-8", errors="ignore")
    kb_body = _function_body(server_src, "kb_upload")
    rf_body = _function_body(server_src, "rf_document_upload")
    check("采集门禁：知识库上传入口过门禁", "inspect_upload" in kb_body, "kb_upload 里没有 inspect_upload")
    check("采集门禁：另一处上传入口转调同一实现（不另写一套）",
          "kb_upload(" in rf_body, "rf_document_upload 没有复用 kb_upload")

    ingest_src = (ROOT / "platform" / "product" / "ingest.py").read_text(encoding="utf-8", errors="ignore")
    save_body = _function_body(ingest_src, "save_upload")
    check("采集门禁：落盘再做一次目录内断言（防路径穿越）",
          "resolve()" in save_body and "raise ValueError" in save_body,
          "save_upload 缺少目录内断言")

    kinds = set(intake.KIND_OF.values())
    known = {"pdf", "zip-word", "zip-excel", "ole", "text"}
    unknown = sorted(kinds - known)
    check("采集门禁：白名单每一类都有校验实现", not unknown,
          f"这些类型没有校验分支，会掉进纯文本判定：{unknown}")
    zip_suffixes = {suffix for suffix, kind in intake.KIND_OF.items() if kind.startswith("zip-")}
    check("采集门禁：docx/xlsx 都要求包内路径（只认魔数分不开这两种）",
          zip_suffixes == set(intake.ZIP_REQUIRED), f"{sorted(zip_suffixes)} vs {sorted(intake.ZIP_REQUIRED)}")


def check_params() -> None:
    """参数中心（ADR-D80 / docs/16 §2-14）：守五条「写一半就静默失效」的不变量。

    行为级断言在产品自检里（改值生效 / 越界 400 / 只读 409 / 未知 404 / 回滚再记一条 / 业务用户 403）；
    门禁只守结构与口径，全部离线、只读：
      1. 五组 17 项、键不重复、生效方式只有三档——注册表本身别退化成随手加的字典；
      2. 每个可编辑项的默认值必须过自己的校验（min/max 写反、enum 默认值不在选项里，界面一开就报错）；
      3. 注册表里的键必须真被实现代码引用——否则界面上有个开关，改了什么都不发生（假开关）;
      4. 默认值不能落库（只存覆盖项），否则升级改默认值对旧库永远不生效；
      5. 变更记录只增不改 + 四个接口都鉴权——历史被覆盖或接口裸奔，都是事后查不出来的那种事故。
    """
    print("\n=== 8. 参数中心（ADR-D80，docs/16 §2-14）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import params  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("参数中心模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    def default_of(key: str):
        spec = params.item(key) or {}
        return spec.get("default")

    rows = params.items()
    keys = [row["key"] for row in rows]
    check("参数中心：五组 17 项、键不重复",
          len(params.GROUPS) == 5 and len(keys) == 17 and len(set(keys)) == 17,
          f"{len(params.GROUPS)} 组 / {len(keys)} 项（去重 {len(set(keys))}）")

    bad_effect = [row["key"] for row in rows if row.get("effect") not in params.EFFECTS]
    missing_reason = [row["key"] for row in rows if not row.get("editable") and not row.get("reason")]
    check("参数中心：生效方式只有三档、只读项都写明原因（不做假开关）",
          not bad_effect and not missing_reason,
          f"生效方式异常 {bad_effect} / 缺原因 {missing_reason}")

    bad_default = []
    for row in rows:
        if not row.get("editable"):
            continue
        ok, _, error = params.validate(row["key"], row.get("default"))
        if not ok:
            bad_default.append(f"{row['key']}（{error}）")
    check("参数中心：可编辑项的默认值都过自己的校验", not bad_default, "、".join(bad_default))

    product_dir = ROOT / "platform" / "product"
    server_src = (product_dir / "server.py").read_text(encoding="utf-8", errors="ignore")
    ingest_src = (product_dir / "ingest.py").read_text(encoding="utf-8", errors="ignore")
    params_src = (product_dir / "params.py").read_text(encoding="utf-8", errors="ignore")
    embedder_src = (product_dir / "embedder.py").read_text(encoding="utf-8", errors="ignore")
    retriever_src = (product_dir / "retriever.py").read_text(encoding="utf-8", errors="ignore")
    store_src = (product_dir / "store.py").read_text(encoding="utf-8", errors="ignore")

    retrieve_sig = retriever_src[retriever_src.find("def retrieve("):][:420]
    check("参数中心：检索四项的默认值与 retrieve() 签名一致",
          all(token in retrieve_sig for token in ("top_k: int = 10", "threshold: float = 0.2",
                                                  "vector_weight: float = 0.3"))
          and default_of("retrieval.top_k") == 10 and default_of("retrieval.threshold") == 0.2
          and default_of("retrieval.vector_weight") == 0.3,
          f"注册表 top_k={default_of('retrieval.top_k')} 阈值={default_of('retrieval.threshold')} "
          f"权重={default_of('retrieval.vector_weight')}")
    check("参数中心：切片长度真接进解析注入（ingest 读该键，且默认 512 与现状一致）",
          "chunk.token_num" in ingest_src and "chunk_token_num" in ingest_src
          and default_of("chunk.token_num") == 512,
          f"注册表默认 {default_of('chunk.token_num')}")
    check("参数中心：检索四项与业务库行数上限都在请求路径上被读（不是只存不用）",
          all(key in server_src for key in ("retrieval.top_k", "retrieval.threshold",
                                            "retrieval.vector_weight", "retrieval.rerank",
                                            "resources.biz_max_rows")),
          "server.py 里找不到这些键的引用")
    apply_body = _function_body(params_src, "apply_runtime")
    idx = embedder_src.find("def configure_limits")
    limits_sig = embedder_src[idx: idx + 500] if idx >= 0 else ""
    check("参数中心：生成 / 超时 / 并发四项推给网关（apply_runtime → configure_limits）",
          all(key in apply_body for key in ("generation.temperature", "generation.max_tokens",
                                            "resources.model_timeout_s", "resources.model_concurrency"))
          and all(token in limits_sig for token in ("temperature", "max_tokens", "timeout_s", "concurrency")),
          "apply_runtime 或 configure_limits 少了一环")

    check("参数中心：默认值不落库（只存覆盖项，升级改默认值才对旧库生效）",
          not re.search(r"def\s+\w*(seed|bootstrap|ensure_defaults|fill_defaults)\w*", params_src)
          and params_src.count("store.set_param_value") == 2,
          f"set_param_value 调用 {params_src.count('store.set_param_value')} 处（应为 change/rollback 各一）")
    check("参数中心：变更记录只增不改（store 里没有改/删 param_changes 的语句）",
          not re.search(r"(UPDATE\s+param_changes|DELETE\s+FROM\s+param_changes)", store_src, re.I),
          "store.py 出现了改或删变更记录的语句")

    check("参数中心：查看接口限管理员/审核员、修改与回滚限系统管理员（走依赖，清单才能判档）",
          "current_admin" in _function_body(server_src, "params_list")
          and "current_admin" in _function_body(server_src, "params_changes")
          and "current_superadmin" in _function_body(server_src, "params_update")
          and "current_superadmin" in _function_body(server_src, "params_rollback")
          and "_require_param_admin" not in server_src,
          "四个接口里有一个没挂鉴权依赖（或还留着内联判等，接口清单看不见）")

    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("参数中心：契约章节与 ADR-D80 已登记在 docs/16",
          "参数中心契约" in doc16 and "D80" in doc16, "docs/16 缺 §2-14 或 D80 行")


def check_interfaces() -> None:
    """接口管理（ADR-D81 / docs/16 §2-15）：守五条「写了会骗人」的不变量。

    行为级断言在产品自检里（清单对齐 app.routes / 无 unregistered / 六项真打通 /
    六码分档 / 核验不改配置 / 审核员能看能核不能改）。
    门禁只守结构与口径，**不 import server**（会开库连图），全部离线、只读：
      1. 每条 `/api/*` 路由都挂得出鉴权档——除白名单（登录 / 退出）外，签名里必须有 `Depends(`；
         裸奔路由在这里红，不靠人记得（「先登记后实施」由机器守）；
      2. 每个 `/api/*` 前缀都归得到模块——新增一组路由忘了登记模块，清单里会变成「其它」；
      3. 清单从 `app.routes` 枚举，不是第二份手写清单；
      4. 核验真的发请求（`probe_models` 里必须有 chat / embed / rerank 调用），不是只看配置；
      5. `/api/health` 里对话与嵌入标 `probe=config` 且文案写「已配置（未实测）」，
         「就绪」只留给真打的重排——「配置了」不许说成「就绪」。
    """
    print("\n=== 9. 接口管理（ADR-D81，docs/16 §2-15）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import interfaces  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("接口管理模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    product_dir = ROOT / "platform" / "product"
    server_src = (product_dir / "server.py").read_text(encoding="utf-8", errors="ignore")
    interfaces_src = (product_dir / "interfaces.py").read_text(encoding="utf-8", errors="ignore")

    routes = [(method.upper(), path, sig) for method, path, sig in re.findall(
        r'@app\.(get|post|patch|put|delete)\("([^"]+)"\)\s*(?:async\s+)?def\s+\w+\((.*?)\)\s*(?:->[^:]*)?:',
        server_src, re.S)]
    bare = [f"{method} {path}" for method, path, sig in routes
            if "Depends(" not in sig and (method, path) not in interfaces.PUBLIC_ROUTES]
    check("接口管理：除白名单外每条 /api 路由都挂得出鉴权档（裸奔即红）",
          not bare, "、".join(bare[:6]) or f"{len(routes)} 条路由全部有鉴权依赖")
    extra_public = [f"{method} {path}" for method, path, sig in routes
                    if "Depends(" in sig and (method, path) in interfaces.PUBLIC_ROUTES]
    check("接口管理：白名单只剩登录与退出（别把有鉴权的接口塞进白名单）",
          not extra_public and interfaces.PUBLIC_ROUTES == {("POST", "/api/auth/login"),
                                                           ("POST", "/api/auth/logout")},
          "、".join(extra_public) or f"{sorted(interfaces.PUBLIC_ROUTES)}")

    unclassified = sorted({path for _method, path, _sig in routes
                           if interfaces.module_of(path)[0] == "other"})
    check("接口管理：每个 /api 前缀都归得到模块（新路由不许落进「其它」）",
          not unclassified, "、".join(unclassified[:8]) or f"{len(interfaces.MODULES)} 个模块全覆盖")

    inventory_body = _function_body(interfaces_src, "portal_inventory")
    check("接口管理：清单从 app.routes 枚举（不维护第二份手写清单）",
          'getattr(app, "routes"' in inventory_body or "app.routes" in inventory_body,
          "portal_inventory 没有遍历 app.routes")
    probe_body = _function_body(interfaces_src, "probe_models")
    check("接口管理：核验真发请求（对话 / 嵌入 / 重排三处都打）",
          all(token in probe_body for token in ("gateway.chat(", "gateway.embed(", "gateway.rerank(")),
          "probe_models 里有角色没真打")

    health_body = _function_body(server_src, "health")
    # 只数「真正拼进 status 文案」的那一处就绪（重排），注释与文档字符串里提到这个词不算
    check("接口管理：health 把「配置」与「实测」分开标，配置项不写就绪",
          health_body.count('kind="config"') == 2
          and health_body.count("已配置（未实测）") == 2
          and health_body.count("} 就绪") == 1 and 'probe": "live"' in health_body.replace("'", '"'),
          f"config 标注 {health_body.count('kind=\"config\"')} 处 / 就绪文案 {health_body.count('} 就绪')} 处")

    body = interfaces.error_body(403, "示例说明")
    gate_body = _function_body(server_src, "gate_business_user")
    check("接口管理：错误体统一 code/message/detail/status 且保留 detail（中间件也不例外）",
          set(body) == {"code", "message", "detail", "status"} and body["detail"] == "示例说明"
          and body["code"] == "forbidden" and all(label in interfaces.ERROR_STATUS
                                                  for label in interfaces.ERROR_LABELS)
          and interfaces.ERROR_STATUS["param_missing"] == 400
          and interfaces.ERROR_STATUS["param_invalid"] == 400
          and "interfaces.error_body" in gate_body,
          f"{sorted(body)} / {interfaces.ERROR_STATUS}")

    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("接口管理：契约章节与 ADR-D81 已登记在 docs/16",
          "接口管理契约" in doc16 and "D81" in doc16, "docs/16 缺 §2-15 或 D81 行")


def check_audit() -> None:
    """操作审计（ADR-D82 / docs/16 §2-16）：守「留痕不许能少、不许能改、不许静默删」这组不变量。

    行为级断言在产品自检里（写操作自动留痕 / 路径模板归一 / 七要素 / 四条件检索 / CSV 导出 /
    导出本身留痕 / 权限 / 清理留记录）。门禁只守结构，**不 import server**（会开库连图）：
      1. 记录挂中间件且处在最外层——业务用户闸门直接挡下的 403 也要留痕（那是安全信号）；
      2. 动作标识取路径模板，不手写动作清单（与 §2-15 同一理由：手写一定漂移）；
      3. 默认记、不是默认放：写方法一律记，`GET` 只放行敏感导出的白名单；
      4. 审计表只增不改——`UPDATE audit_logs` 一条都不许有；
      5. 删除只有一个入口（`prune_audit`），且它自己必须写一条记录——「留痕」不能只是个摆设；
      6. 标签表的每个动作都得还在路由表里（路由改名后标签不许变孤儿）。
    """
    print("\n=== 10. 操作审计（ADR-D82，docs/16 §2-16）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import audit  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("操作审计模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    product_dir = ROOT / "platform" / "product"
    server_src = (product_dir / "server.py").read_text(encoding="utf-8", errors="ignore")
    store_src = (product_dir / "store.py").read_text(encoding="utf-8", errors="ignore")

    middleware_ok = '@app.middleware("http")' in server_src and "async def write_audit" in server_src
    outside = (middleware_ok and "async def gate_business_user" in server_src
               and server_src.index("async def write_audit") > server_src.index("async def gate_business_user"))
    check("操作审计：记录挂中间件且在最外层（闸门挡下的 403 也要留痕）",
          middleware_ok and outside and "audit.is_audited(" in _function_body(server_src, "write_audit"),
          "write_audit 必须注册在 gate_business_user 之后（后注册=更外层）")

    writer = _function_body(server_src, "_write_audit_row")
    check("操作审计：动作标识取路径模板，不手写动作清单（新接口自动有标识）",
          "audit.template_of(" in writer and "app.routes" in writer
          and not re.search(r'"/api/[a-z]', writer),
          "写死路径字面量就等于第二份清单")

    check("操作审计：默认记而不是默认放（写方法一律记，GET 只放行敏感导出）",
          audit.WRITE_METHODS == ("POST", "PUT", "PATCH", "DELETE")
          and audit.is_audited("POST", "/api/还没写的接口") and audit.is_audited("DELETE", "/api/x/1")
          and not audit.is_audited("GET", "/api/kb/datasets")
          and audit.is_audited("GET", "/api/audit/export")
          and set(audit.SKIP_ACTIONS) == {"POST /api/auth/login", "POST /api/auth/logout",
                                          "POST /api/audit/prune", "POST /api/audit/archives"},
          f"不记：{audit.SKIP_ACTIONS}")

    check("操作审计：四档结果（401/403 单列 denied——那是安全信号，不是「失败」）",
          audit.RESULTS == ("ok", "denied", "failed", "error")
          and [audit.result_of(code) for code in (200, 204, 401, 403, 400, 404, 500, 0)]
          == ["ok", "ok", "denied", "denied", "failed", "failed", "error", "error"],
          "；".join(f"{code}→{audit.result_of(code)}" for code in (200, 403, 400, 500)))

    check("操作审计：保留期不少于 6 个月（配小了按 180 算，不悄悄放宽）",
          audit.MIN_RETENTION_DAYS >= 180 and audit.retention_days("30") == 180
          and audit.retention_days("") == 180 and audit.retention_days("365") == 365,
          f"下限 {audit.MIN_RETENTION_DAYS} 天 / 30→{audit.retention_days('30')}")

    env_text = (ROOT / "platform" / "config" / "equipment.env").read_text(encoding="utf-8", errors="ignore")
    secrets_path = ROOT / "platform" / "config" / "secrets.env"
    secrets_text = secrets_path.read_text(encoding="utf-8", errors="ignore") if secrets_path.is_file() else ""
    tpl_text = (ROOT / "platform" / "config" / "equipment.d3000.env.template").read_text(
        encoding="utf-8", errors="ignore")
    check("操作审计：保留期配置键两文件都登记（键对齐由第 4 节守）",
          "AUDIT_RETENTION_DAYS=180" in env_text and "AUDIT_RETENTION_DAYS=180" in tpl_text,
          "equipment.env / d3000 模板缺 AUDIT_RETENTION_DAYS")

    check("操作审计：审计表只增不改（没有 UPDATE audit_logs）",
          "UPDATE audit_logs" not in store_src
          and "CREATE TABLE IF NOT EXISTS audit_logs" in store_src
          and "DELETE FROM audit_logs" in store_src,
          "审计表被 UPDATE 过，痕迹就不可信了")

    # prune_audit 是 Store 的方法（缩进 4 空格），顶层函数提取器抓不到，这里单独截一段
    # 窗口按 D88 加前置校验后的长度放宽到 4200——截太短会把「必留记录」那段切掉，变成假红
    prune_at = store_src.find("def prune_audit(")
    prune_body = store_src[prune_at: prune_at + 4200] if prune_at >= 0 else ""
    check("操作审计：删除只有一个入口，且清理必留一条记录（不许静默删）",
          store_src.count("DELETE FROM audit_logs") == 1 and prune_at >= 0
          and "add_audit(" in prune_body and "deleted" in prune_body,
          f"DELETE audit_logs 出现 {store_src.count('DELETE FROM audit_logs')} 次")

    prune_route = _function_body(server_src, "audit_prune")
    check("操作审计：清理限系统管理员，且走 store.prune_audit（不自己写 DELETE）",
          "current_superadmin" in prune_route and "STORE.prune_audit(" in prune_route
          and "DELETE" not in prune_route,
          "清理接口必须 current_superadmin + STORE.prune_audit")

    columns = [key for key, _label in audit.EXPORT_COLUMNS]
    seven = {"at", "username", "role", "ip", "action", "target", "result"}
    check("操作审计：导出列序 = 报告七要素，且不含正文与密钥",
          seven <= set(columns)
          and not [key for key in columns if key in ("content", "body", "answer", "api_key", "secret")],
          "、".join(columns))

    # 路由已按域拆到 `api/*`（ADR-D92）：扫描范围必须跟着扩，只扫 server.py 会把
    # 搬走的路由当成「孤儿标签」——那是假红，不是路由丢了。
    route_texts = [server_src] + [
        p.read_text(encoding="utf-8", errors="ignore")
        for p in (ROOT / "platform" / "product" / "api").rglob("*.py")]
    routes = {f"{method.upper()} {path}"
              for text in route_texts
              for method, path in re.findall(
                  r'@(?:app|router)\.(get|post|patch|put|delete)\("([^"]+)"\)', text)}
    stale = sorted(set(audit.ACTION_LABELS) - routes)
    check("操作审计：动作中文标签都能对回真实路由（路由改名后标签不许变孤儿）",
          not stale, "、".join(stale[:6]) or f"{len(audit.ACTION_LABELS)} 个标签全部命中路由")
    check("操作审计：未登记的动作显示原路径（宁可难看，不可不实）",
          audit.action_label("POST /api/未来接口") == "POST /api/未来接口",
          audit.action_label("POST /api/未来接口"))

    check("操作审计：写审计失败不连累业务请求，但必须打日志（不许静默失败）",
          "except Exception" in writer and "stderr" in writer,
          "_write_audit_row 必须有 try/except 且把原因打到 stderr")

    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("操作审计：契约章节与 ADR-D82 已登记在 docs/16",
          "操作审计契约" in doc16 and "D82" in doc16, "docs/16 缺 §2-16 或 D82 行")


def check_backup() -> None:
    """备份与恢复（ADR-D83 / docs/16 §2-17）：守「备得全、验得真、演得安全」这组不变量。

    行为级断言在产品自检里（全量四类对象 / 校验值复算 / 篡改必红 / 增量继承与还原 /
    缺基线报错 / 轮转保护基线 / 台账五项 / 权限分档 / 非法参数）。门禁只守结构，**不 import server**：
      1. 四类对象与恢复优先序是常量，不是散在代码里的字符串（顺序即恢复顺序）；
      2. 向量索引必须标 `rebuildable` 且不备——「列出来是为了说清它不需要备」；
      3. 整体校验值包含抽样检索结果，否则「还原后检索一致」没有基线；
      4. 校验用**磁盘实算** sha256 复算，不是拿 manifest 记录值自证；
      5. 增量仍完整备关系库，且必须记 `base`，无基线还原要抛错；
      6. 轮转只打 `rotated` 标记，**永不 DELETE**，也不轮掉仍被增量引用的基线；
      7. 演练只还原到临时目录（`tempfile.mkdtemp`），绝不覆盖运行数据。
    """
    print("\n=== 11. 备份与恢复（ADR-D83，docs/16 §2-17）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import backup  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("备份模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    product_dir = ROOT / "platform" / "product"
    server_src = (product_dir / "server.py").read_text(encoding="utf-8", errors="ignore")
    store_src = (product_dir / "store.py").read_text(encoding="utf-8", errors="ignore")
    backup_src = (product_dir / "backup.py").read_text(encoding="utf-8", errors="ignore")

    order = [row["key"] for row in sorted(backup.OBJECTS, key=lambda item: item["order"])]
    check("备份：四类对象与恢复优先序是常量（配置→关系数据库→原始文件→向量索引）",
          order == ["config", "db", "files", "vector"]
          and {row["key"] for row in backup.OBJECTS} == {"config", "db", "files", "vector"},
          "→".join(order))

    vector = next(row for row in backup.OBJECTS if row["key"] == "vector")
    check("备份：向量索引标可重建且不备（列出来是为了说清它不需要备，不是假装备了）",
          vector["rebuildable"] is True
          and all(row["rebuildable"] is False for row in backup.OBJECTS if row["key"] != "vector")
          and 'objects["vector"] = {"files": [], "bytes": 0, "rebuildable": True' in backup_src,
          "config / db / files 均不可重建，vector 可重建")

    check("备份：抽样检索结果进整体校验值（否则「还原后一致」没有可比对的基线）",
          "sample" in backup.canonical({}, [{"question": "巡检", "hits": [], "cited": 0}])
          and '"inherited"' in backup.canonical({"files": {"inherited": {"a": "b"}}}, []),
          "canonical 必须同时含 sample 与 inherited")

    verifier = _function_body(backup_src, "verify_backup")
    check("备份：校验值用磁盘实算 sha256 复算（拿记录值自证等于没验）",
          "digest = sha256_file(target)" in verifier
          and "canonical(actual_objects" in verifier,
          "verify_backup 必须把重算结果喂给 canonical")

    creator = _function_body(backup_src, "create_backup")
    db_block = creator[creator.find("# ② 关系数据库"):] if "# ② 关系数据库" in creator else ""
    check("备份：增量仍完整备关系库（只备变化部分会让半份备份看起来像完整的）",
          db_block and "backup_sqlite(" in db_block
          and "kind" not in db_block.split("# ③")[0],
          "db 段的写入不受 kind 影响")

    restorer = _function_body(backup_src, "restore_to")
    check("备份：增量必须记 base，缺基线时明确报错（不给「看起来还原成功」的半份数据）",
          '"base"' in creator and "FileNotFoundError" in restorer
          and "missing_inherited" in restorer,
          "restore_to 缺基线必须抛错")

    keeper = _function_body(backup_src, "keep_plan")
    check("备份：轮转只打标记不删文件，且不轮掉仍被增量引用的基线",
          "pinned" in keeper and "rotated" in keeper
          and "DELETE" not in store_src.split("def backup_summary")[0].split("backup_records")[0]
          and store_src.count("DELETE FROM backup_records") == 0,
          "轮转=mark_rotated，台账永不物理删")

    check("备份：台账「没验过」与「验过但坏了」分得开（-1 / 0 / 1 三态）",
          "verify_ok INTEGER DEFAULT -1" in store_src
          and "drill_ok INTEGER DEFAULT -1" in store_src
          and "-1 if row[\"verify_ok\"] is None" in store_src,
          "verify_ok / drill_ok 默认 -1（未验过），0 失败，1 通过")

    overview = _function_body(server_src, "backup_overview")
    drill = _function_body(server_src, "backup_drill")
    check("备份：演练只还原到临时目录（tempfile），绝不覆盖运行数据",
          "tempfile.mkdtemp" in drill and "restore_to(" in drill
          and "shutil.rmtree(work" in drill
          and str(ROOT / "platform" / "data") not in drill,
          "演练目录必须来自 tempfile.mkdtemp 并在 finally 清理")

    manual = sorted(name for name, dep in (
        ("backup_create", "current_superadmin"), ("backup_verify", "current_superadmin"),
        ("backup_drill", "current_superadmin"), ("backup_overview", "current_admin"))
        if dep in _function_body(server_src, name))
    check("备份：发起/校验/演练仅系统管理员，查看台账审核员可用",
          manual == ["backup_create", "backup_drill", "backup_overview", "backup_verify"],
          "、".join(manual))

    columns = [key for key, _label in (
        ("created_at", "备份时间"), ("kind", "类型"), ("objects", "对象范围"),
        ("size_bytes", "体积"), ("checksum", "校验值"), ("path", "存放位置"))]
    # 台账列定义已随运行期配置搬到 `runtime.py`（ADR-D92）；同时守住「只定义一处」，
    # 防止搬完在 server.py 里又留一份副本（两份定义迟早会分叉）。
    runtime_src = (ROOT / "platform" / "product" / "runtime.py").read_text(
        encoding="utf-8", errors="ignore")
    check("备份：台账记录报告要求的五项（时间/对象范围/体积/校验值/存放位置）+ 类型",
          all(field in store_src for field in columns)
          and "BACKUP_COLUMNS" in runtime_src
          and "备份时间" in runtime_src and "存放位置" in runtime_src
          and "BACKUP_COLUMNS = " not in server_src,
          "、".join(columns))

    env_text = (ROOT / "platform" / "config" / "equipment.env").read_text(encoding="utf-8", errors="ignore")
    tpl_text = (ROOT / "platform" / "config" / "equipment.d3000.env.template").read_text(
        encoding="utf-8", errors="ignore")
    keys = ("BACKUP_DIR=", "BACKUP_FULL_DAYS=7", "BACKUP_KEEP=5")
    check("备份：三个配置键两文件都登记（键数对齐由第 4 节守）",
          all(key in env_text and key in tpl_text for key in keys),
          "、".join(keys))

    check("备份：未配置 BACKUP_DIR 时明确标注「同盘」（不装作分离了）",
          "BACKUP_CONFIGURED" in server_src and "separated" in backup_src
          and "BACKUP_CONFIGURED" in _function_body(server_src, "backup_overview"),
          "policy.separated 由是否配置目录决定")

    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("备份：契约章节与 ADR-D83 已登记在 docs/16",
          "备份与恢复契约" in doc16 and "D83" in doc16, "docs/16 缺 §2-17 或 D83 行")


def check_eval_metrics() -> None:
    """评价与治理口径单一化（ADR-D84 / docs/16 §2-18）：守「同一指标只有一套算法」。

    行为级断言在产品自检里（CSI 出数、分母口径、两页同一个数、DQI 样本门槛与 Wilson）。
    门禁只守结构，**不 import server**：
      1. 产品侧只做映射，公式 / 权重 / 阈值全部 import 共享包（`evalstats` 是唯一桥接点）；
      2. 产品侧不得再定义 `csi_from_scores` / `decide_verdict` / `is_badcase` / `dqi_from_counts`
         这类函数——「抄一份」正是两套数的起点；
      3. DQI 的权重、样本门槛、Wilson 区间全仓只有一处实现，`doc_score` 与产品侧都复用它；
      4. 产品库不再用 SQL `AVG` 自算评价均值（`evaluation_summary` / `receipt_summary` 已删）；
      5. 记分卡的探针数来自问答条数、DQI 用共享公式，`csi_mean` 来自同一份汇总；
      6. 共享包只依赖标准库（产品 venv 装不动三方包，import 失败等于全线降级）。
    """
    print("\n=== 12. 评价与治理口径单一化（ADR-D84，docs/16 §2-18）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import evalstats  # noqa: PLC0415
        from eval_service import metrics as shared  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("口径桥接模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    check("口径：产品侧只有一处桥接，且指向 eval_service.metrics",
          evalstats.METRIC_SOURCE == "eval_service.metrics"
          and evalstats.dqi_from_counts is shared.dqi_from_counts
          and evalstats.wilson_interval is shared.wilson_interval
          and evalstats.MIN_SAMPLES == shared.MIN_SAMPLES,
          f"source={evalstats.METRIC_SOURCE}")

    product_dir = ROOT / "platform" / "product"
    product_src = {path.name: path.read_text(encoding="utf-8", errors="ignore")
                   for path in sorted(product_dir.glob("*.py"))}
    banned_defs = ("csi_from_scores", "osi_from_scores", "ssi_from_scores", "decide_verdict",
                   "is_badcase", "dqi_from_counts", "wilson_interval", "weighted_defects",
                   "defect_density", "aggregate_evaluations")
    offenders = [f"{name}:{func}" for name, src in product_src.items()
                 for func in banned_defs if re.search(rf"^\s*def {func}\(", src, re.M)]
    check("口径：产品侧不重新定义评价公式（抄一份就是两套数的起点）",
          not offenders, "、".join(offenders[:4]))

    # 只盯「又写了一遍字面量」：`SEV_WEIGHT = shared.SEV_WEIGHT` 这类转发是允许的（别名，不是副本）
    literal_offenders = [name for name, src in product_src.items()
                         if re.search(r"^SEV_WEIGHT\s*=\s*\{|^MIN_SAMPLES\s*=\s*\d|^VERDICT_\w+\s*=\s*[\"']",
                                      src, re.M)]
    check("口径：产品侧不另存 DQI 权重 / 样本门槛 / 四档常量（字面量副本一律不许）",
          not literal_offenders, "、".join(literal_offenders[:4]))

    doc_score_src = (ROOT / "eval_service" / "doc_score.py").read_text(encoding="utf-8", errors="ignore")
    check("口径：评测服务记分卡复用同一实现（不是各写一份 Wilson / DQI）",
          "dqi_from_counts" in doc_score_src and "def wilson_interval" not in doc_score_src
          and "SEV_WEIGHT = {" not in doc_score_src,
          "doc_score 应 import metrics 的 DQI 段")

    defs = {}
    for path in list((ROOT / "eval_service").glob("*.py")) + list(product_dir.glob("*.py")):
        src = path.read_text(encoding="utf-8", errors="ignore")
        for func in ("wilson_interval", "dqi_from_counts", "weighted_defects"):
            if re.search(rf"^def {func}\(", src, re.M):
                defs.setdefault(func, []).append(path.name)
    check("口径：DQI / Wilson 全仓各只有一处实现（复用的不是复制）",
          all(len(names) == 1 for names in defs.values()) and len(defs) == 3,
          json.dumps(defs, ensure_ascii=False))

    store_src = product_src.get("store.py", "")
    server_src = product_src.get("server.py", "")
    check("口径：产品库不再用 SQL AVG 自算评价均值（两套均值就是两套数）",
          "AVG(CASE WHEN" not in store_src and "def evaluation_summary" not in store_src
          and "def receipt_summary" not in store_src,
          "store.py 里仍有 SQL 均值聚合")
    check("口径：治理汇总的 csi_mean 取自同一份汇总（不再取 receipts 均值）",
          "evalstats.summary(" in _function_body(server_src, "_gov_summary")
          and "receipt_summary" not in _function_body(server_src, "_gov_summary")
          and "receipt_summary" not in server_src,
          "server.py::_gov_summary")
    check("口径：评价汇总接口出 CSI（不再是 6 项均值裸奔）",
          "evalstats.summary(" in _function_body(server_src, "eval_summary"),
          "server.py::eval_summary")

    gov_body = _function_body(server_src, "_gov_rows")
    check("口径：记分卡探针来自问答条数、DQI 走共享公式",
          "doc_stats(" in gov_body and "dqi_from_counts(" in gov_body
          and "100 * (1 - density)" not in gov_body,
          "server.py::_gov_rows")
    check("口径：缺陷按 document_id 归属（同一条缺陷不重复记到跨库同名资料）",
          "def _defect_on_document(" in server_src
          and "_defect_on_document(item, document" in gov_body,
          "server.py::_defect_on_document")

    evalstats_imports = imports_of(product_src.get("evalstats.py", ""))
    check("口径：桥接模块只依赖标准库 + 共享包（产品 venv 装不动三方包）",
          evalstats_imports <= {"__future__", "json", "sys", "pathlib", "typing",
                                "datetime", "eval_service"},
          "、".join(sorted(evalstats_imports)))
    metrics_imports = imports_of((ROOT / "eval_service" / "metrics.py").read_text(
        encoding="utf-8", errors="ignore"))
    check("口径：共享指标模块只依赖标准库（连 numpy 都不许有）",
          metrics_imports <= {"__future__", "math", "datetime", "typing"},
          "、".join(sorted(metrics_imports)))

    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("口径：契约章节与 ADR-D84 已登记在 docs/16",
          "评价与治理口径单一化契约" in doc16 and "D84" in doc16, "docs/16 缺 §2-18 或 D84 行")


def check_eval_alerts() -> None:
    """评价报表周期与告警线（ADR-D85 / docs/16 §2-19）：守「阈值与周期只有一套」。

    行为级断言在产品自检里（三条线判定、样本门槛、P0 不受门槛、旧样本被剔、未知周期 400）。
    门禁只守结构，**不 import server**：
      1. 三条告警线的 code 与阈值只在 `eval_service.metrics` 出现，报表与产品侧都 import；
      2. 周期换算只有 `metrics.period_start` 一处，产品侧不另写「近 7 天」；
      3. 三个汇总接口都接受 `period`，未知取值 400 而不是静默当 all；
      4. 告警只做判定，不做推送（没有邮件/IM/webhook 出口）；
      5. 契约章节与 ADR-D85 已登记。
    """
    print("\n=== 13. 评价报表周期与告警线（ADR-D85，docs/16 §2-19）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import evalstats  # noqa: PLC0415
        from eval_service import metrics as shared  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("告警线：桥接模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    check("告警线：三条线只在共享包里定义，产品侧只转发",
          evalstats.ALERT_LINES is shared.ALERT_LINES
          and evalstats.evaluate_alerts is shared.evaluate_alerts
          and set(shared.ALERT_LINES) == {"csi_low", "fail_ratio_high", "p0_exists"},
          ",".join(sorted(shared.ALERT_LINES)))
    check("告警线：阈值取自报告表 78（3.5 / 10% / P0=0）",
          shared.ALERT_LINES["csi_low"]["threshold"] == 3.5
          and shared.ALERT_LINES["fail_ratio_high"]["threshold"] == 0.10
          and shared.ALERT_LINES["p0_exists"]["threshold"] == 0,
          json.dumps({k: v["threshold"] for k, v in shared.ALERT_LINES.items()}, ensure_ascii=False))
    check("告警线：比率类受样本门槛、计数类不受（有且只有那两条 ratio=True）",
          [code for code, line in shared.ALERT_LINES.items() if line["ratio"]]
          == ["csi_low", "fail_ratio_high"]
          and shared.ALERT_LINES["p0_exists"]["zero_if_missing"] is True,
          json.dumps({k: bool(v["ratio"]) for k, v in shared.ALERT_LINES.items()}, ensure_ascii=False))

    product_dir = ROOT / "platform" / "product"
    product_src = {path.name: path.read_text(encoding="utf-8", errors="ignore")
                   for path in product_dir.glob("*.py")}
    codes = set(shared.ALERT_LINES)
    # `selftest.py` 不参与：自检要按 code 断言「三条都在、判定对」，引用 code 是它的本职；
    # 这里拦的是**生产代码**自己命名与判定（evalstats 是唯一桥接，也不查）。
    offenders = [f"{name}" for name, src in product_src.items()
                 if name not in ("evalstats.py", "selftest.py")
                 and any(f'"{code}"' in src or f"'{code}'" in src for code in codes)]
    check("告警线：生产代码不出现告警 code 字面量（不自己判、不自己命名）",
          not offenders, "、".join(offenders) or "无")

    report_src = (ROOT / "eval_service" / "report.py").read_text(encoding="utf-8", errors="ignore")
    check("告警线：报表复用共享判定（不自己写阈值）",
          "metrics.evaluate_alerts(" in report_src
          and not any(f'"{code}"' in report_src for code in codes),
          "report.py 没走 metrics.evaluate_alerts")

    period_defs = []
    for path in list((ROOT / "eval_service").glob("*.py")) + list(product_dir.glob("*.py")):
        src = path.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"^def period_start\(", src, re.M):
            period_defs.append(path.name)
    check("周期：换算只有一处实现（metrics.period_start）",
          period_defs == ["metrics.py"], "、".join(period_defs) or "无")
    check("周期：产品侧不另写窗口天数（timedelta(days=7) 之类）",
          all("timedelta(days=" not in src for name, src in product_src.items() if name != "evalstats.py"),
          "产品侧出现了自定义窗口")

    server_src = product_src.get("server.py", "")
    for func in ("eval_summary", "gov_summary", "gov_scorecard"):
        body = _function_body(server_src, func)
        check(f"周期：{func} 接受 period 且未知取值回 400",
              "period" in body and "except ValueError" in body and "fail(" in body,
              f"server.py::{func}")
    check("周期：治理汇总的样本也按同一周期过滤（不出现「汇总按周期、记分卡按全量」）",
          "evalstats.filter_messages(" in _function_body(server_src, "_gov_summary"),
          "server.py::_gov_summary")

    push_hits = []
    for name in ("eval_service/report.py", "platform/product/evalstats.py",
                 "platform/product/server.py"):
        src = (ROOT / name).read_text(encoding="utf-8", errors="ignore")
        if any(module in src for module in ("smtplib", "webhook", "钉钉", "企业微信机器人")):
            push_hits.append(name)
    check("告警线：只做判定不做推送（本期没有外部通知通道）",
          not push_hits, "、".join(push_hits) or "无")

    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("告警线：契约章节与 ADR-D85 已登记在 docs/16",
          "评价报表周期与告警线契约" in doc16 and "D85" in doc16, "docs/16 缺 §2-19 或 D85 行")


def check_release_gates() -> None:
    """第 14 节：发布卡点（G12 / ADR-D86）。

    这一节的检查重点不是「有没有这个函数」，而是**语义有没有被改坏**：

    - `insufficient` 必须等于 `blocked`（卡点是放行许可，缺证据不能放行）
    - 七条 code 只有一处定义，产品侧不许出现 code 字面量或阈值字面量
    - 产品侧只读快照，不许在进程里跑回归/扫语料
    """
    print("\n=== 14 发布卡点（G12 / ADR-D86）===")
    product_dir = ROOT / "platform" / "product"
    logic = (ROOT / "eval_service" / "gates.py").read_text(encoding="utf-8", errors="ignore")
    server_src = (product_dir / "server.py").read_text(encoding="utf-8", errors="ignore")
    api_src = (product_dir / "gates_api.py").read_text(encoding="utf-8", errors="ignore")

    defs = []
    for path in list((ROOT / "eval_service").glob("*.py")) + list(product_dir.glob("*.py")):
        src = path.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"^RELEASE_GATES\s*[:=]", src, re.M):
            defs.append(path.name)
    check("卡点：七条定义只有一处（eval_service/gates.py）",
          defs == ["gates.py"], "、".join(defs) or "无")

    try:
        sys.path.insert(0, str(ROOT))
        from eval_service import gates as shared_gates  # noqa: WPS433
    except Exception as exc:  # noqa: BLE001 - 导不进来本身就是失败
        check("卡点：共享包可导入", False, f"{type(exc).__name__}: {exc}")
        return

    codes = [g["code"] for g in shared_gates.RELEASE_GATES]
    check("卡点：七条 code 与报告原文对应（顺序也一致）",
          codes == ["golden_no_severe", "corpus_clean", "safety_redline", "version_ratio",
                    "terminology_mean", "gap_not_worse", "manual_sample"],
          "、".join(codes))
    check("卡点：装备域专项恰为安全 / 版本 / 术语三条",
          list(shared_gates.EQUIPMENT_CODES) == ["safety_redline", "version_ratio", "terminology_mean"],
          "、".join(shared_gates.EQUIPMENT_CODES))

    # 最关键的一条：缺证据必须阻断。这比任何文本检查都直接——跑一次函数看结果。
    blank = shared_gates.evaluate_gates({})
    blank_agg = shared_gates.aggregate_gates(blank)
    check("卡点：空证据时七条全判 insufficient 且全部 blocked",
          len(blank) == 7 and all(x["verdict"] == "insufficient" and x["blocked"] for x in blank),
          "；".join(f"{x['code']}={x['verdict']}" for x in blank))
    check("卡点：空证据的总结论是 block（不能靠「没数据」放行）",
          blank_agg["decision"] == "block" and blank_agg["passed"] == 0,
          blank_agg.get("statement", ""))
    check("卡点：blocked 只由 verdict 推出（不存在「insufficient 但不阻断」的组合）",
          all(x["blocked"] == (x["verdict"] != "pass") for x in blank)
          and '"blocked": verdict != VERDICT_PASS' in logic,
          "gates.py::_result")

    offenders = []
    for name, src in ((p.name, p.read_text(encoding="utf-8", errors="ignore"))
                      for p in product_dir.glob("*.py")):
        # selftest.py 是测试：断言里必然要写 code 名来定位字段，那是消费不是定义
        if name in ("gates_api.py", "selftest.py"):
            continue
        if any(f'"{code}"' in src or f"'{code}'" in src for code in codes):
            offenders.append(name)
    check("卡点：产品侧不出现卡点 code 字面量（只许转发定义）",
          not offenders, "、".join(offenders) or "无")
    check("卡点：产品侧调用同一判定函数（不在本地写判定）",
          "gates.evaluate_gates(" in api_src and "gates.aggregate_gates(" in api_src,
          "gates_api.py 未调用 evaluate_gates / aggregate_gates")

    # 阈值字面量：产品侧一旦出现 0.03 / 4.0 / 10~15 这类比较，就有第二份口径
    literal_hits = []
    for pattern in (r"<=\s*0\.03", r">=\s*4\.0", r"10\s*<=\s*sample", r"sample_size\s*<=\s*15"):
        if re.search(pattern, api_src):
            literal_hits.append(pattern)
    check("卡点：产品侧不写阈值比较（阈值只在 gates.py）",
          not literal_hits, "、".join(literal_hits) or "无")

    imports = imports_of(logic)
    allowed = {"__future__", "json", "sqlite3", "uuid", "datetime", "pathlib", "typing"}
    check("卡点：判定模块零三方依赖（产品 venv 只有 21 包）",
          imports <= allowed, "、".join(sorted(imports - allowed)) or "无")

    # 产品侧不能在进程里跑回归或扫语料：那是 CLI 的活
    heavy = [name for name, src in (("server.py", server_src), ("gates_api.py", api_src))
             if "run_regression" in src or "check_corpus" in src]
    check("卡点：产品进程不跑回归、不扫语料（只读快照）",
          not heavy, "、".join(heavy) or "无")
    check("卡点：产品侧评估用 supersedes 串起快照（签核可追溯）",
          "supersedes=" in api_src and "latest_gate_run(" in api_src,
          "gates_api.py 缺 supersedes / latest_gate_run")

    # 缺口率基线只能来自「已放行」的快照：认了被阻断的，同一批数据评估第二次就拿自己
    # 当基线（rate <= rate 恒成立），这条唯一会随资料补充变化的卡点会永远绿。
    gates_src = (ROOT / "eval_service" / "gates.py").read_text(encoding="utf-8", errors="ignore")
    base_fn = gates_src.split("def _baseline_gap_from_history")[-1].split("\ndef ")[0]
    check("卡点：缺口率基线只继承已放行的快照（decision=release）",
          "decision = ?" in base_fn and "DECISION_RELEASE" in base_fn,
          "`_baseline_gap_from_history` 未按 decision 过滤 —— 会拿自己当基线")

    corpus_src = (ROOT / "tools" / "check_corpus.py").read_text(encoding="utf-8", errors="ignore")
    check("卡点：语料门禁支持 --json（卡点读 JSON，不解析 stdout）",
          '"--json"' in corpus_src and '"errors": total_errors' in corpus_src,
          "check_corpus.py 缺 --json")
    reg_src = (ROOT / "eval_service" / "regression.py").read_text(encoding="utf-8", errors="ignore")
    check("卡点：回归产物带逐条分级与装备域三维（卡点才能判新增 P0）",
          "regression_items.json" in reg_src and '"severity": metrics.severity_of(scored)' in reg_src,
          "regression.py 缺 regression_items.json 或 severity")
    check("卡点：回归只对 badcase 行分级（不全量调 severity_of，否则 P2 虚高）",
          'if scored.get("badcase") else None' in reg_src,
          "regression.py 的分级未按 badcase 过滤")

    check("卡点：契约章节与 ADR-D86 已登记在 docs/16",
          "发布卡点门禁契约" in (
              ROOT / "docs" / "16-项目基线、口径与变更纪律.md"
          ).read_text(encoding="utf-8", errors="ignore") and "D86" in (
              ROOT / "docs" / "16-项目基线、口径与变更纪律.md"
          ).read_text(encoding="utf-8", errors="ignore"),
          "docs/16 缺 §2-20 或 D86 行")


def check_coverage_probes() -> None:
    """第 15 节：覆盖探针（P10 / ADR-D87）。

    这一节盯的是「规则有没有被复制第二份」和两个最容易走偏的口径：

    - 生成规则（分类关键词 / 问句模板 / 必抽集合 / 变体 / 稳定 ID）只在 `eval_service.probe`，
      产品侧只做 `chunk → Clause` 适配，不许出现模板副本；
    - 覆盖率分母**按条款去重不按片数**（`COUNT(DISTINCT clause_no)`），否则长条款放大覆盖率；
    - 无条款号必须显式标「需重解析」而不是「覆盖率 0%」——两者结论天差地别。
    """
    print("\n=== 15 覆盖探针（P10 / ADR-D87）===")
    product_dir = ROOT / "platform" / "product"
    probe_src = (ROOT / "eval_service" / "probe.py").read_text(encoding="utf-8", errors="ignore")
    api_src = (product_dir / "probes_api.py").read_text(encoding="utf-8", errors="ignore")
    store_src = (product_dir / "store.py").read_text(encoding="utf-8", errors="ignore")
    server_src = (product_dir / "server.py").read_text(encoding="utf-8", errors="ignore")

    # 1) 唯一生成入口：产品侧没有原文可解析，只能吃 Clause
    check("探针：生成入口拆成「解析」+「按条款生成」两段（产品侧没有原文可解析）",
          "def build_probes_from_clauses(" in probe_src
          and "build_probes_from_clauses(parse_clauses(text)" in probe_src,
          "probe.py 的 build_probes_for_doc 未转调 build_probes_from_clauses")

    # 2) 产品侧只适配、不复制规则
    copied = [name for name in ("CATEGORY_RULES", "MANDATORY_CATEGORIES =", "def _question_for",
                                "def classify(", "_probe_id(")
              if name in api_src]
    check("探针：产品侧不复制分类/模板/ID 算法（只 import probe_lib）",
          not copied and "probe_lib.build_probes_from_clauses(" in api_src
          and "probe_lib.classify(" in api_src,
          "、".join(copied) or "probes_api.py 未调用 build_probes_from_clauses / classify")

    # 8 条母题是报告给的验数，不是可调参数：只能有一处定义
    check("探针：每份资料母题下限只在 eval_service.probe 定义（产品侧引用不写字面量）",
          "MIN_PROBES_PER_DOC = 8" in probe_src
          and "probe_lib.MIN_PROBES_PER_DOC" in api_src
          and not re.search(r"min_masters\s*(?::\s*int\s*)?=\s*8\b", api_src),
          "probes_api.py 里出现了 8 这个字面量")

    # 3) 分母口径：按条款去重不按片数
    counts_fn = store_src.split("def probe_clause_counts")[-1].split("\n    def ")[0]
    check("探针：覆盖率分母按条款去重（COUNT(DISTINCT clause_no)，不按片数）",
          "COUNT(DISTINCT clause_no)" in counts_fn
          and not re.search(r"SELECT COUNT\(\*\) AS n FROM chunks\s*\"\s*\n?\s*\"?\s*WHERE \" \+ \" AND \"\.join\(where\)",
                            counts_fn),
          "probe_clause_counts 的分母不是条款去重")

    # 4) 覆盖率与区间来自共享 metrics，不另写公式
    check("探针：Wilson 区间复用 eval_service.metrics（不另写 1.96 公式）",
          "metrics.wilson_interval(" in api_src and "1.96" not in api_src,
          "probes_api.py 自己写了区间公式")

    # 5) 无条款号必须显式标注，且不许给 0%
    check("探针：无条款号 → no_clause 状态 + 覆盖率为 None（不显示 0%）",
          '"no_clause"' in api_src
          and 'if clauses <= 0:\n        return {"rate": None' in api_src,
          "probes_api.py 的 _coverage 对 0 条款给了数值或没标 no_clause")

    # 6) 资料/数据集删了，探针必须跟着走（孤儿条目会让总览母题数虚高）
    check("探针：删资料或数据集时连带删探针（不留孤儿条目）",
          store_src.count("DELETE FROM probe_items") >= 2,
          "delete_datasets / delete_documents 未清理 probe_items")

    # 7) 接口鉴权档：生成是要写库的动作，只能系统管理员级
    check("探针：生成接口只对管理员开放（写库动作，依赖式鉴权）",
          "Depends(current_admin)" in server_src.split('"/api/gov/probes/generate"')[-1][:400],
          "POST /api/gov/probes/generate 未挂 current_admin")

    # 8) 三个接口 + 审计标签 + 整份替换（前端页面不在本仓库，只验后端契约）
    check("探针：三个接口都挂在 server.py（总览 / 生成 / 明细）",
          '"/api/gov/probes"' in server_src
          and '"/api/gov/probes/generate"' in server_src
          and '"/api/gov/probes/{document_id}"' in server_src,
          "server.py 缺探针接口")
    audit_src = (product_dir / "audit.py").read_text(encoding="utf-8", errors="ignore")
    check("探针：生成动作已登记操作审计标签（否则审计里只有路径没有动作名）",
          '"POST /api/gov/probes/generate"' in audit_src,
          "audit.py 缺探针生成标签")
    replace_fn = store_src.split("def replace_probes")[-1].split("\n    def ")[0]
    check("探针：生成是整份替换（探针是设计物不是流水，重跑才对得上）",
          "DELETE FROM probe_items WHERE document_id = ?" in replace_fn
          and "INSERT OR REPLACE INTO probe_items" in replace_fn,
          "replace_probes 不是整份替换")

    # 9) 口径与决策必须登记
    base_doc = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(
        encoding="utf-8", errors="ignore")
    check("探针：契约 §2-21 与 ADR-D87 已登记在 docs/16",
          "覆盖探针契约" in base_doc and "| D87 |" in base_doc,
          "docs/16 缺 §2-21 或 D87 行")


def check_audit_archive() -> None:
    """第 16 节：审计按日归档（P11 / ADR-D88）。

    这一节盯的是「只增不删」到底有没有机制撑着，而不是有没有写在文档里：

    - 产物**一天一个**（按日切区间，不是把整段塞一个文件）；
    - **写完即只读 + 同名不覆盖**——「不可就地修改」的两种破坏方式都得挡住；
    - 复验**重算磁盘 sha256**，不是拿台账里的值去和台账里的另一个值比（等于自己验自己）；
    - `prune` **先证后删**：待删区间每一天都有归档台账才允许删，缺一天整批拒绝；
    - 归档与清理**各自留一条带条数的记录**，都不许静默。
    """
    print("\n=== 16 审计按日归档（P11 / ADR-D88）===")
    sys.path.insert(0, str(ROOT / "platform"))
    try:
        from product import audit  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        check("审计归档模块可导入", False, f"{type(exc).__name__}: {exc}")
        return

    product_dir = ROOT / "platform" / "product"
    audit_src = (product_dir / "audit.py").read_text(encoding="utf-8", errors="ignore")
    store_src = (product_dir / "store.py").read_text(encoding="utf-8", errors="ignore")
    server_src = (product_dir / "server.py").read_text(encoding="utf-8", errors="ignore")

    # 1) 按日切区间：一天一个产物，只写日期也要覆盖到 23:59:59
    spans = audit.daily_ranges("2026-10-20", "2026-10-22")
    check("审计归档：产物一天一个（按日切区间，不把整段塞一个文件）",
          [day for day, _lo, _hi in spans] == ["2026-10-20", "2026-10-21", "2026-10-22"]
          and audit.daily_ranges("2026-10-22", "2026-10-22")[0][2].endswith("23:59:59")
          and audit.archive_name("2026-10-22") == "audit-2026-10-22.csv",
          "、".join(day for day, _lo, _hi in spans))

    rejected = 0
    for pair in (("2026-10-22", "2026-10-20"), ("", ""), ("2026-10-01", "2028-01-01")):
        try:
            audit.daily_ranges(*pair)
        except ValueError:
            rejected += 1
    check("审计归档：非法区间拒绝而不静默截断（反向 / 空 / 超过单次上限）",
          rejected == 3 and audit.MAX_ARCHIVE_DAYS >= 180, f"上限 {audit.MAX_ARCHIVE_DAYS} 天")

    # 2) 只读 + 不覆盖：两个都必须写在落盘那一处，缺一个「不可就地修改」就落空
    writer = _function_body(audit_src, "write_archive")
    check("审计归档：写入即只读（0o444）且同名一律不覆盖（不是先删再写）",
          "os.chmod(target, ARCHIVE_MODE)" in writer and "skipped = target.exists()" in writer
          and "ARCHIVE_MODE = 0o444" in audit_src
          and "if not skipped:" in writer and "unlink" not in writer.split("if not skipped:")[0],
          "覆盖会把「当时的记录」静默换成「现在的记录」")

    # 3) 复验必须磁盘实算
    verifier = _function_body(audit_src, "verify_archive")
    check("审计归档：复验重算磁盘 sha256（拿台账值复算＝自己验自己）",
          "sha256_file(target)" in verifier and "actual != expect" in verifier
          and "missing" in verifier,
          "verify_archive 必须读文件重算")

    # 4) prune 先证后删
    prune_at = store_src.find("def prune_audit(")
    prune_body = store_src[prune_at: prune_at + 4200] if prune_at >= 0 else ""
    check("审计清理：先证后删（待删区间每天都有归档台账才允许删，缺一天整批拒绝并列出日期）",
          "audit_archives" in prune_body and "missing" in prune_body
          and "raise ValueError" in prune_body
          and prune_body.index("raise ValueError") < prune_body.index("DELETE FROM audit_logs")
          and "缺：" in prune_body,
          "删除语句必须在归档校验之后")
    check("审计清理：校验参数自己核对区间与天数（调用方少传几天也绕不过去）",
          "wanted[0] != first_at" in prune_body and "wanted[-1] != last_at" in prune_body
          and "_day_span(" in prune_body,
          "只信调用方传的 days 就等于没校验")
    prune_route = _function_body(server_src, "audit_prune")
    check("审计清理：缺归档时按参数错（400）回，不当作服务异常（500）",
          "except ValueError" in prune_route and "fail(" in prune_route
          and "AUDIT_PRUNE_SPAN_LIMIT" in prune_route,
          "缺归档是前置条件没满足，不是服务出错")

    # 5) 台账表与两个动作的留痕
    check("审计归档：台账表记全「日期/条数/字节/校验值/路径/操作人/时间/复验三态」",
          "CREATE TABLE IF NOT EXISTS audit_archives" in store_src
          and all(key in store_src for key in ("sha256 VARCHAR", "verify_ok INTEGER DEFAULT -1",
                                               "operator VARCHAR", "path VARCHAR")),
          "audit_archives 字段不全")
    check("审计归档：同一天只一行（台账按 day 主键，再归档不改写已登记的校验值）",
          "day VARCHAR(16) PRIMARY KEY" in store_src
          and "existing = self.get_audit_archive(key)" in store_src
          and "if existing:" in store_src,
          "同一天写出第二行，复验就不知道该信哪一行")
    check("审计归档：归档与清理各自留一条带条数的记录（都不许静默、也不许重复记）",
          "POST /api/audit/archives" in audit.SKIP_ACTIONS
          and "POST /api/audit/archives" in audit.ACTION_LABELS
          and "归档 {len(spans)} 天" in server_src
          and "已归档 {len(wanted)} 天" in store_src
          and _function_body(server_src, "audit_archives_create").count("STORE.add_audit(") == 1,
          "归档/清理各写一条含条数的记录；中间件那行拿不到条数，故进 SKIP_ACTIONS")

    # 6) 三个接口的权限档：看台账=审核员，归档/复验=系统管理员
    perms = {"GET /api/audit/archives": "current_admin",
             "POST /api/audit/archives": "current_superadmin",
             "POST /api/audit/archives/verify": "current_superadmin"}
    got = {}
    for route in re.finditer(r'@app\.(get|post)\("(/api/audit/archives[^"]*)"\)', server_src):
        body = server_src[route.end(): route.end() + 900]
        got[f"{route.group(1).upper()} {route.group(2)}"] = body
    check("审计归档：三个接口齐备且权限分档（看台账=审核员，归档/复验=系统管理员）",
          set(got) == set(perms) and all(perms[key] in got[key] for key in got),
          "、".join(sorted(got)) or "缺 /api/audit/archives 系列接口")

    # 7) 口径与决策必须登记
    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("审计归档：契约段与 ADR-D88 已登记在 docs/16（含 P11-2 加盐哈希待裁决）",
          "保留期与归档（D88 补）" in doc16 and "| D88 |" in doc16
          and "P11-2" in doc16 and "加盐哈希" in doc16,
          "docs/16 缺 §2-16 归档段或 D88 行")


def check_offline_gate() -> None:
    """第 17 节：离线自检这条门禁自身不许退化（O7 / ADR-D89、D90）。

    第 9 套件最危险的失败方式不是红，而是**永远绿**：mock 一旦不像模型、入口一旦偷偷
    换成一套宽松断言，门禁就成了摆设——每次门禁都过，但什么都没证明。所以这一节盯的
    是「门禁还在不在原位」，不是「今天过没过」。
    """
    print("\n=== 17 离线自检门禁自身（O7 / ADR-D89、D90）===")
    entry = ROOT / "tools" / "selftest_offline.py"
    mock = ROOT / "tools" / "mock_model_gateway.py"
    runner = ROOT / "tools" / "run_all_checks.ps1"
    missing = [p.name for p in (entry, mock, runner) if not p.exists()]
    check("离线自检：三个入口文件齐备（离线入口 / mock 网关 / 门禁脚本）",
          not missing, "缺 " + "、".join(missing) if missing else "齐备")
    if missing:
        return
    entry_src = entry.read_text(encoding="utf-8", errors="ignore")
    mock_src = mock.read_text(encoding="utf-8", errors="ignore")
    runner_src = runner.read_text(encoding="utf-8", errors="ignore")
    store_src = (ROOT / "platform" / "product" / "store.py").read_text(encoding="utf-8", errors="ignore")

    # 1) 跑的还是同一份断言：离线入口只许换外部依赖
    check("离线自检：调的是同一份 selftest.main()（不另写一套更宽松的断言）",
          "selftest.main()" in entry_src and "from product import selftest" in entry_src
          and "check(" not in entry_src,
          "离线入口自己带断言就变成两套口径")

    # 2) mock 只绑回环：绑 0.0.0.0 等于把门禁的模型端开到局域网
    serve_body = _function_body(mock_src, "serve")
    check("离线自检：mock 网关只绑 127.0.0.1（不监听 0.0.0.0）",
          '("127.0.0.1", port)' in serve_body and '("0.0.0.0"' not in serve_body,
          "绑定地址必须是回环字面量")

    # 3) 数据目录必须临时：写进 platform/data 会让第二次跑不干净、还会污染产品库
    check("离线自检：数据目录走 mkdtemp 临时目录（不写 platform/data）",
          "mkdtemp(" in entry_src and 'str(root / "data")' in entry_src
          and "shutil.rmtree(" in entry_src,
          "EQUIPMENT_DATA 必须指向临时目录，且跑完清理")

    # 4) 嵌入不许随机：随机向量会让检索链全红，门禁退化成噪音
    check("离线自检：mock 嵌入按词面哈希（词面相近→向量相近，不是随机向量）",
          "EMBED_DIM" in mock_src and "blake2b" in mock_src and "random" not in mock_src,
          "嵌入一随机，检索/引用/评价三条链就全红")

    # 5) 接进了一键门禁：只加文件不接脚本等于没接
    check("离线自检：run_all_checks.ps1 里确有第 9 套件（不是只放了个文件）",
          "tools\\selftest_offline.py" in runner_src and "9 个套件" in runner_src
          and runner_src.count("@{ name =") >= 9,
          "门禁脚本仍按 8 套件收尾")

    # 6) 同秒排序：uuid 不许再当兜底（D90）
    stray = re.findall(r"ORDER BY \w+ DESC, id DESC", store_src)
    check("同秒排序：不许再用 uuid 当兜底（id 是 uuid4，id DESC 等于随机取行）",
          not stray and "_desc_recent" in store_src,
          "；".join(stray[:3]) or "缺 _desc_recent 收口")

    # 7) 清理零条也要留痕：D82 ⑦「不许静默删」对零条同样成立
    #    注意：prune_audit 是缩进的方法，_function_body 只认顶格 def，这里手动切片。
    prune_at = store_src.find("def prune_audit(")
    prune_body = store_src[prune_at: prune_at + 4200] if prune_at >= 0 else ""
    zero_at = prune_body.find("before <= 0")
    zero_branch = prune_body[zero_at: zero_at + 1200] if zero_at >= 0 else ""
    check("操作审计：清理 0 条也留一条记录（零条不等于没执行过清理）",
          bool(zero_branch) and "清理 0 条" in zero_branch and '"record": record' in zero_branch,
          "零条分支提前 return 会让「今天清过没有」无从查证")

    # 8) mock 只许在门禁侧：产品代码一旦引用假模型，就等于把 mock 混进了产品链路
    product_hits = [p.relative_to(ROOT).as_posix() for p in (ROOT / "platform").rglob("*.py")
                    if "mock_model_gateway" in p.read_text(encoding="utf-8", errors="ignore")]
    check("离线自检：产品代码不引用 mock 网关（假模型只在门禁侧，不进产品链路）",
          not product_hits, "；".join(product_hits[:3]))

    # 9) 口径与决策登记：改口径先改 docs/16
    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")
    check("离线自检：D89 / D90 与 §4 门禁口径已登记（9 个套件）",
          "| D89 |" in doc16 and "| D90 |" in doc16 and "9 个套件" in doc16,
          "docs/16 缺 D89/D90 或 §4 仍写 8 套件")


def _snippet(source: str, needle: str, span: int = 1600) -> str:
    """从 `needle` 起截一段。方法都是缩进定义，`_function_body` 的顶格正则够不着，用这个。"""
    at = source.find(needle)
    return source[at: at + span] if at >= 0 else ""


def _method_body(source: str, name: str) -> str:
    """截出某个方法的函数体（到下一个缩进四格的 def 为止）。

    比按字符数硬截可靠：`_snippet` 的 span 一旦偏大就会串到下一个方法，
    断言「本方法里没有 X」会因为别的方法有 X 而假红。
    """
    at = source.find(f"    def {name}(")
    if at < 0:
        return ""
    tail = source[at:]
    end = re.search(r"\n    def ", tail)
    return tail[: end.start()] if end else tail


def check_retrieval_index() -> None:
    """第 18 节：检索索引（O3 / ADR-D91）——口径不许分叉、失效不许靠人工、载入不许 fetchall。

    第 9 套件（离线自检）只能证明「检索还能用」，证明不了「索引与逐题路径算的是同一个东西」：
    索引把词项集合预先建好、把矩阵预先归一化，一旦有人在这里「顺手优化」公式，
    自检很可能照样绿（结果只是分数轻微偏移），而检索口径已经变了。
    """
    product = ROOT / "platform" / "product"
    store_src = (product / "store.py").read_text(encoding="utf-8", errors="ignore")
    retriever_src = (product / "retriever.py").read_text(encoding="utf-8", errors="ignore")
    textutil_src = (product / "textutil.py").read_text(encoding="utf-8", errors="ignore")
    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")

    # 1) 词项切分只有一处实现：索引里预建的词与问句切的词必须是同一份代码
    retriever_terms = _function_body(retriever_src, "_terms")
    check("检索索引：词项切分只有一处（retriever._terms 只转发 textutil.terms）",
          "def terms(" in textutil_src and "buffer" in textutil_src
          and "return terms(text)" in retriever_terms and "buffer" not in retriever_terms,
          "retriever 里又写了一份切词，索引与问句的词项口径会分叉")

    # 2) 归一化只有一处：两条路径浮点运算顺序必须一致，否则 similarity 六位小数会对不上
    build_body = _method_body(store_src, "_build_index")
    check("检索索引：归一化只有一处（store.normalize_matrix，索引与降级路径共用）",
          "def normalize_matrix(" in store_src and "normalize_matrix(matrix)" in build_body
          and "normalize_matrix(matrix)" in retriever_src,
          "两条路径各写一遍归一化，浮点顺序一差、similarity 就开始漂")

    # 3) 词项打分只有一处，且主路径必须先取索引、再退回载入
    retrieve_body = _function_body(retriever_src, "retrieve")
    index_at = retrieve_body.find("store.retrieval_index(")
    vectors_at = retrieve_body.find("store.vectors(")
    check("检索索引：词项打分只有一处（retriever._term_scores），主路径先取索引再退回载入",
          "def _term_scores(" in retriever_src and "_term_scores(token_sets" in retrieve_body
          and index_at >= 0 and vectors_at > index_at,
          "主路径没走索引，或又写了一份词项打分")

    # 4) 失效不靠人工：写 chunks/documents 一律由 SQL 文本识别触发
    execute_body = _method_body(store_src, "execute")
    many_body = _method_body(store_src, "executemany")
    check("检索索引：写 chunks/documents 自动失效（execute 与 executemany 都识别）",
          "_INDEX_WRITE_RE.search" in execute_body and "_INDEX_WRITE_RE.search" in many_body
          and "conn.on_write = self._invalidate_index" in store_src,
          "靠各处手工调 _invalidate_index 必然漏，漏一处就是「新资料搜不到」")

    # 5) 载入不许 fetchall：10 万片时先攥住 10 万个 Row 再转 dict，峰值双份实测 MemoryError
    vectors_body = _method_body(store_src, "vectors")
    check("检索索引：vectors() 用游标迭代，不用 fetchall（10 万片双份内存会 OOM）",
          bool(vectors_body) and ".fetchall()" not in vectors_body and "for row in cursor" in vectors_body,
          "fetchall 先把整表攥住再转 dict，10 万片实测 MemoryError")

    # 6) 降级路径必须在：超限不缓存，退回逐题
    index_body = _method_body(store_src, "retrieval_index")
    check("检索索引：超限退回逐题路径（index_max_chunks，宁可慢也不吃穿内存）",
          "index_max_chunks" in index_body and "return None" in index_body
          and "RETRIEVAL_INDEX_MAX_CHUNKS" in store_src,
          "没有上限就等于允许把内存吃穿")

    # 7) 不引入 ANN 依赖（麒麟 ARM64 离线，产品 venv 只有 21 个包）
    ann_hits = [p.relative_to(ROOT).as_posix() for p in (ROOT / "platform").rglob("*.py")
                if re.search(r"^\s*(?:import|from)\s+(faiss|annoy|hnswlib)\b",
                             p.read_text(encoding="utf-8", errors="ignore"), re.M)]
    check("检索索引：不引入 ANN 依赖（faiss/annoy/hnswlib 一律不许）",
          not ann_hits, "；".join(ann_hits[:3]))

    # 8) 登记与基准
    bench_file = ROOT / "tools" / "bench_retrieval.py"
    check("检索索引：D91 已登记，基准脚本可复现（tools/bench_retrieval.py --sizes）",
          "| D91 |" in doc16 and bench_file.is_file()
          and "--sizes" in bench_file.read_text(encoding="utf-8", errors="ignore"),
          "缺 D91 或基准脚本")


    # 并发与配置健壮性（上线前全检 P1）：这两条都不会让功能失效，只会在特定条件下炸
    store_src = (ROOT / "platform" / "product" / "store.py").read_text(encoding="utf-8", errors="ignore")
    idx_body = _method_body(store_src, "retrieval_index")
    check("索引：构建段持 _build_lock 且进锁后二次查缓存（并发不各建一份）",
          "_build_lock.acquire(" in idx_body and idx_body.count("_index_cache.get(key)") >= 2,
          "缺锁时 10 万片 ×32 并发约 25 GB，是 OOM 不是变慢")
    check("索引：RETRIEVAL_INDEX_MAX_CHUNKS 非数字时兜底，不让服务起不来",
          "RETRIEVAL_INDEX_MAX_CHUNKS" in store_src and "不是整数" in store_src,
          "性能开关不该有「配错就起不来」的权力")


def check_api_split() -> None:
    """第 19 节：按域拆分（O12 / ADR-D92）——依赖单向、路由数量守恒、鉴权名不许改。

    拆分最怕两件事：① `api/*` 反过来 import `server`（循环依赖，起不来或半初始化）；
    ② 搬的过程中**漏掉或重复**一个路由（145 条里少一条，报告附录五就跟着错）。
    两者都能在文本层抓住，不必真起服务。
    """
    product = ROOT / "platform" / "product"
    server_src = (product / "server.py").read_text(encoding="utf-8", errors="ignore")
    api_dir = product / "api"
    common_src = (api_dir / "common.py").read_text(encoding="utf-8", errors="ignore") \
        if (api_dir / "common.py").is_file() else ""
    runtime_src = (product / "runtime.py").read_text(encoding="utf-8", errors="ignore") \
        if (product / "runtime.py").is_file() else ""
    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")

    # 1) 依赖方向：api/* 不许 import server
    back_imports = [p.relative_to(ROOT).as_posix() for p in api_dir.rglob("*.py")
                    if re.search(r"^\s*(?:from\s+\.\.?\s*import\s+server|from\s+\.\.server\s+import|"
                                 r"import\s+product\.server)", p.read_text(encoding="utf-8", errors="ignore"), re.M)]
    check("按域拆分：api/* 不 import server（依赖单向，否则循环）",
          not back_imports, "；".join(back_imports[:3]))

    # 2) 路由数量守恒：@app.* + @router.* 必须还是 145
    app_routes = len(re.findall(r"^@app\.(?:get|post|put|patch|delete)\(", server_src, re.M))
    router_routes = sum(len(re.findall(r"^@router\.(?:get|post|put|patch|delete)\(",
                                       p.read_text(encoding="utf-8", errors="ignore"), re.M))
                        for p in api_dir.rglob("*.py"))
    #: 路由总数基线。**新增接口必须显式改这个数并写清来源**——这个断言的本意是
    #: 「搬节时不许漏、不许重」，写死一个数字才能发现「搬丢了三条」；新增接口时同步改基线。
    expected_routes = 159   # 145（拆分前）+ 3（D72 记忆）+ 10（预处理工作台两阶段接口）+ 1（原件预览）
    #   10 条 = 文档预处理 POST/GET、预处理版本 GET、块校对 PATCH、页框 page-rects、
    #   页图 page.png、页信息 page-meta、试切 chunks POST、批次 GET、批次提交 POST
    #   1 条 = 原件预览 GET /api/kb/documents/{id}/preview（自带渲染，不调外部服务）
    check(f"按域拆分：路由总数守恒（@app.* + @router.* = {expected_routes}）",
          app_routes + router_routes == expected_routes,
          f"@app {app_routes} + @router {router_routes} = {app_routes + router_routes}，"
          f"应为 {expected_routes}")

    # 3) 鉴权依赖名不许改：接口清单的鉴权档靠依赖树里的 __name__ 判定（D81）
    check("按域拆分：鉴权依赖函数名未改（current_user / current_admin / current_superadmin）",
          all(f"def {name}(" in common_src
              for name in ("current_user", "current_admin", "current_superadmin")),
          "改名会让 145 条接口清单的鉴权档集体失真")

    # 4) 统一错误体的 code 属性不能丢（异常处理器靠它给稳定错误码）
    check("按域拆分：ApiError 保留 code 属性（统一错误体六码五档）",
          "class ApiError(" in common_src and "self.code = code" in common_src,
          "丢了 code，响应体只剩 message，门户分档失效")

    # 5) 静态前端必须挂在所有 include_router 之后
    mount_at = server_src.find('app.mount("/"')
    last_include = server_src.rfind("app.include_router(")
    check("按域拆分：静态前端 mount 在 include_router 之后（否则 / 会吞掉接口）",
          mount_at > 0 and (last_include < 0 or last_include < mount_at),
          "mount('/') 若在 include 之前，后挂的路由永远匹配不到")

    # 6) 运行期全局对象集中在 runtime.py
    check("按域拆分：STORE / GATEWAY / GRAPHDB 集中在 runtime.py",
          all(f"\n{name} = " in runtime_src or runtime_src.startswith(f"{name} = ")
              for name in ("STORE", "GATEWAY", "GRAPHDB")),
          "全局对象若还在 server.py，拆出去的路由模块只能反向 import")

    # 7) 登记
    check("按域拆分：D92 已登记", "| D92 |" in doc16, "docs/16 缺 D92")


def check_memory_scopes() -> None:
    """第 20 节：长期记忆四层分管（ADR-D72）——归属不许由客户端指定、软删不许变硬删。

    这一节守的是**隔离**：一旦 `user` / `conversation` 的归属能被请求体指定，
    或注入时忘了按 owner_id 过滤，用户 A 的偏好就会进用户 B 的提示词。
    那种缺陷不会报错、不会红门禁，只会安静地泄漏——所以必须用文本级断言钉死。
    """
    product = ROOT / "platform" / "product"
    store_src = (product / "store.py").read_text(encoding="utf-8", errors="ignore")
    server_src = (product / "server.py").read_text(encoding="utf-8", errors="ignore")
    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")

    # 1) 四层与顺序：顺序即优先级，改顺序等于改注入优先级
    check("记忆四层：MEMORY_SCOPES 是 conversation>user>project>global",
          'MEMORY_SCOPES = ("conversation", "user", "project", "global")' in store_src,
          "四层定义被改（顺序即注入优先级）")

    # 2) 生效判定收在一条：软删/停用/非 active 都不注入
    for_chat = _method_body(store_src, "memories_for_chat")
    check("记忆四层：注入只取 deleted=0 且 enabled=1 且 status='active'",
          "deleted = 0 AND enabled = 1 AND status = 'active'" in for_chat,
          "少了任一条件，停用或已删的记忆还会进提示词")

    # 3) 归属隔离：user / conversation 必须按 owner_id 过滤
    check("记忆四层：注入按 owner_id 隔离 user / conversation",
          'scope == "user"' in for_chat and "owner_id" in for_chat
          and 'scope == "conversation"' in for_chat and "conversation_id" in for_chat,
          "缺归属过滤就是跨用户泄漏")

    # 4) 过期只是不注入，行还在
    check("记忆四层：过期记忆不注入（软过期，不删行）",
          "expires_at" in for_chat and "<=" in for_chat,
          "过期若靠删行实现，就再也查不到「曾经有过什么」")

    # 5) 写入分端：管理端只能写 global/project，本人端只能写 user/conversation
    check("记忆四层：管理端与本人端分成两个接口（鉴权档才能被依赖树看见）",
          'MEMORY_ADMIN_SCOPES = ("global", "project")' in server_src
          and 'MEMORY_MINE_SCOPES = ("user", "conversation")' in server_src
          and '@app.post("/api/memory/mine")' in server_src,
          "合在一个接口里判 role，接口清单会把「本人可写」误报成管理员档")

    # 6) 归属由服务端强制：本人端不读客户端传的 owner_id
    mine_body = _function_body(server_src, "memory_save_mine")
    check("记忆四层：本人端归属由服务端强制（不读客户端 owner_id）",
          bool(mine_body) and "payload.owner_id" not in mine_body
          and 'user.get("username")' in mine_body,
          "归属能被客户端指定，四层分管等于没有")

    # 7) 删除默认软删
    delete_body = _method_body(store_src, "delete_memory")
    check("记忆四层：删除默认软删（deleted = 1），可恢复",
          "deleted = 1" in delete_body and "def restore_memory" in store_src,
          "硬删之后现场最容易后悔，且 memory_logs 只剩一条 delete")

    # 9) 新列索引必须建在**补列之后**：旧库 memories 没有 owner_id 时，索引写进 SCHEMA
    #    会让服务在升级那一刻直接起不来（实测 sqlite3.OperationalError: no such column）。
    #    自检用的是新建库，永远发现不了这一类缺陷——只有重启活体才会暴露。
    migrate_body = _method_body(store_src, "_migrate")
    check("记忆四层：新列索引建在补列之后（旧库升级不会因缺列起不来）",
          "idx_memories_owner" in migrate_body and "ADD COLUMN" in migrate_body,
          "索引写进 SCHEMA 会在旧库升级时炸；必须放 _migrate 的补列之后")

    # 10) 登记与口径
    check("记忆四层：D72 已登记，docs/16 §2 第 9 条已写四层",
          "| D72 |" in doc16 and "四层范围与优先级" in doc16,
          "缺 D72 或 §2 仍是两范围口径")


def check_credentials() -> None:
    """第 21 节：凭据卫生（ADR-D93）——口令只存哈希、密钥不进仓库、日志不外送原文。

    这一节守的是「上线前全检里那两个 P0」不再回来。它们有一个共同点：
    **功能完全正常，门禁全绿，只有人去翻配置文件才会发现**。所以必须用文本级断言钉死。
    """
    product = ROOT / "platform" / "product"
    cred_src = (product / "credentials.py").read_text(encoding="utf-8", errors="ignore") \
        if (product / "credentials.py").is_file() else ""
    common_src = (product / "api" / "common.py").read_text(encoding="utf-8", errors="ignore")
    server_src = (product / "server.py").read_text(encoding="utf-8", errors="ignore")
    embedder_src = (product / "embedder.py").read_text(encoding="utf-8", errors="ignore")
    env_text = (ROOT / "platform" / "config" / "equipment.env").read_text(encoding="utf-8", errors="ignore")
    secrets_path = ROOT / "platform" / "config" / "secrets.env"
    secrets_text = (secrets_path.read_text(encoding="utf-8", errors="ignore")
                    if secrets_path.is_file() else "")
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8", errors="ignore")
    doc16 = (ROOT / "docs" / "16-项目基线、口径与变更纪律.md").read_text(encoding="utf-8", errors="ignore")

    # 1) 口令必须是加盐哈希 + 常量时间比较
    check("凭据：口令走 PBKDF2 加盐哈希，且用 compare_digest 比较",
          "pbkdf2_hmac" in cred_src and "hmac.compare_digest" in cred_src
          and "PBKDF2_ITERATIONS = 600_000" in cred_src,
          "缺少 KDF 或常量时间比较")

    # 2) 格式损坏必须拒绝，不许回落明文（回落等于改坏一个字符就绕过口令）
    verify_body = _function_body(cred_src, "verify_password")
    check("凭据：哈希格式损坏时拒绝，不回落明文比较",
          "_STORED_RE" in cred_src and "return False, False" in verify_body,
          "格式校验缺失会让「改坏哈希串」变成绕过口令的路径")

    # 3) 登录不许再明文直比
    login_body = _function_body(server_src, "login")
    check("凭据：登录走 verify_password，不再用 != 明文直比",
          "verify_password(" in login_body and 'account["password"] !=' not in login_body,
          "登录处仍有明文比较")

    # 4) 会话密钥不许带公开默认值
    check("凭据：会话签名密钥不回落公开默认值（缺失即拒绝启动或用进程内随机）",
          'ENV.get("PRODUCT_SECRET", "equipment-governance' not in common_src
          and "WEAK_PRODUCT_SECRETS" in common_src
          and "PRODUCT_SECRET_REQUIRED" in common_src,
          "带默认值的 ENV.get 等于把签名密钥写在源码里")

    # 5) 对外视图不许给密钥原文片段
    check("凭据：模型配置对外只给指纹，不给密钥前后缀",
          'key[:4] + "****"' not in embedder_src and "key_fingerprint" in embedder_src,
          "前后缀拼起来就是 8 个字符，属于部分泄漏")

    # 6) 凭据必须在 secrets.env（ADR-D97），且不得有明文口令
    plain = re.search(r"^PRODUCT_USERS=.*:(admin123|audit123|guest123)\b", secrets_text, re.M)
    check("凭据：secrets.env 的 PRODUCT_USERS 已全部为哈希",
          plain is None, "仍有明文口令：" + (plain.group(0)[:40] if plain else ""))
    check("凭据：equipment.env 里不再出现凭据键（已拆分到 secrets.env）",
          "PRODUCT_USERS=" not in env_text and "PRODUCT_SECRET=" not in env_text.replace("PRODUCT_SECRET_REQUIRED=", ""),
          "主配置里仍有凭据键，拆分没落干净")

    # 7) 会话密钥不是弱值
    weak = re.search(r'^PRODUCT_SECRET=(equipment-governance-2026-hys|equipment-governance-secret)?\s*$',
                     secrets_text, re.M)
    check("凭据：secrets.env 的 PRODUCT_SECRET 不是已知弱值", weak is None,
          "仍是曾提交进仓库的弱密钥")

    # 8) env 必须被 gitignore 覆盖（否则下次又会提交）
    check("凭据：.gitignore 覆盖 platform/config/equipment.env 与 secrets.env",
          "platform/config/equipment.env" in gitignore and "platform/config/secrets.env" in gitignore,
          "缺忽略规则")
    check("凭据：secrets.env.template 存在且不含真实密钥",
          (ROOT / "platform" / "config" / "secrets.env.template").is_file()
          and "sk-" not in (ROOT / "platform" / "config" / "secrets.env.template").read_text(
              encoding="utf-8", errors="ignore"),
          "模板缺失或含真值")

    # 9) 交付包里的配置不许含真实模型密钥
    leaked = []
    for path in (ROOT / "deploy").rglob("equipment.env"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"^MODEL_CHAT_API_KEY=sk-", text, re.M):
            leaked.append(path.relative_to(ROOT).as_posix())
    check("凭据：交付包内的 equipment.env 不含真实模型密钥", not leaked,
          "；".join(leaked[:3]))

    # 10) 越权（上线前全检已取证的三处）：归属必须由服务端核验
    conv_body = _function_body(server_src, "conversation_messages")
    check("越权：会话消息按归属校验（不再只凭 conversation_id 直读）",
          "get_conversation(" in conv_body and 'user.get("username")' in conv_body,
          "直接 list_messages 等于任何登录用户可读他人会话")

    mine_body = _function_body(server_src, "memory_save_mine")
    check("越权：会话记忆归属由服务端核验（不取客户端 project 当 owner）",
          "get_conversation(" in mine_body and "只能给本人的会话写记忆" in mine_body,
          "客户端能指定 owner_id 就能往他人会话塞记忆")

    write_body = _function_body(server_src, "_memory_write")
    check("越权：记忆更新校验归属与软删状态",
          "allowed_scopes" in write_body and "只能修改自己的记忆" in write_body
          and "deleted" in write_body,
          "只按 payload.id 取行就改，等于带别人的 id 就能改写")

    # 11) 登记
    check("凭据：D93 已登记", "| D93 |" in doc16, "docs/16 缺 D93")


def check_bat_line_endings() -> None:
    """根目录批处理的行尾必须是 CRLF（2026-10-27 实测事故）。

    `启动装备数据治理.bat` 曾是 **LF 行尾 + UTF-8 中文 + `chcp 65001`**：cmd 按字节读批处理、
    按当前代码页解码，LF 行尾下切代码页会让读取位置错位——把 `rem` 注释的**半截**
    （「自动回落纯混合排序（不报错），」）当成命令执行，末行 `"...python.exe" "...serve.py"`
    被截成只剩 python.exe，直接进了 REPL。`启动演示系统.bat` 一直是 CRLF，从未出过这问题。
    这条只查根目录的 .bat（交付树里没有别的批处理），编辑后必须 `CRLF=n / 裸LF=0`。
    """
    print("\n=== 22. 批处理行尾（Windows 专属）===")
    files = sorted(ROOT.glob("*.bat"))
    bad = []
    for path in files:
        raw = path.read_bytes()
        lf = raw.count(b"\n") - raw.count(b"\r\n")
        if lf:
            bad.append(f"{path.name} 裸LF={lf}")
    check("根目录批处理行尾统一 CRLF（LF + 中文会让 cmd 错位执行）", not bad,
          "；".join(bad) if bad else f"{len(files)} 个文件全部 CRLF")


def main() -> int:
    print("漂移检查（文档 / 代码 / 线上）")
    check_dsl_set()
    check_doc_refs()
    check_code_refs()
    check_model_offline_config()
    check_biz_query()
    check_assets()
    check_intake()
    check_params()
    check_interfaces()
    check_audit()
    check_backup()
    check_eval_metrics()
    check_eval_alerts()
    check_release_gates()
    check_coverage_probes()
    check_audit_archive()
    check_offline_gate()
    check_retrieval_index()
    check_api_split()
    check_memory_scopes()
    check_credentials()
    check_bat_line_endings()
    if "--online" in sys.argv:
        check_online()
    print(f"\n漂移检查结束：{checks} 项，失败 {len(failures)} 项")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
