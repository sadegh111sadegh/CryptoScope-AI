"""Public Bybit spot/linear positioning snapshot for BTC, ETH and ADA."""
from market_data import get_json

BASE_URL = "https://api.bybit.com"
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


def _bybit_result(path, params):
    """Call a public Bybit V5 endpoint and reject application-level API errors."""
    payload = get_json(BASE_URL + path, params)
    if not isinstance(payload, dict):
        raise ValueError("Bybit returned a non-object response")
    code = payload.get("retCode")
    if code not in (0, "0", None):
        raise ValueError(
            "Bybit retCode " + str(code) + ": " +
            str(payload.get("retMsg", "unknown API error"))
        )
    return payload.get("result") or {}


def _asset_snapshot(symbol):
    result = {"available": False}
    errors = []

    # Open interest is reported in the linear contract's units. Sort by
    # timestamp because exchange response ordering should not be assumed.
    try:
        data = _bybit_result("/v5/market/open-interest", {
            "category": "linear", "symbol": symbol,
            "intervalTime": "4h", "limit": 2,
        })
        rows = data.get("list") or []
        valid = [
            row for row in rows
            if _float(row.get("openInterest")) is not None
            and _float(row.get("timestamp")) is not None
        ]
        valid.sort(key=lambda row: int(row["timestamp"]))
        if len(valid) >= 2:
            old = _float(valid[-2].get("openInterest"))
            latest = _float(valid[-1].get("openInterest"))
            result["oi_contracts"] = latest
            result["oi_change_4h_pct"] = _change(old, latest)
        elif len(valid) == 1:
            result["oi_contracts"] = _float(valid[-1].get("openInterest"))
            result["oi_change_4h_pct"] = None
    except Exception as exc:
        errors.append("OI: " + str(exc))

    try:
        data = _bybit_result("/v5/market/funding/history", {
            "category": "linear", "symbol": symbol, "limit": 1,
        })
        rows = data.get("list") or []
        if rows:
            result["funding_rate"] = _float(rows[0].get("fundingRate"))
    except Exception as exc:
        errors.append("Funding: " + str(exc))

    # Bybit's public spot recent-trade endpoint returns up to 60 trades.
    # This is a sample of the latest trades, NOT a 24-hour volume measure.
    try:
        data = _bybit_result("/v5/market/recent-trade", {
            "category": "spot", "symbol": symbol, "limit": 60,
        })
        rows = data.get("list") or []
        buy_quote = 0.0
        sell_quote = 0.0
        valid_count = 0
        for trade in rows:
            price = _float(trade.get("price"))
            size = _float(trade.get("size"))
            side = trade.get("side")
            if price is None or size is None or side not in ("Buy", "Sell"):
                continue
            notional = price * size
            if side == "Buy":
                buy_quote += notional
            else:
                sell_quote += notional
            valid_count += 1
        total_quote = buy_quote + sell_quote
        if valid_count:
            result["spot_trade_count"] = valid_count
            result["spot_buy_quote_recent"] = round(buy_quote, 2)
            result["spot_sell_quote_recent"] = round(sell_quote, 2)
            result["spot_buy_share_pct"] = (
                round(buy_quote / total_quote * 100, 2) if total_quote else None
            )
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
    """Fetch independent positioning metrics; unavailable sources stay null."""
    snapshot = {
        "available": False,
        "source": "Bybit public V5 spot and linear market APIs",
        "period": "OI: 4h change | Spot flow: latest up to 60 trades",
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
