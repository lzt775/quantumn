"""Smoke-test actual imports without calling models or starting a study."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CHECKS = {
    "Quantumn": (ROOT, "import qlib, tables, pypdf, akshare, pyarrow.parquet; from quantumn.web.app import create_app; create_app()"),
    "Trading": (Path(os.environ.get("TRADINGAGENTS_CN_ROOT", ROOT / "engines/trading")),
                "from tradingagents.research_graph import build_research_graph; "
                "from cli.etf_graph_tools import ResearchTools; "
                "tools=ResearchTools(dict(as_of='2026-01-01T15:00:00+08:00')); "
                "assert set(tools.names('joint_research')) <= tools.schemas.keys(); "
                "from app.services.etf_workflow_prompt_template_service import _build_etf_prompt_templates"),
    "RD": (Path(os.environ.get("RD_AGENT_ROOT", ROOT / "engines/rd")),
           "from rdagent.app.qlib_rd_loop.quant import QuantRDLoop; "
           "from rdagent.scenarios.qlib.developer import factor_coder, model_coder, factor_runner, model_runner"),
}


def main():
    print(sys.executable, flush=True)
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), LITELLM_LOCAL_MODEL_COST_MAP="True",
               TRADINGAGENTS_LOG_DIR=str(ROOT / "outputs" / "runtime_logs"))
    failed = False
    for name, (path, statement) in CHECKS.items():
        ok = path.is_dir() and subprocess.run([sys.executable, "-X", "utf8", "-c", statement],
                                              env=env, cwd=path).returncode == 0
        print(name, "OK" if ok else "FAILED", flush=True)
        failed |= not ok
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
