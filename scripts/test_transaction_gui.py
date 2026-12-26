import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from portfolio import atomic_json, load_json

if find_spec("tkinter") and find_spec("_tkinter"):
    import tkinter as tk
    import transaction_gui
else:
    tk = None


@unittest.skipUnless(tk, "Tkinter is unavailable")
class TransactionGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Desktop display unavailable: {exc}")
        self.window.withdraw()
        self.addCleanup(self.window.destroy)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        scripts = self.root / "scripts"
        scripts.mkdir()
        for name in ("update.py", "portfolio.py"):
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
        self.ask = self.enterContext(patch.object(transaction_gui.messagebox, "askyesno", return_value=True))
        self.info = self.enterContext(patch.object(transaction_gui.messagebox, "showinfo"))
        self.error = self.enterContext(patch.object(transaction_gui.messagebox, "showerror"))
        self.editor = transaction_gui.TransactionEditor(self.window, self.root)

    def test_schedule_new_stock_and_cancel_it(self):
        editor = self.editor
        editor.security.set(transaction_gui.NEW_SECURITY)
        editor.update_controls()
        editor.new_id.set("7654321")
        editor.new_name.set("New stock")
        editor.new_type.set("stock")
        editor.trade_date.set((self.today + timedelta(days=1)).isoformat())
        editor.value.set("1000")
        editor.submit_trade()
        self.error.assert_not_called()
        trades = load_json(self.root / "config" / "trades.json")
        self.assertEqual((trades[-1]["securityId"], trades[-1]["amountIls"]), ("7654321", "1000"))
        self.assertEqual(load_json(self.root / "config" / "securities.json")[-1]["type"], "stock")
        self.assertEqual(load_json(self.root / "data" / "dashboard.json")["transactionHistory"][0]["status"], "scheduled")

        editor.trades_table.selection_set(trades[-1]["id"])
        editor.submit_cancel()
        self.error.assert_not_called()
        self.assertEqual(load_json(self.root / "config" / "trades.json")[-1]["reversesTradeId"], trades[-1]["id"])
        self.assertEqual(load_json(self.root / "data" / "dashboard.json")["transactionHistory"][0]["status"], "cancelled")

    def test_sell_all_previews_and_freezes_units(self):
        editor = self.editor
        editor.action.set("sell")
        editor.update_controls()
        editor.sizing.set("all")
        editor.update_controls()
        editor.submit_trade()
        self.error.assert_not_called()
        sale = load_json(self.root / "config" / "trades.json")[-1]
        self.assertEqual(sale["action"], "sell")
        self.assertEqual(sale["executedUnits"], "10")
        self.assertIn("Units: 10", self.ask.call_args.args[1])
        self.assertEqual(load_json(self.root / "data" / "dashboard.json")["transactionHistory"][0]["status"], "completed")

    def test_buy_by_units_and_sell_by_amount_with_fees(self):
        editor = self.editor
        editor.sizing.set("units")
        editor.value.set("3")
        editor.fee.set("1")
        editor.submit_trade()
        editor.action.set("sell")
        editor.update_controls()
        editor.sizing.set("amount")
        editor.value.set("250")
        editor.fee.set("5")
        editor.submit_trade()
        self.error.assert_not_called()
        buy_trade, sale = load_json(self.root / "config" / "trades.json")[-2:]
        self.assertEqual((buy_trade["units"], buy_trade["feeIls"]), ("3", "1"))
        self.assertEqual((sale["amountIls"], sale["executedUnits"], sale["feeIls"]), ("250", "2.5", "5"))

    def test_declined_or_stale_preview_does_not_save_trade(self):
        editor = self.editor
        editor.value.set("1000")
        self.ask.return_value = False
        editor.submit_trade()
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])

        def change_data(*_args, **_kwargs):
            atomic_json(self.root / "config" / "manual-prices.json", {
                "prices": [{"securityId": "1234567", "date": self.today.isoformat(),
                            "price": "101", "currency": "ILS"}], "fx": [],
            })
            return True

        self.ask.side_effect = change_data
        editor.submit_trade()
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])
        self.assertIn("changed since the preview", self.error.call_args.args[1])

    def test_rejected_buy_is_not_saved(self):
        self.editor.value.set("200000")
        self.editor.submit_trade()
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])
        self.assertIn("insufficient_cash", self.error.call_args.args[1])
        self.ask.assert_not_called()

    def test_invalid_fee_is_reported_without_saving(self):
        self.editor.value.set("1000")
        self.editor.fee.set("")
        self.editor.submit_trade()
        self.assertEqual(load_json(self.root / "config" / "trades.json"), [self.buy])
        self.assertIn("fee", self.error.call_args.args[1])
        self.ask.assert_not_called()

    def test_dashboard_failure_reports_that_trade_was_saved(self):
        self.editor.value.set("1000")
        failure = subprocess.CalledProcessError(1, ["update"], stderr="update failed")
        with patch.object(transaction_gui, "rebuild_dashboard", side_effect=failure):
            self.editor.submit_trade()
        self.assertEqual(len(load_json(self.root / "config" / "trades.json")), 2)
        self.assertIn("Trade saved", self.error.call_args.args[0])
        self.assertIn("update failed", self.error.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
