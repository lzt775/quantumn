"""Check research inputs before a Qlib backtest and preserve the findings."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
import pandas as pd

from quantumn.factors.base import FactorSpec


@dataclass(frozen=True)
class DataIssue:
    severity: str
    code: str
    date: str
    symbol: str
    field: str
    detail: str


@dataclass
class DataHealthReport:
    quote_rows: int
    benchmark_days: int
    lookback_days: int
    candidate_counts: list[dict] = field(default_factory=list)
    issues: list[DataIssue] = field(default_factory=list)
    selected_execution_rows_checked: int = 0

    def add(self, severity: str, code: str, date: object, symbol: str, field_name: str, detail: str) -> None:
        self.issues.append(DataIssue(severity, code, str(pd.Timestamp(date).date()), symbol, field_name, detail))

    @property
    def has_errors(self) -> bool:
        return any(issue.severity == "error" for issue in self.issues)

    def summary(self) -> dict:
        counts = pd.Series([issue.code for issue in self.issues], dtype="str").value_counts().to_dict()
        errors = sum(issue.severity == "error" for issue in self.issues)
        warnings = len(self.issues) - errors
        return {
            "status": "failed" if errors else "warnings" if warnings else "passed",
            "error_count": errors,
            "warning_count": warnings,
            "issue_counts": counts,
            "quote_rows_checked": self.quote_rows,
            "benchmark_days_checked": self.benchmark_days,
            "lookback_days": self.lookback_days,
            "selected_execution_rows_checked": self.selected_execution_rows_checked,
            "candidate_counts": self.candidate_counts,
        }

    def write(self, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        columns = list(DataIssue.__dataclass_fields__)
        pd.DataFrame([asdict(issue) for issue in self.issues], columns=columns).to_csv(
            output_dir / "data_health.csv", index=False, encoding="utf-8-sig"
        )
        summary = self.summary()
        status_label = {"passed": "通过", "warnings": "通过（有异常）", "failed": "未通过"}[summary["status"]]
        lines = [
            "# 数据体检报告",
            "",
            f"状态：{status_label}；关键错误：{summary['error_count']}；其他异常：{summary['warning_count']} 项（同一日期可能有多个字段异常）。",
            f"行情记录：{self.quote_rows}；基准交易日：{self.benchmark_days}；因子回看：{self.lookback_days} 个交易日。",
            f"已检查目标股票执行日价格：{self.selected_execution_rows_checked} 条。",
            "",
            "| 异常类型 | 数量 |",
            "| --- | ---: |",
        ]
        for code, count in summary["issue_counts"].items():
            lines.append(f"| {code} | {count} |")
        lines.extend([
            "",
            "| 决策日 | 候选记录 | 因子历史充足 | 有效评分 | 零分 | 入选边界同分 |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ])
        for item in self.candidate_counts:
            lines.append(
                f"| {item['date']} | {item['total']} | {item['with_history']} | {item['valid']} | "
                f"{item.get('zero_scores', 0)} | {item.get('cutoff_ties', 0)} |"
            )
        lines.extend(["", "完整异常明细见 `data_health.csv`。", ""])
        if self.issues:
            lines.extend([
                "| 严重性 | 类型 | 日期 | 股票 | 字段 | 说明 |",
                "| --- | --- | --- | --- | --- | --- |",
            ])
            for issue in self.issues[:20]:
                lines.append(
                    f"| {issue.severity} | {issue.code} | {issue.date} | {issue.symbol} | "
                    f"{issue.field} | {issue.detail} |"
                )
            if len(self.issues) > 20:
                lines.append(f"\n仅展示前 20 项；其余 {len(self.issues) - 20} 项见 CSV。")
        (output_dir / "data_health.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _positive_finite(values: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    return pd.Series(np.isfinite(numeric) & (numeric > 0), index=values.index)


def valid_candidate_mask(frame: pd.DataFrame, factor: FactorSpec) -> pd.Series:
    score = pd.to_numeric(frame["score"], errors="coerce")
    return (
        _positive_finite(frame["close"])
        & _positive_finite(frame["volume"])
        & factor.valid_history(frame[factor.history_field])
        & pd.Series(np.isfinite(score), index=frame.index)
    )


def inspect_market_data(
    calendar: pd.DatetimeIndex,
    decisions: Mapping[pd.Timestamp, pd.Timestamp],
    features: pd.DataFrame,
    benchmark: pd.Series,
    *,
    top_n: int,
    factor: FactorSpec,
    benchmark_symbol: str,
) -> DataHealthReport:
    report = DataHealthReport(len(features), len(calendar), factor.required_history_days)
    for field_name in ("open", "close"):
        valid = _positive_finite(features[field_name])
        for symbol, date in features.index[~valid]:
            value = features.loc[(symbol, date), field_name]
            code = f"missing_{field_name}" if pd.isna(value) else f"invalid_{field_name}"
            report.add("warning", code, date, symbol, field_name, "缺失或非正数行情")

    benchmark_on_calendar = benchmark.reindex(calendar)
    for date in calendar[~_positive_finite(benchmark_on_calendar)]:
        report.add("error", "invalid_benchmark_close", date, benchmark_symbol, "close", "基准收盘价缺失或无效")

    quote_dates = features.index.get_level_values("datetime")
    for decision_date in decisions:
        frame = features.loc[quote_dates == decision_date]
        history_ok = factor.valid_history(frame[factor.history_field])
        valid = valid_candidate_mask(frame, factor)
        with_history = int(history_ok.sum())
        valid_count = int(valid.sum())
        valid_scores = pd.to_numeric(frame.loc[valid, "score"], errors="coerce")
        zero_scores = int((valid_scores == 0).sum())
        cutoff_ties = 0
        if valid_count > top_n:
            cutoff = valid_scores.nlargest(top_n).iloc[-1]
            tied = int((valid_scores == cutoff).sum())
            if int((valid_scores > cutoff).sum()) + tied > top_n:
                cutoff_ties = tied
                report.add(
                    "warning", "score_cutoff_tie", decision_date, "", "score",
                    f"入选边界有 {tied} 只股票同分；同分按股票代码排序，不能据此区分预测强弱",
                )
        report.candidate_counts.append({
            "date": decision_date.date().isoformat(),
            "total": len(frame),
            "with_history": with_history,
            "valid": valid_count,
            "zero_scores": zero_scores,
            "cutoff_ties": cutoff_ties,
        })
        for symbol, date in frame.index[~history_ok]:
            report.add(
                "warning", "missing_factor_history", date, symbol, factor.history_field,
                "因子所需历史数据不足或无效",
            )
        if valid_count < top_n:
            code = "insufficient_history" if with_history < top_n else "insufficient_candidates"
            report.add(
                "error", code, decision_date, "", "score",
                f"需要 {top_n} 只；因子历史充足 {with_history} 只，有效评分 {valid_count} 只",
            )
    return report


def inspect_execution_prices(
    report: DataHealthReport,
    selected_by_date: Mapping[pd.Timestamp, Sequence[str]],
    features: pd.DataFrame,
    *, missing_policy: str = "error",
) -> None:
    if missing_policy not in {"error", "skip_missing"}:
        raise ValueError("invalid missing execution price policy")
    severity = "error" if missing_policy == "error" else "warning"
    for date, symbols in selected_by_date.items():
        for symbol in symbols:
            report.selected_execution_rows_checked += 1
            key = (symbol, pd.Timestamp(date))
            if key not in features.index:
                report.add(severity, "missing_execution_quote", date, symbol, "open/close", "执行日无行情记录")
                continue
            row = features.loc[key]
            for field_name in ("open", "close"):
                if not _positive_finite(pd.Series([row[field_name]])).iloc[0]:
                    report.add(
                        severity, f"invalid_execution_{field_name}", date, symbol, field_name,
                        "目标股票执行日价格缺失或无效",
                    )
