"""Select RD evidence and completed-round checkpoints from local experiment archives."""
import json
import re


RUN_ID = re.compile(r"\d{8}T\d{6}(?:\d{6})?Z(?:_[a-f0-9]{8})?")


def checkpoint(folder):
    paths = (folder / "trace" / "__session__").glob("*/4_record")
    return max((p for p in paths if p.parent.name.isdigit() and p.is_file()),
               key=lambda p: int(p.parent.name), default=None)


def matching_history(destination, ticker, market, horizon):
    memories = []
    for folder in sorted(destination.parent.iterdir(), reverse=True):
        if folder.name >= destination.name or not RUN_ID.fullmatch(folder.name):
            continue
        try:
            meta = json.loads((folder / "run.json").read_bytes())
        except (OSError, ValueError):
            continue
        settings = meta.get("training_effective", {})
        if (meta.get("protocol_type") == "opening_gap" or meta.get("status") not in ("completed", "no_valid_candidate") or meta.get("ticker") != ticker
                or meta.get("market", ticker or "csi300") != market or settings.get("horizon", 1) != horizon):
            continue
        for index, row in reversed(list(enumerate(meta.get("experiments", [])))):
            if index < meta.get("inherited_rounds", 0):
                continue
            tasks = folder / "progress" / f"{index}-direct_exp_gen-tasks.json"
            try:
                features = json.loads(tasks.read_bytes())["value"]
            except (OSError, ValueError, KeyError):
                features = []
            memories.append(dict(run_id=folder.name, round=index+1, periods=meta.get("periods"),
                                 training={k: settings.get(k) for k in ("trainer","validation","horizon","retain_pct","threshold_bp")},
                                 hypothesis=row.get("hypothesis","")[:1500], decision=row.get("decision"),
                                 tasks=[dict(name=t.get("name"), formula=str(t.get("formula") or "")[:400]) for t in features[:8]],
                                 metrics=row.get("metrics","")[:1300], reason=row.get("reason","")[:900]))
            if len(memories) == 5:
                return memories
    return memories
