"""Suspend a verified local RD process tree and resume the same workers."""
import json

import psutil


def identity(proc):
    return [proc.pid, proc.create_time()]


def pause_tree(root, marker):
    suspended = []

    def suspend(proc):
        if proc.status() != psutil.STATUS_STOPPED:
            proc.suspend()
            suspended.append(proc)
        # Once the parent is suspended it cannot create another child.
        for child in proc.children():
            try:
                suspend(child)
            except psutil.NoSuchProcess:
                continue

    try:
        suspend(root)
        record = dict(root=identity(root), workers=[identity(p) for p in suspended])
        temp = marker.with_suffix(".tmp")
        temp.write_text(json.dumps(record), encoding="utf-8")
        temp.replace(marker)
    except Exception:
        for proc in reversed(suspended):
            try:
                proc.resume()
            except psutil.NoSuchProcess:
                pass
        raise


def resume_tree(root, record, marker):
    # A stale or edited file cannot direct a signal outside the verified tree.
    workers = {tuple(identity(p)): p for p in [root, *root.children(recursive=True)]}
    for key in reversed(record["workers"]):
        proc = workers.get(tuple(key))
        try:
            if proc and proc.status() == psutil.STATUS_STOPPED:
                proc.resume()
        except psutil.NoSuchProcess:
            pass
    marker.unlink(missing_ok=True)
