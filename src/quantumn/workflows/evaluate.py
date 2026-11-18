"""Evaluate saved factor scores against future returns without changing signals."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import pandas as pd

from quantumn.data.forward_returns import build_forward_returns, read_evaluation_quotes
from quantumn.factors.evaluation import FactorEvaluation, evaluate_factor, summarize_evaluation
from quantumn.data.forward_returns import EvaluationQuotes


def run(run_dir: Path, horizons: tuple[int, ...] = (1, 5, 20), groups: int = 5,
        data_dir: Path | None = None) -> Path:
    run_dir = run_dir.resolve()
    source = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    config = source["config"]
    score_path = run_dir / "scores.csv"
    frame = pd.read_csv(score_path, parse_dates=["asof_date"])
    scores = frame.rename(columns={"symbol": "instrument", "asof_date": "datetime"}).set_index(
        ["instrument", "datetime"])["score"]
    if scores.empty:
        raise ValueError("the source run has no saved scores")
    provider_uri = data_dir.resolve() if data_dir else Path(config["data_dir"])
    quotes = read_evaluation_quotes(provider_uri, scores.index.get_level_values("instrument"),
                                    config["start"], config["end"])
    horizons = tuple(sorted(set(horizons)))
    labels = build_forward_returns(scores, quotes, horizons)
    result = evaluate_factor(labels, groups)
    return write_evaluation(run_dir, source, quotes, result, horizons, groups, provider_uri)


def write_evaluation(run_dir: Path, source: dict, quotes: EvaluationQuotes,
                     result: FactorEvaluation, horizons: tuple[int, ...], groups: int,
                     provider_uri: Path | None = None) -> Path:
    """Save a computed evaluation, allowing studies to reuse shared outcome labels."""
    config = source["config"]
    score_path = run_dir / "scores.csv"
    provider_uri = provider_uri or Path(config["data_dir"])
    summary = summarize_evaluation(result, pd.Timestamp(config["evaluation_start"]))
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8]
    output_dir = run_dir / f"factor_evaluation_{suffix}"
    output_dir.mkdir(exist_ok=False)
    for filename, table in (("observations.csv", result.observations), ("by_date.csv", result.by_date),
                            ("groups.csv", result.groups), ("summary.csv", summary)):
        table.to_csv(output_dir / filename, index=False, encoding="utf-8-sig")
    manifest = {
        "source_run": str(run_dir), "scores_sha256": sha256(score_path.read_bytes()).hexdigest(),
        "factor_spec": source.get("metadata", {}).get("factor_spec"),
        "config": config, "provider_uri": str(provider_uri), "qlib_version": quotes.qlib_version,
        "horizons": list(horizons), "group_count": groups, "min_ic_pairs": 20,
        "label_definition": "next trading day's open to the open h trading days later",
        "label_policy": "all holding-window open/close/volume quotes finite and positive; no forward fill",
        "period_policy": "research exits before split; evaluation enters at/after split; straddles only in all",
        "summary": json.loads(summary.to_json(orient="records")),
    }
    (output_dir / "summary.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    window = (f"{config['lookback_months']} 个自然月" if "lookback_months" in config
              else f"{config['lookback_days']} 个交易日")
    lines = [
        "# 因子预测作用检测", "",
        f"来源：`{run_dir.name}`；因子：`{config['factor_name']}`；评分窗口：{window}。",
        f"评分日期范围：{config['start']} 至 {config['end']}；分段边界：{config['evaluation_start']}。",
        "标签从决策后的下一交易日开盘开始，持有指定交易日后按开盘价观察收益；不含费用及真实成交限制。",
        "分组在决策日确定，从第 1 组（最低分）到最高组；同分使用平均排名，不按代码拆开同分股票。",
        "标签期间缺失、非正或非有限行情会使该标签退出统计；不回写原评分和持仓，也不把缺失当零收益。",
        "相关性为各决策日的 Spearman Rank IC，再按日期等权平均；正值表示高分股票通常收益更高。",
        "最高组减最低组是平均持有期收益差，不能解释为实际可交易的多空收益。",
        "按交易起止日划分前后两段，跨分界的标签仅进入全段。持有期可能重叠，股票与日期也不独立，未做显著性结论。",
        "若本时段已参与挑选公式或参数，以下结果只能作探索性检测，不能算未见数据上的最终检验。", "",
        "| 时段 | 持有日数 | 决策日 | IC有效日期 | 平均Rank IC | IC为正比例 | 最高组−最低组 | 标签覆盖 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in summary.itertuples(index=False):
        lines.append(f"| {row.period} | {row.horizon} | {row.decision_dates} | {row.ic_dates} | "
                     f"{row.mean_rank_ic:.4f} | {row.positive_ic_fraction:.1%} | "
                     f"{row.mean_high_minus_low:.2%} | {row.label_coverage:.1%} |")
    lines += ["", "## 分组平均持有期收益", "",
              "| 时段 | 持有日数 | " + " | ".join(f"第 {g} 组" for g in range(1, groups + 1)) + " |",
              "| --- | ---: | " + " | ".join("---:" for _ in range(groups)) + " |"]
    for _, row in summary.iterrows():
        lines.append(f"| {row['period']} | {int(row['horizon'])} | "
                     + " | ".join(f"{row[f'group_{g}_mean_return']:.2%}" for g in range(1, groups + 1)) + " |")
    lines += ["", "逐日相关性、收益差和缺失数量见 `by_date.csv`；分组数量见 `groups.csv`；逐条标签见 `observations.csv`。", ""]
    (output_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Check saved factor scores against future returns")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 20])
    parser.add_argument("--groups", type=int, default=5)
    parser.add_argument("--data-dir", type=Path)
    args = parser.parse_args()
    output = run(args.run_dir, tuple(args.horizons), args.groups, args.data_dir)
    print(f"检测报告：{output / 'report.md'}")


if __name__ == "__main__":
    main()
