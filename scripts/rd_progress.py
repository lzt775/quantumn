"""Publish dashboard-safe summaries of the official RD loop's structured events."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


class ProgressStorage:
    def __init__(self, folder):
        self.folder = Path(folder) / "progress"
        self.folder.mkdir(exist_ok=True)

    def write(self, number, stage, kind, value, at=None):
        event = dict(round=int(number) + 1, stage=stage, kind=kind, value=value,
                     at=(at or datetime.now(timezone.utc)).isoformat())
        path = self.folder / f"{number}-{stage}-{kind}.json"
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.folder, delete=False) as tmp:
            json.dump(event, tmp, ensure_ascii=False)
        Path(tmp.name).replace(path)

    def start(self, message):
        match = re.fullmatch(r"Start Loop (\d+), Step \d+: (\w+)", message.record["message"])
        if match:
            self.write(*match.groups(), "start", None)

    def log(self, obj, *, tag, at=None):
        match = re.fullmatch(r"Loop_(\d+)\.(direct_exp_gen|coding|running|feedback|record)\.(.+)\.[\d-]+", tag)
        if not match:
            return
        number, stage, name = match.groups()
        if name == "hypothesis generation":
            kind, value = "proposal", dict(action=obj.action, text=str(obj.hypothesis), reason=str(obj.reason))
        elif name == "experiment generation":
            kind, value = "tasks", [dict(name=t.name, description=t.description.split("\n登记表达式：")[0] if getattr(t,"expression",None) else t.description,
                                         **({"expression":t.expression} if getattr(t,"expression",None) else {}),
                                         formula=getattr(t, "factor_formulation", None)) for t in obj]
        elif name == "feedback":
            kind, value = "review", dict(decision=bool(obj.decision), reason=str(obj.reason),
                **{key:str(getattr(obj,key,None) or "") for key in ("observations","hypothesis_evaluation","new_hypothesis")})
        elif name == "time_info":
            kind, value = "timing", {k: obj[k].isoformat() for k in ("start_time", "end_time")}
        elif name == "runner result":
            kind, value = "metrics", str(obj.result) if obj.result is not None else ""
        else:
            return
        self.write(number, stage, kind, value, at)


def import_trace(folder):
    """Recover small signed records from earlier runs using the RD environment."""
    from rdagent.core.serialization import load
    store = ProgressStorage(folder)
    trace = folder / "trace"
    for name in ("time_info", "hypothesis generation", "experiment generation", "feedback"):
        for path in trace.glob(f"Loop_*/*/{name}/*/*.pkl"):
            loop, stage, _, pid, _ = path.relative_to(trace).parts
            with path.open("rb") as stream:
                obj = load(stream, allow_unsafe_legacy=False)
            at = datetime.strptime(path.stem, "%Y-%m-%d_%H-%M-%S-%f").replace(tzinfo=timezone.utc)
            store.log(obj, tag=f"{loop}.{stage}.{name}.{pid}", at=at)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="从本机 RD 已签名的历史记录重建研究进度")
    parser.add_argument("folder", type=Path)
    import_trace(parser.parse_args().folder.resolve())
