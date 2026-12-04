"""Public Binance spot/futures positioning snapshot for BTC, ETH and ADA."""
from market_data import get_json

ASSETS = {
    "BTC": {"symbol": "BTCUSDT", "name": "بیت‌کوین"},
    "ETH": {"symbol": "ETHUSDT", "name": "اتریوم"},
    "ADA": {"symbol": "ADAUSDT", "name": "کاردانو"},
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


def _asset_snapshot(symbol):
    result = {"available": False}
    errors = []

    try:
        rows = get_json(
            "https://fapi.binance.com/futures/data/openInterestHist",
            {"symbol": symbol, "period": "4h", "limit": 2},
        )
        valid = [row for row in rows if _float(row.get("sumOpenInterest")) is not None]
        if len(valid) >= 2:
            old = _float(valid[-2].get("sumOpenInterest"))
            latest = _float(valid[-1].get("sumOpenInterest"))
            result["oi_contracts"] = latest
            result["oi_change_4h_pct"] = _change(old, latest)
        elif len(valid) == 1:
            result["oi_contracts"] = _float(valid[-1].get("sumOpenInterest"))
            result["oi_change_4h_pct"] = None
    except Exception as exc:
        errors.append("OI: " + str(exc))

    try:
        rows = get_json(
            "https://fapi.binance.com/fapi/v1/fundingRate",
            {"symbol": symbol, "limit": 1},
        )
        if rows:
            result["funding_rate"] = _float(rows[-1].get("fundingRate"))
    except Exception as exc:
        errors.append("Funding: " + str(exc))

    try:
        # Binance spot hourly klines: quote volume is index 7 and taker-buy
        # quote volume is index 10. Aggregate the most recent 24 hourly candles.
        rows = get_json(
            "https://api.binance.com/api/v3/klines",
            {"symbol": symbol, "interval": "1h", "limit": 24},
        )
        total_quote = 0.0
        buy_quote = 0.0
        count = 0
        for candle in rows:
            if len(candle) > 10:
                total = _float(candle[7])
                buy = _float(candle[10])
                if total is not None and buy is not None:
                    total_quote += total
                    buy_quote += buy
                    count += 1
        if count:
            sell_quote = max(0.0, total_quote - buy_quote)
            result["spot_buy_quote_24h"] = round(buy_quote, 2)
            result["spot_sell_quote_24h"] = round(sell_quote, 2)
            result["spot_buy_share_pct"] = round(
                buy_quote / total_quote * 100, 2
            ) if total_quote else None
    except Exception as exc:
        errors.append("Spot volume: " + str(exc))

    result["available"] = any(
        result.get(key) is not None
        for key in ("oi_change_4h_pct", "funding_rate", "spot_buy_share_pct")
    )
    if errors:
        result["source_errors"] = errors
    return result


def get_derivatives_snapshot():
    """Fetch independent positioning metrics; unavailable sources stay null."""
    snapshot = {
        "available": False,
        "source": "Binance public spot and USD-M futures APIs",
        "period": "OI: 4h change | Spot taker volume: last 24 hourly candles",
        "assets": {},
    }
    for ticker, info in ASSETS.items():
        try:
            item = _asset_snapshot(info["symbol"])
        except Exception as exc:
            item = {"available": False, "source_errors": [str(exc)]}
        item["name"] = info["name"]
        snapshot["assets"][ticker] = item
        snapshot["available"] = snapshot["available"] or item.get("available", False)
    return snapshot
