"""Prepare the upstream finance scenario with the configured local Qlib release."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

from filelock import FileLock


class LocalQlibConfigurationError(ValueError):
    """Configuration errors safe to show in the local dashboard."""


def prepare(upstream, config, diagnostics=None):
    project = config.parent.parent
    settings = tomllib.loads(config.read_text(encoding="utf-8"))["paths"]
    provider = (project / settings["data_dir"]).resolve()
    calendar = provider / "calendars/day.txt"
    if not calendar.is_file():
        raise LocalQlibConfigurationError(f"Qlib 行情目录缺少交易日历：{provider}")
    python = Path(os.environ.get("RD_QLIB_PYTHON", Path(sys.prefix).parent / "qutumn-qlib/python.exe")).resolve()
    if not python.is_file():
        raise LocalQlibConfigurationError("RD_QLIB_PYTHON 未指向可用的 Qlib 解释器")
    probe = subprocess.run([str(python), "-c", "import tables"], capture_output=True)
    if probe.returncode:
        if diagnostics:
            diagnostics.write_bytes(probe.stderr)
        raise LocalQlibConfigurationError(f"Qlib 解释器无法加载 PyTables。请检查 {python} 的 tables 安装")
    template = upstream / "rdagent/scenarios/qlib/experiment/factor_data_template"
    fingerprint = hashlib.sha256(json.dumps([str(provider), settings.get("data_release")]).encode()
                                 + calendar.read_bytes() + (template / "generate.py").read_bytes()).hexdigest()[:16]
    cache = project / settings["output_dir"] / "rdagent_inputs" / fingerprint
    cache.parent.mkdir(parents=True, exist_ok=True)
    # Qlib's recorder uses a separate file store in each experiment workspace.
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    os.environ.setdefault("LOG_LLM_CHAT_CONTENT", "false")
    os.environ.update(RD_QLIB_PROVIDER=str(provider), RD_QLIB_PYTHON=str(python),
                      FACTOR_COSTEER_DATA_FOLDER=str(cache / "full"), FACTOR_COSTEER_DATA_FOLDER_DEBUG=str(cache / "debug"))
    with FileLock(str(cache) + ".lock"):
        if cache.exists():
            if not all((cache / kind / "daily_pv.h5").is_file() for kind in ("full", "debug")):
                raise LocalQlibConfigurationError(f"本地因子数据缓存不完整：{cache}")
        else:
            with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
                stage = Path(tmp) / "data"
                stage.mkdir()
                build = subprocess.run([str(python), str(template / "generate.py")], cwd=stage, capture_output=True)
                if build.returncode:
                    if diagnostics:
                        diagnostics.write_bytes(build.stderr)
                    hint = "，详见本次实验的 qlib_prepare.log" if diagnostics else ""
                    raise LocalQlibConfigurationError(f"Qlib 行情导出失败（退出码 {build.returncode}）{hint}")
                for kind, suffix in (("full", "all"), ("debug", "debug")):
                    folder = stage / kind
                    folder.mkdir()
                    (stage / f"daily_pv_{suffix}.h5").rename(folder / "daily_pv.h5")
                    shutil.copyfile(template / "README.md", folder / "README.md")
                stage.rename(cache)
    return str(cache)
