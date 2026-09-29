"""Small local Qlib datasets for testing real expression evaluation."""

from pathlib import Path

import numpy as np
import pandas as pd


def write_qlib_dataset(root: Path, calendar: pd.DatetimeIndex, instruments: dict[str, pd.DataFrame]) -> None:
    (root / "calendars").mkdir(parents=True)
    (root / "instruments").mkdir()
    (root / "calendars" / "day.txt").write_text(
        "\n".join(calendar.strftime("%Y-%m-%d")) + "\n", encoding="utf-8",
    )
    membership = []
    for symbol, bars in instruments.items():
        directory = root / "features" / symbol.lower()
        directory.mkdir(parents=True)
        start_index = calendar.get_loc(bars.index[0])
        for field in bars:
            np.concatenate(([start_index], bars[field].to_numpy())).astype("<f4").tofile(
                directory / f"{field}.day.bin"
            )
        membership.append(f"{symbol}\t{bars.index[0]:%Y-%m-%d}\t{bars.index[-1]:%Y-%m-%d}")
    for universe in ("all", "csi300"):
        (root / "instruments" / f"{universe}.txt").write_text("\n".join(membership) + "\n", encoding="utf-8")
