"""Diagnostics on train only, and like-for-like validation account comparisons."""
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd


def number(v):
    return round(float(v), 8) if pd.notna(v) and np.isfinite(v) else None


def diagnose(features, label):
    values = features.replace([np.inf, -np.inf], np.nan)
    corr = values.corr(min_periods=3).abs()
    items = []
    for name, x in values.items():
        pair = pd.concat([x.rename("x"), label.rename("y")], axis=1).dropna()
        bins = []
        groups = pd.qcut(pair.x, 5, duplicates="drop") if pair.x.nunique() > 1 else None
        if groups is not None:
            for interval, subset in pair.groupby(groups, observed=True):
                bins.append(dict(range=str(interval), n=len(subset), mean_pct=number(100*subset.y.mean())))
        ic = pair.x.rolling(20, min_periods=20).corr(pair.y).replace([np.inf,-np.inf], np.nan).dropna()
        others = corr[name].drop(name).dropna()
        spread = x.quantile(.75) - x.quantile(.25)
        items.append(dict(name=str(name), total=len(x), valid=len(pair), missing=int(x.isna().sum()),
            coverage=number(100*x.notna().mean()), unique=x.nunique(),
            outliers=int(((x < x.quantile(.25)-1.5*spread) | (x > x.quantile(.75)+1.5*spread)).sum()),
            ic=number(pair.corr().iloc[0,1]), rank_ic=number(pair.corr(method="spearman").iloc[0,1]),
            icir=number(ic.mean()/ic.std()) if len(ic)>1 and ic.std()>0 else None,
            peer=str(others.idxmax()) if len(others) else None, similarity=number(others.max()),
            groups=bins, series=[dict(date=str(day)[:10], value=number(v), ic=number(ic.get(day)))
                                 for day,v in pair.x.items()]))
    return items


def publish(plan, label, evaluate, selected=None, metrics=None):
    """Called in a single workspace. Labels and predictions indexed by ISO trading date."""
    report = dict(round=int(os.environ.get("RD_LAB_ROUND", "1")), factors=[], models=[])
    if Path("strategy_choice.json").exists():
        report["strategies"] = json.loads(Path("strategy_choice.json").read_bytes())
    if Path("study.json").exists():
        report["study"] = json.loads(Path("study.json").read_bytes())
    path = Path("combined_factors_df.parquet")
    if path.exists():
        data = pd.read_parquet(path)["feature"].xs("SH"+plan["ticker"], level="instrument").sort_index()
        data.index = pd.to_datetime(data.index).strftime("%Y-%m-%d")
        start, end = plan["periods"]["train"]
        target = label.loc[start:end]
        report["factors"] = diagnose(data.reindex(target.index), target)
        valid=data.reindex(label.loc[slice(*plan["periods"]["valid"])].index)
        for item in report["factors"]:
            item["validation_missing"]=int((~np.isfinite(valid[item["name"]])).sum())
            item["validation_total"]=len(valid)
        if "study" in report:
            names=report["study"]["selected"]["names"]
            missing=~np.isfinite(valid[names]).all(axis=1)
            report["study"]["unavailable_dates"]=list(valid.index[missing])
            report["study"]["valid_total"]=len(valid)
    output = Path("factor_lab.json")
    def save():
        tmp = output.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False), encoding="utf8")
        tmp.replace(output)
    save()
    path = Path("validation_predictions.parquet")
    begin, end = plan["periods"]["valid"]
    expected = label.loc[begin:end]
    comparison = path.exists()
    if comparison:
        data = pd.read_parquet(path).xs("SH"+plan["ticker"], level="instrument")
        data.index = pd.to_datetime(data.index).strftime("%Y-%m-%d")
        actual = data.pop("actual")
    elif selected is not None and plan.get("evaluation_version") == 2:
        actual = expected
        data = selected.to_frame(os.environ.get("RD_LAB_TRAINER","official"))
    else:
        return
    if not data.index.equals(expected.index) or not actual.index.equals(expected.index) or not np.allclose(actual, expected, atol=2e-6, rtol=1e-5):
        raise ValueError("模型验证标签与账户收益日期或口径不一致")
    errors = data.sub(actual, axis=0).pow(2).mean()
    if comparison:
        report["winner"] = report.get("study",{}).get("winner") or errors.idxmin()
        if selected is not None and (not selected.index.equals(data.index) or
                                     not np.allclose(selected, data[report["winner"]], atol=1e-8)):
            raise ValueError("模型对照选出的验证预测与实际账户输入不一致")
    for name, pred in data.items():
        if comparison and name not in {"ridge","linear","elastic","forest","logistic","group","lightgbm","blend","regime"}:
            raise ValueError("未知对照训练器")
        account = metrics if metrics is not None and (not comparison or report["winner"]==name) else evaluate(name, pred)
        report["models"].append(dict(name=name, n=len(pred), rmse_bp=number(10000*np.sqrt(errors[name])),
            hit=number(100*((pred>0)==(actual>0)).mean()),
            metrics={k:number(v) for k,v in account.items()},
            series=[dict(date=d, prediction=number(100*v), actual=number(100*actual[d]),
                         error=number(100*(v-actual[d]))) for d,v in pred.items()]))
        save()
