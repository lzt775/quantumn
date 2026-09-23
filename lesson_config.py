"""教学脚本共用的实验设置。"""

from datetime import datetime
from pathlib import Path


DATA_PATH = Path(__file__).resolve().parent / "datas" / "2005-2006-day-001.txt"
START_DATE = datetime(2005, 1, 1)
END_DATE = datetime(2005, 12, 31)
STARTING_CASH = 10000.0
COMMISSION = 0.001  # 每边 0.1%
SMA_PERIOD = 10
TRADE_SIZE =2
