import copy
import subprocess
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from zoneinfo import ZoneInfo

from portfolio import ROOT, calculate, load_json, parse_date
from transaction import (
    cancellable_trades,
    make_cancellation,
    make_security_trade,
    preview_transaction,
    rebuild_dashboard,
    save_transaction,
)


NEW_SECURITY = "Add a new TASE security..."


def load_state(root):
    return {
        "portfolio": load_json(root / "config" / "portfolio.json"),
        "securities": load_json(root / "config" / "securities.json"),
        "trades": load_json(root / "config" / "trades.json"),
        "stored": load_json(root / "data" / "prices.json"),
        "manual": load_json(root / "config" / "manual-prices.json"),
    }


def today_in_israel():
    return datetime.now(ZoneInfo("Asia/Jerusalem")).date()


def next_order(trades, day):
    return 1 + max((item["order"] for item in trades if item["date"] == day.isoformat()), default=0)


class TransactionEditor:
    def __init__(self, window, root=ROOT):
        self.window, self.root = window, root
        self.window.title("Virtual portfolio - developer transaction editor")
        self.window.minsize(720, 600)
        self.action = tk.StringVar(value="buy")
        self.trade_date = tk.StringVar(value=today_in_israel().isoformat())
        self.security = tk.StringVar()
        self.new_id = tk.StringVar()
        self.new_name = tk.StringVar()
        self.new_type = tk.StringVar(value="fund")
        self.sizing = tk.StringVar(value="amount")
        self.value = tk.StringVar()
        self.fee = tk.StringVar(value="0")
        self.cancel_date = tk.StringVar(value=today_in_israel().isoformat())
        self.security_ids = {}

        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Virtual portfolio transactions", font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Local developer tool. No broker orders are placed.", wraplength=680).pack(anchor="w", pady=(2, 12))
        tabs = ttk.Notebook(frame)
        tabs.pack(fill="both", expand=True)
        trade_tab = ttk.Frame(tabs, padding=12)
        cancel_tab = ttk.Frame(tabs, padding=12)
        tabs.add(trade_tab, text="Buy / sell")
        tabs.add(cancel_tab, text="Cancel transaction")
        trade_tab.columnconfigure(1, weight=1)
        cancel_tab.columnconfigure(0, weight=1)
        cancel_tab.rowconfigure(2, weight=1)

        ttk.Label(trade_tab, text="Action").grid(row=0, column=0, sticky="w", pady=5)
        actions = ttk.Frame(trade_tab)
        actions.grid(row=0, column=1, sticky="w")
        ttk.Radiobutton(actions, text="Buy", variable=self.action, value="buy", command=self.update_controls).pack(side="left")
        ttk.Radiobutton(actions, text="Sell", variable=self.action, value="sell", command=self.update_controls).pack(side="left", padx=12)
        self.field(trade_tab, 1, "Trade date (YYYY-MM-DD)", self.trade_date)
        ttk.Label(trade_tab, text="TASE security").grid(row=2, column=0, sticky="w", pady=5)
        self.security_select = ttk.Combobox(trade_tab, textvariable=self.security, state="readonly")
        self.security_select.grid(row=2, column=1, sticky="ew", pady=5)
        self.security_select.bind("<<ComboboxSelected>>", self.update_controls)
        self.new_id_entry = self.field(trade_tab, 3, "New security number", self.new_id)
        self.new_name_entry = self.field(trade_tab, 4, "New security name", self.new_name)
        ttk.Label(trade_tab, text="New security type").grid(row=5, column=0, sticky="w", pady=5)
        self.type_select = ttk.Combobox(trade_tab, textvariable=self.new_type, values=("fund", "stock", "etf"), state="readonly")
        self.type_select.grid(row=5, column=1, sticky="ew", pady=5)
        ttk.Label(trade_tab, text="Specify").grid(row=6, column=0, sticky="w", pady=5)
        self.sizing_select = ttk.Combobox(trade_tab, textvariable=self.sizing, values=("amount", "units"), state="readonly")
        self.sizing_select.grid(row=6, column=1, sticky="ew", pady=5)
        self.sizing_select.bind("<<ComboboxSelected>>", self.update_controls)
        self.value_entry = self.field(trade_tab, 7, "Gross amount (ILS) / units", self.value)
        self.field(trade_tab, 8, "Fee (ILS)", self.fee)
        ttk.Label(trade_tab, text="Amounts exclude fees. New security quotes must be verified as agorot.",
                  wraplength=650).grid(row=9, column=0, columnspan=2, sticky="w", pady=(12, 8))
        ttk.Button(trade_tab, text="Preview and save", command=self.submit_trade).grid(row=10, column=1, sticky="e", pady=8)

        ttk.Label(cancel_tab, text="Select a transaction to cancel, including a scheduled one.").grid(row=0, column=0, sticky="w")
        date_row = ttk.Frame(cancel_tab)
        date_row.grid(row=1, column=0, sticky="ew", pady=8)
        ttk.Label(date_row, text="Cancellation date (YYYY-MM-DD)").pack(side="left")
        ttk.Entry(date_row, textvariable=self.cancel_date, width=14).pack(side="left", padx=10)
        table_frame = ttk.Frame(cancel_tab)
        table_frame.grid(row=2, column=0, sticky="nsew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        self.trades_table = ttk.Treeview(table_frame, columns=("date", "action", "security", "status"),
                                         show="headings", selectmode="browse", height=12)
        for column, title, width in (("date", "Date", 100), ("action", "Action", 75),
                                      ("security", "Security", 300), ("status", "Status", 110)):
            self.trades_table.heading(column, text=title)
            self.trades_table.column(column, width=width, minwidth=60)
        self.trades_table.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.trades_table.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.trades_table.configure(yscrollcommand=scrollbar.set)
        buttons = ttk.Frame(cancel_tab)
        buttons.grid(row=3, column=0, sticky="e", pady=10)
        ttk.Button(buttons, text="Reload", command=self.refresh).pack(side="left", padx=8)
        ttk.Button(buttons, text="Preview cancellation", command=self.submit_cancel).pack(side="left")
        self.refresh()

    @staticmethod
    def field(parent, row, label, variable):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=5, padx=(0, 15))
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(row=row, column=1, sticky="ew", pady=5)
        return entry

    def update_controls(self, _event=None):
        new = self.security.get() == NEW_SECURITY
        for entry in (self.new_id_entry, self.new_name_entry):
            entry.configure(state="normal" if new else "disabled")
        self.type_select.configure(state="readonly" if new else "disabled")
        choices = ("amount", "units", "all") if self.action.get() == "sell" else ("amount", "units")
        self.sizing_select.configure(values=choices)
        if self.sizing.get() not in choices:
            self.sizing.set("amount")
        self.value_entry.configure(state="disabled" if self.sizing.get() == "all" else "normal")

    def refresh(self):
        try:
            state = load_state(self.root)
            result = calculate(state["portfolio"], state["securities"], state["trades"],
                               state["stored"], state["manual"], today_in_israel())
            statuses = {item["id"]: item["status"] for item in result["transactionHistory"]}
            self.security_ids = {
                f"{item['id']} | {item['name']}": item["id"] for item in state["securities"]
                if item.get("provider") == "tase" and item["currency"] == "ILS"
            }
            values = [*self.security_ids, NEW_SECURITY]
            self.security_select.configure(values=values)
            if self.security.get() not in values:
                self.security.set(values[0])
            self.update_controls()
            self.trades_table.delete(*self.trades_table.get_children())
            names = {item["id"]: item["name"] for item in state["securities"]}
            for item in sorted(cancellable_trades(state["trades"]),
                               key=lambda trade: (trade["date"], trade["order"]), reverse=True):
                sid = item["securityId"]
                self.trades_table.insert("", "end", iid=item["id"],
                                         values=(item["date"], item["action"], f"{sid} | {names[sid]}", statuses[item["id"]]))
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Cannot load portfolio", str(exc), parent=self.window)

    def submit_trade(self):
        try:
            state, today = load_state(self.root), today_in_israel()
            day = parse_date(self.trade_date.get().strip(), "trade date")
            securities = copy.deepcopy(state["securities"])
            if self.security.get() == NEW_SECURITY:
                sid = self.new_id.get().strip()
                if any(item["id"] == sid for item in securities):
                    raise ValueError("This security already exists; select it from the list.")
            else:
                sid = self.security_ids.get(self.security.get())
                if not sid or not any(item["id"] == sid for item in securities):
                    raise ValueError("Select an existing TASE security or add a new one.")
            old_security = next((item for item in securities if item["id"] == sid), None)
            old_start = old_security["trackingStart"] if old_security else None
            trade = make_security_trade(
                self.action.get(), day, next_order(state["trades"], day), securities, sid,
                self.new_name.get().strip(), self.new_type.get(), self.sizing.get(),
                self.value.get().strip(), self.fee.get().strip(),
            )
            entry = preview_transaction(state["portfolio"], securities, state["trades"],
                                        state["stored"], state["manual"], today, trade)
            security_name = next(item["name"] for item in securities if item["id"] == sid)
            details = [f"Action: {trade['action']}", f"Security: {security_name} ({sid})", f"Date: {trade['date']}",
                       f"Status: {entry['status']}", f"Gross amount (ILS): {entry['amountIls'] or 'not yet known'}",
                       f"Fee (ILS): {trade['feeIls']}"]
            if "units" in trade:
                details.append(f"Requested units: {trade['units']}")
            elif trade.get("sellAll"):
                details.append("Requested units: all holdings at execution")
            elif "amountIls" in trade:
                details.append(f"Requested gross amount (ILS): {trade['amountIls']}")
            if "price" in trade:
                details.append(f"Price: {trade['price']} ILS on {trade['priceDate']}")
            if "executedUnits" in trade:
                details.append(f"Units: {trade['executedUnits']}")
            if old_start and day.isoformat() < old_start:
                details.append(f"Tracking start will change from {old_start} to {day.isoformat()}.")
            if old_security is None:
                details.append("New security: verify its identity, type and agorot quote.")
            if entry["status"] == "pending":
                details.append(f"Pending: {entry['pendingReason']}. Refresh prices to resolve.")
            if entry["status"] == "scheduled":
                details.append("It may be rejected later if cash or holdings are insufficient.")
            details.append("This is a virtual trade, not a broker order.")
            self.confirm_and_save(state, today, securities, trade, "\n".join(details))
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Cannot prepare trade", str(exc), parent=self.window)

    def submit_cancel(self):
        try:
            selection = self.trades_table.selection()
            if not selection:
                raise ValueError("Select a transaction to cancel.")
            state, today = load_state(self.root), today_in_israel()
            day = parse_date(self.cancel_date.get().strip(), "cancellation date")
            trade = make_cancellation(day, next_order(state["trades"], day), state["trades"], selection[0])
            entry = preview_transaction(state["portfolio"], state["securities"], state["trades"],
                                        state["stored"], state["manual"], today, trade)
            details = (f"Cancel {entry['action']} of {entry['securityId']} dated {entry['date']}?\n"
                       f"Cancellation date: {day.isoformat()}\n\nThis changes the virtual portfolio history.")
            self.confirm_and_save(state, today, state["securities"], trade, details)
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Cannot prepare cancellation", str(exc), parent=self.window)

    def confirm_and_save(self, state, today, securities, trade, details):
        if not messagebox.askyesno("Confirm virtual transaction", details, parent=self.window):
            return
        if today != today_in_israel() or state != load_state(self.root):
            raise ValueError("Portfolio data changed since the preview. Reload and preview again.")
        try:
            save_transaction(self.root, securities, state["trades"], trade)
        except OSError as exc:
            messagebox.showerror("Save failed", f"{exc}\nSecurity changes may already have been saved.", parent=self.window)
            return
        try:
            result = rebuild_dashboard(self.root)
        except (OSError, subprocess.CalledProcessError) as exc:
            details = (exc.stderr or str(exc)) if isinstance(exc, subprocess.CalledProcessError) else str(exc)
            messagebox.showerror("Trade saved; dashboard update failed",
                                 f"{details}\nRun python 'scripts\\update.py' and review the files.", parent=self.window)
            return
        message = ("Saved locally and dashboard rebuilt. Commit and push config and data changes "
                   "for GitHub Actions. Refresh TASE prices separately when needed.")
        if result.stderr.strip():
            message += f"\n\nUpdate warnings:\n{result.stderr.strip()}"
        messagebox.showinfo("Transaction saved", message, parent=self.window)
        self.refresh()


def main():
    window = tk.Tk()
    TransactionEditor(window)
    window.mainloop()


if __name__ == "__main__":
    main()
