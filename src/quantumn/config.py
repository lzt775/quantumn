"""Validated settings for a reproducible research run."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
import math
from pathlib import Path
import tomllib

from quantumn.factors.factory import make_factor


@dataclass(frozen=True)
class ResearchConfig:
    name: str
    factor_name: str
    start: date
    end: date
    evaluation_start: date
    universe: str
    benchmark: str
    lookback_days: int
    top_n: int
    invested_fraction: float
    max_single_weight: float
    initial_cash: float
    rebalance: str
    buy_cost: float
    sell_cost: float
    min_cost: float
    impact_cost: float
    limit_threshold: float
    trade_unit: int
    deal_price: str
    data_dir: Path
    output_dir: Path
    data_release: str
    config_hash: str
    missing_execution_price_policy: str = "error"

    def to_manifest(self) -> dict:
        result = asdict(self)
        for field in ("start", "end", "evaluation_start"):
            result[field] = result[field].isoformat()
        for field in ("data_dir", "output_dir"):
            result[field] = str(result[field])
        return result


def load_config(path: Path, overrides: dict | None = None) -> ResearchConfig:
    path = path.resolve()
    raw = path.read_bytes()
    settings = tomllib.loads(raw.decode("utf-8"))
    research = dict(settings["research"])
    if overrides:
        allowed = {
            "name", "factor", "lookback_days", "start", "end", "evaluation_start", "rebalance",
        }
        unexpected = set(overrides) - allowed
        if unexpected:
            raise ValueError(f"unsupported research overrides: {sorted(unexpected)}")
        research.update(overrides)
    execution = settings["execution"]
    paths = settings["paths"]
    project_root = path.parent.parent

    config = ResearchConfig(
        name=str(research["name"]),
        factor_name=str(research.get("factor", "momentum")),
        start=date.fromisoformat(research["start"]),
        end=date.fromisoformat(research["end"]),
        evaluation_start=date.fromisoformat(research["evaluation_start"]),
        universe=str(research["universe"]),
        benchmark=str(research["benchmark"]),
        lookback_days=int(research["lookback_days"]),
        top_n=int(research["top_n"]),
        invested_fraction=float(research["invested_fraction"]),
        max_single_weight=float(research["max_single_weight"]),
        initial_cash=float(research["initial_cash"]),
        rebalance=str(research["rebalance"]),
        buy_cost=float(execution["buy_cost"]),
        sell_cost=float(execution["sell_cost"]),
        min_cost=float(execution["min_cost"]),
        impact_cost=float(execution["impact_cost"]),
        limit_threshold=float(execution["limit_threshold"]),
        trade_unit=int(execution["trade_unit"]),
        deal_price=str(execution["deal_price"]),
        data_dir=(project_root / paths["data_dir"]).resolve(),
        output_dir=(project_root / paths["output_dir"]).resolve(),
        data_release=str(paths["data_release"]),
        config_hash=sha256(
            raw + (
                json.dumps(overrides, sort_keys=True, ensure_ascii=False).encode("utf-8")
                if overrides else b""
            )
        ).hexdigest(),
        missing_execution_price_policy=str(execution.get("missing_price_policy", "error")),
    )
    if not config.start < config.evaluation_start <= config.end:
        raise ValueError("evaluation_start must fall after start and on or before end")
    if config.rebalance not in {"monthly", "every_5"}:
        raise ValueError("rebalance must be monthly or every_5")
    if config.missing_execution_price_policy not in {"error", "skip_missing"}:
        raise ValueError("missing_price_policy must be error or skip_missing")
    if config.lookback_days < 2 or config.top_n < 1:
        raise ValueError("lookback_days must be >= 2 and top_n must be >= 1")
    make_factor(config.factor_name, config.lookback_days)
    if not 0 < config.invested_fraction <= 1:
        raise ValueError("invested_fraction must be in (0, 1]")
    if not 0 < config.max_single_weight <= 1:
        raise ValueError("max_single_weight must be in (0, 1]")
    if config.invested_fraction / config.top_n > config.max_single_weight + 1e-12:
        raise ValueError("equal weights would exceed max_single_weight")
    if config.initial_cash <= 0 or config.trade_unit < 1:
        raise ValueError("initial_cash and trade_unit must be positive")
    if not all(math.isfinite(value) for value in (
        config.invested_fraction, config.max_single_weight, config.initial_cash,
        config.buy_cost, config.sell_cost, config.min_cost, config.impact_cost,
        config.limit_threshold,
    )):
        raise ValueError("numeric settings must be finite")
    if any(value < 0 for value in (config.buy_cost, config.sell_cost, config.min_cost, config.impact_cost)):
        raise ValueError("cost assumptions cannot be negative")
    if not 0 < config.limit_threshold < 1 or config.deal_price != "open":
        raise ValueError("this baseline requires an open price and a limit threshold in (0, 1)")
    return config
