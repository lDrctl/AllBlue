import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import toss_api
import toss_portfolio


class PortfolioProfitLossTests(unittest.TestCase):
    def test_quote_refresh_preserves_broker_profit_loss_and_valuation(self):
        items = []
        for symbol, gain, rate in (("LOSS", "-20", "-0.1667"), ("GAIN", "5", "0.0526")):
            items.append({
                "name": symbol, "symbol": symbol, "currency": "USD", "quantity": "1",
                "averagePurchasePrice": "100", "lastPrice": "100",
                "marketValue": {"amount": "100", "purchaseAmount": "100"},
                "profitLoss": {"amount": gain, "rate": rate},
            })

        def response(method, path, **kwargs):
            if path == "/api/v1/holdings":
                return {"result": {"items": items}}
            self.assertEqual(path, "/api/v1/prices")
            return {"result": [
                {"symbol": item["symbol"], "currency": "USD", "lastPrice": "150",
                 "timestamp": "2026-01-02T12:00:00+00:00"}
                for item in items
            ]}

        with patch("toss_api._request", side_effect=response):
            original = toss_api.fetch_holdings("test", toss_api.Account(1, "Test"))
            refreshed = toss_api.refresh_holding_prices("test", original)

        for before, after in zip(original, refreshed):
            self.assertEqual(after.last_price, Decimal("150"))
            self.assertEqual((after.value, after.gain, after.return_rate),
                             (before.value, before.gain, before.return_rate))
        self.assertLess(refreshed[0].gain, 0)
        self.assertGreater(refreshed[1].gain, 0)

        stamp = datetime.now(timezone.utc)
        fx = toss_api.ExchangeRate(Decimal("1300"), stamp)
        with tempfile.TemporaryDirectory() as directory:
            with patch("toss_portfolio.DB_PATH", Path(directory) / "portfolio.sqlite3"):
                toss_portfolio.save_snapshot(refreshed, stamp, fx, buying_power=toss_api.BuyingPower())
                saved = toss_portfolio.load_snapshot()[0]
        self.assertEqual(saved, refreshed)
        for show_krw in (False, True):
            rows = [toss_portfolio._row(item, show_krw, fx) for item in saved]
            self.assertEqual(rows[0]["수익률"], "-16.67%")
            self.assertEqual(rows[1]["수익률"], "+5.26%")
            self.assertTrue(rows[0]["평가손익"].startswith("-"))
            self.assertTrue(rows[1]["평가손익"].startswith("+"))


if __name__ == "__main__":
    unittest.main()
