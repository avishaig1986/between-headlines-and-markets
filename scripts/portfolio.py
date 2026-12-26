import json
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]


def load_json(path):
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def decimal(value, name, allow_zero=False):
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{name}: invalid number") from exc
    if not result.is_finite() or result < 0 or (result == 0 and not allow_zero):
        raise ValueError(f"{name}: must be {'non-negative' if allow_zero else 'positive'}")
    return result


def parse_date(value, name):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{name}: invalid ISO date") from exc


def valid_funder_url(value):
    if value is None:
        return True
    parsed = urlparse(value)
    return (
        parsed.scheme == "https"
        and parsed.hostname is not None
        and (parsed.hostname == "funder.co.il" or parsed.hostname.endswith(".funder.co.il"))
        and parsed.username is None
        and parsed.password is None
        and parsed.port in (None, 443)
    )


def validate(portfolio, securities, trades, today):
    start = parse_date(portfolio["trackingStart"], "portfolio trackingStart")
    if start > today:
        raise ValueError("portfolio trackingStart is in the future")
    if portfolio["baseCurrency"] != "ILS":
        raise ValueError("only ILS base currency is supported")
    decimal(portfolio["initialCashIls"], "initialCashIls")
    by_id = {}
    for security in securities:
        security_id = security["id"]
        if not security_id or security_id in by_id:
            raise ValueError(f"duplicate or empty security id: {security_id}")
        parse_date(security["trackingStart"], f"{security_id} trackingStart")
        if not valid_funder_url(security.get("funderUrl")):
            raise ValueError(f"{security_id}: invalid Funder URL")
        if security["type"] not in ("mutual_fund", "stock", "etf"):
            raise ValueError(f"{security_id}: unsupported security type")
        by_id[security_id] = security

    ids, ordering, cancelled = set(), set(), set()
    for trade in trades:
        trade_id = trade["id"]
        if not trade_id or trade_id in ids:
            raise ValueError(f"duplicate or empty trade id: {trade_id}")
        ids.add(trade_id)
        day = parse_date(trade["date"], f"{trade_id} date")
        if day < start or (day > today and trade.get("scheduled") is not True):
            raise ValueError(f"{trade_id}: trade date outside tracking period")
        if "scheduled" in trade and not isinstance(trade["scheduled"], bool):
            raise ValueError(f"{trade_id}: scheduled must be a boolean")
        order = trade["order"]
        if not isinstance(order, int) or isinstance(order, bool) or order < 0:
            raise ValueError(f"{trade_id}: invalid order")
        if (day, order) in ordering:
            raise ValueError(f"{trade_id}: duplicate trade order on {day}")
        ordering.add((day, order))
        if trade["action"] == "cancel":
            if day > today:
                raise ValueError(f"{trade_id}: cancellations cannot be scheduled")
            target = trade.get("reversesTradeId")
            if not target or target in cancelled:
                raise ValueError(f"{trade_id}: missing or duplicate cancellation")
            cancelled.add(target)
            continue
        if trade["securityId"] not in by_id or trade["action"] not in ("buy", "sell"):
            raise ValueError(f"{trade_id}: invalid security or action")
        if "sellAll" in trade and (trade["action"] != "sell" or trade["sellAll"] is not True):
            raise ValueError(f"{trade_id}: sellAll is only supported for sales")
        choices = [key for key in ("amountIls", "units", "sellAll") if key in trade]
        if len(choices) != 1:
            raise ValueError(f"{trade_id}: specify exactly one of amountIls, units or sellAll")
        if choices[0] != "sellAll":
            decimal(trade[choices[0]], trade_id)
        decimal(trade.get("feeIls", "0"), f"{trade_id} fee", allow_zero=True)
        if "price" in trade:
            decimal(trade["price"], f"{trade_id} price")
            price_date = parse_date(trade["priceDate"], f"{trade_id} priceDate")
            if price_date > day:
                raise ValueError(f"{trade_id}: price is after trade date")
        if "fxToIls" in trade:
            decimal(trade["fxToIls"], f"{trade_id} FX")
            fx_date = parse_date(trade["fxDate"], f"{trade_id} fxDate")
            if fx_date > day:
                raise ValueError(f"{trade_id}: FX is after trade date")
        if "executedUnits" in trade:
            if trade["action"] != "sell" or "units" in trade or "price" not in trade or "fxToIls" not in trade:
                raise ValueError(f"{trade_id}: invalid executedUnits")
            decimal(trade["executedUnits"], f"{trade_id} executedUnits")
        if "rejectionReason" in trade:
            if (trade.get("scheduled") is not True or day > today
                    or trade["rejectionReason"] not in ("insufficient_cash", "insufficient_units")
                    or "price" in trade or "fxToIls" in trade or "executedUnits" in trade):
                raise ValueError(f"{trade_id}: invalid rejection")
    for target in cancelled:
        original = next((trade for trade in trades if trade["id"] == target), None)
        if original is None or original["action"] == "cancel":
            raise ValueError(f"invalid cancellation target: {target}")
        cancellation = next(trade for trade in trades if trade.get("reversesTradeId") == target)
        future_cancel = (original.get("scheduled") is True and cancellation["date"] < original["date"]
                         and not any(key in original for key in ("price", "fxToIls", "executedUnits", "rejectionReason")))
        if not future_cancel and (cancellation["date"], cancellation["order"]) <= (original["date"], original["order"]):
            raise ValueError(f"cancellation must follow its target: {target}")
    return by_id, cancelled


def merge_observations(stored, manual, securities, today):
    prices, rates = {}, {}
    for kind, destination in (("prices", prices), ("fx", rates)):
        for origin, records in (("stored", stored.get(kind, [])), ("manual", manual.get(kind, []))):
            for record in records:
                item = dict(record)
                day = parse_date(item["date"], f"{kind} date")
                if day > today:
                    raise ValueError(f"{kind}: future observation")
                if kind == "prices":
                    sid = item["securityId"]
                    if sid not in securities or item["currency"] != securities[sid]["currency"]:
                        raise ValueError(f"{sid}: unknown security or incorrect currency")
                    unit = item.get("quoteUnit", "ILS" if item["currency"] == "ILS" else item["currency"])
                    if unit not in (item["currency"], "agorot"):
                        raise ValueError(f"{sid}: unsupported quote unit")
                    if unit == "agorot" and item["currency"] != "ILS":
                        raise ValueError(f"{sid}: agorot must use ILS")
                    value = decimal(item["price"], f"{sid} price")
                    if unit == "agorot":
                        value /= 100
                    item["price"] = str(value)
                    item["quoteUnit"] = item["currency"]
                    key = (sid, day.isoformat())
                else:
                    if item["from"] == "ILS":
                        raise ValueError("ILS FX is implicit")
                    decimal(item["rateToIls"], "FX rate")
                    key = (item["from"], day.isoformat())
                item["source"] = item.get("source", "manual" if origin == "manual" else "unknown")
                if origin == "stored" or key not in destination or item.get("override", False):
                    destination[key] = item
    return {
        "prices": sorted(prices.values(), key=lambda p: (p["securityId"], p["date"])),
        "fx": sorted(rates.values(), key=lambda p: (p["from"], p["date"])),
    }


def as_of(items, key, value, day):
    matches = [item for item in items if item[key] == value and item["date"] <= day.isoformat()]
    return max(matches, key=lambda item: item["date"], default=None)


def fx_at(currency, observations, day):
    if currency == "ILS":
        return {"rateToIls": "1", "date": day.isoformat(), "source": "implicit"}
    return as_of(observations["fx"], "from", currency, day)


def replay(portfolio, securities, trades, observations, today):
    by_id, cancelled = validate(portfolio, securities, trades, today)
    initial = decimal(portfolio["initialCashIls"], "initialCashIls")
    cash, positions, history = initial, {}, []
    resolved_trades, trade_amounts, rejected_trades = {}, {}, {}
    ordered = sorted(
        (trade for trade in trades if trade["action"] != "cancel" and trade["id"] not in cancelled
         and "rejectionReason" not in trade and trade["date"] <= today.isoformat()),
        key=lambda trade: (trade["date"], trade["order"]),
    )
    pending = []
    blocked = False
    index = 0
    day = parse_date(portfolio["trackingStart"], "trackingStart")
    while day <= today:
        while index < len(ordered) and ordered[index]["date"] == day.isoformat():
            trade = ordered[index]
            security = by_id[trade["securityId"]]
            price = (
                {"price": trade["price"], "date": trade["priceDate"], "source": "trade"}
                if "price" in trade
                else as_of(observations["prices"], "securityId", security["id"], day)
            )
            rate = (
                {"rateToIls": trade["fxToIls"], "date": trade["fxDate"], "source": "trade"}
                if "fxToIls" in trade
                else fx_at(security["currency"], observations, day)
            )
            if price is None or rate is None or blocked:
                pending.append({
                    "id": trade["id"],
                    "securityId": security["id"],
                    "date": trade["date"],
                    "amountIls": trade.get("amountIls"),
                    "reason": "missing_price" if price is None else "missing_fx" if rate is None else "previous_trade_pending",
                })
                blocked = True
                index += 1
                continue
            price_ils = decimal(price["price"], "price") * decimal(rate["rateToIls"], "FX")
            fee = decimal(trade.get("feeIls", "0"), "fee", allow_zero=True)
            position = positions.get(security["id"], {"units": Decimal(0), "cost": Decimal(0), "openedAt": None})
            rejection = None
            if trade["action"] == "buy":
                with localcontext() as ctx:
                    ctx.prec = 40
                    amount = decimal(trade["amountIls"], "amount") if "amountIls" in trade else decimal(trade["units"], "units") * price_ils
                    units = amount / price_ils
                if amount + fee > cash:
                    rejection = "insufficient_cash"
            else:
                with localcontext() as ctx:
                    ctx.prec = 40
                    if "executedUnits" in trade:
                        units = decimal(trade["executedUnits"], "executedUnits")
                    elif "units" in trade:
                        units = decimal(trade["units"], "units")
                    elif trade.get("sellAll"):
                        units = position["units"]
                    else:
                        units = decimal(trade["amountIls"], "amountIls") / price_ils
                if units == 0 or units > position["units"]:
                    rejection = "insufficient_units"
                amount = units * price_ils
                proceeds = amount - fee
                if rejection is None and cash + proceeds < 0:
                    rejection = "insufficient_cash"
            if rejection:
                if trade.get("scheduled") is True and "price" not in trade:
                    rejected_trades[trade["id"]] = rejection
                    index += 1
                    continue
                raise ValueError(f"{trade['id']}: {rejection.replace('_', ' ')}")
            resolved_trades[trade["id"]] = {
                "price": str(price["price"]),
                "priceDate": price["date"],
                "fxToIls": str(rate["rateToIls"]),
                "fxDate": rate["date"],
            }
            if trade["action"] == "buy":
                if position["units"] == 0:
                    position["openedAt"] = trade["date"]
                cash -= amount + fee
                position["units"] += units
                position["cost"] += amount + fee
            else:
                if "units" not in trade:
                    resolved_trades[trade["id"]]["executedUnits"] = str(units)
                position["cost"] *= (position["units"] - units) / position["units"]
                position["units"] -= units
                cash += proceeds
            positions[security["id"]] = position
            trade_amounts[trade["id"]] = str(amount)
            index += 1

        total, reasons = cash, []
        if blocked:
            reasons.append("pending_trade")
        for sid, position in positions.items():
            if position["units"] == 0:
                continue
            price = as_of(observations["prices"], "securityId", sid, day)
            rate = fx_at(by_id[sid]["currency"], observations, day)
            if price is None or rate is None:
                reasons.append(f"missing_price_or_fx:{sid}")
            else:
                total += position["units"] * decimal(price["price"], "price") * decimal(rate["rateToIls"], "FX")
        history.append({
            "date": day.isoformat(),
            "cashIls": None if blocked else str(cash),
            "totalValueIls": None if reasons else str(total),
            "returnPercent": None if reasons else str((total / initial - 1) * 100),
            "status": reasons,
        })
        day += timedelta(days=1)

    current = []
    for sid, position in positions.items():
        if position["units"] == 0:
            continue
        price = as_of(observations["prices"], "securityId", sid, today)
        rate = fx_at(by_id[sid]["currency"], observations, today)
        value = position["units"] * decimal(price["price"], "price") * decimal(rate["rateToIls"], "FX") if price and rate else None
        current.append({
            "securityId": sid,
            "entryDate": position["openedAt"],
            "units": str(position["units"]),
            "costBasisIls": str(position["cost"]),
            "entryPriceIls": str(position["cost"] / position["units"]),
            "currentPrice": price,
            "currentFx": rate,
            "valueIls": str(value) if value is not None else None,
            "returnPercent": str((value / position["cost"] - 1) * 100) if value is not None else None,
            "weightPercent": str(value / Decimal(history[-1]["totalValueIls"]) * 100)
            if value is not None and history[-1]["totalValueIls"] is not None and Decimal(history[-1]["totalValueIls"]) > 0 else None,
        })
    cancellations = {trade["reversesTradeId"]: trade["date"] for trade in trades if trade["action"] == "cancel"}
    pending_by_id = {trade["id"]: trade for trade in pending}
    transaction_history = []
    for trade in sorted(trades, key=lambda item: (item["date"], item["order"]), reverse=True):
        if trade["action"] == "cancel":
            continue
        trade_id = trade["id"]
        amount = trade_amounts.get(trade_id, trade.get("amountIls"))
        known_units = trade.get("units", trade.get("executedUnits"))
        if amount is None and trade_id in cancellations and known_units is not None and "price" in trade and "fxToIls" in trade:
            amount = str(decimal(known_units, "units") * decimal(trade["price"], "price")
                         * decimal(trade["fxToIls"], "FX"))
        rejection = trade.get("rejectionReason", rejected_trades.get(trade_id))
        transaction_history.append({
            "id": trade_id,
            "securityId": trade["securityId"],
            "date": trade["date"],
            "action": trade["action"],
            "amountIls": amount,
            "feeIls": trade.get("feeIls", "0"),
            "status": ("cancelled" if trade_id in cancellations else "rejected" if rejection
                       else "scheduled" if trade["date"] > today.isoformat()
                       else "pending" if trade_id in pending_by_id else "completed"),
            "cancelledAt": cancellations.get(trade_id),
            "pendingReason": pending_by_id[trade_id]["reason"] if trade_id in pending_by_id else None,
            "rejectionReason": rejection,
        })
    return {"history": history, "positions": current, "pendingTrades": pending,
            "resolvedTrades": resolved_trades, "rejectedTrades": rejected_trades,
            "transactionHistory": transaction_history}


def security_series(security, observations, today):
    start = parse_date(security["trackingStart"], "security trackingStart")
    points = []
    base = None
    available = [
        item for item in observations["prices"]
        if item["securityId"] == security["id"] and start.isoformat() <= item["date"] <= today.isoformat()
    ]
    if not available:
        return points
    day = parse_date(min(item["date"] for item in available), "first price date")
    while day <= today:
        price = as_of(available, "securityId", security["id"], day)
        if price is None:
            day += timedelta(days=1)
            continue
        rate = fx_at(security["currency"], observations, day)
        value = decimal(price["price"], "price") * decimal(rate["rateToIls"], "FX") if rate else None
        if base is None and value is not None:
            base = value
        points.append({
            "date": day.isoformat(),
            "priceDate": price["date"],
            "price": price["price"],
            "currency": price["currency"],
            "source": price["source"],
            "fxDate": rate["date"] if rate else None,
            "returnPercent": str((value / base - 1) * 100) if value is not None and base is not None else None,
        })
        day += timedelta(days=1)
    return points


def calculate(portfolio, securities, trades, stored, manual, today):
    by_id, _ = validate(portfolio, securities, trades, today)
    observations = merge_observations(stored, manual, by_id, today)
    result = replay(portfolio, securities, trades, observations, today)
    return {
        "portfolio": portfolio,
        "securities": securities,
        "observations": observations,
        **result,
        "securitySeries": {security["id"]: security_series(security, observations, today) for security in securities},
    }


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as file:
            json.dump(value, file, ensure_ascii=False, indent=2)
            file.write("\n")
        for attempt in range(10):
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.1)
    finally:
        if temporary.exists():
            temporary.unlink()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
