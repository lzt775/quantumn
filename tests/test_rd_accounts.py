import json
from quantumn.web.rd_accounts import account_details


def test_validation_balance_and_differences(tmp_path):
    plan=dict(periods=dict(valid=["2026-01-05","2026-01-06"]), start=dict(equity=200),
              validation_start_account=dict(equity=100), coverage=dict(valid=dict(sessions=2)))
    (tmp_path/"etf_protocol.json").write_text(json.dumps(plan))
    root=tmp_path/"workspaces"/"one"
    root.mkdir(parents=True)
    path=root/"auction_daily.csv"
    path.write_text("date,baseline,model,all_high,baseline_order,model_order,all_high_order,baseline_cost,model_cost,all_high_cost,gap,label,score,model_signal\n"
                    "2026-01-05,98,99,99,0,0,-100,1,2,3,.01,-.01,.01,False\n"
                    "2026-01-06,97,101,100,0,0,0,1,1,1,.01,.02,-.02,True\n")
    def read():
        return account_details(tmp_path,["one"],{"one":"valid"})["one"]
    book=read()
    assert book["initial"]==[100,100,100]
    assert [r["changed"] for r in book["days"]]==[True,False]
    assert book["days"][1]["signal"] is True
    path.write_text(path.read_text().replace("2026-01-06","2026-01-05"))
    assert "error" in read()
