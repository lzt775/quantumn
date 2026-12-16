"""Durable investigation folders, one active execution per investigation."""
import json
import re
import subprocess
import sys
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException

from quantumn.orchestration.router import Request, plan


class Investigations:
    def __init__(self, store, jobs):
        self.root = store.output_root.resolve() / "investigations"
        self.data = store.config.data_dir.resolve()
        self.jobs = jobs
        self.lock = Lock()
        self.active = {}

    def folder(self, rid):
        path = self.root / rid
        if not re.fullmatch("[a-f0-9]{32}",rid) or not (path/"request.json").is_file():
            raise HTTPException(404,"找不到调研任务")
        return path

    def start(self, req):
        rid = uuid4().hex
        path = self.root / rid
        path.mkdir(parents=True)
        (path/"request.json").write_text(req.model_dump_json(),encoding="utf8")
        return self.resume(rid)

    def current(self, rid):
        if rid in self.active:
            job = self.jobs.get(self.active[rid])
            if job["status"] in ("queued","running","stopping"):
                return job

    def resume(self, rid: str):
        folder = self.folder(rid)
        req = Request.model_validate_json((folder/"request.json").read_bytes())

        def work(job_id):
            result = self.jobs.run_process(job_id,[sys.executable,"-X","utf8","-m",
                "quantumn.orchestration.investigator",str(folder),str(self.data)],
                stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,encoding="utf8")
            if result.returncode:
                raise ValueError("深度调研中断，"+(
                    (folder/"error.txt").read_text(encoding="utf8") if (folder/"error.txt").is_file()
                    else "请检查模型及工作环境"))
            if (folder/"result.json").is_file():
                return json.loads((folder/"result.json").read_bytes())
            return {"paused":True,"investigation":rid}

        with self.lock:
            if self.current(rid) or (folder/"result.json").is_file():
                raise HTTPException(409,"任务正在执行或已完成")
            for file in ("pause","error.txt"):
                (folder/file).unlink(missing_ok=True)
            job = self.jobs.submit_task(work,investigation=rid,plan=plan(req))
            self.active[rid] = job["id"]
            with (folder/"attempts.txt").open("a",encoding="utf8") as out:
                out.write(job["id"]+"\n")
            return job

    def pause(self, rid: str):
        folder = self.folder(rid)
        with self.lock:
            if not self.current(rid):
                raise HTTPException(409,"任务未在运行")
            (folder/"pause").touch()
        return {"status":"pausing"}

    def detail(self, rid: str):
        folder = self.folder(rid)
        def read(name):
            path = folder/name
            return json.loads(path.read_bytes()) if path.is_file() else None
        with self.lock:
            job = self.current(rid)
            attempts = (folder/"attempts.txt").read_text(encoding="utf8").splitlines()
        result = read("result.json")
        error = folder/"error.txt"
        status = "completed" if result else "interrupted"
        if job:
            status = "pausing" if (folder/"pause").exists() else job["status"]
        elif not result and (folder/"pause").exists():
            status = "paused"
        return dict(status=status,request=read("request.json"),progress=read("progress.json"),result=result,
                    attempts=attempts,error=error.read_text(encoding="utf8") if error.is_file() else None)

    def evidence(self,rid: str,key: str):
        path = self.folder(rid)/(key+".json")
        if not re.fullmatch("e-[a-f0-9]{12}",key) or not path.is_file():
            raise HTTPException(404,"无此回执")
        return json.loads(path.read_bytes())
