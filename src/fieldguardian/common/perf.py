"""计时工具（ADR 0011）：先量，再改。"""

import functools
import inspect
import logging
import math
import statistics
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fieldguardian.common.fileio import append_jsonl, read_jsonl
from fieldguardian.common.run import Run, current_run

logger = logging.getLogger(__name__)

PERF_FILE = "perf.jsonl"


@dataclass
class Timing:
    """一次计时的结果。with 块结束后 seconds 才有值。"""

    name: str
    seconds: float = 0.0
    ok: bool = True


@contextmanager
def timer(name: str) -> Iterator[Timing]:
    """计一段代码的耗时。在一次运行之中调用会自动记进 perf.jsonl 并在结束时汇总。"""
    timing = Timing(name)
    start = time.perf_counter()
    try:
        yield timing
    except BaseException:
        timing.ok = False
        raise
    finally:
        timing.seconds = time.perf_counter() - start
        logger.debug("%s 用时 %s", name, format_seconds(timing.seconds))
        run = current_run()
        if run is not None:
            _record(run, timing)


def timed(template: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """计时装饰器：每次调用被装饰的函数都计一次时，模板可用 {参数名} 引用实参。"""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        signature = inspect.signature(func)

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            with timer(template.format(**bound.arguments)):
                return func(*args, **kwargs)

        return wrapper

    return decorator


def benchmark(
    func: Callable[..., Any], *args: Any, repeat: int = 20, warmup: int = 3, **kwargs: Any
) -> dict[str, float]:
    """性能测试：先预热 warmup 次，再重复执行 repeat 次，统计耗时分布（秒）。"""
    for _ in range(warmup):
        func(*args, **kwargs)
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        func(*args, **kwargs)
        times.append(time.perf_counter() - start)
    times.sort()
    return {
        "repeat": repeat,
        "mean_s": statistics.fmean(times),
        "median_s": statistics.median(times),
        "p95_s": _percentile(times, 0.95),
        "min_s": times[0],
        "max_s": times[-1],
    }


def summarize_perf(path: Path) -> dict[str, dict[str, float]]:
    """把 perf.jsonl 里的记录按名称汇总：次数、总耗时、平均、P95、最大（秒）。"""
    groups: dict[str, list[float]] = {}
    for record in read_jsonl(path):
        groups.setdefault(record["name"], []).append(record["seconds"])
    summary = {}
    for name, values in groups.items():
        values.sort()
        summary[name] = {
            "count": len(values),
            "total_s": round(sum(values), 6),
            "mean_s": round(statistics.fmean(values), 6),
            "p95_s": round(_percentile(values, 0.95), 6),
            "max_s": round(values[-1], 6),
        }
    return summary


def format_seconds(seconds: float) -> str:
    """把秒数写成人好读的样子：0.000012 -> "12 µs"，0.0123 -> "12.3 ms"，75 -> "1 分 15 秒"。"""
    if seconds < 1e-3:
        return f"{seconds * 1e6:.0f} µs"
    if seconds < 1:
        return f"{seconds * 1e3:.1f} ms"
    if seconds < 60:
        return f"{seconds:.2f} 秒"
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)} 分 {rest:.0f} 秒"


def _percentile(sorted_values: list[float], q: float) -> float:
    """最近秩法求分位数：排好序的列表里第 ceil(q·n) 个值。"""
    rank = max(1, math.ceil(q * len(sorted_values)))
    return sorted_values[rank - 1]


def _record(run: Run, timing: Timing) -> None:
    """把一次计时写进运行的 perf.jsonl，并登记“运行结束时汇总”的回调。"""
    append_jsonl(
        run.path(PERF_FILE),
        {"name": timing.name, "seconds": round(timing.seconds, 6), "ok": timing.ok},
    )
    run.on_close(_summarize_into)


def _summarize_into(run: Run) -> None:
    """运行结束时调用：把计时汇总写进 summary.perf。"""
    run.summary["perf"] = summarize_perf(run.path(PERF_FILE))
