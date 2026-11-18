from dataclasses import replace
from datetime import date
from decimal import Decimal
import unittest

from quantumn.data.financial_statements import Statement, reconcile_quarter_ttm, statement_as_of


def filing(period, published, available, cash, profit, assets, prior_cash, prior_profit, prior_assets):
    values = map(Decimal, (cash, profit, assets, prior_cash, prior_profit, prior_assets))
    return Statement(
        "SH600519", date.fromisoformat(period), date.fromisoformat(published),
        date.fromisoformat(available), 1, *values,
    )


class FinancialStatementTest(unittest.TestCase):
    def setUp(self):
        self.prior = filing("2023-09-30", "2023-10-21", "2023-10-23", 50, 55, 260, 9, 46, 252)
        self.annual = filing("2023-12-31", "2024-04-03", "2024-04-08", 67, 78, 273, 37, 65, 252)
        self.current = filing("2024-09-30", "2024-10-26", "2024-10-28", 44, 63, 287, 50, 55, 273)

    def test_correction_is_visible_only_on_its_own_available_date(self):
        revised = replace(
            self.current, version_rank=2, operating_cash_flow=Decimal(45),
            published_on=date(2024, 11, 2), available_on=date(2024, 11, 4),
        )
        args = ([revised, self.current], self.current.symbol, self.current.period_end)
        self.assertIsNone(statement_as_of(*args, date(2024, 10, 27)))
        self.assertEqual(statement_as_of(*args, date(2024, 10, 28)), self.current)
        self.assertEqual(statement_as_of(*args, date(2024, 11, 2)), self.current)
        self.assertEqual(statement_as_of(*args, date(2024, 11, 4)), revised)

    def test_ttm_uses_same_quarter_ytd_and_current_assets(self):
        result = reconcile_quarter_ttm(self.current, self.annual, self.prior)
        self.assertEqual(result.operating_cash_flow, Decimal(61))
        self.assertEqual(result.net_profit, Decimal(86))
        self.assertEqual(result.cash_profit_gap_ratio, Decimal(-25) / Decimal(287))
        self.assertEqual(result.available_on, date(2024, 10, 28))

    def test_changed_comparatives_are_retained_without_a_candidate_score(self):
        rereported = replace(
            self.current, comparative_assets=Decimal(274), comparative_cash_flow=Decimal(49),
        )
        result = reconcile_quarter_ttm(rereported, self.annual, self.prior)
        self.assertEqual((result.cash_flow_restated_by, result.assets_restated_by), (-1, 1))
        self.assertIsNone(result.operating_cash_flow)
        self.assertIsNone(result.cash_profit_gap_ratio)

    def test_wrong_period_issuer_and_denominator_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "prior-year same quarter"):
            reconcile_quarter_ttm(self.current, self.annual, self.annual)
        with self.assertRaisesRegex(ValueError, "same issuer"):
            reconcile_quarter_ttm(self.current, self.annual, replace(self.prior, symbol="SH600809"))
        with self.assertRaisesRegex(ValueError, "positive"):
            reconcile_quarter_ttm(replace(self.current, assets=Decimal(0)), self.annual, self.prior)


if __name__ == "__main__":
    unittest.main()
