from contextlib import chdir
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
import pytest

from quantumn.rd_check import compute,reconcile
from quantumn.auction_role_facts import report_conflicts,role_facts
from quantumn.rd_resume import design_checkpoint


def test_design_recovery_requires_finished_investigation_and_no_design(tmp_path):
    row=dict(research_signature="abc",proposal={"idea":"test"},rd_search={"stop":"完成"},rd_queries=[{}])
    meta=dict(status="cancelled",protocol_type="opening_gap",planner="native",research_rounds=[row])
    assert design_checkpoint(tmp_path,meta)
    assert not design_checkpoint(tmp_path,dict(meta,status="running"))
    assert not design_checkpoint(tmp_path,dict(meta,research_rounds=[dict(row,rd_search={})]))
    session=tmp_path/"trace/__session__/0"
    session.mkdir(parents=True)
    (session/"0_direct_exp_gen").write_bytes(b"saved")
    assert not design_checkpoint(tmp_path,meta)


def test_receipt_aliases_preserve_units_and_cannot_cross_into_labels():
    from scripts.rd_proposal_tools import read_rows
    entry={"request":{"tool":"training_bars"},"result":{"rows":{"2026-01-05":{"$close":1.2,"$gap":.01}}}}
    page=read_rows(dict(series="rows",fields=["close","gap"]),entry,"E-a",{})
    assert page["row_page"][0]["$gap"]==.01
    with pytest.raises(ValueError):
        read_rows(dict(series="rows",fields=["exitprice"]),entry,"E-a",{})
    prices={"request":{"tool":"auction_segments"},"result":{"rows":{"2026-01-05":{"entry":1.1,"close":1.2,"gap_pct":1.}}}}
    page=read_rows(dict(series="rows",fields=["entryprice","exitprice","gap"]),prices,"E-b",{})
    assert page["row_page"][0]==dict(date="2026-01-05",entry=1.1,close=1.2,gap_pct=1.)
    assert page["resolved_fields"]["gap"]=="gap_pct" and "100" in page["note"]


def test_shifted_auction_volume_rejected():
    index=pd.MultiIndex.from_product([pd.date_range("2026-01-01",periods=100),["SH588170"]],names=["datetime","instrument"])
    data=pd.DataFrame({"$volume":np.arange(100.)**2+4,"$gap":np.sin(np.arange(100.))},index=index)
    expression="clip(z(gap*log(volume/mean(lag(volume,1),20)),60,20),5)"
    raw=data["$gap"]*np.log(data["$volume"]/data["$volume"].shift(1).rolling(20).mean())
    w=raw.rolling(60,min_periods=20)
    correct=((raw-w.mean())/w.std()).clip(-5,5)
    pd.testing.assert_series_equal(compute(expression,data),correct)
    wrong=compute(expression,data.assign(**{"$volume":data["$volume"].shift(1)}))
    values=pd.DataFrame({"good":correct,"bad":wrong})
    selected,report=reconcile(values,{"good":expression,"bad":expression},data,
                              {"train":["2026-01-01","2026-03-01"],"valid":["2026-03-02","2026-04-01"]})
    assert list(selected)==["good"] and report[1]["mismatches"]>0
    for expr in ("lag(volume,-1)","exitprice","volume.shift(-1)","mean(volume,0)"):
        with pytest.raises(ValueError):
            compute(expr,data)


def test_population_without_metric():
    stats=dict(window=["2025-01-01","2026-01-01"],aligned=315,high_opens=121,after_pct=dict(median=.12,down=58))
    facts=role_facts({"E-aa":dict(request=dict(tool="auction_segments"),result=dict(summary=stats))})
    assert report_conflicts("12 个高开日中约09:35 后收益待核对。",facts)
    assert not report_conflicts("样本中筛选出 12 个高开日。",facts)


def test_recheck_does_not_revalidate_rejected_text_as_a_new_claim():
    from engines.trading.cli.quant_recheck import restore_source
    stats=dict(window=["2025-01-01","2026-01-01"],aligned=315,high_opens=121,after_pct=dict(median=.12,down=58))
    seed=dict(source_run="20261217T081426Z_6d7d3291",queries=[dict(role="bull",evidence_id="E-f7283c371203",
        request=dict(tool="auction_segments"),result=dict(summary=stats))],
        reports={"bull":"部分完成\n后段下跌58日\n待处理：后段下跌60日"},
        role_deliveries={"bull":dict(status="partial",sections=[dict(text="后段下跌58日")])})
    assert restore_source(seed,["bull"])[1]["bull"]=="部分完成\n后段下跌58日"
    seed["role_deliveries"]["bull"]["sections"][0]["text"]="后段下跌60日"
    assert "bull" in restore_source(seed,["bull"])[2]


def test_selection_only_reads_training_rows(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"engines/rd/rdagent/scenarios/qlib/experiment"))
    from rd_study import design, splits
    from rd_tabular import FactorEstimator
    idx=pd.MultiIndex.from_product([pd.date_range("2025-01-01",periods=200),["SH588170"]],names=["datetime","instrument"])
    rng=np.random.default_rng(88)
    x=pd.DataFrame(rng.normal(size=(200,4)),index=idx,columns=["STD5","close","x","y"])
    x["dup"]=x.x
    x["missing"]=np.nan
    y=pd.DataFrame({"target":x.x*.05+x.y*.02},index=idx)
    train=pd.concat({"feature":x,"label":y},axis=1)
    for a,b in splits(len(train),5,"rolling",55):
        assert a.stop+6<=b.start and a.stop-a.start<=55
    with chdir(tmp_path):
        model=FactorEstimator("ridge",compare=["ridge","linear"],study=True)
        design(model,train,["x","dup","missing","y"])
        report=json.loads(Path("study.json").read_bytes())
    assert len(report["combinations"])==5
    assert report["quality"][1]["reason"] and report["quality"][2]["reason"]
    assert set(report["selected"]["names"])=={"x","y"}
    assert {"blend","regime"} <= report["losses"].keys()
    assert len(report["trials"])==4
    assert model.members["linear"]._score(x.assign(x=np.nan)).eq(0).all()
