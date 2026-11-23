"""Run factor variants under one shared research and execution configuration."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import tomllib
from typing import Callable, Mapping
from uuid import uuid4

import pandas as pd

from quantumn.config import load_config
from quantumn.factors.factory import make_factor
from quantumn.workflows.research import run


def load_comparison(path: Path) -> tuple[str, Path, list[dict]]:
    path = path.resolve()
    settings = tomllib.loads(path.read_text(encoding="utf-8"))
    comparison = settings["comparison"]
    name = str(comparison["name"])
    if not re.fullmatch(r"[a-zA-Z0-9_]+", name):
        raise ValueError("comparison name must contain only letters, digits, or underscores")
    base_config = (path.parent / comparison["base_config"]).resolve()
    load_config(base_config)
    variants = []
    seen = set()
    for raw in settings["variants"]:
        variant = {
            "name": str(raw["name"]),
            "factor": str(raw["factor"]),
            "lookback_days": int(raw["lookback_days"]),
        }
        if not re.fullmatch(r"[a-zA-Z0-9_]+", variant["name"]):
            raise ValueError(f"invalid variant name: {variant['name']!r}")
        if variant["name"] in seen:
            raise ValueError(f"duplicate variant name: {variant['name']}")
        seen.add(variant["name"])
        make_factor(variant["factor"], variant["lookback_days"])
        variants.append(variant)
    if len(variants) < 2:
        raise ValueError("comparison needs at least two variants")
    return name, base_config, variants


def comparison_rows(results: list[tuple[str, Path, dict]]) -> pd.DataFrame:
    rows = []
    for name, output_dir, summary in results:
        config = summary["config"]
        for period in ("all", "research", "evaluation"):
            metrics = summary["periods"][period]
            rows.append({
                "variant": name,
                "factor": config["factor_name"],
                "window": config["lookback_days"],
                "period": period,
                "trading_days": metrics["trading_days"],
                "net_return": metrics["total_return"],
                "benchmark_return": metrics["benchmark_return"],
                "excess_return": metrics["total_return"] - metrics["benchmark_return"],
                "max_drawdown": metrics["max_drawdown"],
                "turnover": metrics["total_turnover"],
                "cost_amount": metrics["total_cost"],
                "data_warnings": summary["data_health"]["warning_count"],
                "report_dir": str(output_dir),
            })
    return pd.DataFrame(rows)


def write_comparison(output_dir: Path, results: list[tuple[str, Path, dict]]) -> None:
    table = comparison_rows(results)
    table.to_csv(output_dir / "comparison.csv", index=False, encoding="utf-8-sig")
    manifest = {
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "variants": [
            {"name": name, "output_dir": str(path), "config": summary["config"]}
            for name, path, summary in results
        ],
    }
    (output_dir / "comparison.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 因子策略比较",
        "",
        "这是探索性比较；若已经根据某段结果选择或调整参数，就不能再把同一段当作未见过的最终检验。",
        "所有方案共用基础配置中的股票池、资金、调仓、执行价格和费用；只更换因子与窗口。",
        "净超额收益 = 策略扣费后收益 − 同期基准收益；换手率和费用越低通常越容易落地。",
        "",
        "| 方案 | 时段 | 交易日 | 净收益 | 基准 | 净超额 | 最大回撤 | 换手率合计 | 模拟费用 | 数据警告 | 详情 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in table.itertuples(index=False):
        report_link = f"../{Path(row.report_dir).name}/report.md"
        lines.append(
            f"| {row.variant} | {row.period} | {row.trading_days} | {row.net_return:.2%} | "
            f"{row.benchmark_return:.2%} | {row.excess_return:+.2%} | "
            f"{row.max_drawdown:.2%} | {row.turnover:.2f} | {row.cost_amount:,.2f} | "
            f"{row.data_warnings} | [报告]({report_link}) |"
        )
    lines += ["", "逐项原始指标见 `comparison.csv`；配置和单次输出目录见 `comparison.json`。", ""]
    (output_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8")


def run_variants(
    base_path: Path,
    name: str,
    variants: list[dict],
    *,
    shared_overrides: Mapping[str, str] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    before_publish: Callable[[], None] | None = None,
) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_]+", name):
        raise ValueError("comparison name must contain only letters, digits, or underscores")
    if not 2 <= len(variants) <= 8:
        raise ValueError("comparison needs 2 to 8 variants")
    seen = set()
    for variant in variants:
        if not re.fullmatch(r"[a-zA-Z0-9_]+", variant["name"]):
            raise ValueError(f"invalid variant name: {variant['name']!r}")
        if variant["name"] in seen:
            raise ValueError(f"duplicate variant name: {variant['name']}")
        seen.add(variant["name"])
        make_factor(variant["factor"], int(variant["lookback_days"]))
    output_root = load_config(base_path).output_dir
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    output_dir = output_root / f"{name}_{run_id}"
    output_dir.mkdir(parents=True, exist_ok=False)
    results = []
    for index, variant in enumerate(variants, start=1):
        if on_progress:
            on_progress(index, len(variants), variant["name"])
        print(f"运行方案：{variant['name']}", flush=True)
        overrides = {**(shared_overrides or {}), **variant}
        variant_dir, summary = run(base_path, overrides=overrides)
        results.append((variant["name"], variant_dir, summary))
        print(f"完成：{variant_dir / 'report.md'}", flush=True)
    if before_publish:
        before_publish()
    write_comparison(output_dir, results)
    return output_dir


def run_comparison(path: Path) -> Path:
    name, base_path, variants = load_comparison(path)
    return run_variants(base_path, name, variants)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare factor variants with shared backtest settings")
    parser.add_argument("--config", type=Path, default=Path("configs/compare.toml"))
    args = parser.parse_args()
    output_dir = run_comparison(args.config)
    print(f"比较报告：{output_dir / 'comparison.md'}")


if __name__ == "__main__":
    main()
