"""Public OKX market positioning snapshot for BTC, ETH and ADA."""
from market_data import get_json

# OKX documents a dedicated EEA API domain for EU-registered users.
BASE_URL = "https://eea.okx.com"
ASSETS = {
    "BTC": {"ccy": "BTC", "swap": "BTC-USDT-SWAP", "spot": "BTC-USDT", "name": "بیت‌کوین"},
    "ETH": {"ccy": "ETH", "swap": "ETH-USDT-SWAP", "spot": "ETH-USDT", "name": "اتریوم"},
    "ADA": {"ccy": "ADA", "swap": "ADA-USDT-SWAP", "spot": "ADA-USDT", "name": "کاردانو"},
}


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _change(old, new):
    if old is None or new is None or old == 0:
        return None
    return round((new - old) / abs(old) * 100, 2)


def _okx_result(path, params):
    payload = get_json(BASE_URL + path, params)
    if not isinstance(payload, dict):
        raise ValueError("OKX returned a non-object response")
    code = payload.get("code")
    if code not in (0, "0", None):
        raise ValueError(
            "OKX code " + str(code) + ": " +
            str(payload.get("msg", "unknown API error"))
        )
    return payload.get("data") or []


def _asset_snapshot(info):
    result = {"available": False}
    errors = []

    # Historical contract OI, sampled at 4-hour intervals.
    try:
        rows = _okx_result("/api/v5/rubik/stat/contracts/open-interest-history", {
            "instId": info["swap"], "period": "4H", "limit": "2",
        })
        valid = [
            row for row in rows
            if len(row) >= 3 and _float(row[0]) is not None and _float(row[3] if len(row) > 3 else row[1]) is not None
        ]
        # This endpoint's documented row is [ts, oi, oiCcy, oiUsd].
        valid.sort(key=lambda row: int(row[0]))
        if len(valid) >= 2:
            old = _float(valid[-2][1])
            latest = _float(valid[-1][1])
            result["oi_contracts"] = latest
            result["oi_change_4h_pct"] = _change(old, latest)
        elif len(valid) == 1:
            result["oi_contracts"] = _float(valid[-1][1])
            result["oi_change_4h_pct"] = None
    except Exception as exc:
        errors.append("OI: " + str(exc))

    try:
        rows = _okx_result("/api/v5/public/funding-rate", {
            "instId": info["swap"],
        })
        if rows:
            result["funding_rate"] = _float(rows[0].get("fundingRate"))
    except Exception as exc:
        errors.append("Funding: " + str(exc))

    # Completed 15-minute spot candles for breakout / breakdown context.
    try:
        rows = _okx_result("/api/v5/market/candles", {
            "instId": info["spot"], "bar": "15m", "limit": "30",
        })
        candles = []
        for row in rows:
            if len(row) < 9 or str(row[8]) != "1":
                continue
            try:
                candles.append({
                    "ts": int(row[0]), "high": float(row[2]),
                    "low": float(row[3]), "close": float(row[4]),
                    "volume": float(row[7]),
                })
            except (TypeError, ValueError):
                continue
        candles.sort(key=lambda candle: candle["ts"])
        if len(candles) >= 21:
            previous = candles[-21:-1]
            latest = candles[-1]
            resistance = max(candle["high"] for candle in previous)
            support = min(candle["low"] for candle in previous)
            average_volume = sum(candle["volume"] for candle in previous) / len(previous)
            result["price_15m"] = latest["close"]
            result["resistance_20_15m"] = resistance
            result["support_20_15m"] = support
            result["distance_to_resistance_pct"] = round((resistance / latest["close"] - 1) * 100, 3) if latest["close"] else None
            result["distance_to_support_pct"] = round((latest["close"] / support - 1) * 100, 3) if support else None
            result["volume_ratio_15m"] = round(latest["volume"] / average_volume, 2) if average_volume else None
            result["breakout_up"] = latest["close"] > resistance
            result["breakdown_down"] = latest["close"] < support
    except Exception as exc:
        errors.append("15m price action: " + str(exc))

    # Public spot trade tape; this is a recent sample, not 24h volume.
    try:
        rows = _okx_result("/api/v5/market/trades", {
            "instId": info["spot"], "limit": "100",
        })
        buy_quote = 0.0
        sell_quote = 0.0
        count = 0
        for trade in rows:
            price = _float(trade.get("px"))
            size = _float(trade.get("sz"))
            side = trade.get("side")
            if price is None or size is None or side not in ("buy", "sell"):
                continue
            if side == "buy":
                buy_quote += price * size
            else:
                sell_quote += price * size
            count += 1
        total = buy_quote + sell_quote
        if count:
            result["spot_trade_count"] = count
            result["spot_buy_quote_recent"] = round(buy_quote, 2)
            result["spot_sell_quote_recent"] = round(sell_quote, 2)
            result["spot_buy_share_pct"] = round(buy_quote / total * 100, 2) if total else None
    except Exception as exc:
        errors.append("Spot trades: " + str(exc))

    result["available"] = any(
        result.get(key) is not None
        for key in ("oi_change_4h_pct", "funding_rate", "spot_buy_share_pct")
    )
    if errors:
        result["source_errors"] = errors
    return result


def get_derivatives_snapshot():
    snapshot = {
        "available": False,
        "source": "OKX public API (EEA domain)",
        "period": "OI: 4h change | Spot flow: latest up to 100 trades",
        "assets": {},
    }
    for ticker, info in ASSETS.items():
        try:
            item = _asset_snapshot(info)
        except Exception as exc:
            item = {"available": False, "source_errors": [str(exc)]}
        item["name"] = info["name"]
        snapshot["assets"][ticker] = item
        snapshot["available"] = snapshot["available"] or item.get("available", False)
    return snapshot
