import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from portfolio import atomic_json, load_json


class ParameterizedTransactionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        scripts = self.root / "scripts"
        scripts.mkdir()
        for name in ("transaction.py", "portfolio.py", "update.py"):
            shutil.copyfile(Path(__file__).parent / name, scripts / name)
        self.today = datetime.now(ZoneInfo("Asia/Jerusalem")).date()
        start = (self.today - timedelta(days=2)).isoformat()
        self.security = {"id": "1234567", "name": "Test fund", "type": "mutual_fund",
                         "currency": "ILS", "provider": "tase", "quoteUnit": "agorot",
                         "trackingStart": start, "funderUrl": None}
        self.buy = {"id": "existing-buy", "date": start, "order": 1, "securityId": "1234567",
                    "action": "buy", "amountIls": "1000", "feeIls": "0",
                    "price": "100", "priceDate": start, "fxToIls": "1", "fxDate": start}
        for name, value in {
            "config/portfolio.json": {"baseCurrency": "ILS", "initialCashIls": "100000", "trackingStart": start},
            "config/securities.json": [self.security], "config/trades.json": [self.buy],
            "config/manual-prices.json": {"prices": [], "fx": []},
            "data/prices.json": {"prices": [{"securityId": "1234567", "date": start,
                                             "price": "100", "currency": "ILS"}], "fx": []},
        }.items():
            atomic_json(self.root / name, value)
        self.script = scripts / "transaction.py"

    def run_cli(self, *args, input_text=""):
        return subprocess.run([sys.executable, str(self.script), *args], input=input_text,
                              text=True, encoding="utf-8", capture_output=True, timeout=30)

    def test_buy_and_sell_modes_save_without_prompts_when_confirmed(self):
        commands = [
            ("--action", "buy", "--security-id", "1234567", "--amount", "200", "--fee", "2", "--yes"),
            ("--action", "sell", "--security-id", "1234567", "--units", "2", "--yes"),
            ("--action", "sell", "--security-id", "1234567", "--sell-all", "--yes"),
        ]
        for command in commands:
            result = self.run_cli(*command)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("Save this virtual trade?", result.stdout)
        buy, sale, sell_all = load_json(self.root / "config" / "trades.json")[-3:]
        self.assertEqual((buy["date"], buy["amountIls"], buy["feeIls"]), (self.today.isoformat(), "200", "2"))
        self.assertEqual((sale["units"], sale["action"]), ("2", "sell"))
        self.assertTrue(sell_all["sellAll"])
        self.assertEqual(sell_all["executedUnits"], "10")
        self.assertEqual(load_json(self.root / "data" / "dashboard.json")["positions"], [])

    def test_schedule_new_stock_with_parameters(self):
        future = (self.today + timedelta(days=1)).isoformat()
        result = self.run_cli("--action", "buy", "--security-id", "7654321", "--name", "Test stock",
                              "--type", "stock", "--date", future, "--units", "3", "--yes")
        self.assertEqual(result.returncode, 0, result.stderr)
        security = load_json(self.root / "config" / "securities.json")[-1]
        trade = load_json(self.root / "config" / "trades.json")[-1]
        self.assertEqual((security["id"], security["type"]), ("7654321", "stock"))
        self.assertEqual((trade["date"], trade["units"], trade["feeIls"]), (future, "3", "0"))
        self.assertIn('"status": "scheduled"', result.stdout)
        self.assertEqual(load_json(self.root / "data" / "dashboard.json")["transactionHistory"][0]["status"], "scheduled")

    def test_dry_run_and_declined_confirmation_make_no_changes(self):
        base = ("--action", "sell", "--security-id", "1234567", "--amount", "200")
        preview = self.run_cli(*base, "--dry-run")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn('"executedUnits": "2"', preview.stdout)
        self.assertIn('"name": "Test fund"', preview.stdout)
        self.assertIn("Preview only; no changes made.", preview.stdout)
        declined = self.run_cli(*base, input_text="n\n")
        self.assertEqual(declined.returncode, 0, declined.stderr)
        self.assertIn("No changes made.", declined.stdout)
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])
        self.assertFalse((self.root / "data" / "dashboard.json").exists())

    def test_new_security_preview_does_not_save_and_missing_price_stays_pending(self):
        args = ("--action", "buy", "--security-id", "7654321", "--name", "Test stock",
                "--type", "stock", "--amount", "100")
        preview = self.run_cli(*args, "--dry-run")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn('"status": "pending"', preview.stdout)
        self.assertIn('"name": "Test stock"', preview.stdout)
        self.assertEqual(load_json(self.root / "config" / "securities.json"), [self.security])
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])
        saved = self.run_cli(*args, "--yes")
        self.assertEqual(saved.returncode, 0, saved.stderr)
        dashboard = load_json(self.root / "data" / "dashboard.json")
        self.assertEqual(dashboard["pendingTrades"][0]["reason"], "missing_price")

    def test_missing_confirmation_fails_without_writing(self):
        result = self.run_cli("--action", "buy", "--security-id", "1234567", "--amount", "100")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No input provided; no changes made.", result.stderr)
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])

    def test_invalid_arguments_and_rejected_trade_do_not_write(self):
        cases = [
            (("--action", "buy", "--security-id", "1234567", "--amount", "100", "--units", "1"), "not allowed"),
            (("--action", "buy", "--security-id", "1234567", "--sell-all"), "--sell-all requires"),
            (("--action", "buy", "--security-id", "7654321", "--name", "New", "--amount", "100", "--yes"), "valid type"),
            (("--action", "buy", "--security-id", "1234567", "--name", "Ignored", "--amount", "100"), "only for new"),
            (("--action", "sell", "--security-id", "1234567", "--units", "1000", "--yes"), "insufficient_units"),
            (("--action", "buy", "--security-id", "1234567", "--amount", "0", "--yes"), "positive"),
            (("--action", "buy", "--security-id", "1234567", "--amount", "100", "--fee", "-1", "--yes"), "non-negative"),
            (("--action", "buy", "--security-id", "1234567", "--amount", "100", "--date", "invalid", "--yes"), "invalid ISO date"),
            (("--action", "buy", "--security-id", "1234567", "--amount", "100", "--yes", "--dry-run"), "not allowed"),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])
                self.assertEqual(load_json(self.root / "config" / "securities.json"), [self.security])

    def test_help_requires_no_transaction_and_does_not_save(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--security-id", result.stdout)
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])


if __name__ == "__main__":
    unittest.main()
