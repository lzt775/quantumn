"""Single-instrument experiment design. All model choices use training labels only."""
from itertools import combinations
from pathlib import Path
import json

import numpy as np
import pandas as pd


def splits(n, horizon, validation, window):
    edges = np.linspace(n//2,n,4,dtype=int)
    for first, stop in zip(edges,edges[1:]):
        end=int(first)-horizon-1
        start=max(0,end-window) if validation=="rolling" else 0
        if end-start < 12 or stop<=first:
            raise ValueError("训练期不足以构造三折时序验证")
        yield slice(start,end),slice(int(first),int(stop))


def grid(name, params):
    variants={"ridge":[{"alpha":.1},{"alpha":10.}], "elastic":[{"alpha":.001}],
              "forest":[{"max_depth":4}], "lightgbm":[{"max_depth":3,"learning_rate":.04}],
              "logistic":[{"C":.1},{"C":10.}], "group":[{"groups":3}]}
    yield params
    for item in variants.get(name,[]):
        if {**params,**item}!=params:
            yield {**params,**item}


def rmse(y,pred):
    err=np.asarray(y)-np.asarray(pred)
    if not np.isfinite(err).all():
        raise ValueError("内部检验出现非有限值")
    return float(np.sqrt(np.mean(err**2))*10000)


def design(owner,train,new):
    if not train.index.is_unique or not train.index.is_monotonic_increasing or train.index.get_level_values("instrument").nunique()!=1:
        raise ValueError("组合研究要求单一标的且时间有序")
    features=train["feature"].replace([np.inf,-np.inf],np.nan)
    y=train["label"].iloc[:,0]
    folds=list(splits(len(y),owner.horizon,owner.validation,owner.window_days))
    seed=features.iloc[folds[0][0]]
    base=[k for k in features if k not in new]
    if not base or set(new)-set(features):
        raise ValueError("候选与实际训练列不一致")
    accepted=[]
    quality=[]
    for k in new:
        coverage=float(seed[k].notna().mean())
        why=""
        if coverage<.65 or seed[k].nunique()<2:
            why="首折有效覆盖低于 65% 或无变化"
        elif accepted and seed[accepted].corrwith(seed[k]).abs().max()>.995:
            why="与已选候选高度相关"
        elif len(accepted)>=5:
            why="本轮组合搜索上限为五列"
        if not why:
            accepted.append(k)
        quality.append(dict(name=k,coverage=coverage,reason=why))

    def trial(cols,name,params):
        series=[]
        errors=[]
        for a,b in folds:
            model=type(owner)(name,tuning=params)
            model.columns=cols
            model.required=[k for k in cols if k in new]
            model._fit(train.iloc[a])
            pred=model._score(features.iloc[b])
            errors.append(rmse(y.iloc[b],pred))
            series.append(pred)
        return pd.concat(series),errors

    dates=train.index.get_level_values("datetime")
    def stamp(i):return str(dates[i])[:10]
    report=dict(quality=quality,base_count=len(base),combinations=[],trials=[],folds=[
        dict(start=stamp(a.start),end=stamp(a.stop-1),test_start=stamp(b.start),test_end=stamp(b.stop-1))
        for a,b in folds])
    inner=y.iloc[folds[0][1].start:]
    candidates=[[]]+[list(c) for size in range(1,len(accepted)+1) for c in combinations(accepted,size)]
    for names in candidates:
        pred,loss=trial(base+names,"ridge",{})
        report["combinations"].append(dict(names=names,scope="base",errors=loss,rmse=rmse(inner,pred)))
    if accepted:
        pred,loss=trial(accepted,"ridge",{})
        report["combinations"].append(dict(names=accepted,scope="only",errors=loss,rmse=rmse(inner,pred)))
    # Include the original pool as an explicit null hypothesis. No forced promotion.
    choice=min(report["combinations"],key=lambda x:x["rmse"])
    cols=(base if choice["scope"]=="base" else [])+choice["names"]
    report["selected"]=choice
    predictions={}
    members={}
    for name in owner.compare:
        options=[]
        for params in grid(name, owner.tuning if name==owner.method else {}):
            pred,errors=trial(cols,name,params)
            row=dict(name=name,params=params,errors=errors,rmse=rmse(inner,pred))
            options.append((row,pred))
            report["trials"].append(row)
        row,pred=min(options,key=lambda pair:pair[0]["rmse"])
        row["chosen"]=True
        predictions[name]=pred
        model=type(owner)(name,validation=owner.validation,refit_days=owner.refit_days,
                          window_days=owner.window_days,horizon=owner.horizon,tuning=row["params"])
        model.columns=cols
        model.required=choice["names"]
        model._fit(train)
        members[name]=model

    scores=pd.DataFrame(predictions)
    owner.members=members
    owner.regime=None
    if "STD5" in seed and seed.STD5.nunique()>1:
        threshold=float(seed.STD5.median())
        high=features.loc[inner.index,"STD5"]>threshold
        if min(high.sum(),(~high).sum())>=15:
            def best(mask):
                return min(members,key=lambda k:rmse(inner[mask],scores.loc[mask,k]))
            owner.regime=dict(threshold=threshold,high=best(high),low=best(~high))
    scores=blend(owner,scores,features.loc[inner.index])
    losses={name:rmse(inner,scores[name]) for name in scores}
    owner.winner=min(losses,key=losses.get)
    report.update(winner=owner.winner,regime=owner.regime,losses=losses)
    Path("study.json").write_text(json.dumps(report,ensure_ascii=False,allow_nan=False),encoding="utf8")


def blend(owner,scores,features):
    scores["blend"]=scores.mean(axis=1,skipna=False)
    rule=owner.regime
    if rule:
        scores["regime"]=scores[rule["high"]].where(features.STD5>rule["threshold"],scores[rule["low"]])
    return scores
