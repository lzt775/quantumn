"""Explicit daily execution availability for studies that allow unfilled orders."""

import numpy as np
from qlib.backtest.exchange import Exchange


class ValidQuoteExchange(Exchange):
    """Block unavailable original prices instead of Qlib's close-price fallback."""

    def _update_limit(self, limit_threshold):
        super()._update_limit(limit_threshold)
        for direction, price in (("limit_buy", self.buy_price), ("limit_sell", self.sell_price)):
            values = self.quote_df[[price, "$close", "$volume"]].to_numpy(dtype=float)
            invalid = (~np.isfinite(values) | (values <= 0)).any(axis=1)
            self.quote_df[direction] = self.quote_df[direction] | invalid
