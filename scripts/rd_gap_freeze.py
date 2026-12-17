"""Freeze a validation candidate, then score its unchanged model on withheld sessions."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import pickle
import shutil
import subprocess
import sys


def freeze_candidate(experiments, folder, python):
    # Pick the latest accepted runnable candidate. If none passed validation, give
    # the latest runnable one a clearly labelled diagnostic, without promoting it.
    available = [(i, exp, feedback) for i, (exp, feedback) in enumerate(experiments, 1)
                 if exp.result is not None and (exp.experiment_workspace.workspace_path/"validation_recorder.json").is_file()]
    if not available:
        raise ValueError("已有开发指标，但找不到已完成的验证段模型记录，无法冻结候选")
    number, exp, feedback = next((row for row in reversed(available) if row[2].decision), available[-1])
    ws = exp.experiment_workspace.workspace_path
    frozen = folder/"frozen_evaluation"
    frozen.mkdir()
    recorder = json.loads((ws/"validation_recorder.json").read_bytes())
    artifacts = ws/"mlruns"/str(recorder["experiment"])/recorder["recorder"]/"artifacts"
    for name in ("params.pkl", "task"):
        shutil.copyfile(artifacts/name, frozen/name)
    if (ws/"rd_tabular.py").exists():
        shutil.copyfile(ws/"rd_tabular.py", frozen/"rd_tabular.py")
    for name in ("rd_study.py","study.json"):
        if (ws/name).exists():
            shutil.copyfile(ws/name,frozen/name)
    ref = ws/"combined_factors_df.parquet"
    if ref.exists():
        shutil.copyfile(ref, frozen/"development_factors.parquet")
    implementations = {}
    visited = set()
    def collect(node):
        if id(node) in visited:
            return
        visited.add(id(node))
        for parent in getattr(node, "based_experiments", []):
            collect(parent)
        verdicts = node.prop_dev_feedback if node.prop_dev_feedback is not None else []
        for i,(item, verdict) in enumerate(zip(node.sub_workspace_list, verdicts)):
            if hasattr(node,"checked_columns") and node.sub_tasks[i].factor_name not in node.checked_columns:
                continue
            if item and verdict:
                code = item.file_dict["factor.py"]
                implementations[hashlib.sha256(code.encode()).hexdigest()] = code
        for code in node.base_feature_codes.values():
            implementations[hashlib.sha256(code.encode()).hexdigest()] = code
    collect(exp)
    for digest, code in implementations.items():
        script = frozen/digest/"factor.py"
        script.parent.mkdir()
        script.write_bytes(code.encode())
    config = json.loads((folder/"etf_protocol.json").read_bytes())
    if (ws/"strategy_choice.json").exists():
        shutil.copyfile(ws/"strategy_choice.json",frozen/"strategy_choice.json")
    manifest = dict(round=number, developer_accepted=bool(feedback.decision), period=config["periods"]["test"],
                    validation_period=config["periods"]["valid"], frozen_at=datetime.now(timezone.utc).isoformat(),
                    formula_sources=list(implementations), recorder=recorder, hypothesis=str(exp.hypothesis),
                    sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in frozen.iterdir() if p.is_file()})
    (frozen/"freeze.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf8")
    subprocess.run([python, __file__, str(folder)], cwd=frozen, check=True)
    return dict(manifest, **json.loads((frozen/"results.json").read_bytes()))


def compute_factor(script, folder):
    """Provide only the history ending at the decision being scored."""
    import runpy
    import pandas as pd
    data = pd.read_hdf(folder/"holdout_features.h5", key="data")
    protocol = json.loads((folder/"etf_protocol.json").read_bytes())
    dev_end = pd.Timestamp(protocol["periods"]["valid"][1])
    begin, end = map(pd.Timestamp, protocol["periods"]["test"])
    days = data.index.get_level_values("datetime").unique()
    slices = []
    for day in [dev_end, *days[(begin <= days) & (days <= end)]]:
        data.loc[:day].to_hdf("daily_pv.h5", key="data", mode="w")
        output = Path("result.h5")
        output.unlink(missing_ok=True)
        runpy.run_path(str(script), run_name="__main__")
        result = pd.read_hdf(output)
        if isinstance(result, pd.Series):
            result = result.to_frame()
        result.index = result.index.reorder_levels(["datetime", "instrument"])
        slices.append(result if day == dev_end else result.loc[result.index.get_level_values("datetime") == day])
    pd.concat(slices).sort_index().to_parquet("scored.parquet")


def evaluate_frozen(folder):
    import pandas as pd
    import qlib
    from qlib.utils import init_instance_by_config
    from audit_gap_accounts import reconcile
    from rd_gap_native import SYMBOL, account_ledger
    frozen = folder/"frozen_evaluation"
    manifest = json.loads((frozen/"freeze.json").read_bytes())
    for name, digest in manifest["sha256"].items():
        if hashlib.sha256((frozen / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"冻结输入校验失败：{name}")
    for digest in manifest["formula_sources"]:
        if hashlib.sha256((frozen / digest / "factor.py").read_bytes()).hexdigest() != digest:
            raise ValueError(f"冻结因子源码校验失败：{digest}")
    dev_end = pd.Timestamp(manifest["validation_period"][1])
    if (frozen/"development_factors.parquet").is_file():
        expected = pd.read_parquet(frozen/"development_factors.parquet")["feature"]
        if expected.index.get_level_values("datetime").max() > dev_end:
            raise ValueError("开发期因子包含冻结期数据")
        chosen = {}
        for digest in manifest["formula_sources"]:
            work = frozen/digest
            env = {k:v for k,v in os.environ.items() if not k.upper().endswith(("_API_KEY","_API_TOKEN","_AUTH_TOKEN"))}
            with (work/"replay.log").open("w", encoding="utf8") as log:
                subprocess.run([sys.executable, __file__, str(folder), str(work/"factor.py")],
                               cwd=work, check=True, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=600)
            output = pd.read_parquet(work/"scored.parquet")
            for col in expected.columns.intersection(output.columns):
                # A later experiment may reuse a name with different code. Match
                # against the exact factor values supplied to the frozen trainer.
                aligned = output[col].reindex(expected.index)
                if aligned.equals(expected[col]):
                    chosen[col] = output[col]
        missing = expected.columns.difference(chosen)
        if len(missing):
            raise ValueError("冻结源码未能复现开发区间的因子值：" + ", ".join(map(str, missing)))
        combined = pd.DataFrame({col:chosen[col] for col in expected.columns})
        combined.columns = pd.MultiIndex.from_product([["feature"], expected.columns])
        combined.to_parquet(frozen/"combined_factors_df.parquet")
    # Rebuild only the dataset; no fit, hyperparameter selection or reviewer call.
    sys.path.insert(0, str(frozen))
    qlib.init(provider_uri=str(folder/"provider"), kernels=1)
    task = pickle.loads((frozen/"task").read_bytes())
    config = task["dataset"]
    config["kwargs"]["handler"]["kwargs"]["end_time"] = manifest["period"][1]
    config["kwargs"]["segments"]["test"] = manifest["period"]
    dataset = init_instance_by_config(config)
    model = pickle.loads((frozen/"params.pkl").read_bytes())
    scores = model.predict(dataset)
    protocol = json.loads((folder/"etf_protocol.json").read_bytes())
    if (frozen/"strategy_choice.json").exists():
        choice = json.loads((frozen/"strategy_choice.json").read_bytes())
        if choice["selected"]:
            protocol["rule"] = choice["rows"][choice["selected"]]["rule"]
    if "validation_cutoff" in protocol:
        from rd_etf_native import account_metrics
        os.environ["RD_ETF_PROTOCOL"] = str(folder/"etf_protocol.json")
        result = account_metrics(protocol, scores.unstack("instrument"), frozen/"account_final", False, publish=False)
        (frozen/"results.json").write_text(pd.Series(result).to_json(), encoding="utf8")
        return
    scores = scores.xs(SYMBOL, level="instrument")
    scores.index = pd.to_datetime(scores.index).strftime("%Y-%m-%d")
    sessions = json.loads((folder/"gap_sessions.json").read_bytes())
    ledger, _ = account_ledger(protocol, sessions, scores, "test")
    trades = []
    result = reconcile(folder, ledger, trades)
    ledger.to_csv(frozen/"auction_daily.csv")
    pd.DataFrame(trades, columns=["date","account","phase","ticker","shares","reference_price",
                                 "gross_cny","commission","slippage"]).to_csv(frozen/"fills.csv", index=False)
    (frozen/"results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        compute_factor(Path(sys.argv[2]), Path(sys.argv[1]))
    else:
        evaluate_frozen(Path(sys.argv[1]))
