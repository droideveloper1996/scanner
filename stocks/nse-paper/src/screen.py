from . import config as C, signals


def sufficient_coverage(covered, universe_size):
    return universe_size > 0 and covered / universe_size >= C.MIN_SCAN_COVERAGE


def rank(feats, regime, events, weights, universe_size):
    if not sufficient_coverage(len(feats), universe_size):
        return [], [], []
    candidates = signals.scan(feats, regime, events)
    trades = [candidate for candidate in candidates if candidate["side"] != "WATCH"]
    watch = [candidate for candidate in candidates if candidate["side"] == "WATCH"][:5]
    for candidate in candidates:
        key = f"{candidate['setup']}|{candidate['side']}"
        candidate["weight"] = weights.get(key, 1.0)
    eligible = [candidate for candidate in trades if candidate["weight"] > 0]
    eligible.sort(key=lambda candidate: (-candidate["score"] * candidate["weight"], candidate["symbol"]))
    top = eligible[:C.MAX_ALERTS]
    top_keys = {(candidate["symbol"], candidate["setup"]) for candidate in top}
    for candidate in trades:
        candidate["alerted"] = (candidate["symbol"], candidate["setup"]) in top_keys
    shadow = [candidate for candidate in trades if not candidate["alerted"]]
    return top, watch, top + shadow[:max(0, 30 - len(top))]
