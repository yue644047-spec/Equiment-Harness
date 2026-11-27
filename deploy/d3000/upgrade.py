#!/usr/bin/env python3
"""版本升级四步与回退（v2.0 六期 ⑥，依据 `docs/19` §4 六期）。

四步（每一步都可单独失败、失败可退回）：
  1. **停机**  `systemctl stop equipment-product equipment-rerank`
  2. **替换**  备份当前指针 → 解包/登记新版本 → 切换 `current` 指针（**不动配置与数据**）
  3. **自检**  起服务 → 跑 `deploy/d3000/selfcheck.py` 全链路
  4. **回归**  跑固定题集回归（黄金集），与基线比
任一步失败 → **自动回退**到上一版本并重新自检（`--no-rollback-on-*` 可关掉自动回退）。

为什么用 Python 而不是 bash：目标机（银河麒麟）一定装了 python3（产品本身就需要），
而 bash 脚本在本机开发环境无法执行——用 Python 写，**四步流程能在本机完整演练**，
演练记录就是这条交付项的验证证据。

目录约定（与 `deploy/d3000/README.md` 一致）：
  <root>/releases/<version>/     每个版本一份完整内容
  <root>/current                 指向在用版本的指针（POSIX 用软链；Windows 用 current.txt）
  <root>/shared/config/          配置（升级不动它）
  <root>/shared/data/            数据（升级不动它）
  <root>/state/history.jsonl     升级/回退历史

用法：
  python3 deploy/d3000/upgrade.py --action status   --root /opt/equipment
  python3 deploy/d3000/upgrade.py --action upgrade  --root /opt/equipment --bundle /tmp/equipment-v2.0.1.tar.gz
  python3 deploy/d3000/upgrade.py --action rollback --root /opt/equipment
  python3 deploy/d3000/upgrade.py --action upgrade --dry-run      # 只打印计划
  python3 deploy/d3000/upgrade.py --selftest                      # 本机演练（不碰服务）
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_ROOT = Path("/opt/equipment")
SERVICES = ["equipment-product", "equipment-rerank"]
COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".git", "node_modules", "data", "*.log")


# ----------------------------------------------------------------- 基础设施

class Runner:
    """跑外部命令。`--dry-run` 时只打印不执行；`--no-systemctl` 时跳过服务管理。"""

    def __init__(self, dry_run: bool = False, systemctl: bool = True, log: Optional[List[str]] = None):
        self.dry_run = dry_run
        self.systemctl = systemctl
        self.log = log if log is not None else []

    def record(self, text: str) -> None:
        self.log.append(text)
        print("  " + text)

    def shell(self, argv: List[str], what: str) -> bool:
        self.record("%s：%s" % (what, " ".join(argv)))
        if self.dry_run:
            return True
        try:
            done = subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=1800)
        except (OSError, subprocess.SubprocessError) as exc:
            self.record("  ↑ 执行失败：%s" % exc)
            return False
        return done.returncode == 0

    def capture(self, argv: List[str]) -> Dict[str, Any]:
        """跑一条命令并取回 stdout。

        刻意**不用管道**：DSH 受限模式下子进程开不了命名管道（会 EPERM），
        所以把 stdout 落到临时文件再读——Windows 与银河麒麟都成立。
        """
        if self.dry_run:
            return {"returncode": 0, "stdout": "(dry-run)", "argv": argv}
        import tempfile
        handle = tempfile.NamedTemporaryFile("w+", suffix=".out", delete=False, encoding="utf-8")
        handle.close()
        try:
            with open(handle.name, "w", encoding="utf-8") as sink:
                done = subprocess.run(argv, stdout=sink, stderr=subprocess.STDOUT, timeout=7200)
            text = Path(handle.name).read_text(encoding="utf-8", errors="replace")
            return {"returncode": done.returncode, "stdout": text, "argv": argv}
        except (OSError, subprocess.SubprocessError) as exc:
            return {"returncode": 127, "stdout": "执行失败：%s" % exc, "argv": argv}
        finally:
            try:
                Path(handle.name).unlink()
            except OSError:
                pass


def pointer_path(root: Path) -> Path:
    return root / "current"


def read_pointer(root: Path) -> str:
    """读「当前版本」。POSIX 上 `current` 是软链；Windows 上退化成 current.txt。"""
    link = pointer_path(root)
    if link.is_symlink():
        return os.path.basename(os.readlink(link))
    text = root / "current.txt"
    if text.exists():
        return text.read_text(encoding="utf-8").strip()
    if link.exists() and link.is_file():
        return link.read_text(encoding="utf-8").strip()
    return ""


def write_pointer(root: Path, version: str) -> str:
    """切换当前版本指针。软链可用就用软链（原子切换），否则用文本指针。"""
    target = root / "releases" / version
    link = pointer_path(root)
    note = ""
    try:
        if link.is_symlink() or link.exists():
            if link.is_symlink():
                link.unlink()
            elif link.is_file():
                link.unlink()
            else:
                shutil.rmtree(link)
        os.symlink(target, link)
        note = "current → %s（软链）" % version
    except (OSError, NotImplementedError, AttributeError) as exc:
        (root / "current.txt").write_text(version, encoding="utf-8")
        note = "current.txt = %s（本平台不支持软链，退化为文本指针：%s）" % (version, exc)
    return note


def history_file(root: Path) -> Path:
    return root / "state" / "history.jsonl"


def append_history(root: Path, record: Dict[str, Any]) -> None:
    path = history_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    record.setdefault("at", time.strftime("%Y-%m-%dT%H:%M:%S"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def load_history(root: Path) -> List[Dict[str, Any]]:
    path = history_file(root)
    if not path.exists():
        return []
    items: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return items


# ----------------------------------------------------------------- 四步

def step_stop(runner: Runner) -> bool:
    ok = True
    for service in SERVICES:
        if not runner.systemctl:
            runner.record("跳过停机（--no-systemctl）：%s" % service)
            continue
        ok = runner.shell(["systemctl", "stop", service], "停机") and ok
    return ok


def step_start(runner: Runner) -> bool:
    ok = True
    for service in reversed(SERVICES):
        if not runner.systemctl:
            runner.record("跳过启动（--no-systemctl）：%s" % service)
            continue
        ok = runner.shell(["systemctl", "start", service], "起服务") and ok
    return ok


def _split_cmd(cmd: Any) -> List[str]:
    """把命令行拆成 argv。演练时直接传列表（避免 Windows 反斜杠被 shlex 吃掉）。"""
    if isinstance(cmd, (list, tuple)):
        return [str(item) for item in cmd]
    return shlex.split(str(cmd), posix=(os.name != "nt"))


def step_swap(root: Path, version: str, bundle: str, runner: Runner) -> Dict[str, Any]:
    """替换：备份指针 → 落地新版本 → 切指针。配置与数据（shared/）不参与替换。"""
    releases = root / "releases"
    target = releases / version
    previous = read_pointer(root)
    result: Dict[str, Any] = {"previous": previous, "version": version, "target": str(target)}

    if target.exists() and not runner.dry_run:
        result["reused"] = True
        runner.record("版本目录已存在，直接复用：%s" % target)
    else:
        if not runner.dry_run:
            releases.mkdir(parents=True, exist_ok=True)
        source = Path(bundle) if bundle else None
        if source is None:
            runner.record("未提供 --bundle：假定 %s 已由摆渡/解压在位" % target)
        elif source.is_dir():
            runner.record("复制版本目录：%s → %s" % (source, target))
            if not runner.dry_run:
                shutil.copytree(source, target, ignore=COPY_IGNORE, dirs_exist_ok=True)
        elif source.is_file() and _looks_like_tar(source):
            runner.record("解包版本包：%s → %s" % (source, target))
            if not runner.dry_run:
                stage = root / "state" / ("staging-" + version)
                if stage.exists():
                    shutil.rmtree(stage)
                stage.mkdir(parents=True, exist_ok=True)
                with tarfile.open(source, "r:*") as archive:
                    try:
                        archive.extractall(stage, filter="data")   # Python 3.12+：拒绝危险成员
                    except TypeError:                              # 老解释器没有 filter 参数
                        archive.extractall(stage)
                # 包内常见的两层结构：equipment-<版本>/ 或直接 platform/ + deploy/
                inner = _bundle_root(stage)
                if target.exists():
                    shutil.rmtree(target)
                shutil.move(str(inner), str(target))
                shutil.rmtree(stage, ignore_errors=True)
        else:
            runner.record("无法识别的版本来源：%s（应为目录或 .tar.gz）" % source)
            return {**result, "ok": False, "error": "版本来源不可识别"}

    if not runner.dry_run and not target.exists():
        return {**result, "ok": False, "error": "版本目录不存在：%s" % target}

    # 配置与数据：只在首次部署时放置，升级不覆盖
    config = root / "shared" / "config"
    data = root / "shared" / "data"
    if not runner.dry_run:
        config.mkdir(parents=True, exist_ok=True)
        data.mkdir(parents=True, exist_ok=True)
        template = target / "platform" / "config" / "equipment.d3000.env.template"
        if template.exists() and not (config / "equipment.env").exists():
            shutil.copy2(template, config / "equipment.env")
            runner.record("首次部署：已从模板生成 %s（请按 03-配置填写清单.md 填必填项）" % (config / "equipment.env"))
        env_path = config / "equipment.env"
        if env_path.exists() and "<必填" in env_path.read_text(encoding="utf-8", errors="replace"):
            runner.record("★ %s 里仍有 <必填> 占位未填——**自检与回归会因此失败**，"
                          "先按 03-配置填写清单.md 填完再升级" % env_path)

    if runner.dry_run:
        runner.record("切换指针：current → %s" % version)
    else:
        runner.record(write_pointer(root, version))
    return {**result, "ok": True}


def _looks_like_tar(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith(".tar") or name.endswith(".tar.gz") or name.endswith(".tgz")


def _bundle_root(stage: Path) -> Path:
    """在解包暂存目录里找出「版本根」：唯一一层子目录，或暂存目录本身。"""
    entries = [item for item in stage.iterdir() if not item.name.startswith(".")]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    if (stage / "platform").exists() or (stage / "deploy").exists() or (stage / "MANIFEST.txt").exists():
        return stage
    dirs = [item for item in entries if item.is_dir()]
    return dirs[0] if dirs else stage


def step_selfcheck(runner: Runner, root: Path, args: argparse.Namespace) -> Dict[str, Any]:
    if args.selfcheck_cmd:
        argv = _split_cmd(args.selfcheck_cmd)
    else:
        python = sys.executable
        argv = [python, str(root / "current" / "deploy" / "d3000" / "selfcheck.py"),
                "--base", args.base, "--out", str(root / "state" / "reports")]
    outcome = runner.capture(argv)
    passed = outcome["returncode"] == 0
    runner.record("自检 %s（退出码 %s）" % ("通过" if passed else "不通过", outcome["returncode"]))
    return {"ok": passed, "argv": argv, "returncode": outcome["returncode"],
            "output_tail": "\n".join(outcome["stdout"].splitlines()[-25:])}


def step_regression(runner: Runner, root: Path, args: argparse.Namespace) -> Dict[str, Any]:
    """第 4 步：回归。

    默认判据 = **固定题集（黄金集）跑一遍新产品版本**，两条门：
      ① 出现空回答 / 链路报错即不通过（`--fail-on-error`）；
      ② 与上一版本的基线比：报错数、未命中数不得增加，首字 P95 不得超 1.5 倍（`--fail-on-regression`）。
    基线文件 `state/regression-baseline.json` 由每次健康回归自动更新，
    所以第一次升级只有门①，之后两门都生效。
    """
    if args.regression_cmd:
        argv = _split_cmd(args.regression_cmd)
    else:
        current = root / "current"
        bench = current / "tools" / "bench_calibration.py"
        if not bench.exists():
            runner.record("没有固定题集回归工具，跳过回归：%s" % bench)
            return {"ok": True, "skipped": True, "reason": "回归工具不存在"}
        baseline = root / "state" / "regression-baseline.json"
        argv = [sys.executable, str(bench), "--run", "--engine", "product",
                "--base", args.base, "--out", str(root / "state" / "reports"),
                "--fail-on-error", "--fail-on-regression",
                "--write-baseline", str(baseline)]
        env_file = root / "shared" / "config" / "equipment.env"
        if env_file.exists():
            argv += ["--env-file", str(env_file)]
        if baseline.exists():
            argv += ["--compare", str(baseline)]
        else:
            runner.record("首次回归：暂无基线，本次通过后自动成为基线（%s）" % baseline)
    outcome = runner.capture(argv)
    passed = outcome["returncode"] == 0
    runner.record("回归 %s（退出码 %s）" % ("通过" if passed else "不通过", outcome["returncode"]))
    return {"ok": passed, "argv": argv, "returncode": outcome["returncode"],
            "output_tail": "\n".join(outcome["stdout"].splitlines()[-25:])}


def previous_version(root: Path) -> str:
    """上一版本 = 最近一次升级记录里的 `previous`（只要不等于当前在用版本）。

    这样即使那次升级最后失败了（它同样记了 previous），回退目标也是**升级前**那版。
    """
    current = read_pointer(root)
    for record in reversed(load_history(root)):
        if record.get("action") == "upgrade" and record.get("previous") \
                and record.get("previous") != current:
            return str(record["previous"])
    releases = root / "releases"
    if releases.exists():
        others = [item.name for item in releases.iterdir() if item.is_dir() and item.name != current]
        if others:
            return sorted(others)[-1]
    return ""


# ----------------------------------------------------------------- 动作

def action_status(root: Path, runner: Runner) -> int:
    current = read_pointer(root)
    releases = root / "releases"
    versions = sorted(item.name for item in releases.iterdir() if item.is_dir()) if releases.exists() else []
    print("根目录：%s" % root)
    print("当前版本：%s" % (current or "（未切换，还没部署过）"))
    print("已就位版本：%s" % ("、".join(versions) if versions else "无"))
    print("上一版本：%s" % (previous_version(root) or "无"))
    print("历史记录：%s" % history_file(root))
    for record in load_history(root)[-5:]:
        print("  %s  %s  v%s  %s" % (record.get("at"), record.get("action"),
                                     record.get("version"), "ok" if record.get("ok") else "失败"))
    if runner.systemctl and not runner.dry_run:
        for service in SERVICES:
            out = runner.capture(["systemctl", "is-active", service])
            print("  服务 %s：%s" % (service, out["stdout"].strip() or "未知"))
    return 0


def action_upgrade(root: Path, args: argparse.Namespace) -> int:
    version = args.version or time.strftime("v%Y%m%d-%H%M%S")
    runner = Runner(dry_run=args.dry_run, systemctl=args.systemctl)
    print("升级：%s → %s%s" % (read_pointer(root) or "(空)", version, "（dry-run）" if args.dry_run else ""))
    print("第 1 步 停机")
    if not step_stop(runner):
        if not args.dry_run:
            append_history(root, {"action": "upgrade", "version": version, "ok": False, "stage": "stop"})
        print("停机失败，中止（未做任何替换）。")
        return 1
    print("第 2 步 替换")
    swap = step_swap(root, version, args.bundle, runner)
    if not swap.get("ok"):
        if not args.dry_run:
            append_history(root, {"action": "upgrade", "version": version, "ok": False, "stage": "swap",
                                  "error": swap.get("error"), "previous": swap.get("previous")})
        print("替换失败：%s" % swap.get("error"))
        return 1
    print("第 3 步 自检")
    step_start(runner)
    selfcheck = step_selfcheck(runner, root, args)
    regression = {"ok": True, "skipped": True, "reason": "自检未通过，未进入回归"}
    rollback_reason = ""
    if not selfcheck["ok"]:
        rollback_reason = "自检不通过"
    else:
        print("第 4 步 回归")
        regression = step_regression(runner, root, args)
        if not regression["ok"]:
            rollback_reason = "回归不通过"

    record = {"action": "upgrade", "version": version, "previous": swap.get("previous"),
              "ok": not rollback_reason, "stage": "done", "selfcheck": selfcheck["ok"],
              "regression": regression["ok"], "rollback_reason": rollback_reason}
    if not args.dry_run:
        append_history(root, record)

    if rollback_reason:
        print("升级未通过（%s）" % rollback_reason)
        if args.automatic_rollback:
            target = swap.get("previous") or ""
            print("自动回退 → %s" % (target or "（无上一版本，需人工处置）"))
            back = action_rollback(root, args, automatic=True, target=target)
            # 升级本身没通过，退出码必须非 0：1 = 已回退成功，2 = 回退也没站住
            return 1 if back == 0 else 2
        print("已按 --no-rollback-on-failure 保留当前版本；人工回退：python3 %s --action rollback" % __file__)
        return 1
    print("升级完成：当前版本 %s" % version)
    return 0


def action_rollback(root: Path, args: argparse.Namespace, automatic: bool = False,
                    target: str = "") -> int:
    runner = Runner(dry_run=args.dry_run, systemctl=args.systemctl)
    before = read_pointer(root)
    target = target or args.version or previous_version(root)
    if not target:
        print("没有可回退的版本（历史里找不到上一版本，releases 里也没有其它版本）。")
        if not args.dry_run:
            append_history(root, {"action": "rollback", "version": "", "ok": False,
                                  "error": "无可回退版本", "automatic": automatic})
        return 1
    print("回退 → %s%s" % (target, "（自动）" if automatic else ""))
    step_stop(runner)
    if runner.dry_run:
        runner.record("切换指针：current → %s" % target)
    else:
        runner.record(write_pointer(root, target))
    step_start(runner)
    selfcheck = step_selfcheck(runner, root, args)
    if not args.dry_run:
        append_history(root, {"action": "rollback", "version": target, "previous": before,
                              "ok": selfcheck["ok"], "automatic": automatic,
                              "selfcheck": selfcheck["ok"]})
    if selfcheck["ok"]:
        print("回退完成：当前版本 %s（自检通过）" % target)
        return 0
    print("回退后自检仍不通过——**这是硬故障**，按 04-验收与排障.md 处理，不要反复重启服务。")
    return 1


# ----------------------------------------------------------------- 演练与自测

def cmd_selftest(args: argparse.Namespace) -> int:
    """本机演练完整四步（含一次「自检失败 → 自动回退」），不碰 systemd、不联网。"""
    import tempfile

    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw) / "opt-equipment"
        for version in ("v1.0.0", "v1.1.0"):
            config_dir = root / "releases" / version / "platform" / "config"
            config_dir.mkdir(parents=True)
            (config_dir / "equipment.d3000.env.template").write_text(
                "MODEL_CHAT_BASE_URL=<必填>\n", encoding="utf-8")
            (root / "releases" / version / "deploy" / "d3000").mkdir(parents=True)
        write_pointer(root, "v1.0.0")
        expect(read_pointer(root) == "v1.0.0", "指针写入/读回应一致（实测 %s）" % read_pointer(root))

        # 四步：dry-run 全通过
        args_dry = argparse.Namespace(dry_run=True, systemctl=False, bundle="", version="v1.1.0",
                                      selfcheck_cmd="", regression_cmd="", base="http://127.0.0.1:8095",
                                      automatic_rollback=True)
        expect(action_upgrade(root, args_dry) == 0, "dry-run 升级应通过")

        # 真跑一次：自检用一条必成功的命令（传列表，避免 Windows 路径被 shlex 吃掉）
        args_ok = argparse.Namespace(dry_run=False, systemctl=False, bundle="", version="v1.1.0",
                                     selfcheck_cmd=_echo_cmd(0), regression_cmd=_echo_cmd(0),
                                     base="http://127.0.0.1:8095", automatic_rollback=True)
        expect(action_upgrade(root, args_ok) == 0, "四步（自检+回归通过）应成功")
        expect(read_pointer(root) == "v1.1.0", "升级后指针应指向新版本")
        expect((root / "shared" / "config" / "equipment.env").exists(), "首次部署应生成配置文件")
        expect((root / "shared" / "config" / "equipment.env").read_text(encoding="utf-8").count("<必填>") == 1,
               "配置文件应来自模板")
        config_before = (root / "shared" / "config" / "equipment.env").read_text(encoding="utf-8")
        (root / "shared" / "config" / "equipment.env").write_text(config_before + "PRODUCT_PORT=8095\n",
                                                                  encoding="utf-8")
        history = load_history(root)
        expect(len(history) == 1 and history[0]["ok"] is True, "成功升级应落一条历史")
        expect(history[0]["previous"] == "v1.0.0", "历史应记下上一版本")

        # 再升级一次，自检失败 → 自动回退
        (root / "releases" / "v1.2.0").mkdir(parents=True)
        args_bad = argparse.Namespace(dry_run=False, systemctl=False, bundle="", version="v1.2.0",
                                      selfcheck_cmd=_echo_cmd(3), regression_cmd=_echo_cmd(0),
                                      base="http://127.0.0.1:8095", automatic_rollback=True)
        code = action_upgrade(root, args_bad)
        expect(code != 0, "自检失败时升级应返回非 0（实测 %s）" % code)
        expect(read_pointer(root) in ("v1.0.0", "v1.1.0"), "自检失败应自动回退（实测 %s）" % read_pointer(root))
        history = load_history(root)
        expect(any(item["action"] == "rollback" for item in history), "应留下回退记录")
        expect(any(item.get("rollback_reason") == "自检不通过" for item in history), "应记下回退原因")
        expect((root / "shared" / "config" / "equipment.env").read_text(encoding="utf-8").count("PRODUCT_PORT") == 1,
               "替换不得覆盖 shared/config（配置保留）")

        # 回归失败也要回退
        (root / "releases" / "v1.3.0").mkdir(parents=True)
        args_reg = argparse.Namespace(dry_run=False, systemctl=False, bundle="", version="v1.3.0",
                                      selfcheck_cmd=_echo_cmd(0), regression_cmd=_echo_cmd(4),
                                      base="http://127.0.0.1:8095", automatic_rollback=True)
        expect(action_upgrade(root, args_reg) != 0, "回归失败时应返回非 0")
        expect(any(item.get("rollback_reason") == "回归不通过" for item in load_history(root)),
               "应记下「回归不通过」")

        # 版本包解包：equipment-<version>/ 一层要能落位
        import tarfile
        bundle = Path(raw) / "bundle.tar.gz"
        staging = Path(raw) / "staging" / "equipment-v1.4.0" / "platform"
        staging.mkdir(parents=True)
        (staging / "marker.txt").write_text("v1.4.0", encoding="utf-8")
        with tarfile.open(bundle, "w:gz") as archive:
            archive.add(str(Path(raw) / "staging" / "equipment-v1.4.0"), arcname="equipment-v1.4.0")
        args_bundle = argparse.Namespace(dry_run=False, systemctl=False, bundle=str(bundle),
                                        version="v1.4.0", selfcheck_cmd=_echo_cmd(0),
                                        regression_cmd=_echo_cmd(0), base="http://127.0.0.1:8095",
                                        automatic_rollback=True)
        expect(action_upgrade(root, args_bundle) == 0, "从 .tar.gz 升级应成功")
        expect((root / "releases" / "v1.4.0" / "platform" / "marker.txt").exists(),
               "包内一层目录应落位为 releases/<version>")
        expect(read_pointer(root) == "v1.4.0", "升级后指针应为 v1.4.0")

        # status 与回退
        expect(action_status(root, Runner(dry_run=True, systemctl=False)) == 0, "status 应可跑")
        args_rb = argparse.Namespace(dry_run=False, systemctl=False, bundle="", version="",
                                     selfcheck_cmd=_echo_cmd(0), regression_cmd="",
                                     base="http://127.0.0.1:8095", automatic_rollback=True)
        expect(action_rollback(root, args_rb) == 0, "手动回退应成功")
        expect(read_pointer(root) != "v1.4.0", "回退后指针应离开 v1.4.0")

    for label in failures:
        print("  [FAIL] " + label)
    print("升级/回退演练：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


def _echo_cmd(code: int) -> List[str]:
    """演练用的假「自检/回归」命令：按给定期望退出码退出（跨平台，直接给 argv）。"""
    return [sys.executable, "-c", "import sys; print('演练命令'); sys.exit(%d)" % code]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="版本升级四步（停机/替换/自检/回归）与回退")
    parser.add_argument("--action", default="status", choices=["upgrade", "rollback", "status"])
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="部署根目录（默认 /opt/equipment）")
    parser.add_argument("--bundle", default="", help="新版本来源：目录或 .tar.gz")
    parser.add_argument("--version", default="", help="版本号（默认按时间生成）")
    parser.add_argument("--base", default="http://127.0.0.1:8095", help="自检/回归用的产品地址")
    parser.add_argument("--selfcheck-cmd", dest="selfcheck_cmd", default="", help="覆盖自检命令")
    parser.add_argument("--regression-cmd", dest="regression_cmd", default="", help="覆盖回归命令")
    parser.add_argument("--dry-run", dest="dry_run", action="store_true", help="只打印计划")
    parser.add_argument("--no-systemctl", dest="systemctl", action="store_false", default=True,
                        help="不操作 systemd（演练用）")
    parser.add_argument("--no-rollback-on-failure", dest="automatic_rollback", action="store_false",
                        default=True, help="失败时不自动回退（默认自动回退）")
    parser.add_argument("--selftest", action="store_true", help="本机演练四步与回退")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        return cmd_selftest(args)
    root = Path(args.root)
    if not args.dry_run:
        root.mkdir(parents=True, exist_ok=True)
    if args.action == "status":
        return action_status(root, Runner(dry_run=args.dry_run, systemctl=args.systemctl))
    if args.action == "upgrade":
        return action_upgrade(root, args)
    return action_rollback(root, args)


if __name__ == "__main__":
    raise SystemExit(main())
