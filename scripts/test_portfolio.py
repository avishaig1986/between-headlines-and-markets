import os
import shutil
import subprocess
import sys
import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import update
import transaction
from portfolio import atomic_json, calculate, load_json


TODAY = date(2026, 12, 26)
PORTFOLIO = {"baseCurrency": "ILS", "initialCashIls": "100000", "trackingStart": "2026-12-22"}
SECURITIES = [
    {"id": "a", "name": "A", "type": "mutual_fund", "currency": "ILS", "trackingStart": "2026-12-22", "funderUrl": "https://www.funder.co.il/fund/123"},
    {"id": "b", "name": "B", "type": "stock", "currency": "USD", "trackingStart": "2026-12-23", "funderUrl": None},
]
EMPTY = {"prices": [], "fx": []}


def price(sid, day, value, currency="ILS", **extra):
    return {"securityId": sid, "date": day, "price": str(value), "currency": currency, **extra}


def buy(sid, day, order, amount):
    return {"id": f"buy-{sid}-{order}", "securityId": sid, "date": day, "order": order, "action": "buy", "amountIls": str(amount), "feeIls": "0"}


class PortfolioTests(unittest.TestCase):
    def test_future_trade_is_scheduled_without_affecting_today(self):
        trade = {**buy("a", "2026-12-27", 1, 10000), "scheduled": True}
        result = calculate(PORTFOLIO, SECURITIES, [trade], EMPTY, EMPTY, TODAY)
        self.assertEqual(result["transactionHistory"][0]["status"], "scheduled")
        self.assertEqual(Decimal(result["history"][-1]["cashIls"]), Decimal("100000"))
        self.assertEqual(result["pendingTrades"], [])

    def test_scheduled_rejection_is_persisted_and_later_trade_continues(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            trades = [{**buy("a", "2026-12-22", 1, 200000), "scheduled": True},
                      {**buy("a", "2026-12-22", 2, 1000), "scheduled": True}]
            for name, value in {
                "config/portfolio.json": PORTFOLIO, "config/securities.json": [SECURITIES[0]],
                "config/trades.json": trades, "config/manual-prices.json": EMPTY,
                "data/prices.json": {"prices": [price("a", "2026-12-21", 100)], "fx": []},
            }.items():
                atomic_json(root / name, value)
            with patch.object(update, "ROOT", root), \
                    patch.object(update, "datetime", SimpleNamespace(now=lambda _tz: datetime(2026, 12, 26))), \
                    patch("sys.argv", ["update.py"]), patch("sys.stderr"):
                self.assertEqual(update.main(), 0)
                saved = load_json(root / "config/trades.json")
                self.assertEqual(saved[0]["rejectionReason"], "insufficient_cash")
                self.assertNotIn("price", saved[0])
                self.assertEqual(saved[1]["priceDate"], "2026-12-21")
                atomic_json(root / "config/portfolio.json", {**PORTFOLIO, "initialCashIls": "300000"})
                self.assertEqual(update.main(), 0)
            dashboard = load_json(root / "data/dashboard.json")
            self.assertEqual(dashboard["transactionHistory"][1]["status"], "rejected")
            self.assertEqual(Decimal(dashboard["positions"][0]["units"]), Decimal("10"))

    def test_sale_amount_and_sell_all_lock_executed_units(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            trades = [
                buy("a", "2026-12-22", 1, 1000),
                {"id": "sell-amount", "securityId": "a", "date": "2026-12-23", "order": 1,
                 "action": "sell", "amountIls": "200", "feeIls": "5", "scheduled": True},
                {"id": "sell-all", "securityId": "a", "date": "2026-12-24", "order": 1,
                 "action": "sell", "sellAll": True, "scheduled": True},
            ]
            for name, value in {
                "config/portfolio.json": PORTFOLIO, "config/securities.json": [SECURITIES[0]],
                "config/trades.json": trades, "config/manual-prices.json": EMPTY,
                "data/prices.json": {"prices": [price("a", "2026-12-22", 100)], "fx": []},
            }.items():
                atomic_json(root / name, value)
            with patch.object(update, "ROOT", root), \
                    patch.object(update, "datetime", SimpleNamespace(now=lambda _tz: datetime(2026, 12, 26))), \
                    patch("sys.argv", ["update.py"]):
                self.assertEqual(update.main(), 0)
                saved = load_json(root / "config/trades.json")
                self.assertEqual(Decimal(saved[1]["executedUnits"]), Decimal("2"))
                self.assertEqual(Decimal(saved[2]["executedUnits"]), Decimal("8"))
                saved.append(buy("a", "2026-12-23", 2, 500))
                atomic_json(root / "config/trades.json", saved)
                self.assertEqual(update.main(), 0)
            self.assertEqual(Decimal(load_json(root / "data/dashboard.json")["positions"][0]["units"]), Decimal("5"))

    def test_scheduled_trade_missing_price_stays_pending(self):
        trade = {**buy("a", "2026-12-22", 1, 1000), "scheduled": True}
        result = calculate(PORTFOLIO, SECURITIES, [trade], EMPTY, EMPTY, TODAY)
        self.assertEqual(result["transactionHistory"][0]["status"], "pending")
        self.assertEqual(result["rejectedTrades"], {})

    def test_scheduled_sale_without_holdings_is_rejected_and_does_not_block_buy(self):
        trades = [
            {"id": "sell-all", "securityId": "a", "date": "2026-12-22", "order": 1,
             "action": "sell", "sellAll": True, "scheduled": True},
            {**buy("a", "2026-12-22", 2, 1000), "scheduled": True},
        ]
        result = calculate(PORTFOLIO, SECURITIES, trades,
                           {"prices": [price("a", "2026-12-22", 100)], "fx": []}, EMPTY, TODAY)
        self.assertEqual(result["rejectedTrades"], {"sell-all": "insufficient_units"})
        self.assertEqual(Decimal(result["positions"][0]["units"]), Decimal("10"))

    def test_interactive_new_future_security_is_saved_without_fetching(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name, value in {
                "config/portfolio.json": PORTFOLIO, "config/securities.json": [],
                "config/trades.json": [], "config/manual-prices.json": EMPTY, "data/prices.json": EMPTY,
            }.items():
                atomic_json(root / name, value)
            answers = ["buy", "2026-12-27", "1234567", "New fund", "fund", "amount", "1000", "", "y"]
            with patch.object(transaction, "ROOT", root), \
                    patch.object(transaction, "datetime", SimpleNamespace(now=lambda _tz: datetime(2026, 12, 26))), \
                    patch("builtins.input", side_effect=answers), \
                    patch.object(transaction.subprocess, "run", return_value=SimpleNamespace(stdout="", stderr="")) as rebuild, \
                    patch("sys.stdout"):
                transaction.main()
            securities = load_json(root / "config/securities.json")
            trades = load_json(root / "config/trades.json")
            self.assertEqual((securities[0]["id"], securities[0]["type"]), ("1234567", "mutual_fund"))
            self.assertTrue(trades[0]["scheduled"])
            self.assertEqual(trades[0]["amountIls"], "1000")
            rebuild.assert_called_once()
            with patch.object(update, "tasekit_prices") as fetch:
                _prices, failures = update.fetch_tase(securities, EMPTY, TODAY)
            self.assertEqual(failures, [])
            fetch.assert_not_called()

    def test_interactive_cancel_prevents_future_trade_even_after_its_date(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            security = {**SECURITIES[0], "id": "1234567", "provider": "tase"}
            future = {**buy("1234567", "2026-12-27", 1, 1000), "scheduled": True}
            for name, value in {
                "config/portfolio.json": PORTFOLIO, "config/securities.json": [security],
                "config/trades.json": [future], "config/manual-prices.json": EMPTY, "data/prices.json": EMPTY,
            }.items():
                atomic_json(root / name, value)
            with patch.object(transaction, "ROOT", root), \
                    patch.object(transaction, "datetime", SimpleNamespace(now=lambda _tz: datetime(2026, 12, 26))), \
                    patch("builtins.input", side_effect=["cancel", "", "1", "y"]), \
                    patch.object(transaction.subprocess, "run", return_value=SimpleNamespace(stdout="", stderr="")), patch("sys.stdout"):
                transaction.main()
            trades = load_json(root / "config/trades.json")
            result = calculate(PORTFOLIO, [security], trades, EMPTY, EMPTY, date(2026, 12, 28))
            self.assertEqual(result["transactionHistory"][0]["status"], "cancelled")
            self.assertEqual(result["positions"], [])

    def test_future_cancellation_cannot_silently_cancel_now(self):
        trades = [buy("a", "2026-12-22", 1, 1000),
                  {"id": "cancel", "date": "2026-12-27", "order": 1, "action": "cancel",
                   "reversesTradeId": "buy-a-1", "scheduled": True}]
        with self.assertRaisesRegex(ValueError, "cancellations cannot be scheduled"):
            calculate(PORTFOLIO, SECURITIES, trades, EMPTY, EMPTY, TODAY)

    def test_cancelled_sell_all_without_executed_units_has_no_amount(self):
        trades = [
            {"id": "sale", "securityId": "a", "date": "2026-12-22", "order": 1,
             "action": "sell", "sellAll": True, "price": "100", "priceDate": "2026-12-22",
             "fxToIls": "1", "fxDate": "2026-12-22"},
            {"id": "cancel", "date": "2026-12-23", "order": 1, "action": "cancel",
             "reversesTradeId": "sale"},
        ]
        result = calculate(PORTFOLIO, SECURITIES, trades, EMPTY, EMPTY, TODAY)
        self.assertIsNone(result["transactionHistory"][0]["amountIls"])

    def test_interactive_cli_displays_hebrew_when_default_encoding_is_not_utf8(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            for name in ("transaction.py", "portfolio.py"):
                shutil.copyfile(Path(__file__).parent / name, scripts / name)
            security = {**SECURITIES[0], "id": "1234567", "name": "קרן", "provider": "tase"}
            for name, value in {
                "config/portfolio.json": {**PORTFOLIO, "trackingStart": (date.today() - timedelta(days=2)).isoformat()},
                "config/securities.json": [security], "config/trades.json": [],
                "config/manual-prices.json": EMPTY, "data/prices.json": EMPTY,
            }.items():
                atomic_json(root / name, value)
            result = subprocess.run(
                [sys.executable, str(scripts / "transaction.py")],
                input=b"buy\n\n1234567\namount\n100\n\nn\n", capture_output=True,
                env={**os.environ, "PYTHONIOENCODING": "cp1252"}, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
            self.assertIn("קרן", result.stdout.decode("utf-8"))
            self.assertEqual(load_json(root / "config/trades.json"), [])

    def test_pending_trade_never_appears_as_cash_or_return(self):
        result = calculate(PORTFOLIO, SECURITIES, [buy("a", "2026-12-22", 1, 10000)], EMPTY, EMPTY, TODAY)
        self.assertIsNone(result["history"][-1]["totalValueIls"])
        self.assertIsNone(result["history"][-1]["cashIls"])
        self.assertEqual(result["pendingTrades"][0]["reason"], "missing_price")

    def test_as_of_prices_and_fx_no_future_values(self):
        trades = [buy("a", "2026-12-22", 1, 10000), buy("b", "2026-12-23", 1, 10000)]
        observations = {
            "prices": [price("a", "2026-12-21", 100), price("a", "2026-12-24", 110),
                       price("b", "2026-12-23", 10, "USD"), price("b", "2026-12-25", 12, "USD")],
            "fx": [{"from": "USD", "date": "2026-12-23", "rateToIls": "4"}],
        }
        result = calculate(PORTFOLIO, SECURITIES, trades, observations, EMPTY, TODAY)
        self.assertEqual(Decimal(result["history"][1]["totalValueIls"]), Decimal("100000"))
        self.assertEqual(Decimal(result["history"][-1]["totalValueIls"]), Decimal("103000"))
        self.assertEqual(Decimal(result["history"][-1]["returnPercent"]), Decimal("3"))
        self.assertEqual(result["securitySeries"]["a"][0]["date"], "2026-12-24")

    def test_partial_sale_realized_profit_and_cost_basis(self):
        trades = [
            buy("a", "2026-12-22", 1, 10000),
            {"id": "sell-a", "securityId": "a", "date": "2026-12-24", "order": 1, "action": "sell", "units": "50", "feeIls": "0"},
        ]
        observations = {"prices": [price("a", "2026-12-22", 100), price("a", "2026-12-24", 120)], "fx": []}
        result = calculate(PORTFOLIO, SECURITIES, trades, observations, EMPTY, TODAY)
        self.assertEqual(Decimal(result["history"][-1]["totalValueIls"]), Decimal("102000"))
        self.assertEqual(Decimal(result["history"][-1]["cashIls"]), Decimal("96000"))
        self.assertEqual(Decimal(result["positions"][0]["costBasisIls"]), Decimal("5000"))
        self.assertEqual(Decimal(result["positions"][0]["returnPercent"]), Decimal("20"))
        self.assertEqual(result["positions"][0]["entryDate"], "2026-12-22")
        self.assertAlmostEqual(float(result["positions"][0]["weightPercent"]), 6000 / 102000 * 100)

    def test_backdated_trade_cannot_cause_later_oversell(self):
        trades = [
            buy("a", "2026-12-22", 1, 10000),
            {"id": "sell-1", "securityId": "a", "date": "2026-12-23", "order": 1, "action": "sell", "units": "80"},
            {"id": "sell-2", "securityId": "a", "date": "2026-12-24", "order": 1, "action": "sell", "units": "30"},
        ]
        with self.assertRaisesRegex(ValueError, "insufficient units"):
            calculate(PORTFOLIO, SECURITIES, trades, {"prices": [price("a", "2026-12-22", 100)], "fx": []}, EMPTY, TODAY)

    def test_manual_agorot_and_override(self):
        stored = {"prices": [price("a", "2026-12-22", 90, source="other")], "fx": []}
        manual = {"prices": [price("a", "2026-12-22", 10000, quoteUnit="agorot", override=True)], "fx": []}
        result = calculate(PORTFOLIO, SECURITIES, [buy("a", "2026-12-22", 1, 10000)], stored, manual, TODAY)
        self.assertEqual(Decimal(result["positions"][0]["units"]), Decimal("100"))

    def test_missing_fx_blocks_entire_portfolio(self):
        result = calculate(PORTFOLIO, SECURITIES, [buy("b", "2026-12-23", 1, 10000)],
                           {"prices": [price("b", "2026-12-23", 10, "USD")], "fx": []}, EMPTY, TODAY)
        self.assertEqual(result["pendingTrades"][0]["reason"], "missing_fx")
        self.assertIsNone(result["history"][-1]["totalValueIls"])

    def test_invalid_funder_url_rejected(self):
        bad = [{**SECURITIES[0], "funderUrl": "https://funder.co.il.attacker.test/"}]
        with self.assertRaisesRegex(ValueError, "invalid Funder URL"):
            calculate(PORTFOLIO, bad, [], EMPTY, EMPTY, TODAY)

    def test_cancellation_replays_history(self):
        trades = [
            buy("a", "2026-12-22", 1, 10000),
            {"id": "cancel", "date": "2026-12-24", "order": 1, "action": "cancel", "reversesTradeId": "buy-a-1"},
        ]
        result = calculate(PORTFOLIO, SECURITIES, trades, EMPTY, EMPTY, TODAY)
        self.assertEqual(Decimal(result["history"][-1]["totalValueIls"]), Decimal("100000"))
        self.assertEqual(result["positions"], [])
        self.assertEqual(result["transactionHistory"][0]["status"], "cancelled")
        self.assertEqual(result["transactionHistory"][0]["cancelledAt"], "2026-12-24")
        self.assertEqual(Decimal(result["transactionHistory"][0]["amountIls"]), Decimal("10000"))

    def test_transaction_history_reports_gross_sale_amount_and_fee(self):
        trades = [
            buy("b", "2026-12-22", 1, 1000),
            {"id": "sell-b", "securityId": "b", "date": "2026-12-24", "order": 1,
             "action": "sell", "units": "10", "feeIls": "5"},
        ]
        observations = {"prices": [price("b", "2026-12-22", 10, "USD"),
                                   price("b", "2026-12-24", 12, "USD")],
                        "fx": [{"from": "USD", "date": "2026-12-22", "rateToIls": "4"}]}
        result = calculate(PORTFOLIO, SECURITIES, trades, observations, EMPTY, TODAY)
        sale, purchase = result["transactionHistory"]
        self.assertEqual((sale["id"], sale["status"], sale["date"]), ("sell-b", "completed", "2026-12-24"))
        self.assertEqual(Decimal(sale["amountIls"]), Decimal("480"))
        self.assertEqual(Decimal(sale["feeIls"]), Decimal("5"))
        self.assertEqual(Decimal(purchase["amountIls"]), Decimal("1000"))
        self.assertEqual(Decimal(result["history"][-1]["cashIls"]), Decimal("99475"))

    def test_transaction_history_marks_unresolved_amounts_and_cancellations(self):
        trades = [
            {"id": "cancelled-sale", "securityId": "a", "date": "2026-12-22", "order": 1,
             "action": "sell", "units": "2", "price": "10", "priceDate": "2026-12-22",
             "fxToIls": "1", "fxDate": "2026-12-22"},
            {"id": "cancel", "date": "2026-12-23", "order": 1, "action": "cancel",
             "reversesTradeId": "cancelled-sale"},
            {"id": "pending", "securityId": "a", "date": "2026-12-24", "order": 1,
             "action": "buy", "units": "5"},
        ]
        result = calculate(PORTFOLIO, SECURITIES, trades, EMPTY, EMPTY, TODAY)
        pending, cancelled = result["transactionHistory"]
        self.assertEqual((pending["status"], pending["pendingReason"], pending["amountIls"]),
                         ("pending", "missing_price", None))
        self.assertEqual((cancelled["status"], cancelled["cancelledAt"]), ("cancelled", "2026-12-23"))
        self.assertEqual(Decimal(cancelled["amountIls"]), Decimal("20"))

    def test_resolved_buy_price_is_frozen_across_price_corrections(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name, value in {
                "config/portfolio.json": PORTFOLIO,
                "config/securities.json": [SECURITIES[0]],
                "config/trades.json": [buy("a", "2026-12-22", 1, 10000)],
                "config/manual-prices.json": {"prices": [price("a", "2026-12-22", 100)], "fx": []},
                "data/prices.json": EMPTY,
            }.items():
                atomic_json(root / name, value)
            with patch.object(update, "ROOT", root), patch("sys.argv", ["update.py"]):
                self.assertEqual(update.main(), 0)
                self.assertEqual(load_json(root / "config/trades.json")[0]["price"], "100")
                atomic_json(root / "config/manual-prices.json", {"prices": [price("a", "2026-12-22", 200)], "fx": []})
                self.assertEqual(update.main(), 0)
            result = load_json(root / "data/dashboard.json")
            self.assertEqual(Decimal(result["positions"][0]["units"]), Decimal("100"))
            self.assertEqual(Decimal(result["positions"][0]["valueIls"]), Decimal("20000"))

    def test_seven_budgeted_purchases_use_the_full_initial_balance(self):
        days = ["2026-12-22", "2026-12-22", "2026-12-23", "2026-12-23", "2026-12-24", "2026-12-24", "2026-12-26"]
        securities = [
            {"id": str(i), "name": str(i), "type": "mutual_fund", "currency": "ILS", "trackingStart": day, "funderUrl": None}
            for i, day in enumerate(days)
        ]
        trades = [buy(str(i), day, i, 40000 if i == 6 else 10000) for i, day in enumerate(days)]
        prices = {"prices": [price(str(i), "2026-12-22", 100) for i in range(7)], "fx": []}
        result = calculate(PORTFOLIO, securities, trades, prices, EMPTY, TODAY)
        self.assertEqual(result["pendingTrades"], [])
        self.assertEqual(len(result["positions"]), 7)
        self.assertEqual(Decimal(result["history"][-1]["cashIls"]), Decimal("0"))
        self.assertEqual(Decimal(result["history"][-1]["totalValueIls"]), Decimal("100000"))

    def test_fetcher_keeps_existing_data_and_reports_provider_failure(self):
        class BadTicker:
            def history(self, **_kwargs):
                raise ValueError("provider unavailable")

        yahoo = SimpleNamespace(Ticker=lambda _ticker: BadTicker())
        configured = [{**SECURITIES[1], "provider": "yahoo", "ticker": "EXAMPLE", "quoteUnit": "USD"}]
        original = {"prices": [price("b", "2026-12-23", 10, "USD")], "fx": []}
        with patch.dict("sys.modules", {"yfinance": yahoo}), patch("sys.stderr"):
            result, failures = update.fetch_yahoo(configured, [], original, TODAY)
        self.assertEqual(result["prices"], original["prices"])
        self.assertEqual(len(failures), 1)

    def test_fetcher_ignores_today_for_an_open_non_israeli_market(self):
        class Frame:
            empty = False

            def iterrows(self):
                return iter([
                    (datetime(2026, 12, 25), {"Close": 12}),
                    (datetime(2026, 12, 26), {"Close": 13}),
                ])

        class Ticker:
            def history(self, **_kwargs):
                return Frame()

        yahoo = SimpleNamespace(Ticker=lambda _ticker: Ticker())
        configured = [{**SECURITIES[1], "provider": "yahoo", "ticker": "EXAMPLE", "quoteUnit": "USD"}]
        with patch.dict("sys.modules", {"yfinance": yahoo}):
            result, failures = update.fetch_yahoo(configured, [], EMPTY, TODAY)
        self.assertEqual(failures, [])
        self.assertEqual([item["date"] for item in result["prices"]], ["2026-12-25"])

    def test_eodhd_fetches_dated_closes_and_preserves_precision(self):
        configured = [{**SECURITIES[0], "provider": "eodhd", "ticker": "EXAMPLE.TA", "quoteUnit": "agorot"}]
        payload = b'[{"date":"2026-12-21","close":125.123456789012345},{"date":"2026-12-24","close":130}]'
        with patch.object(update, "urlopen", return_value=BytesIO(payload)) as request:
            result, failures = update.fetch_eodhd(configured, EMPTY, TODAY, "test-key")
        self.assertEqual(failures, [])
        self.assertEqual([p["date"] for p in result["prices"]], ["2026-12-21", "2026-12-24"])
        self.assertEqual(result["prices"][0]["price"], "125.123456789012345")
        self.assertEqual(result["prices"][0]["quoteUnit"], "agorot")
        url = request.call_args.args[0].full_url
        self.assertIn("/api/eod/EXAMPLE.TA?", url)
        self.assertIn("from=2026-12-08", url)
        self.assertIn("to=2026-12-25", url)
        self.assertIn("api_token=test-key", url)

    def test_eodhd_rejects_bad_rows_without_partial_updates(self):
        configured = [{**SECURITIES[0], "provider": "eodhd", "ticker": "EXAMPLE.TA", "quoteUnit": "ILS"}]
        original = {"prices": [price("a", "2026-12-20", 100)], "fx": []}
        payload = b'[{"date":"2026-12-21","close":120},{"date":"2026-12-26","close":130}]'
        with patch.object(update, "urlopen", return_value=BytesIO(payload)), patch("sys.stderr"):
            result, failures = update.fetch_eodhd(configured, original, TODAY, "test-key")
        self.assertEqual(result["prices"], original["prices"])
        self.assertIn("out-of-range", failures[0])

    def test_eodhd_repeated_history_is_idempotent(self):
        configured = [{**SECURITIES[0], "provider": "eodhd", "ticker": "EXAMPLE.TA", "quoteUnit": "ILS"}]
        payload = b'[{"date":"2026-12-21","close":100}]'
        with patch.object(update, "urlopen", side_effect=lambda *args, **kwargs: BytesIO(payload)):
            result, failures = update.fetch_eodhd(configured, EMPTY, TODAY, "test-key")
            result, second_failures = update.fetch_eodhd(configured, result, TODAY, "test-key")
        self.assertEqual(failures + second_failures, [])
        self.assertEqual(len(result["prices"]), 1)

    def test_eodhd_http_error_does_not_expose_key(self):
        configured = [{**SECURITIES[0], "provider": "eodhd", "ticker": "EXAMPLE.TA", "quoteUnit": "ILS"}]
        error = HTTPError("https://eodhd.com/?api_token=test-key", 403, "Forbidden", {}, None)
        with patch.object(update, "urlopen", side_effect=error), patch("sys.stderr") as output:
            result, failures = update.fetch_eodhd(configured, EMPTY, TODAY, "test-key")
        self.assertEqual(result["prices"], [])
        self.assertIn("HTTP 403", failures[0])
        self.assertNotIn("test-key", failures[0])
        self.assertNotIn("test-key", "".join(call.args[0] for call in output.write.call_args_list))

    def test_eodhd_missing_mapping_and_conflicts_are_reported(self):
        configured = [{**SECURITIES[0], "provider": "eodhd", "ticker": None, "quoteUnit": None}]
        with patch.object(update, "urlopen") as request, patch("sys.stderr"):
            result, failures = update.fetch_eodhd(configured, EMPTY, TODAY, "test-key")
        self.assertEqual(result["prices"], [])
        self.assertIn("verified EODHD ticker", failures[0])
        request.assert_not_called()
        configured[0].update(ticker="EXAMPLE.TA", quoteUnit="ILS")
        original = {"prices": [price("a", "2026-12-24", 100)], "fx": []}
        with patch.object(update, "urlopen", return_value=BytesIO(b'[{"date":"2026-12-24","close":125}]')), patch("sys.stderr"):
            result, failures = update.fetch_eodhd(configured, original, TODAY, "test-key")
        self.assertEqual(result["prices"], original["prices"])
        self.assertIn("different price", failures[0])

    def test_eodhd_search_reports_identifiers_without_saving_prices(self):
        payload = b'[{"Code":"TEST","Exchange":"TA","Name":"Example","ISIN":"IL123","previousClose":123}]'
        with patch.object(update, "urlopen", return_value=BytesIO(payload)) as request, patch("sys.stdout") as output:
            failures = update.search_eodhd(["a"], "test-key")
        self.assertEqual(failures, [])
        self.assertIn("/api/search/a?", request.call_args.args[0].full_url)
        printed = "".join(call.args[0] for call in output.write.call_args_list)
        self.assertIn('"Code": "TEST"', printed)
        self.assertNotIn("previousClose", printed)
        self.assertNotIn("test-key", printed)

    def test_eodhd_search_custom_queries_are_encoded_and_do_not_update_data(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            atomic_json(root / "config/securities.json", [SECURITIES[0]])
            argv = ["update.py", "--search-eodhd", "--eodhd-query", "IL0051028764",
                    "--eodhd-query", "Harel Infrastructure"]
            with patch.object(update, "ROOT", root), patch.object(update, "eodhd_request", return_value=[]) as request, \
                    patch.dict("os.environ", {"API_EODHD_KEY": "test-key"}), \
                    patch("sys.argv", argv), patch("sys.stdout"):
                self.assertEqual(update.main(), 0)
            self.assertEqual([call.args[0] for call in request.call_args_list],
                             ["search/IL0051028764", "search/Harel%20Infrastructure"])
            self.assertFalse((root / "data").exists())

    def test_eodhd_main_persists_history_and_resolves_trade(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            security = {**SECURITIES[0], "provider": "eodhd", "ticker": "EXAMPLE.TA", "quoteUnit": "ILS"}
            for name, value in {
                "config/portfolio.json": PORTFOLIO,
                "config/securities.json": [security],
                "config/trades.json": [buy("a", "2026-12-22", 1, 10000)],
                "config/manual-prices.json": EMPTY,
                "data/prices.json": EMPTY,
            }.items():
                atomic_json(root / name, value)
            payload = b'[{"date":"2026-12-21","close":100},{"date":"2026-12-24","close":120}]'
            with patch.object(update, "ROOT", root), patch.object(update, "urlopen", return_value=BytesIO(payload)), \
                    patch.dict("os.environ", {"API_EODHD_KEY": "test-key"}), \
                    patch.object(update, "datetime", SimpleNamespace(now=lambda _tz: datetime(2026, 12, 26))), \
                    patch("sys.argv", ["update.py", "--fetch-eodhd"]):
                self.assertEqual(update.main(), 0)
            self.assertEqual(len(load_json(root / "data/prices.json")["prices"]), 2)
            self.assertEqual(load_json(root / "config/trades.json")[0]["priceDate"], "2026-12-21")
            self.assertEqual(load_json(root / "data/dashboard.json")["pendingTrades"], [])

    def test_tase_main_stores_agorot_history_and_resolves_trade(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            security = {**SECURITIES[0], "provider": "tase", "quoteUnit": "agorot"}
            for name, value in {
                "config/portfolio.json": PORTFOLIO,
                "config/securities.json": [security],
                "config/trades.json": [buy("a", "2026-12-22", 1, 10000)],
                "config/manual-prices.json": EMPTY,
                "data/prices.json": EMPTY,
            }.items():
                atomic_json(root / name, value)
            closes = [(date(2026, 12, 21), 400.0), (date(2026, 12, 24), 480.85)]
            with patch.object(update, "ROOT", root), patch.object(update, "tasekit_prices", return_value=closes), \
                    patch.object(update, "datetime", SimpleNamespace(now=lambda _tz: datetime(2026, 12, 26))), \
                    patch("sys.argv", ["update.py", "--fetch-tase"]), patch("sys.stdout"):
                self.assertEqual(update.main(), 0)
            result = load_json(root / "data/dashboard.json")
            self.assertEqual(result["pendingTrades"], [])
            self.assertEqual(Decimal(result["positions"][0]["units"]), Decimal("2500"))
            self.assertEqual(load_json(root / "data/prices.json")["prices"][1]["price"], "480.85")

    def test_tase_fetches_only_recent_days_after_first_run(self):
        configured = [{**SECURITIES[0], "provider": "tase", "quoteUnit": "agorot"}]
        closes = [(date(2026, 12, 24), 480.85)]
        with patch.object(update, "tasekit_prices", return_value=closes) as fetch, patch("sys.stdout"):
            result, failures = update.fetch_tase(configured, EMPTY, TODAY)
            result, second_failures = update.fetch_tase(configured, result, TODAY)
        self.assertEqual(failures + second_failures, [])
        self.assertEqual(len(result["prices"]), 1)
        self.assertEqual([call.args[1:] for call in fetch.call_args_list],
                         [(date(2026, 12, 8), TODAY), (date(2026, 12, 17), TODAY)])

    def test_tase_bad_response_preserves_history(self):
        configured = [{**SECURITIES[0], "provider": "tase", "quoteUnit": "agorot"}]
        original = {"prices": [price("a", "2026-12-24", 100, quoteUnit="agorot")], "fx": []}
        for response in ([(date(2026, 12, 23), 100.0), (date(2026, 12, 24), 101.0)],
                         [(date(2026, 12, 23), 100.0), (date(2026, 12, 27), 101.0)],
                         [(date(2026, 12, 23), float("nan"))], []):
            with patch.object(update, "tasekit_prices", return_value=response), patch("sys.stderr"):
                result, failures = update.fetch_tase(configured, original, TODAY)
            self.assertEqual(result["prices"], original["prices"])
            self.assertEqual(len(failures), 1)

    @unittest.skipUnless(find_spec("tasekit"), "TASEKit is not installed")
    def test_tasekit_fund_history_uses_maya_redemption_price_in_short_windows(self):
        def history(_client, fund_id, from_date, to_date):
            day = date.fromisoformat(to_date[:10]).strftime("%d.%m.%Y")
            return f"fund,date,purchase,redemption\n{fund_id},{day},101.00,100.00\n"

        with patch("tasekit.api.TaseClient.fetch_maya_fund_history_csv", autospec=True, side_effect=history) as maya, \
                patch("tasekit.api.TaseClient.fetch_eod_csv") as exchange:
            closes = update.tasekit_prices({"id": "5102876", "type": "mutual_fund"}, date(2026, 11, 20), TODAY)
        self.assertEqual(closes, [(TODAY, 100.0), (date(2026, 12, 1), 100.0)])
        self.assertEqual([call.args[2:] for call in maya.call_args_list],
                         [("2026-12-02T00:00:00.000Z", "2026-12-26T00:00:00.000Z"),
                          ("2026-11-07T00:00:00.000Z", "2026-12-01T00:00:00.000Z")])
        exchange.assert_not_called()

    def test_api_ninjas_uses_supplied_date_and_private_header(self):
        configured = [{**SECURITIES[0], "provider": "api_ninjas", "ticker": "IL:123", "quoteUnit": "ILS"}]
        payload = b'{"fund_ticker":"IL:123","currency":"ILS","price":125.5}'
        with patch.object(update, "urlopen", return_value=BytesIO(payload)) as request:
            result, failures = update.fetch_api_ninjas(configured, EMPTY, {"a": "2026-12-24"}, TODAY, "test-key")
        self.assertEqual(failures, [])
        self.assertEqual(result["prices"][0]["date"], "2026-12-24")
        self.assertEqual(result["prices"][0]["price"], "125.5")
        self.assertEqual(request.call_args.args[0].get_header("X-api-key"), "test-key")
        self.assertNotIn("test-key", request.call_args.args[0].full_url)

    def test_api_ninjas_reports_unavailable_price_and_preserves_history(self):
        configured = [{**SECURITIES[0], "provider": "api_ninjas", "ticker": "IL:123", "quoteUnit": "ILS"}]
        original = {"prices": [price("a", "2026-12-22", 100)], "fx": []}
        payload = b'{"fund_ticker":"IL:123","currency":"ILS","price":"premium only"}'
        with patch.object(update, "urlopen", return_value=BytesIO(payload)), patch("sys.stderr"):
            result, failures = update.fetch_api_ninjas(configured, original, {"a": "2026-12-24"}, TODAY, "test-key")
        self.assertEqual(result["prices"], original["prices"])
        self.assertIn("price unavailable", failures[0])

    def test_api_ninjas_rejects_invalid_date_before_request(self):
        configured = [{**SECURITIES[0], "provider": "api_ninjas", "ticker": "IL:123", "quoteUnit": "ILS"}]
        with patch.object(update, "urlopen") as request:
            with self.assertRaisesRegex(ValueError, "future"):
                update.fetch_api_ninjas(configured, EMPTY, {"a": "2026-12-27"}, TODAY, "test-key")
        request.assert_not_called()

    def test_api_ninjas_rejects_conflicting_existing_price(self):
        configured = [{**SECURITIES[0], "provider": "api_ninjas", "ticker": "IL:123", "quoteUnit": "ILS"}]
        original = {"prices": [price("a", "2026-12-24", 100)], "fx": []}
        payload = b'{"fund_ticker":"IL:123","currency":"ILS","price":125.5}'
        with patch.object(update, "urlopen", return_value=BytesIO(payload)), patch("sys.stderr"):
            result, failures = update.fetch_api_ninjas(configured, original, {"a": "2026-12-24"}, TODAY, "test-key")
        self.assertEqual(result["prices"], original["prices"])
        self.assertIn("different price", failures[0])

    def test_api_ninjas_stock_uses_stock_endpoint(self):
        configured = [{**SECURITIES[1], "provider": "api_ninjas", "ticker": "EXAMPLE", "quoteUnit": "USD"}]
        payload = b'{"ticker":"EXAMPLE","currency":"USD","price":12.34567890123456789}'
        with patch.object(update, "urlopen", return_value=BytesIO(payload)) as request:
            result, failures = update.fetch_api_ninjas(configured, EMPTY, {"b": "2026-12-24"}, TODAY, "test-key")
        self.assertEqual(failures, [])
        self.assertIn("/v1/stockprice?", request.call_args.args[0].full_url)
        self.assertEqual(result["prices"][0]["price"], "12.34567890123456789")

    def test_api_ninjas_main_persists_price_with_env_key(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            security = {**SECURITIES[0], "provider": "api_ninjas", "ticker": "IL:123", "quoteUnit": "ILS"}
            for name, value in {
                "config/portfolio.json": PORTFOLIO,
                "config/securities.json": [security],
                "config/trades.json": [buy("a", "2026-12-22", 1, 10000)],
                "config/manual-prices.json": EMPTY,
                "data/prices.json": EMPTY,
            }.items():
                atomic_json(root / name, value)
            payload = b'{"fund_ticker":"IL:123","currency":"ILS","price":125.5}'
            argv = ["update.py", "--fetch-api-ninjas", "--api-ninjas-date", "a=2026-12-24"]
            with patch.object(update, "ROOT", root), patch.object(update, "urlopen", return_value=BytesIO(payload)), \
                    patch.dict("os.environ", {"API_NINJAS_KEY": "test-key"}), patch("sys.argv", argv):
                self.assertEqual(update.main(), 0)
            self.assertEqual(load_json(root / "data/prices.json")["prices"][0]["date"], "2026-12-24")
            self.assertNotIn("price", load_json(root / "config/trades.json")[0])
            self.assertEqual(len(load_json(root / "data/dashboard.json")["pendingTrades"]), 1)


if __name__ == "__main__":
    unittest.main()
