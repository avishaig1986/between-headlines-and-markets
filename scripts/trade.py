import argparse
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from portfolio import ROOT, atomic_json, calculate, load_json


def main():
    parser = argparse.ArgumentParser(description="Validate and add one virtual transaction")
    parser.add_argument("trade_file", help="Path to a JSON object describing the trade")
    parser.add_argument("--yes", action="store_true", help="Confirm without an interactive prompt")
    args = parser.parse_args()
    with open(args.trade_file, encoding="utf-8") as file:
        trade = json.load(file)
    trades_path = ROOT / "config" / "trades.json"
    trades = load_json(trades_path)
    result = calculate(
        load_json(ROOT / "config" / "portfolio.json"),
        load_json(ROOT / "config" / "securities.json"),
        [*trades, trade],
        load_json(ROOT / "data" / "prices.json"),
        load_json(ROOT / "config" / "manual-prices.json"),
        datetime.now(ZoneInfo("Asia/Jerusalem")).date(),
    )
    if result["pendingTrades"]:
        raise ValueError(f"trades cannot be fully validated: {result['pendingTrades'][0]['reason']}")
    for key, value in result["resolvedTrades"].get(trade["id"], {}).items():
        trade.setdefault(key, value)
    print(json.dumps(trade, ensure_ascii=False, indent=2))
    if args.yes or input("Confirm this virtual trade? [y/N] ").strip().lower() == "y":
        atomic_json(trades_path, [*trades, trade])
        print("Trade saved. Run python scripts/update.py and review the resulting files.")
    else:
        print("No changes made.")


if __name__ == "__main__":
    main()
