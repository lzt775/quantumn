import json

from quantumn.rd_history import checkpoint_memory, matching_history, memory_prompt, remember_round


def archive(root, stamp="20261201T100000Z_aaaaaaaa", **extra):
    folder = root/stamp
    (folder/"progress").mkdir(parents=True)
    meta = dict(status="completed",ticker="588170",market="588170",training_effective={"horizon":1},
                periods=dict(train=["2025-01-01","2026-08-21"], valid=["2026-08-24","2026-09-16"],
                             test=["2026-09-17","2026-11-25"]),
                experiments=[dict(decision=False,hypothesis="结果后描述",metrics="禁止提前读",reason="旧评审")])
    meta.update(extra)
    (folder/"run.json").write_text(json.dumps(meta))
    (folder/"progress/0-direct_exp_gen-tasks.json").write_text(json.dumps({"value":[dict(name="GAP",formula="open / close")]}))
    (folder/"progress/0-direct_exp_gen-proposal.json").write_text(json.dumps({"value":dict(text="竞价缺口")}))
    return folder,meta


def history(root,cutoff="2026-08-21",gap=False):
    return matching_history(root/"20261216T100000Z_bbbbbbbb","588170","588170",1,
                            cutoff=cutoff,question="竞价缺口",opening_gap=gap)


def test_visibility_boundaries(tmp_path):
    archive(tmp_path)
    assert not history(tmp_path,"2026-08-20")
    plan, = history(tmp_path)
    assert plan["outcome"]=="plan_only"
    assert plan["tasks"][0]["name"]=="GAP"
    text = json.dumps(memory_prompt([plan]),ensure_ascii=False)
    assert all(word not in text for word in ("结果后描述","禁止提前读","旧评审","decision","rejected"))
    assert history(tmp_path,"2026-11-24")[0]["outcome"]=="plan_only"
    assert history(tmp_path,"2026-11-25")[0]["outcome"]=="rejected"
    assert not history(tmp_path,gap=True)


def test_opening_gap_review_omits_frozen_holdout(tmp_path):
    archive(tmp_path,protocol_type="opening_gap",review_period="valid",frozen_evaluation={"secret":"独立检验结果"})
    assert not history(tmp_path)
    item, = history(tmp_path,"2026-09-16",True)
    assert item["review_period"]=="valid" and item["outcome"]=="rejected"
    assert "独立检验结果" not in json.dumps(item,ensure_ascii=False)
    assert history(tmp_path,"2026-09-15",True)[0]["outcome"]=="plan_only"


def test_unsafe_inherited_plans_and_later_rounds_excluded(tmp_path):
    archive(tmp_path,history_evidence=[dict(reason="previous")])
    archive(tmp_path,"20261201T110000Z_cccccccc",resume_from="parent")
    archive(tmp_path,"20261201T120000Z_dddddddd",periods={})
    archive(tmp_path,"20261201T130000Z_eeeeeeee",training_effective={"horizon":5})
    archive(tmp_path,"20261216T100001Z_ffffffff")
    assert not history(tmp_path)


def test_interruption_pending_and_repeat_detection(tmp_path):
    folder,meta=archive(tmp_path, status="failed",experiments=[])
    record=dict(round=1,proposal=dict(idea="初始观察"),rd_search=dict(relied_on=["RD-1"]),
                trading_team=dict(role_deliveries={"index":dict(handoffs=[dict(target="RD",text="比较板块超额")])}))
    first=remember_round(folder,meta,record)
    assert first["outcome"]=="pending"
    assert not checkpoint_memory(meta,1)
    first=remember_round(folder,meta,record,"研究假设",dict(decision=False,reason="未改善",new_hypothesis="分组重算"),"IC=-0.1")
    assert len(meta["research_memory"])==1
    assert first["outcome"]=="rejected"
    (folder/"progress/1-direct_exp_gen-tasks.json").write_text(json.dumps({"value":[dict(name="OTHER",formula="open/close")]}))
    second=remember_round(folder,meta,dict(round=2),"第二轮",dict(decision=False,reason="工具中断"),"")
    assert second["outcome"]=="no_result" and second["repeats"][0]["round"]==1
    previous=checkpoint_memory(meta,1)
    assert previous["feedback"]["reason"]=="未改善"
    assert previous["followups"][0]["text"]=="比较板块超额"
    (folder/"run.json").write_text(json.dumps(meta))
    assert len(history(tmp_path))==1
    assert {item["outcome"] for item in history(tmp_path,"2026-11-30")}=={"rejected","no_result"}


def test_deduplicate_identical_plans_and_rank_by_question(tmp_path):
    archive(tmp_path)
    archive(tmp_path,"20261202T100000Z_bbbbbbbb")
    folder,_=archive(tmp_path,"20261203T100000Z_cccccccc")
    (folder/"progress/0-direct_exp_gen-proposal.json").write_text(json.dumps({"value":{"text":"均线"}}))
    (folder/"progress/0-direct_exp_gen-tasks.json").write_text(json.dumps({"value":[{"name":"MA","formula":"mean(close)"}]}))
    rows=history(tmp_path)
    assert [item["hypothesis"] for item in rows]==["竞价缺口","均线"]
    assert rows[0]["run_id"].startswith("20261202")


def test_stock_pool_order_does_not_split_memory(tmp_path):
    archive(tmp_path,ticker=None,market="SZ000001, SH600519")
    assert matching_history(tmp_path/"20261216T100000Z_bbbbbbbb",None,"SH600519,SZ000001",1,cutoff="2026-08-21")
    assert not matching_history(tmp_path/"20261216T100000Z_bbbbbbbb",None,"SH600519",1,cutoff="2026-08-21")


def test_planner_and_analysts_receive_separate_memory(tmp_path,monkeypatch):
    from pathlib import Path
    from scripts.rd_proposal_tools import planner_prompt
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"engines/trading"))
    from cli.quant_completion import packet_for_role
    archive(tmp_path)
    prior=memory_prompt(history(tmp_path))
    packet=json.loads(planner_prompt(dict(question="当前问题",prior_research=prior),22000))
    assert packet["question"]=="当前问题" and packet["prior_research"][0]["tasks"]==["GAP"]
    memory=dict(prior_research=prior,previous_handoffs=[dict(role="index",text="比较指数"),
                                                      dict(role="sector",text="核对行业")])
    def assigned(role):
        return packet_for_role(dict(role=role,memory=memory))["research_memory"]["previous_handoffs"]
    assert [r["text"] for r in assigned("index")]==["比较指数"]
    assert len(assigned("research_manager_v2"))==2
