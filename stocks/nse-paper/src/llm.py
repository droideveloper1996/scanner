import json
import os
from pathlib import Path


def _strings(values, limit):
    if not isinstance(values, list):
        return []
    return [item[:300] for item in values if isinstance(item, str)][:limit]


def _text(value):
    return value[:300] if isinstance(value, str) else ""


def _call(system_file, payload, max_tokens=3500):
    if not os.getenv("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic

        kw = {}
        if os.getenv("USE_WEB_SEARCH") == "1":
            kw["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]
        client = anthropic.Anthropic(timeout=40, max_retries=1)
        resp = client.messages.create(
            model=os.getenv("LLM_MODEL") or "claude-sonnet-5-5", max_tokens=max_tokens,
            system=Path(system_file).read_text(),
            messages=[dict(role="user", content=json.dumps(payload, allow_nan=False))], **kw)
        text = "".join(block.text for block in resp.content if block.type == "text")
        result = json.loads(text[text.index("{"): text.rindex("}") + 1])
        return result if isinstance(result, dict) else None
    except Exception as error:
        print(f"Optional LLM analysis failed ({type(error).__name__}).")
        return None


def analyse(candidates, regime, lessons):
    if not candidates:
        return None
    result = _call("prompts/setup_analyst.md", dict(regime=regime, lessons=lessons, candidates=candidates))
    if not result:
        return None
    keys = {(row["symbol"], row["setup"]) for row in candidates}
    reports = result.get("setups")
    views = []
    for row in reports if isinstance(reports, list) else []:
        if not isinstance(row, dict):
            continue
        key = (_text(row.get("symbol")), _text(row.get("setup")))
        verdict = row.get("verdict")
        if key not in keys or verdict not in ("TRADE", "WATCH", "SKIP"):
            continue
        keys.remove(key)
        confidence = row.get("confidence")
        views.append(dict(symbol=key[0], setup=key[1], verdict=verdict,
                          confidence=round(confidence, 2) if type(confidence) in (int, float)
                          and 0 <= confidence <= 1 else None,
                          thesis=_text(row.get("thesis")), invalidation=_text(row.get("invalidation")),
                          red_flags=_strings(row.get("red_flags"), 3)))
    return dict(market_view=_text(result.get("market_view")), setups=views)


def review(stats, recent_trades, llm_value, lessons):
    result = _call("prompts/review_analyst.md", dict(stats=stats, recent_trades=recent_trades,
                                                    llm_value=llm_value, current_lessons=lessons))
    if not result:
        return None
    return dict(lessons=_strings(result.get("lessons"), 10),
                hypotheses=_strings(result.get("hypotheses"), 5),
                proposed_change=_text(result.get("proposed_change")),
                kill_list=_strings(result.get("kill_list"), 10))
