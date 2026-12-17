"""Validated options shared by the local RD scheduler, CLI and dashboard."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EstimatorTuning(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    groups: int | None = Field(None, ge=2)
    alpha: float | None = Field(None, gt=0)
    C: float | None = Field(None, gt=0)
    n_estimators: int | None = Field(None, ge=1)
    max_depth: int | None = Field(None, ge=1)
    learning_rate: float | None = Field(None, gt=0)


TUNABLE = {"group": {"groups"}, "ridge": {"alpha"}, "elastic": {"alpha"}, "logistic": {"C"},
           "forest": {"n_estimators", "max_depth"}, "lightgbm": {"n_estimators", "max_depth", "learning_rate"}}


class ResearchOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    direction: Literal["bandit", "llm", "random", "factor", "model"] = "bandit"
    model_brief: str = Field("", max_length=1000)
    trainer: Literal["official", "rd", "group", "linear", "ridge", "elastic", "logistic", "forest", "lightgbm"] = "official"
    validation: Literal["holdout", "expanding", "rolling", "rd"] = "holdout"
    refit_days: int = Field(20, ge=1, le=252)
    window_days: int = Field(120, ge=20, le=2520)
    horizon: int = Field(1, ge=1, le=60)
    train_pct: int = Field(60, ge=10, le=90)
    valid_pct: int = Field(20, ge=5, le=60)
    threshold_bp: float = Field(0, ge=-10000, le=10000)
    retain_pct: float = Field(50, ge=0, le=100)
    tuning: EstimatorTuning = Field(default_factory=EstimatorTuning)
    sizing: Literal["fixed","compare","rd"] = "fixed"
    study: bool = False
    compare: list[Literal["group", "linear", "ridge", "elastic", "logistic", "forest", "lightgbm"]] = Field(default_factory=list, max_length=7)

    @model_validator(mode="after")
    def compatible(self):
        if self.study and (not self.compare or self.direction!="factor"):
            raise ValueError("组合研究需要仅因子方向和至少两种训练器")
        if self.sizing != "fixed" and self.direction != "factor":
            raise ValueError("仓位规则研究仅适用于因子方向")
        if self.compare and (self.direction != "factor" or self.trainer not in self.compare or
                             len(set(self.compare)) != len(self.compare) or len(self.compare) < 2):
            raise ValueError("对照实验需要仅因子方向，并列出至少两种不同训练器（含主训练器）")
        if self.train_pct + self.valid_pct >= 100:
            raise ValueError("训练与验证比例之和须小于 100%")
        if self.validation != "holdout" and self.trainer == "official":
            raise ValueError("滚动重训需要选择因子训练器或交由 RD 选择训练器")
        if self.tuning.model_dump(exclude_none=True).keys() - TUNABLE.get(self.trainer, set()):
            raise ValueError("训练参数与所选训练器不匹配")
        return self

    def check_scope(self, mode, ticker):
        if (self.compare or self.sizing != "fixed") and not ticker:
            raise ValueError("账户对照需要选择账户 ETF")
        overrides = self.model_dump(exclude_defaults=True)
        if overrides and mode != "fin_quant":
            raise ValueError("训练设置适用于官方研究入口")
        if not ticker and overrides.keys() & {"horizon", "train_pct", "valid_pct", "threshold_bp", "retain_pct"}:
            raise ValueError("预测期限、时间比例和机动仓设置适用于 ETF 官方研究")
