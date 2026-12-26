import unittest
from datetime import datetime, timezone

from scripts.sync_fxblue_progress import parse_fxblue_csv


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
        self.assertGreater(metrics["logProgressPercent"], 0)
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
Sell,2026.12.26 10:00:00,5,0,0,0
"""
        now = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

        metrics = parse_fxblue_csv(csv_text, now)

        self.assertEqual(metrics["currentBalance"], 155)
        self.assertEqual(metrics["growthPercent"], 37.5)
        self.assertEqual(metrics["dailyNet"], 5)
        self.assertEqual(metrics["dailyPercent"], 10)

    def test_rejects_an_unrecognized_export_instead_of_publishing_fake_data(self):
        with self.assertRaisesRegex(ValueError, "recognizable"):
            parse_fxblue_csv("FX Blue Account History\nNo data available")


if __name__ == "__main__":
    unittest.main()
