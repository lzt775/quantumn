"""Shared environment resolution without loading either agent runtime."""
import os
from pathlib import Path
import sys
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def model_settings(path=None, *, require_key=False):
    values = dotenv_values(path or ROOT / ".env", encoding="utf-8-sig", interpolate=False)
    keys = ("ETF_LLM_MODEL", "ETF_LLM_BASE_URL", "ETF_LLM_API_KEY", "ETF_LLM_THINKING",
            "ETF_LLM_MAX_TOKENS", "TUSHARE_TOKEN", "FINNHUB_API_KEY", "ALPHA_VANTAGE_API_KEY")
    settings = {key: os.environ.get(key, values.get(key)) for key in keys}
    if require_key:
        for key in keys[:3]:
            if not settings[key]:
                raise ValueError(f"缺少 {key}")
    return settings


def interpreter(name, variable):
    override = os.environ.get(variable)
    candidate = Path(override or sys.executable)
    if not candidate.is_file():
        raise ValueError(f"找不到 {name} 解释器，请设置 {variable} 后重启服务。")
    return str(candidate)


def components():
    for name, env, override, folder, root_var, entry in (
        ("Quantumn", "qutumn-qlib", "RD_QLIB_PYTHON", ROOT, "", "src/quantumn/web/app.py"),
        ("Trading", "tradingagents-cn", "ETF_RESEARCH_PYTHON", ROOT / "engines/trading",
         "TRADINGAGENTS_CN_ROOT", "cli/etf_graph_tools.py"),
        ("RD", "rdagent-etf", "RD_AGENT_PYTHON", ROOT / "engines/rd",
         "RD_AGENT_ROOT", "rdagent/app/qlib_rd_loop/quant.py"),
    ):
        root = Path(os.environ.get(root_var, folder)) if root_var else folder
        try:
            path = interpreter(env, override)
            found = True
        except ValueError:
            found = False
        yield dict(name=name, environment="当前 Python" if found and path == sys.executable else override,
                   interpreter=found, entry=(root / entry).is_file())
