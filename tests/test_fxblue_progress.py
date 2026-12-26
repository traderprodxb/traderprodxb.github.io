import unittest
from datetime import datetime, timezone

from scripts.sync_fxblue_progress import (
    apply_live_equity,
    parse_fxblue_account_info,
    parse_fxblue_csv,
)


class FxBlueProgressTests(unittest.TestCase):
    def test_calculates_balance_daily_return_and_goal_progress(self):
        csv_text = """FX Blue Account History
Ticket,Open time,Type,Size,Item,Price,S/L,T/P,Close time,Price,Commission,Taxes,Swap,Profit,Order comment,Magic number
1,2026.12.25 10:00:00,Deposit,0,,0,0,0,2026.12.25 10:00:00,0,0,0,0,40,Initial deposit,0
2,2026.12.25 11:00:00,Buy,1,EURUSD,1.1,0,0,2026.12.25 11:30:00,1.2,-1,0,0,10,Trade,1
3,2026.12.26 08:00:00,Sell,1,EURUSD,1.2,0,0,2026.12.26 08:30:00,1.1,-1,0,0,5,Trade,1
"""
        now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

        metrics = parse_fxblue_csv(csv_text, now)

        self.assertEqual(metrics["currentBalance"], 53)
        self.assertEqual(metrics["dailyNet"], 4)
        self.assertAlmostEqual(metrics["dailyPercent"], 4 / 49 * 100, places=5)
        self.assertEqual(metrics["growthPercent"], 32.5)
        self.assertGreater(metrics["neededPercent"], 0)
        self.assertGreater(metrics["journeyProgressPercent"], 50)
        self.assertEqual(metrics["totalDeposits"], 40)
        self.assertEqual(metrics["realizedGains"], 13)
        self.assertEqual(metrics["realizedLosses"], 0)
        self.assertEqual(metrics["dayBasis"], "UTC")

    def test_reads_latest_balance_column_when_export_provides_it(self):
        csv_text = """FX Blue Account History
Type,Close time,Profit,Commission,Swap,Taxes,Balance
Buy,2026.12.25 10:00:00,5,0,0,0,45
Sell,2026.12.26 10:00:00,-2,0,0,0,43
"""
        now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

        metrics = parse_fxblue_csv(csv_text, now)

        self.assertEqual(metrics["currentBalance"], 43)
        self.assertEqual(metrics["dailyNet"], -2)
        self.assertLess(metrics["dailyPercent"], 0)

    def test_excludes_later_deposits_from_trading_growth(self):
        csv_text = """FX Blue Account History
Type,Close time,Profit,Commission,Swap,Taxes
Deposit,2026.12.25 10:00:00,40,0,0,0
Buy,2026.12.25 11:00:00,10,0,0,0
Deposit,2026.12.26 09:00:00,100,0,0,0
Withdrawal,2026.12.26 09:30:00,-25,0,0,0
Sell,2026.12.26 10:00:00,5,0,0,0
"""
        now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

        metrics = parse_fxblue_csv(csv_text, now)

        self.assertEqual(metrics["currentBalance"], 130)
        self.assertEqual(metrics["growthPercent"], 37.5)
        self.assertEqual(metrics["dailyNet"], 5)
        self.assertEqual(metrics["dailyPercent"], 10)
        self.assertEqual(metrics["totalDeposits"], 140)
        self.assertEqual(metrics["totalWithdrawals"], 25)
        self.assertEqual(metrics["realizedGains"], 15)
        self.assertEqual(metrics["externalCashflow"], 75)

    def test_rejects_an_unrecognized_export_instead_of_publishing_fake_data(self):
        with self.assertRaisesRegex(ValueError, "recognizable"):
            parse_fxblue_csv("FX Blue Account History\nNo data available")

    def test_live_equity_shows_a_red_loss_until_break_even(self):
        csv_text = """FX Blue Account History
Type,Close time,Profit,Commission,Swap,Taxes
Deposit,2026.12.25 10:00:00,40,0,0,0
Sell,2026.12.26 10:00:00,-2,0,0,0
"""
        now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
        metrics = parse_fxblue_csv(csv_text, now)
        account_info = parse_fxblue_account_info(
            "<div>Balance</div><strong>£38.00</strong>"
            "<div>Equity</div><strong>£35.00</strong>"
        )

        result = apply_live_equity(metrics, account_info)

        self.assertEqual(result["currentBalance"], 38)
        self.assertEqual(result["currentEquity"], 35)
        self.assertEqual(result["netPnl"], -5)
        self.assertEqual(result["floatingPnl"], -3)
        self.assertEqual(result["growthPercent"], -12.5)
        self.assertLess(result["journeyProgressPercent"], 50)
        self.assertEqual(result["gainNeeded"], 4000005)
        self.assertEqual(result["realizedLosses"], 2)

    def test_break_even_and_profit_are_on_opposite_sides_of_the_goal_marker(self):
        csv_text = """FX Blue Account History
Type,Close time,Profit,Commission,Swap,Taxes
Deposit,2026.12.25 10:00:00,40,0,0,0
"""
        metrics = parse_fxblue_csv(csv_text)
        at_break_even = apply_live_equity(
            metrics.copy(), {"balance": 40, "equity": 40}
        )
        in_profit = apply_live_equity(
            metrics.copy(), {"balance": 45, "equity": 45}
        )

        self.assertEqual(at_break_even["netPnl"], 0)
        self.assertEqual(at_break_even["journeyProgressPercent"], 50)
        self.assertGreater(in_profit["netPnl"], 0)
        self.assertGreater(in_profit["journeyProgressPercent"], 50)
        self.assertEqual(in_profit["gainNeeded"], 3999995)

    def test_derives_live_equity_from_balance_and_floating_loss(self):
        account_info = parse_fxblue_account_info(
            "<div>Account balance: £40.00</div>"
            "<div>Floating P/L: -£5.00</div>"
        )

        self.assertEqual(account_info["balance"], 40)
        self.assertEqual(account_info["equity"], 35)

    def test_reads_labeled_values_from_widget_json_and_rejects_missing_equity(self):
        account_info = parse_fxblue_account_info(
            '<script>{"balance": 40, "equity": 35}</script>'
        )

        self.assertEqual(account_info["balance"], 40)
        self.assertEqual(account_info["equity"], 35)
        with self.assertRaisesRegex(ValueError, "did not expose a readable equity"):
            parse_fxblue_account_info("<div>Balance: £40.00</div>")


if __name__ == "__main__":
    unittest.main()
