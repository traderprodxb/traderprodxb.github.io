import unittest
from datetime import datetime, timezone

from scripts.sync_fxblue_progress import parse_chart_data, snapshot

NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)


def data(balance, closed):
    return {"balance": balance, "equity": balance, "floatingPL": 0, "closedPL": closed}


class SyncTests(unittest.TestCase):
    def test_reads_widget_json(self):
        html = 'document.ChartData = {"balance":1,"equity":1,"floatingPL":0,"closedPL":-5,"currency":"GBP"}\n;'
        self.assertEqual(parse_chart_data(html)["closedPL"], -5)
        with self.assertRaises(ValueError):
            parse_chart_data("(Only allowed when logged in)")

    def test_detects_deposits_and_withdrawals(self):
        start = snapshot(data(260.39, -1039.69), {}, NOW)
        self.assertEqual((start["totalDeposits"], start["totalWithdrawals"]), (1702.75, 402.67))
        added = snapshot(data(360.39, -1039.69), start, NOW)
        self.assertEqual(added["totalDeposits"], 1802.75)
        taken = snapshot(data(310.39, -1039.69), added, NOW)
        self.assertEqual(taken["totalWithdrawals"], 452.67)

    def test_ignores_commission_noise_and_trading_results(self):
        result = snapshot(data(159.92, -1139.69), {}, NOW)
        self.assertEqual((result["totalDeposits"], result["totalWithdrawals"]), (1702.75, 402.67))


if __name__ == "__main__":
    unittest.main()
