"""Pre-register bounded sizing rules, then compare on one fixed forecast series."""
import json
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    threshold_bp: float = Field(ge=-10000, le=10000)
    size_pct: float = Field(gt=0, le=100)
    ramp_bp: float = Field(ge=0, le=10000)
    rationale: str = Field(min_length=1, max_length=400)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: list[Rule] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def unique_rules(self):
        if len({(r.threshold_bp,r.size_pct,r.ramp_bp) for r in self.rules}) != len(self.rules):
            raise ValueError("仓位规则重复")
        return self


def register(mode, auction, context, ask):
    if mode == "fixed":
        return []
    if mode == "compare":
        return [dict(threshold_bp=-20, size_pct=50, ramp_bp=0, rationale="留出 20 基点缓冲后固定减半"),
                dict(threshold_bp=0, size_pct=100, ramp_bp=100, rationale="预测跌幅从零到 1% 时逐步提高减仓幅度")]
    scope = ("仅高开且预测为负时可减仓，上限为组合权益的2%，保留10%底仓。threshold_bp 不得大于0。"
             if auction else "仅调整机动仓，底仓保留，最大可减全部机动仓。")
    prompt = ("你是 RD 策略研究员。仅依据本轮训练期证据预登记一至三条不同的仓位规则。"
              "以预测收益基点为输入，严格低于 threshold_bp 才减仓。size_pct 是允许减仓上限的百分比(0,100]。"
              "ramp_bp 为0则固定减仓，否则超出阈值的幅度除以 ramp_bp 线性放大至上限。"
              "阈值范围[-10000,10000]，斜坡范围[0,10000]。"+scope+
              '仅返回 JSON {"rules":[{"threshold_bp":-10,"size_pct":50,"ramp_bp":30,"rationale":"依据与风险"}]}。')
    proposal = Proposal.model_validate_json(ask(context,prompt))
    if auction and any(r.threshold_bp > 0 for r in proposal.rules):
        raise ValueError("竞价减仓阈值不得大于零")
    return proposal.model_dump()["rules"]


def fraction(score, rule):
    gap = rule["threshold_bp"] - score*10000
    if not gap > 0:
        return 0.
    return rule["size_pct"]/100 * (min(1., gap/rule["ramp_bp"]) if rule["ramp_bp"] else 1.)


def compare_rules(plan, evaluate):
    root = Path(os.environ["RD_ETF_PROTOCOL"]).parent
    path = root / ("policies_" + os.environ.get("RD_LAB_ROUND","1") + ".json")
    if not path.exists():
        return None
    rules = json.loads(path.read_bytes())
    auction = plan.get("protocol_type") == "opening_gap"
    original = dict(threshold_bp=plan.get("threshold_bp",0),size_pct=100 if auction else 100-plan["retain_pct"],
                    ramp_bp=0, rationale="原始减仓规则")
    rows = []
    for i, rule in enumerate([original,*rules]):
        result = evaluate(i, rule)
        rows.append(dict(rule=rule, changed_days=result.get("changed_days"), **{key:float(result[key]) for key in
            ("portfolio_net_pct","gain_pp","max_drawdown_pct","cost_cny","triggers")}))
    best = 0
    for i, row in enumerate(rows[1:],1):
        if row["gain_pp"] > max(0,rows[best]["gain_pp"]) and row["max_drawdown_pct"] <= rows[0]["max_drawdown_pct"]:
            best = i
    decision = dict(rows=rows, selected=best)
    Path("strategy_choice.json").write_text(json.dumps(decision,ensure_ascii=False,allow_nan=False),encoding="utf8")
    return decision
