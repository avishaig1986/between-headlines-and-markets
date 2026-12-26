import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from portfolio import ROOT, atomic_json, calculate, decimal, load_json, parse_date, utc_now


def eodhd_request(path, params, api_key):
    if not api_key or not api_key.strip():
        raise ValueError("API_EODHD_KEY is required for EODHD")
    query = urlencode({**params, "api_token": api_key, "fmt": "json"})
    request = Request(f"https://eodhd.com/api/{path}?{query}")
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response, parse_float=Decimal)
    except HTTPError as exc:
        raise ValueError(f"EODHD HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError):
        raise ValueError("EODHD connection failed") from None
    except (ValueError, UnicodeDecodeError):
        raise ValueError("EODHD returned invalid JSON") from None


def search_eodhd(queries, api_key):
    if not api_key or not api_key.strip():
        raise ValueError("API_EODHD_KEY is required for EODHD")
    failures = []
    for query in queries:
        try:
            data = eodhd_request(f"search/{quote(query, safe='')}", {}, api_key)
            if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
                raise ValueError("EODHD returned an invalid search response")
            print(f"{query}:")
            if not data:
                print("  No matches; try another identifier or fund name.")
            for item in data:
                fields = {key: item[key] for key in ("Code", "Exchange", "Name", "Type", "Country", "Currency", "ISIN")
                          if key in item}
                print("  " + json.dumps(fields, ensure_ascii=False))
        except ValueError as exc:
            failures.append(f"{query}: {exc}")
            print(f"Market data failed: {failures[-1]}", file=sys.stderr)
    return failures


def new_observations(security, closes, existing, source):
    """Turn (date, price) pairs into new observations, rejecting conflicts with stored ones."""
    additions, seen = [], set()
    for date_text, value in closes:
        key = (security["id"], date_text)
        if key in seen:
            raise ValueError(f"duplicate price dates returned for {date_text}")
        seen.add(key)
        if key in existing:
            previous = existing[key]
            if (decimal(previous["price"], "existing price") != value
                    or previous["currency"] != security["currency"]
                    or previous.get("quoteUnit", previous["currency"]) != security["quoteUnit"]):
                raise ValueError(f"a different price already exists for {date_text}")
        else:
            additions.append({
                "securityId": security["id"], "date": date_text, "price": str(value),
                "currency": security["currency"], "quoteUnit": security["quoteUnit"], "source": source,
            })
    return additions


def tasekit_prices(security, start, end):
    """Return (date, closing price in agorot) pairs from TASE through TASEKit."""
    try:
        from tasekit import Security
        from tasekit.api import TaseClient
        from tasekit.exceptions import TaseError
        from tasekit.parsers import parse_maya_fund_csv
    except ImportError:
        raise ValueError("TASEKit is missing; run: python -m pip install -r requirements-tase.txt") from None
    try:
        if security["type"] != "mutual_fund":
            frame = Security(security["id"]).history(start=start.isoformat(), end=end.isoformat())
            return [(day.date(), close) for day, close in frame["Close"].items()]
        # Security.history() tries the exchange feed first, where the same number can be another security
        client, prices, window_end = TaseClient(), [], end
        while window_end >= start:
            # MAYA may page at 20 rows, so ask for at most 25 days at a time
            window_start = window_end - timedelta(days=24)
            text = client.fetch_maya_fund_history_csv(
                security["id"], f"{window_start}T00:00:00.000Z", f"{window_end}T00:00:00.000Z")
            frame = parse_maya_fund_csv(text)
            prices += [(day.date(), close) for day, close in frame["Close"].items()]
            window_end = window_start - timedelta(days=1)
        return prices
    except TaseError as exc:
        raise ValueError(f"TASE: {exc}") from None


def fetch_tase(securities, stored, today):
    configured = [security for security in securities if security.get("provider") == "tase"]
    if not configured:
        raise ValueError("no securities are configured for TASE")
    updated = {**stored, "prices": list(stored.get("prices", [])), "fx": list(stored.get("fx", []))}
    existing = {(item["securityId"], item["date"]): item for item in updated["prices"]}
    failures = []
    for security in configured:
        security_id = security["id"]
        try:
            if parse_date(security["trackingStart"], f"{security_id} trackingStart") > today:
                continue
            if security["currency"] != "ILS" or security.get("quoteUnit") != "agorot":
                raise ValueError("TASE prices require currency ILS and quoteUnit agorot")
            start = parse_date(security["trackingStart"], f"{security_id} trackingStart") - timedelta(days=14)
            fetched = [item["date"] for item in updated["prices"]
                       if item["securityId"] == security_id and item.get("source") == "tase"]
            if fetched:
                start = max(start, parse_date(max(fetched), "stored price date") - timedelta(days=7))
            # Fund prices are final once published; today's exchange session may not be
            end = today if security["type"] == "mutual_fund" else today - timedelta(days=1)
            closes = []
            for day, close in tasekit_prices(security, start, end):
                if day > end:
                    raise ValueError("TASE returned a future or unfinished price date")
                closes.append((day.isoformat(), decimal(close, "TASE closing price")))
            if not closes:
                raise ValueError("TASE returned no price history")
            for observation in new_observations(security, closes, existing, "tase"):
                updated["prices"].append(observation)
                existing[(security_id, observation["date"])] = observation
            latest_date, latest_price = max(closes)
            print(f"{security_id}: latest TASE price {latest_price} agorot on {latest_date}")
        except ValueError as exc:
            failures.append(f"{security_id}: {exc}")
            print(f"Market data failed: {failures[-1]}", file=sys.stderr)
    return updated, failures


def fetch_eodhd(securities, stored, today, api_key):
    if not api_key or not api_key.strip():
        raise ValueError("API_EODHD_KEY is required for EODHD")
    if not any(security.get("provider") == "eodhd" for security in securities):
        raise ValueError("no securities are configured for EODHD")
    updated = {**stored, "prices": list(stored.get("prices", [])), "fx": list(stored.get("fx", []))}
    existing = {(item["securityId"], item["date"]): item for item in updated["prices"]}
    failures = []
    for security in securities:
        if security.get("provider") != "eodhd":
            continue
        security_id = security["id"]
        try:
            ticker, unit = security.get("ticker"), security.get("quoteUnit")
            if not isinstance(ticker, str) or not ticker.strip() or unit not in (security["currency"], "agorot"):
                raise ValueError("configure a verified EODHD ticker and quoteUnit")
            if unit == "agorot" and security["currency"] != "ILS":
                raise ValueError("agorot must use ILS")
            start = parse_date(security["trackingStart"], f"{security_id} trackingStart") - timedelta(days=14)
            end = today - timedelta(days=1)
            data = eodhd_request(f"eod/{quote(ticker, safe='')}",
                                 {"from": start.isoformat(), "to": end.isoformat(), "period": "d"}, api_key)
            if not isinstance(data, list) or not data:
                raise ValueError("EODHD returned no price history")
            closes = []
            for row in data:
                if not isinstance(row, dict):
                    raise ValueError("EODHD returned an invalid price row")
                date_text = row.get("date")
                day = parse_date(date_text, "EODHD price date")
                if day.isoformat() != date_text or not start <= day <= end:
                    raise ValueError("EODHD returned an out-of-range or invalid price date")
                raw_price = row.get("close")
                if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float, Decimal)):
                    raise ValueError("EODHD returned an invalid closing price")
                closes.append((date_text, decimal(raw_price, "EODHD closing price")))
            for observation in new_observations(security, closes, existing, "eodhd"):
                updated["prices"].append(observation)
                existing[(security_id, observation["date"])] = observation
        except ValueError as exc:
            failures.append(f"{security_id}: {exc}")
            print(f"Market data failed: {failures[-1]}", file=sys.stderr)
    return updated, failures


def fetch_api_ninjas(securities, stored, price_dates, today, api_key):
    if not api_key or not api_key.strip():
        raise ValueError("API_NINJAS_KEY is required for API Ninjas")

    by_id = {security["id"]: security for security in securities}
    for security_id, date_text in price_dates.items():
        security = by_id.get(security_id)
        if security is None or security.get("provider") != "api_ninjas":
            raise ValueError(f"{security_id}: not configured for API Ninjas")
        day = parse_date(date_text, f"{security_id} API Ninjas price date")
        if day.isoformat() != date_text:
            raise ValueError(f"{security_id}: API Ninjas price date must be YYYY-MM-DD")
        if day > today:
            raise ValueError(f"{security_id}: API Ninjas price date is in the future")
        if security.get("type") not in ("mutual_fund", "stock"):
            raise ValueError(f"{security_id}: API Ninjas supports mutual funds and stocks")
        if not security.get("ticker") or security.get("quoteUnit") not in (security["currency"], "agorot"):
            raise ValueError(f"{security_id}: API Ninjas requires ticker and quoteUnit")
        if security["quoteUnit"] == "agorot" and security["currency"] != "ILS":
            raise ValueError(f"{security_id}: agorot must use ILS")

    updated = {**stored, "prices": list(stored.get("prices", [])), "fx": list(stored.get("fx", []))}
    existing = {(item["securityId"], item["date"]): item for item in updated["prices"]}
    failures = []
    for security_id, date_text in price_dates.items():
        security = by_id[security_id]
        endpoint = "mutualfund" if security["type"] == "mutual_fund" else "stockprice"
        query = urlencode({"ticker": security["ticker"]})
        request = Request(f"https://api.api-ninjas.com/v1/{endpoint}?{query}", headers={"X-Api-Key": api_key})
        try:
            with urlopen(request, timeout=15) as response:
                data = json.load(response, parse_float=Decimal)
            if not isinstance(data, dict):
                raise ValueError("provider returned an invalid response")
            if security["type"] == "mutual_fund" and data.get("fund_ticker") != security["ticker"]:
                raise ValueError("provider returned a different fund")
            if data.get("currency") != security["currency"]:
                raise ValueError("provider returned an unexpected currency")
            raw_price = data.get("price")
            if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float, Decimal)):
                raise ValueError("price unavailable; check the API Ninjas subscription and response")
            value = decimal(raw_price, f"{security_id} price")
            key = (security_id, date_text)
            if key in existing:
                previous = existing[key]
                if (decimal(previous["price"], f"{security_id} existing price") != value
                        or previous["currency"] != security["currency"]
                        or previous.get("quoteUnit", previous["currency"]) != security["quoteUnit"]):
                    raise ValueError("a different price already exists for this date")
            else:
                observation = {
                    "securityId": security_id,
                    "date": date_text,
                    "price": str(value),
                    "currency": security["currency"],
                    "quoteUnit": security["quoteUnit"],
                    "source": "api_ninjas",
                }
                updated["prices"].append(observation)
                existing[key] = observation
        except HTTPError as exc:
            failures.append(f"{security_id}: API Ninjas HTTP {exc.code}")
        except (URLError, TimeoutError, OSError):
            failures.append(f"{security_id}: API Ninjas connection failed")
        except ValueError as exc:
            failures.append(f"{security_id}: {exc}")
        if failures and failures[-1].startswith(f"{security_id}:"):
            print(f"Market data failed: {failures[-1]}", file=sys.stderr)
    return updated, failures


def api_ninjas_date(value):
    security_id, separator, day = value.partition("=")
    if not separator or not security_id or not day:
        raise argparse.ArgumentTypeError("expected SECURITY_ID=YYYY-MM-DD")
    try:
        if parse_date(day, f"{security_id} price date").isoformat() != day:
            raise ValueError(f"{security_id}: price date must be YYYY-MM-DD")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return security_id, day


def fetch_yahoo(securities, fx_sources, stored, today):
    import yfinance as yf

    updated = {**stored, "prices": list(stored.get("prices", [])), "fx": list(stored.get("fx", []))}
    existing = {(p["securityId"], p["date"]) for p in updated["prices"]}
    failures = []
    now = datetime.now(ZoneInfo("Asia/Jerusalem"))
    for security in securities:
        if security.get("provider") != "yahoo":
            continue
        ticker = security.get("ticker")
        quote_unit = security.get("quoteUnit")
        if not ticker or quote_unit not in (security["currency"], "agorot"):
            raise ValueError(f"{security['id']}: Yahoo requires ticker and quoteUnit")
        start = datetime.fromisoformat(security["trackingStart"]).date() - timedelta(days=14)
        try:
            data = yf.Ticker(ticker).history(
                start=start.isoformat(),
                end=(today + timedelta(days=1)).isoformat(),
                auto_adjust=False,
                timeout=15,
                raise_errors=True,
            )
            if data.empty:
                raise ValueError("provider returned no prices")
            for timestamp, row in data.iterrows():
                day = timestamp.date()
                if day > today or (day == today and not (security.get("market") == "TA" and now.hour >= 18)):
                    continue
                close = row["Close"]
                if close != close or close <= 0:
                    continue
                key = (security["id"], day.isoformat())
                if key not in existing:
                    updated["prices"].append({
                        "securityId": security["id"],
                        "date": day.isoformat(),
                        "price": str(close),
                        "currency": security["currency"],
                        "quoteUnit": quote_unit,
                        "source": "yahoo",
                    })
                    existing.add(key)
        except Exception as exc:
            failures.append(f"{security['id']}: {exc}")
            print(f"Market data failed: {security['id']}: {exc}", file=sys.stderr)
    existing_fx = {(item["from"], item["date"]) for item in updated["fx"]}
    for source in fx_sources:
        if source.get("provider") != "yahoo":
            continue
        currency, ticker = source["from"], source["ticker"]
        relevant = [security for security in securities if security["currency"] == currency]
        if not relevant:
            continue
        start = min(datetime.fromisoformat(security["trackingStart"]).date() for security in relevant) - timedelta(days=14)
        try:
            data = yf.Ticker(ticker).history(
                start=start.isoformat(),
                end=today.isoformat(),
                auto_adjust=False,
                timeout=15,
                raise_errors=True,
            )
            if data.empty:
                raise ValueError("provider returned no FX rates")
            for timestamp, row in data.iterrows():
                day = timestamp.date()
                close = row["Close"]
                key = (currency, day.isoformat())
                if day >= today or close != close or close <= 0 or key in existing_fx:
                    continue
                updated["fx"].append({
                    "from": currency,
                    "date": day.isoformat(),
                    "rateToIls": str(close),
                    "source": "yahoo",
                })
                existing_fx.add(key)
        except Exception as exc:
            failures.append(f"FX {currency}: {exc}")
            print(f"Market data failed: FX {currency}: {exc}", file=sys.stderr)
    return updated, failures


def main():
    parser = argparse.ArgumentParser(description="Rebuild the portfolio dashboard")
    parser.add_argument("--fetch-yahoo", action="store_true", help="Fetch configured Yahoo symbols after checking data rights")
    parser.add_argument("--search-eodhd", action="store_true", help="Search EODHD for configured security IDs without saving prices")
    parser.add_argument("--eodhd-query", action="append", default=[], metavar="QUERY",
                        help="Search EODHD by ISIN, ticker or name instead of configured IDs; repeat for multiple queries")
    parser.add_argument("--fetch-eodhd", action="store_true", help="Fetch configured EODHD historical closing prices")
    parser.add_argument("--fetch-tase", action="store_true", help="Fetch configured TASE prices through TASEKit")
    parser.add_argument("--fetch-api-ninjas", action="store_true", help="Fetch API Ninjas quotes with manually verified dates")
    parser.add_argument("--api-ninjas-date", action="append", type=api_ninjas_date, default=[],
                        metavar="SECURITY_ID=YYYY-MM-DD", help="Verified date of a current API Ninjas quote; repeat per security")
    args = parser.parse_args()
    if args.fetch_api_ninjas != bool(args.api_ninjas_date):
        parser.error("--fetch-api-ninjas and at least one --api-ninjas-date must be provided together")
    if len(dict(args.api_ninjas_date)) != len(args.api_ninjas_date):
        parser.error("each API Ninjas security must have exactly one price date")
    if args.search_eodhd and (args.fetch_eodhd or args.fetch_yahoo or args.fetch_api_ninjas or args.fetch_tase):
        parser.error("--search-eodhd cannot be combined with fetch options")
    if args.eodhd_query and not args.search_eodhd:
        parser.error("--eodhd-query requires --search-eodhd")
    if any(not query.strip() for query in args.eodhd_query):
        parser.error("--eodhd-query cannot be empty")
    today = datetime.now(ZoneInfo("Asia/Jerusalem")).date()
    securities = load_json(ROOT / "config" / "securities.json")
    if args.search_eodhd:
        queries = args.eodhd_query or [security["id"] for security in securities]
        return 2 if search_eodhd(queries, os.environ.get("API_EODHD_KEY")) else 0
    portfolio = load_json(ROOT / "config" / "portfolio.json")
    trades = load_json(ROOT / "config" / "trades.json")
    manual = load_json(ROOT / "config" / "manual-prices.json")
    stored = load_json(ROOT / "data" / "prices.json")
    failures = []
    if args.fetch_yahoo:
        stored, failures = fetch_yahoo(securities, load_json(ROOT / "config" / "fx.json"), stored, today)
    if args.fetch_api_ninjas:
        stored, api_failures = fetch_api_ninjas(securities, stored, dict(args.api_ninjas_date), today, os.environ.get("API_NINJAS_KEY"))
        failures.extend(api_failures)
    if args.fetch_eodhd:
        stored, eodhd_failures = fetch_eodhd(securities, stored, today, os.environ.get("API_EODHD_KEY"))
        failures.extend(eodhd_failures)
    if args.fetch_tase:
        stored, tase_failures = fetch_tase(securities, stored, today)
        failures.extend(tase_failures)
    if args.fetch_yahoo or args.fetch_api_ninjas or args.fetch_eodhd or args.fetch_tase:
        stored["fetchFailures"] = failures
        stored["fetchCheckedAt"] = utc_now()
    result = calculate(portfolio, securities, trades, stored, manual, today)
    resolved = result.pop("resolvedTrades")
    rejected = result.pop("rejectedTrades")
    for trade in trades:
        if trade["id"] in resolved:
            for key, value in resolved[trade["id"]].items():
                trade.setdefault(key, value)
        if trade["id"] in rejected:
            trade["rejectionReason"] = rejected[trade["id"]]
            print(f"Scheduled trade rejected: {trade['id']}: {trade['rejectionReason']}", file=sys.stderr)
    result["updatedAt"] = utc_now()
    result["asOfDate"] = today.isoformat()
    result["fetchFailures"] = stored.get("fetchFailures", [])
    atomic_json(ROOT / "data" / "prices.json", stored)
    atomic_json(ROOT / "config" / "trades.json", trades)
    atomic_json(ROOT / "data" / "history.json", result["history"])
    atomic_json(ROOT / "data" / "dashboard.json", result)
    print(f"Dashboard rebuilt: {len(result['pendingTrades'])} pending trades; {len(failures)} fetch failures.")
    if failures:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
