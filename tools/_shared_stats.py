"""交付期质量取证的公共算法（口径来自 `docs/01` §12.3）。

为什么单独一个文件：一致率、置信区间、分位数这三套算法要被
`bench_calibration.py` / `check_q4_agreement.py` / `check_q6_gap.py` 共用。
口径只能有一份实现，否则三份代码会各自漂移。

口径要点（`docs/01` §12.3）：
  * 比率类指标必须给点估计与 95% 置信区间（Wald 区间）；
  * 样本量 < 100 时必须标注「样本不足，仅供参考」。

只用标准库，便于在目标机（银河麒麟 + python3）直接跑。
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

SMALL_SAMPLE_THRESHOLD = 100  # `docs/01` §12.3：n < 100 标注「样本不足，仅供参考」


def percentile(values: Sequence[float], ratio: float) -> Optional[float]:
    """线性插值分位数（与 numpy 默认口径一致，避免各工具各算一套）。"""
    if not values:
        return None
    ordered = sorted(float(item) for item in values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * ratio
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def wald_ci(success: int, total: int, z: float = 1.96) -> Dict[str, Optional[float]]:
    """比例的 Wald 95% 置信区间。"""
    if total <= 0:
        return {"low": None, "high": None, "half_width": None}
    p_hat = success / total
    se = math.sqrt(p_hat * (1 - p_hat) / total)
    half = z * se
    return {"low": max(0.0, p_hat - half), "high": min(1.0, p_hat + half), "half_width": half}


def rate_stats(success: int, total: int) -> Dict[str, Any]:
    """比率类指标：点估计 + 95% CI + 样本量提示。"""
    ci = wald_ci(success, total)
    return {
        "n": total,
        "k": success,
        "rate": (success / total) if total else None,
        "rate_pct": (100.0 * success / total) if total else None,
        "ci95_low_pct": None if ci["low"] is None else 100.0 * ci["low"],
        "ci95_high_pct": None if ci["high"] is None else 100.0 * ci["high"],
        "small_sample": total < SMALL_SAMPLE_THRESHOLD,
        "note": "样本不足，仅供参考（n=%d < %d）" % (total, SMALL_SAMPLE_THRESHOLD)
        if total < SMALL_SAMPLE_THRESHOLD else "",
    }


def mean_stats(values: Iterable[float]) -> Dict[str, Any]:
    """均值类指标：均值 + 95% CI（t≈1.96，n 大时近似）。"""
    items = [float(item) for item in values if item is not None]
    if not items:
        return {"n": 0, "mean": None, "sd": None, "ci95_low": None, "ci95_high": None}
    mean = sum(items) / len(items)
    if len(items) > 1:
        variance = sum((item - mean) ** 2 for item in items) / (len(items) - 1)
        sd = math.sqrt(variance)
        half = 1.96 * sd / math.sqrt(len(items))
    else:
        sd, half = 0.0, 0.0
    return {"n": len(items), "mean": mean, "sd": sd,
            "ci95_low": mean - half, "ci95_high": mean + half}


def sha256_file(path: Path, block: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(block)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stamp(when: Optional[time.struct_time] = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", when or time.localtime())


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def write_json(path: Path, payload: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def rel(path: Path, root: Optional[Path] = None) -> str:
    path = Path(path)
    try:
        return str(path.relative_to(root)) if root else str(path)
    except ValueError:
        return str(path)


def fmt(value: Optional[float], digits: int = 1, suffix: str = "") -> str:
    if value is None:
        return "—"
    return ("%." + str(digits) + "f%s") % (value, suffix)


def verdict_mark(ok: Optional[bool]) -> str:
    if ok is None:
        return "未验证"
    return "达标" if ok else "不达标"


def selftest() -> int:
    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    expect(percentile([], 0.5) is None, "空序列分位数应为 None")
    expect(percentile([5], 0.95) == 5, "单元素分位数应为自身")
    expect(percentile([1, 2, 3, 4], 0.5) == 2.5, "P50 应为 2.5")
    expect(abs(percentile([1, 2, 3, 4], 0.95) - 3.85) < 1e-9, "P95 应为 3.85")

    ci = wald_ci(21, 30)
    expect(abs(ci["low"] - 0.5360) < 0.002, "n=30 k=21 下界应约 0.536（实测 %.4f）" % ci["low"])
    expect(abs(ci["high"] - 0.8640) < 0.002, "n=30 k=21 上界应约 0.864（实测 %.4f）" % ci["high"])

    stats = rate_stats(21, 30)
    expect(abs(stats["rate_pct"] - 70.0) < 1e-9, "一致率应为 70%")
    expect(stats["small_sample"] is True, "n=30 应标注样本不足")
    expect(rate_stats(80, 100)["small_sample"] is False, "n=100 不应标注样本不足")
    expect(rate_stats(0, 0)["rate"] is None, "n=0 时比率应为 None")

    mean = mean_stats([1, 2, 3, 4])
    expect(abs(mean["mean"] - 2.5) < 1e-9 and mean["n"] == 4, "均值应为 2.5")
    expect(mean["ci95_low"] < 2.5 < mean["ci95_high"], "均值 95% CI 应包住均值")
    expect(mean_stats([])["mean"] is None, "空序列均值应为 None")
    expect(mean_stats([7])["sd"] == 0.0, "单元素标准差应为 0")

    for label in failures:
        print("  [FAIL] " + label)
    print("公共算法自测：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(selftest())
