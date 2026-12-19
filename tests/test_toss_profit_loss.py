import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import toss_api
import toss_portfolio
from allblue_portfolio_dashboard import balance


class PortfolioProfitLossTests(unittest.TestCase):
    def test_positive_dollar_gain_can_have_negative_won_gain(self):
        item = toss_api.TossHolding("Example", "EX", "USD", Decimal("2"), Decimal("100"),
                                    Decimal("110"), Decimal("220"), Decimal("20"), Decimal("0.1"),
                                    purchase_amount=Decimal("200"))
        transaction = {"symbol": "EX", "currency": "USD", "assetClass": "STOCK",
                       "transactionType": "BUY", "settled": True, "isCancellation": False,
                       "quantity": "2", "amount": "200", "exchangeRate": "1500"}
        # An empty page can still have a next page according to the API contract.
        pages = [{"result": {"transactions": [], "hasNext": True, "nextCursor": "next"}},
                 {"result": {"transactions": [transaction], "hasNext": False}}]
        with patch("toss_api._request", side_effect=pages) as request:
            row, = toss_api.fetch_purchase_costs("test", toss_api.Account(1, "Test"), [item])
        self.assertEqual(request.call_args.kwargs["params"]["cursor"], "next")
        self.assertEqual(row.purchase_krw, Decimal("300000"))
        stamp = datetime.now(timezone.utc)
        fx = toss_api.ExchangeRate(Decimal("1300"), stamp)
        won = toss_portfolio._row(row, True, fx)
        dollars = toss_portfolio._row(row, False, fx)
        self.assertEqual(won["평가손익"], "-14,000원")
        self.assertEqual(won["수익률"], "-4.67%")
        self.assertEqual(dollars["수익률"], won["수익률"])
        self.assertTrue(dollars["평가손익"].startswith("-"))
        totals = balance([row], fx, toss_api.BuyingPower(Decimal("0"), Decimal("0")))
        self.assertEqual((totals.cost, totals.gain), (Decimal("300000"), Decimal("-14000")))
        with tempfile.TemporaryDirectory() as directory:
            with patch("toss_portfolio.DB_PATH", Path(directory) / "portfolio.sqlite3"):
                toss_portfolio.save_snapshot([row], stamp, fx, buying_power=toss_api.BuyingPower())
                self.assertEqual(toss_portfolio.load_snapshot()[0], [row])

    def test_incomplete_cost_uses_explicitly_labeled_trading_currency_profit(self):
        item = toss_api.TossHolding("Example", "EX", "USD", Decimal("2"), Decimal("100"),
                                    Decimal("110"), Decimal("220"), Decimal("20"), Decimal("0.1"),
                                    purchase_amount=Decimal("200"))
        transaction = {"symbol": "EX", "currency": "USD", "assetClass": "STOCK",
                       "transactionType": "BUY", "settled": True, "isCancellation": False,
                       "quantity": "2", "amount": "200", "exchangeRate": "1500"}
        for changes in ({"exchangeRate": None}, {"settled": False}, {"quantity": "1"},
                        {"amount": "190"}, {"transactionType": "SELL"}, {"isCancellation": True}):
            with self.subTest(changes=changes):
                payload = {"result": {"transactions": [{**transaction, **changes}], "hasNext": False}}
                with patch("toss_api._request", return_value=payload):
                    row, = toss_api.fetch_purchase_costs("test", toss_api.Account(1, "Test"), [item])
                self.assertIsNone(row.purchase_krw)
                fx = toss_api.ExchangeRate(Decimal("1300"), datetime.now(timezone.utc))
                shown = toss_portfolio._row(row, True, fx)
                self.assertEqual(shown["수익률"], "+10.00%")
                self.assertEqual(shown["평가손익"], "+26,000원")
                self.assertEqual(shown["손익 기준"], "USD · 원화 원가 미확인")
                totals = balance([row], fx, toss_api.BuyingPower(Decimal("0"), Decimal("0")))
                self.assertEqual(totals.gain, Decimal("26000"))
                self.assertTrue(totals.native_profit)
                self.assertEqual(totals.total, Decimal("286000"))

    def test_transaction_permission_error_keeps_safe_failure_reason_and_holdings(self):
        item = toss_api.TossHolding("Example", "EX", "USD", Decimal("2"), Decimal("100"),
                                    Decimal("110"), Decimal("220"), Decimal("20"), Decimal("0.1"))
        with patch("toss_api._request", side_effect=toss_api.TossApiError("API 권한을 확인해 주세요.", 403)):
            row, = toss_api.fetch_purchase_costs("test", toss_api.Account(1, "Test"), [item])
        self.assertIn("HTTP 403", row.cost_status)
        self.assertIn("API 권한", row.cost_status)
        self.assertEqual(row.gain, Decimal("20"))
        self.assertIsNone(row.purchase_krw)

    def test_quote_refresh_revalues_positions_and_preserves_original_api_values(self):
        items = []
        for symbol, gain, rate in (("LOSS", "-20", "-0.1667"), ("GAIN", "5", "0.0526")):
            items.append({
                "name": symbol, "symbol": symbol, "currency": "USD", "quantity": "1",
                "averagePurchasePrice": "100", "lastPrice": "100",
                "marketValue": {"amount": "100", "purchaseAmount": "200" if symbol == "LOSS" else "100"},
                "profitLoss": {"amount": gain, "rate": rate},
            })

        def response(method, path, **kwargs):
            if path == "/api/v1/holdings":
                return {"result": {"items": items}}
            if path == "/api/v1/transactions":
                return {"result": {"hasNext": False, "transactions": [
                    {"symbol": item["symbol"], "assetClass": "STOCK", "currency": "USD",
                     "transactionType": "BUY", "isCancellation": False, "settled": True,
                     "quantity": "1", "amount": item["marketValue"]["purchaseAmount"],
                     "exchangeRate": "1300"} for item in items
                ]}}
            self.assertEqual(path, "/api/v1/prices")
            return {"result": [
                {"symbol": item["symbol"], "currency": "USD", "lastPrice": "150",
                 "timestamp": "2026-01-02T12:00:00+00:00"}
                for item in items
            ]}

        with patch("toss_api._request", side_effect=response):
            original = toss_api.fetch_holdings("test", toss_api.Account(1, "Test"))
            refreshed = toss_api.refresh_holding_prices("test", original)
            refreshed = toss_api.fetch_purchase_costs("test", toss_api.Account(1, "Test"), refreshed)

        for before, after in zip(original, refreshed):
            self.assertEqual(after.last_price, Decimal("150"))
            self.assertEqual(after.value, Decimal("150"))
            self.assertEqual(after.api_gain, before.gain)
            self.assertEqual(after.api_return_rate, before.return_rate)
        self.assertEqual(refreshed[0].gain, Decimal("-50"))
        self.assertEqual(refreshed[0].return_rate, Decimal("-0.25"))
        self.assertEqual(refreshed[1].gain, Decimal("50"))
        self.assertEqual(refreshed[1].return_rate, Decimal("0.5"))
        self.assertLess(refreshed[0].gain, 0)
        self.assertGreater(refreshed[1].gain, 0)

        stamp = datetime.now(timezone.utc)
        fx = toss_api.ExchangeRate(Decimal("1300"), stamp)
        totals = balance(refreshed, fx, toss_api.BuyingPower(Decimal("0"), Decimal("0")))
        self.assertEqual(totals.total, Decimal("390000"))
        self.assertEqual(totals.gain, Decimal("0"))
        with tempfile.TemporaryDirectory() as directory:
            with patch("toss_portfolio.DB_PATH", Path(directory) / "portfolio.sqlite3"):
                toss_portfolio.save_snapshot(refreshed, stamp, fx, buying_power=toss_api.BuyingPower())
                saved = toss_portfolio.load_snapshot()[0]
        self.assertEqual(saved, refreshed)
        for show_krw in (False, True):
            rows = [toss_portfolio._row(item, show_krw, fx) for item in saved]
            self.assertEqual(rows[0]["수익률"], "-25.00%")
            self.assertEqual(rows[1]["수익률"], "+50.00%")
            self.assertTrue(rows[0]["평가손익"].startswith("-"))
            self.assertTrue(rows[1]["평가손익"].startswith("+"))

    def test_missing_purchase_amount_uses_quantity_and_average_price(self):
        item = toss_api.TossHolding("Example", "EX", "KRW", Decimal("2.5"), Decimal("100"),
                                    Decimal("80"), Decimal("200"), Decimal("-40"), Decimal("-0.1"))
        stamp = datetime.now(timezone.utc)
        with patch("toss_api._price_batch", return_value={("EX", "KRW"): (Decimal("120"), stamp)}):
            row, = toss_api.refresh_holding_prices("test", [item])
        self.assertEqual((row.value, row.gain, row.return_rate),
                         (Decimal("300"), Decimal("50"), Decimal("0.2")))

    def test_unavailable_quote_preserves_holdings_values(self):
        item = toss_api.TossHolding("Example", "EX", "KRW", Decimal("2"), Decimal("100"),
                                    Decimal("80"), Decimal("160"), Decimal("-42"), Decimal("-0.21"))
        with patch("toss_api._price_batch", return_value={}):
            row, = toss_api.refresh_holding_prices("test", [item])
        self.assertEqual(row, replace(item, balance_price=item.last_price))

    def test_zero_purchase_amount_has_defined_return(self):
        item = toss_api.TossHolding("Example", "EX", "USD", Decimal("1"), Decimal("100"),
                                    Decimal("80"), Decimal("80"), Decimal("80"), Decimal("0"),
                                    purchase_amount=Decimal("0"))
        stamp = datetime.now(timezone.utc)
        with patch("toss_api._price_batch", return_value={("EX", "USD"): (Decimal("120"), stamp)}):
            row, = toss_api.refresh_holding_prices("test", [item])
        self.assertEqual((row.value, row.gain, row.return_rate),
                         (Decimal("120"), Decimal("120"), Decimal("0")))


if __name__ == "__main__":
    unittest.main()
