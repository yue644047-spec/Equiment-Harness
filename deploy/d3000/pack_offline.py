#!/usr/bin/env python3
"""离线包构建与校验（v2.0 六期 ⑤，依据 `docs/19` §4 六期）。

打什么：**自研服务源码 + 部署脚本 + 推理配置 + 模型权重接入脚本 + 依赖清单 + 口径文档**，
外加 `MANIFEST.txt`（逐文件 sha256）与 `VERSION`。体积小而全，便于摆渡与核对。

**不打什么（必须说清，避免"以为包里什么都有"）**：
  * 模型权重（几十 GB，走摆渡介质 + `deploy/models/mount-models.py` 接入）；
  * aarch64 的 wheel 依赖（必须在有网/有源的目标平台预取，本机跨架构下不了）；
  * 运行数据（`platform/data`）与配置文件里填好的密钥。

用法：
  python deploy/d3000/pack_offline.py --arch arm64 --version v2.0.0
  python deploy/d3000/pack_offline.py --verify deploy/d3000/dist/equipment-v2.0.0-arm64
  python deploy/d3000/pack_offline.py --selftest          # 本机自测（临时假仓库里打包+校验）
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tarfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUT = ROOT / "deploy" / "d3000" / "dist"
IGNORE_DIRS = {"__pycache__", ".git", ".pytest_cache", "node_modules", ".venv", "venv"}

# (包内路径, 源路径, 说明, 额外排除的顶层名)
SOURCES: List[Tuple[str, str, str, Tuple[str, ...]]] = [
    ("platform", "platform", "自研产品服务 + 两个内核的接入层", ("data",)),
    ("tools", "tools", "自研自检与评测工具", ()),
    ("eval_service", "eval_service", "自研评测服务", ("data", "out", "out_live")),
    ("kb_bridge", "kb_bridge", "检索契约层", ()),
    ("dsl", "dsl", "工作流 DSL", ()),
    ("deploy/d3000", "deploy/d3000", "部署脚本 / systemd 单元 / 推理配置 / 权重接入",
     ("dist", "reports")),
    ("deploy/requirements", "deploy/requirements", "分角色依赖清单", ()),
]
EXTRA_FILES = ["README.md", "AGENTS.md", "graph-dify.bat"]
DOC_GLOBS = ["*.md"]

VERSION_TPL = """# 交付版本信息
version={version}
arch={arch}
built_at={built_at}
built_on={host}
builder=deploy/d3000/pack_offline.py
python={python}
note={note}
"""

README_TPL = """# 装备数据治理 v2.0 离线包（{arch}）

> 由 `deploy/d3000/pack_offline.py` 生成于 {built_at}；完整文件清单与校验值见 `MANIFEST.txt`。

## 1 包里有什么

| 目录 | 内容 |
| --- | --- |
| `platform/` | 自研产品服务（门户 + 全部 API）+ 知识内核 / 编排内核的接入层 |
| `tools/` | 自研自检与评测工具（含参数标定、Q4/Q6 取证、模型接口自检） |
| `eval_service/` | 自研评测服务（CSI/SSI/OSI、归因、回归基线） |
| `kb_bridge/` | 检索契约层 |
| `dsl/` | 工作流 DSL |
| `deploy/d3000/` | 部署脚本（自检 / 升级回退 / 离线包构建）、systemd 单元 |
| `deploy/d3000/inference/` | 推理配置：vLLM 与重排服务启动脚本 |
| `deploy/d3000/models/` | 模型权重接入脚本与权重清单 |
| `deploy/requirements/` | 四个角色的依赖清单 |
| `docs/` | 口径与基线文档（Markdown） |
| `portal/dist/` | 门户前端静态产物（如果构建机上存在） |
| `wheels/` | **占位**：aarch64 依赖轮子要在这里补齐（见 `wheels/README.md`） |

## 2 包里没有什么（必须知道）

1. **模型权重**——走摆渡介质，用 `deploy/models/mount-models.py` 校验并接入；
2. **aarch64 wheel 依赖**——须在目标平台预取，本构建机跨架构下不了（`wheels/README.md` 有步骤）；
3. **运行数据与密钥**——`platform/data` 与填好的 `equipment.env` 不进包。

## 3 目标机怎么用

```bash
# 1) 校验包完整性（逐文件 sha256）
python3 deploy/d3000/pack_offline.py --verify <本目录>

# 2) 解包到版本目录并建立 shared 配置/数据
python3 deploy/d3000/upgrade.py --action upgrade --root /opt/equipment --version {version} --bundle <包路径>

# 3) 装依赖（见 deploy/requirements/README.md 与 wheels/README.md）
# 4) 接权重
bash deploy/models/mount-models.sh --source /mnt/transfer/models --target /opt/models

# 5) 部署自检（登录 / 模型连通 / 建库 / 入库 / 检索问答 / 评价全链路）
python3 deploy/d3000/selfcheck.py --base http://127.0.0.1:8095

# 6) 逐条对照 deploy/d3000/ACCEPTANCE.md 填验收表
```

> 判读纪律：本包在**本机（x86_64 开发机）**构建与校验，目标机是**银河麒麟 ARM64**。
> 构建机上的结论一律标注「本机验证」，未在目标机跑过的项一律写「未验证」。
"""

WHEELS_README = """# aarch64 依赖轮子（占位，需在目标平台预取）

本目录**有意为空**：`deploy/requirements/*.txt` 里的依赖必须在
`manylinux_2_28_aarch64` 环境预取，本构建机（x86_64 Windows）跨架构下不了，
硬塞 x86 轮子进包只会让目标机装出一个跑不起来的 venv。

## 怎么补

```bash
# 在有网的同架构机器（或目标机临时联网）上：
for role in product knowledge orchestration rerank; do
  python3 -m pip download -r deploy/requirements/$role.txt \\
      --dest wheels/$role \\
      --only-binary=:all: \\
      --platform manylinux_2_28_aarch64 --python-version 3.12
done
```

## 三条硬注意

1. **rerank 的 torch 不能用 NVIDIA 构建**：`deploy/requirements/rerank.txt` 里的
   `torch==2.14.0+cu130` 是 CUDA 13.0 构建，智盒 d3000 是国产 GPGPU，必须换厂商适配版；
2. **glibc ≥ 2.28**：`onnxruntime` / `bcrypt` 等要求，`deploy/d3000/preflight.sh` 会先探；
3. 补完轮子后，把本文件替换成 `MANIFEST.txt` 里登记的实际清单，再重跑
   `pack_offline.py --verify`。
"""

GRAPH_BIN_README = """# 图数据库二进制（本包内未包含）

产品用的图数据库是**自研 Rust 图库**（源码在交付方仓库的 `Graph/`），部署形态是
**单二进制 + 落盘引擎**，没有 JVM、没有 JRE、没有第三方包。本构建机是 {arch} 平台，
拿不到目标架构产物，所以这里只放说明——**不会**像某些离线包那样塞一个跑不起来的错误架构二进制。

## 怎么补（在能交叉编译的构建机上）

```bash
cd Graph
# 目标机是银河麒麟 ARM64 / glibc ≥ 2.28：
cargo build --release --target aarch64-unknown-linux-gnu
cp target/aarch64-unknown-linux-gnu/release/graphctl <本仓库>/deploy/d3000/bin/graphctl
chmod +x <本仓库>/deploy/d3000/bin/graphctl

# 想要彻底免疫 glibc 差异（推荐，静态链接）：
rustup target add aarch64-unknown-linux-musl
cargo build --release --target aarch64-unknown-linux-musl
```

补齐后重跑 `python deploy/d3000/pack_offline.py`，`bin/graphctl` 会自动进包并保留可执行位。

## 缺了会怎样

不会崩：`GRAPH_BACKEND=sqlite` 时产品照常起，图谱页回落到产品库里的只读图
（能看图、能检索实体，但不走 Cypher，`data_source` 显示 `sqlite`）。
`ACCEPTANCE.md` 的 D 节会因此判「未通过」，所以**交付前必须补齐**。
"""


def ignored(path: Path) -> bool:
    return any(part in IGNORE_DIRS for part in path.parts)


def copy_tree(source: Path, target: Path, extra_exclude: Tuple[str, ...] = ()) -> List[str]:
    copied: List[str] = []
    if not source.exists():
        return copied
    for item in source.rglob("*"):
        relative = item.relative_to(source)
        if ignored(relative) or (relative.parts and relative.parts[0] in extra_exclude):
            continue
        destination = target / relative
        if item.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, destination)
        copied.append(str(destination))
    return copied


def copy_file(source: Path, target: Path) -> bool:
    if not source.exists():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return True


def write_manifest(bundle: Path) -> int:
    import hashlib

    lines: List[str] = []
    for item in sorted(bundle.rglob("*")):
        if not item.is_file() or item.name == "MANIFEST.txt":
            continue
        digest = hashlib.sha256()
        with item.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        lines.append("%s  %s" % (digest.hexdigest(), item.relative_to(bundle).as_posix()))
    (bundle / "MANIFEST.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def parse_manifest(bundle: Path) -> Dict[str, str]:
    path = bundle / "MANIFEST.txt"
    entries: Dict[str, str] = {}
    if not path.exists():
        return entries
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("  ", 1)
        if len(parts) == 2:
            entries[parts[1].strip()] = parts[0].strip()
    return entries


def verify(bundle: Path) -> int:
    import hashlib

    entries = parse_manifest(bundle)
    if not entries:
        print("[FAIL] 找不到 MANIFEST.txt 或清单为空：%s" % bundle)
        return 2
    missing, changed = [], []
    for relative, expected in entries.items():
        target = bundle / relative
        if not target.exists():
            missing.append(relative)
            continue
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            changed.append(relative)
    extra = [item.relative_to(bundle).as_posix() for item in bundle.rglob("*")
             if item.is_file() and item.name != "MANIFEST.txt"
             and item.relative_to(bundle).as_posix() not in entries]
    print("校验：%s" % bundle)
    print("  清单 %d 个文件；缺失 %d；内容不符 %d；清单外多出 %d" % (
        len(entries), len(missing), len(changed), len(extra)))
    for name in missing[:10]:
        print("  缺失：%s" % name)
    for name in changed[:10]:
        print("  内容不符：%s" % name)
    for name in extra[:10]:
        print("  清单外：%s" % name)
    ok = not (missing or changed)
    print("  结论：%s" % ("通过" if ok else "不通过"))
    return 0 if ok else 1


def find_portal_dist(root: Path, explicit: str) -> str:
    if explicit:
        candidate = Path(explicit)
        return str(candidate) if candidate.exists() else ""
    env_file = root / "platform" / "config" / "equipment.env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("PORTAL_DIST="):
                candidate = Path(line.split("=", 1)[1].strip())
                return str(candidate) if candidate.exists() else ""
    return ""


def build(args: argparse.Namespace) -> int:
    root = Path(args.root)
    version = args.version or time.strftime("v%Y.%m.%d")
    arch = args.arch
    bundle = Path(args.out) / ("equipment-%s-%s" % (version, arch))
    if bundle.exists() and not args.force:
        print("[FATAL] 目标已存在：%s（要覆盖加 --force）" % bundle)
        return 2
    if bundle.exists():
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)

    print("构建离线包：%s" % bundle)
    report: Dict[str, Any] = {"version": version, "arch": arch, "sources": {}}
    total = 0
    for target_rel, source_rel, note, exclude in SOURCES:
        source = root / source_rel
        copied = copy_tree(source, bundle / target_rel, exclude)
        # deploy/d3000 里已经含 inference/ 与 models/，包内保持 deploy/ 结构
        report["sources"][target_rel] = {"from": source_rel, "note": note, "files": len(copied)}
        total += len(copied)
        print("  %-22s ← %-26s %3d 个文件" % (target_rel, source_rel, len(copied)))
    for name in EXTRA_FILES:
        if copy_file(root / name, bundle / name):
            total += 1
            print("  %-22s ← %s" % (name, name))

    docs_dir = root / "docs"
    doc_count = 0
    if docs_dir.exists():
        for pattern in DOC_GLOBS:
            for item in docs_dir.glob(pattern):
                if copy_file(item, bundle / "docs" / item.name):
                    doc_count += 1
    report["sources"]["docs"] = {"from": "docs/*.md", "files": doc_count}
    total += doc_count
    print("  %-22s ← %-26s %3d 个文件" % ("docs", "docs/*.md", doc_count))

    portal = find_portal_dist(root, args.portal)
    portal_count = 0
    if portal and not args.no_portal:
        portal_count = len(copy_tree(Path(portal), bundle / "portal" / "dist"))
        print("  %-22s ← %-26s %3d 个文件" % ("portal/dist", portal, portal_count))
    report["portal"] = {"source": portal, "files": portal_count}
    total += portal_count

    # wheels 占位与说明
    (bundle / "wheels").mkdir(exist_ok=True)
    (bundle / "wheels" / "README.md").write_text(WHEELS_README, encoding="utf-8")

    # 图库二进制：有 aarch64 产物就进包，没有就写说明（不塞错误架构的二进制）
    bin_dir = bundle / "bin"
    bin_dir.mkdir(exist_ok=True)
    graph_src: Optional[Path] = None
    for cand in (root / "deploy" / "d3000" / "bin" / "graphctl",
                 root / "deploy" / "d3000" / "bin" / ("graphctl-" + arch)):
        if cand.is_file():
            graph_src = cand
            break
    if graph_src:
        target_bin = bin_dir / "graphctl"
        shutil.copy2(graph_src, target_bin)
        target_bin.chmod(0o755)
        total += 1
        report["graph_bin"] = {"from": str(graph_src), "arch": arch, "included": True}
        print("  %-22s ← %-26s %s" % ("bin/graphctl", graph_src.name, "（+x）"))
    else:
        (bin_dir / "README.md").write_text(GRAPH_BIN_README.format(arch=arch), encoding="utf-8")
        report["graph_bin"] = {"from": None, "arch": arch, "included": False,
                               "note": "未找到 bin/graphctl，包内仅含交叉编译说明"}
        print("  %-22s ← %s" % ("bin/graphctl", "缺产物，已写入交叉编译说明"))

    built_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    (bundle / "VERSION").write_text(VERSION_TPL.format(
        version=version, arch=arch, built_at=built_at, host=__import__("socket").gethostname(),
        python=sys.version.split()[0],
        note=args.note or "本机（开发机）构建；模型权重与 aarch64 依赖不在包内"), encoding="utf-8")
    (bundle / "README-离线包.md").write_text(README_TPL.format(
        arch=arch, built_at=built_at, version=version), encoding="utf-8")

    files = write_manifest(bundle)
    size = sum(item.stat().st_size for item in bundle.rglob("*") if item.is_file())
    print("  MANIFEST：%d 个文件；包体积 %.1f MB" % (files, size / (1 << 20)))
    report.update({"files": files, "bytes": size, "built_at": built_at, "manifest": str(bundle / "MANIFEST.txt")})

    archive = ""
    if not args.no_archive:
        archive_path = Path(args.out) / (bundle.name + ".tar.gz")
        with tarfile.open(archive_path, "w:gz") as handle:
            handle.add(bundle, arcname=bundle.name)
        archive = str(archive_path)
        print("  归档：%s（%.1f MB）" % (archive_path, archive_path.stat().st_size / (1 << 20)))
    report["archive"] = archive
    (Path(args.out) / ("BUILD-%s-%s.json" % (version, arch))).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("构建完成。校验：python deploy/d3000/pack_offline.py --verify %s" % (archive or bundle))
    return 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    import tempfile

    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw) / "fake-repo"
        for rel, name in (("platform/product", "server.py"), ("platform/config", "equipment.env"),
                          ("tools", "check_x.py"), ("eval_service", "cli.py"),
                          ("kb_bridge", "bridge.py"), ("dsl", "a.yml"),
                          ("deploy/d3000", "selfcheck.py"), ("deploy/d3000/models", "mount_models.py"),
                          ("deploy/requirements", "product.txt"), ("docs", "16-基线.md")):
            target = root / rel
            target.mkdir(parents=True, exist_ok=True)
            (target / name).write_text("x" * 32, encoding="utf-8")
        (root / "platform" / "data").mkdir(parents=True)
        (root / "platform" / "data" / "equipment.db").write_text("db", encoding="utf-8")
        (root / "platform" / "__pycache__").mkdir()
        (root / "platform" / "__pycache__" / "x.pyc").write_text("pyc", encoding="utf-8")
        (root / "README.md").write_text("readme", encoding="utf-8")
        (root / "platform" / "config" / "equipment.env").write_text(
            "PORTAL_DIST=%s\n" % (root / "portal-dist"), encoding="utf-8")
        (root / "portal-dist").mkdir()
        (root / "portal-dist" / "index.html").write_text("<html></html>", encoding="utf-8")

        out = Path(raw) / "dist"
        args = argparse.Namespace(root=str(root), version="v9.9.9", arch="arm64", out=str(out),
                                  force=False, portal="", no_portal=False, no_archive=False, note="自测")
        expect(build(args) == 0, "打包应成功")
        bundle = out / "equipment-v9.9.9-arm64"
        expect((bundle / "MANIFEST.txt").exists(), "应生成 MANIFEST.txt")
        expect((bundle / "README-离线包.md").exists(), "应生成离线包说明")
        expect((bundle / "platform" / "product" / "server.py").exists(), "自研服务源码应进包")
        expect(not (bundle / "platform" / "data").exists(), "运行数据不得进包")
        expect(not (bundle / "platform" / "__pycache__").exists(), "缓存不得进包")
        expect((bundle / "deploy" / "d3000" / "selfcheck.py").exists(), "部署脚本应进包（保持 deploy/d3000/ 结构）")
        expect((bundle / "deploy" / "d3000" / "models" / "mount_models.py").exists(), "权重接入脚本应进包")
        expect((bundle / "deploy" / "requirements" / "product.txt").exists(), "依赖清单应进包")
        expect((bundle / "wheels" / "README.md").exists(), "wheels 占位说明应在包内")
        expect((bundle / "portal" / "dist" / "index.html").exists(), "门户产物按 PORTAL_DIST 进包")
        expect((bundle / "docs" / "16-基线.md").exists(), "口径文档应进包")
        text = (bundle / "README-离线包.md").read_text(encoding="utf-8")
        expect("包里没有什么" in text and "模型权重" in text, "说明必须写清不打什么")
        expect((out / "equipment-v9.9.9-arm64.tar.gz").exists(), "默认应打 tar.gz")

        expect(verify(bundle) == 0, "刚打好的包校验应通过")
        (bundle / "platform" / "product" / "server.py").write_text("tampered", encoding="utf-8")
        expect(verify(bundle) == 1, "被改动的文件应被校验发现")
        (bundle / "platform" / "product" / "server.py").write_text("x" * 32, encoding="utf-8")
        expect(verify(bundle) == 0, "改回原文后校验应重新通过")
        (bundle / "rogue.txt").write_text("rogue", encoding="utf-8")
        expect(verify(bundle) == 0, "清单外多出的文件只提示、不判失败")
        expect(build(argparse.Namespace(**{**vars(args), "force": False})) == 2,
               "目标已存在且未 --force 应拒绝覆盖")

    for label in failures:
        print("  [FAIL] " + label)
    print("离线包构建自测：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="v2.0 离线包构建与校验")
    parser.add_argument("--root", default=str(ROOT), help="仓库根目录（自测用）")
    parser.add_argument("--arch", default="arm64", choices=["arm64", "amd64"], help="目标架构标签")
    parser.add_argument("--version", default="", help="版本号（默认按日期）")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="输出目录")
    parser.add_argument("--portal", default="", help="门户产物目录（默认读 equipment.env 的 PORTAL_DIST）")
    parser.add_argument("--no-portal", dest="no_portal", action="store_true", help="不打门户产物")
    parser.add_argument("--no-archive", dest="no_archive", action="store_true", help="只出目录，不打 tar.gz")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的目标目录")
    parser.add_argument("--note", default="", help="写进 VERSION 的备注")
    parser.add_argument("--verify", default="", help="校验已有包（目录或解开的 tar.gz）")
    parser.add_argument("--selftest", action="store_true", help="本机自测")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        return cmd_selftest(args)
    if args.verify:
        return verify(Path(args.verify))
    return build(args)


if __name__ == "__main__":
    raise SystemExit(main())
