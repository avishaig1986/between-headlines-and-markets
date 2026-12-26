import argparse
import json
import subprocess
import sys
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from portfolio import ROOT, atomic_json, calculate, decimal, load_json, parse_date


def choose(prompt, options):
    while True:
        value = input(prompt).strip().lower()
        if value in options:
            return value
        print(f"Choose one of: {', '.join(options)}")


def number(prompt, allow_zero=False, default=None):
    while True:
        value = input(prompt).strip() or default
        try:
            decimal(value, "value", allow_zero=allow_zero)
            return value
        except ValueError as exc:
            print(exc)


def make_security_trade(action, day, order, securities, security_id, name, kind, choice, value, fee):
    if action not in ("buy", "sell"):
        raise ValueError("Choose buy or sell.")
    if not (security_id.isascii() and security_id.isdigit() and 6 <= len(security_id) <= 8):
        raise ValueError("Enter a 6- to 8-digit TASE security number.")
    security = next((item for item in securities if item["id"] == security_id), None)
    if security is None:
        if not name or kind not in ("fund", "stock", "etf"):
            raise ValueError("A new security needs a name and a valid type.")
        security = {
            "id": security_id, "name": name, "type": "mutual_fund" if kind == "fund" else kind,
            "currency": "ILS", "provider": "tase", "quoteUnit": "agorot",
            "trackingStart": day.isoformat(), "funderUrl": None,
        }
        securities.append(security)
    elif security.get("provider") != "tase" or security["currency"] != "ILS":
        raise ValueError("This tool supports TASE securities in ILS only.")
    elif day.isoformat() < security["trackingStart"]:
        security["trackingStart"] = day.isoformat()

    options = ("amount", "units", "all") if action == "sell" else ("amount", "units")
    if choice not in options:
        raise ValueError(f"Choose one of: {', '.join(options)}")
    trade = {
        "id": f"{action}-{uuid4()}", "date": day.isoformat(), "order": order,
        "securityId": security_id, "action": action, "scheduled": True,
    }
    if choice == "all":
        trade["sellAll"] = True
    elif choice == "amount":
        decimal(value, "amount")
        trade["amountIls"] = value
    else:
        decimal(value, "units")
        trade["units"] = value
    decimal(fee, "fee", allow_zero=True)
    trade["feeIls"] = fee
    return trade


def new_security_trade(action, day, order, securities):
    print("Existing securities:")
    for security in securities:
        print(f"  {security['id']}: {security['name']} ({security['type']})")
    while True:
        security_id = input("TASE security number (existing or new): ").strip()
        if security_id.isascii() and security_id.isdigit() and 6 <= len(security_id) <= 8:
            break
        print("Enter a 6- to 8-digit TASE security number.")
    security = next((item for item in securities if item["id"] == security_id), None)
    name, kind = "", ""
    if security is None:
        print("New security. Verify its number, type, and that its TASE quote is in agorot.")
        while not name:
            name = input("Security name: ").strip()
        kind = choose("Type [fund/stock/etf]: ", ("fund", "stock", "etf"))
    elif day.isoformat() < security["trackingStart"]:
        print(f"Tracking start for {security_id} will be moved to {day.isoformat()}.")
    options = ("amount", "units", "all") if action == "sell" else ("amount", "units")
    choice = choose(f"Specify {'/'.join(options)}: ", options)
    value = (number("Gross amount before fee (ILS): ") if choice == "amount"
             else number("Number of units: ") if choice == "units" else None)
    fee = number("Fee in ILS [0]: ", allow_zero=True, default="0")
    return make_security_trade(action, day, order, securities, security_id, name, kind, choice, value, fee)


def cancellable_trades(trades):
    cancelled = {item["reversesTradeId"] for item in trades if item["action"] == "cancel"}
    return [item for item in trades if item["action"] != "cancel" and item["id"] not in cancelled]


def make_cancellation(day, order, trades, target_id):
    if not any(item["id"] == target_id for item in cancellable_trades(trades)):
        raise ValueError("That trade does not exist or is already cancelled.")
    return {"id": f"cancel-{uuid4()}", "date": day.isoformat(), "order": order,
            "action": "cancel", "reversesTradeId": target_id}


def new_cancellation(day, order, trades):
    candidates = cancellable_trades(trades)
    if not candidates:
        raise ValueError("There are no trades to cancel.")
    for index, item in enumerate(candidates, 1):
        print(f"  {index}: {item['date']} {item['action']} {item['securityId']} ({item['id']})")
    choice = choose("Trade number to cancel: ", tuple(str(index) for index in range(1, len(candidates) + 1)))
    target = candidates[int(choice) - 1]
    return make_cancellation(day, order, trades, target["id"])


def preview_transaction(portfolio, securities, trades, stored, manual, today, trade):
    result = calculate(portfolio, securities, [*trades, trade], stored, manual, today)
    entry_id = trade["reversesTradeId"] if trade["action"] == "cancel" else trade["id"]
    entry = next(item for item in result["transactionHistory"] if item["id"] == entry_id)
    if entry["status"] == "rejected":
        raise ValueError(f"Trade rejected: {entry['rejectionReason']}. Nothing was saved.")
    trade.update(result["resolvedTrades"].get(trade["id"], {}))
    return entry


def save_transaction(root, securities, trades, trade):
    atomic_json(root / "config" / "securities.json", securities)
    try:
        atomic_json(root / "config" / "trades.json", [*trades, trade])
    except OSError:
        print("Could not save the trade. Security changes may already have been saved.", file=sys.stderr)
        raise


def rebuild_dashboard(root):
    return subprocess.run([sys.executable, str(root / "scripts" / "update.py")], check=True,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def parse_options(argv):
    parser = argparse.ArgumentParser(
        description="Record a virtual TASE buy or sell; run without arguments for interactive mode."
    )
    parser.add_argument("--action", choices=("buy", "sell"), required=True)
    parser.add_argument("--security-id", required=True, help="TASE security number")
    parser.add_argument("--date", help="Trade date YYYY-MM-DD (default: today in Israel)")
    size = parser.add_mutually_exclusive_group(required=True)
    size.add_argument("--amount", help="Gross amount in ILS, before fees")
    size.add_argument("--units", help="Number of units")
    size.add_argument("--sell-all", action="store_true", help="Sell all holdings at execution")
    parser.add_argument("--fee", default="0", help="Fee in ILS (default: 0)")
    parser.add_argument("--name", help="Name of a new security")
    parser.add_argument("--type", choices=("fund", "stock", "etf"), help="Type of a new security")
    confirm = parser.add_mutually_exclusive_group()
    confirm.add_argument("--yes", action="store_true", help="Save without an interactive confirmation")
    confirm.add_argument("--dry-run", action="store_true", help="Preview without saving")
    args = parser.parse_args(argv)
    if args.sell_all and args.action != "sell":
        parser.error("--sell-all requires --action sell")
    return args


def main(argv=None):
    args = parse_options(argv) if argv else None
    today = datetime.now(ZoneInfo("Asia/Jerusalem")).date()
    portfolio = load_json(ROOT / "config" / "portfolio.json")
    securities = load_json(ROOT / "config" / "securities.json")
    trades = load_json(ROOT / "config" / "trades.json")
    stored = load_json(ROOT / "data" / "prices.json")
    manual = load_json(ROOT / "config" / "manual-prices.json")

    print("Virtual portfolio only: this does not place a broker order.")
    if args:
        action = args.action
        day = parse_date(args.date or today.isoformat(), "trade date")
        if day < parse_date(portfolio["trackingStart"], "portfolio trackingStart"):
            raise ValueError("Trade date cannot precede the portfolio tracking start.")
    else:
        action = choose("Buy, sell or cancel? [buy/sell/cancel]: ", ("buy", "sell", "cancel"))
        while True:
            raw_date = input(f"Trade date YYYY-MM-DD [{today.isoformat()}]: ").strip() or today.isoformat()
            try:
                day = parse_date(raw_date, "trade date")
                if day < parse_date(portfolio["trackingStart"], "portfolio trackingStart"):
                    raise ValueError("Trade date cannot precede the portfolio tracking start.")
                if action == "cancel" and day > today:
                    raise ValueError("A cancellation cannot be scheduled for a future date.")
                break
            except ValueError as exc:
                print(exc)
    order = 1 + max((item["order"] for item in trades if item["date"] == day.isoformat()), default=0)
    if args:
        security_id = args.security_id.strip()
        existing = next((item for item in securities if item["id"] == security_id), None)
        if existing and (args.name is not None or args.type is not None):
            raise ValueError("--name and --type are only for new securities.")
        if existing is None:
            print("New security: verify its number, type, and that its TASE quote is in agorot.")
        elif day.isoformat() < existing["trackingStart"]:
            print(f"Tracking start for {security_id} will be moved to {day.isoformat()}.")
        choice = "all" if args.sell_all else "amount" if args.amount is not None else "units"
        value = args.amount if choice == "amount" else args.units
        trade = make_security_trade(action, day, order, securities, security_id,
                                    (args.name or "").strip(), args.type, choice, value, args.fee)
    else:
        trade = (new_cancellation(day, order, trades) if action == "cancel"
                 else new_security_trade(action, day, order, securities))

    entry = preview_transaction(portfolio, securities, trades, stored, manual, today, trade)
    preview = {"trade": trade, "status": entry["status"]}
    if args:
        security = next(item for item in securities if item["id"] == trade["securityId"])
        preview["security"] = {key: security[key] for key in ("id", "name", "type", "currency", "quoteUnit")
                               if key in security}
    print(json.dumps(preview, ensure_ascii=False, indent=2))
    if entry["status"] == "scheduled":
        print("Future execution depends on the price, cash and holdings available on that date.")
    elif entry["status"] == "pending":
        print(f"Pending: {entry['pendingReason']}. Update prices to resolve it; insufficient funds or units will reject it.")
    if args and args.dry_run:
        print("Preview only; no changes made.")
        return
    if not (args and args.yes) and choose("Save this virtual trade? [y/n]: ", ("y", "n")) != "y":
        print("No changes made.")
        return
    save_transaction(ROOT, securities, trades, trade)
    print("Trade saved. Rebuilding the dashboard...")
    result = rebuild_dashboard(ROOT)
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    print("To refresh TASE prices, run: python 'scripts\\update.py' --fetch-tase")
    print("Commit and push config and data changes to run scheduled trades on GitHub Actions.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main(sys.argv[1:])
    except subprocess.CalledProcessError as exc:
        print(f"Trade saved, but dashboard rebuild failed: {exc.stderr or exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    except EOFError:
        print("No input provided; no changes made.", file=sys.stderr)
        raise SystemExit(1) from None
