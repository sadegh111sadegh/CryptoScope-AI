"""Heuristic squeeze setup detection; scores are evidence counts, not probabilities."""

def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def evaluate_squeeze(item):
    """Classify squeeze readiness and breakout confirmation from independent evidence."""
    funding = _number(item.get("funding_rate"))
    oi = _number(item.get("oi_change_4h_pct"))
    buy_share = _number(item.get("spot_buy_share_pct"))
    distance_resistance = _number(item.get("distance_to_resistance_pct"))
    distance_support = _number(item.get("distance_to_support_pct"))
    volume_ratio = _number(item.get("volume_ratio_15m"))
    breakout_up = item.get("breakout_up") is True
    breakdown_down = item.get("breakdown_down") is True

    short_checks = [
        funding is not None and funding <= -0.0001,
        oi is not None and oi >= 1.0,
        buy_share is not None and buy_share >= 55.0,
        distance_resistance is not None and -0.1 <= distance_resistance <= 0.6,
        volume_ratio is not None and volume_ratio >= 1.3,
    ]
    long_checks = [
        funding is not None and funding >= 0.0001,
        oi is not None and oi >= 1.0,
        buy_share is not None and buy_share <= 45.0,
        distance_support is not None and -0.1 <= distance_support <= 0.6,
        volume_ratio is not None and volume_ratio >= 1.3,
    ]

    short_score = sum(short_checks)
    long_score = sum(long_checks)
    # Funding direction is a required context filter; other signals cannot
    # independently turn a crowded-long market into a short-squeeze alert.
    short_ready = funding is not None and funding <= -0.0001 and short_score >= 3
    long_ready = funding is not None and funding >= 0.0001 and long_score >= 3
    short_confirmed = short_ready and breakout_up and volume_ratio is not None and volume_ratio >= 1.5
    long_confirmed = long_ready and breakdown_down and volume_ratio is not None and volume_ratio >= 1.5

    def label(score, confirmed):
        if confirmed:
            return "حرکت تأییدشده"
        if score >= 4:
            return "آمادگی زیاد"
        if score >= 3:
            return "آمادگی متوسط"
        return "نشانه کافی دیده نمی‌شود"

    return {
        "short_squeeze": {
            "score": short_score, "ready": short_ready, "confirmed": short_confirmed,
            "label": label(short_score, short_confirmed),
        },
        "long_squeeze": {
            "score": long_score, "ready": long_ready, "confirmed": long_confirmed,
            "label": label(long_score, long_confirmed),
        },
        "evidence_available": sum(value is not None for value in (
            funding, oi, buy_share, distance_resistance, distance_support, volume_ratio
        )),
    }
