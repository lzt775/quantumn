"""Build the quarterly ETF product data used by the local research workflow."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from quantumn.data.etf_products import build_products
from quantumn.data.etf_research import ARCHIVE


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path,
                        default=ROOT / "outputs" / ARCHIVE / "etf_three_way_20261117",
                        help="包含 fund_manifest.json 和 fund_sources 的目录")
    try:
        path, count = build_products(parser.parse_args().archive)
    except ModuleNotFoundError as exc:
        if exc.name != "pypdf":
            raise
        parser.exit(1, '请在季报提取环境中运行 python -m pip install "pypdf>=5"\n')
    print(f"已核对并保存 {count} 份季报：{path}")
