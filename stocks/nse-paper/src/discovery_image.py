"""Render the approved Telegram watchlist layout using the daily scan."""

import json
import math
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH = 1120
FONT_DIRS = (Path("/usr/share/fonts/truetype/dejavu"), Path("/System/Library/Fonts/Supplemental"))
BACKGROUND, WHITE, INK, MUTED = "#F8F7F2", "#FFFFFF", "#162836", "#485C66"
BLUE, GREEN, RED, GRID = "#183A59", "#155741", "#953C41", "#E4E9E8"
RULES = json.loads((Path(__file__).resolve().parents[2] / "plan-rules.json").read_text())
PRICE_BANDS = (("Under INR 150", 0, 150), ("INR 150 to under 500", 150, 500), ("INR 500 and above", 500, math.inf))


def font(size, bold=False):
    names = ("DejaVuSans-Bold.ttf", "Arial Bold.ttf") if bold else ("DejaVuSans.ttf", "Arial.ttf")
    for root, name in zip(FONT_DIRS, names):
        if (root / name).is_file():
            return ImageFont.truetype(str(root / name), size)
    return ImageFont.load_default(size=size)


def maximum_reference(plan):
    trigger, stop, target = (plan[key] for key in ("trigger", "stop", "target"))
    cost, reward, gap = (RULES[key] for key in ("round_trip_cost", "min_net_reward_risk", "max_entry_gap_r"))
    rr_limit = (target + reward * stop) / ((1 + reward) * (1 + cost))
    gap_limit = trigger + gap * (trigger - stop)
    return math.floor(100 * min(rr_limit, gap_limit, plan.get("max_price", math.inf))) / 100


def date_heading(report):
    session = report.get("next_session")
    if not session:
        return "Next NSE session"
    day = date.fromisoformat(session)
    return f"{day:%A}, {day.day} {day:%B}"


def write_image(path, report):
    plans = report.get("display_plans", [])[:8]
    groups = [(title, sorted((plan for plan in plans if low <= plan["trigger"] < high),
                             key=lambda plan: plan["trigger"])) for title, low, high in PRICE_BANDS]
    groups = [(title, rows) for title, rows in groups if rows]
    bottom = 505 + 39 * len(groups) + 63 * max(1, len(plans))
    image = Image.new("RGB", (WIDTH, bottom + 471), BACKGROUND)
    draw = ImageDraw.Draw(image)

    def text(at, content, size, color=INK, bold=False, anchor=None, width=None):
        face = font(size, bold)
        if width is not None:
            while size > 15 and draw.textlength(content, font=face) > width:
                size -= 1
                face = font(size, bold)
        draw.text(at, content, fill=color, font=face, anchor=anchor)

    draw.rectangle((0, 0, WIDTH, 233), fill=BLUE)
    text((48, 35), "NSE  /  PAPER WATCHLIST", 26, "#A7CDDE", True)
    text((46, 83), date_heading(report), 69, WHITE, True, width=1025)
    source = date.fromisoformat(report["date"])
    text((50, 173), f"Based on the {source.day} {source:%B %Y} close", 29, "#D6E3EA")

    text((49, 266), "Entry checklist", 35, INK, True)
    for index, line in enumerate(("Wait for a 15-minute close above Trigger.", "If price exceeds Max ref., wait for a retest.")):
        y = 327 + index * 48
        draw.ellipse((52, y + 7, 66, y + 21), fill="#357B68")
        text((82, y), line, 29, MUTED)

    columns = (70, 372, 546, 721, 891, 1054)
    draw.rounded_rectangle((46, 430, 1074, bottom), 18, fill=WHITE)
    draw.rounded_rectangle((402, 436, 745, bottom - 6), 12, fill="#ECF4ED")
    headers = ("Symbol", "Last", "Trigger", "Max ref.", "Stop", "Target")
    for i, (x, label) in enumerate(zip(columns, headers)):
        text((x, 468), label, 25, GREEN if i in (2, 3) else MUTED, True, "rm" if i else "lm")

    y = 496
    if not groups:
        text((70, y + 32), "No setups qualified for the next session.", 26, MUTED, anchor="lm")
    for title, rows in groups:
        draw.rectangle((49, y, 1071, y + 40), fill="#EDF1F3")
        text((69, y + 20), title, 23, BLUE, True, "lm")
        y += 39
        for plan in rows:
            last = f"{plan['price']:,.2f}" if plan.get("price") is not None else "—"
            levels = (plan["trigger"], maximum_reference(plan), plan["stop"], plan["target"])
            values = (plan["symbol"], last, *(f"{value:,.2f}" for value in levels))
            available = columns[1] - columns[0] - draw.textlength(last, font=font(30)) - 16
            for i, (x, value) in enumerate(zip(columns, values)):
                color = GREEN if i in (2, 3) else RED if i == 4 else INK
                text((x, y + 31), value, 34 if i == 0 else 30, color, i in (0, 2, 3),
                     "rm" if i else "lm", available if i == 0 else 150)
            y += 63
            draw.line((68, y, 1053, y), fill=GRID)

    text((49, bottom + 23), f"Levels in INR. Max ref. preserves {RULES['min_net_reward_risk']:g}R after modeled costs.", 25, MUTED)
    text((49, bottom + 60), "Paper confirmation. Live spread and market depth are unverified.", 25, MUTED)
    draw.line((49, bottom + 113, 1071, bottom + 113), fill="#D0DADC", width=2)
    summary = report["summary"]
    text((49, bottom + 143), f"{summary['listed']:,} equities checked   /   {summary['watches']} watch candidates   /   "
                            f"{summary['risks']} risk flags", 26, BLUE, True, width=1020)
    breakouts = [row for row in report["watches"] if row["status"] == "breakout watch"][:3]

    def market_panel(x, title, rows, color, risk=False):
        y, panel_width = bottom + 198, 499
        draw.rounded_rectangle((x, y, x + panel_width, y + 231), radius=16, fill=WHITE)
        text((x + 18, y + 14), title, 29, color, True)
        y += 54
        if not rows:
            text((x + 18, y + 6), "No matches this session", 24, MUTED)
        for row in rows:
            draw.line((x + 17, y, x + panel_width - 17, y), fill=GRID)
            text((x + 18, y + 5), row["symbol"], 26, INK, True, width=290)
            text((x + panel_width - 18, y + 19), f"{row['day_pct']:+.2f}%", 25, color, True, "rm")
            if risk:
                detail = row["flags"][0]
            else:
                volume = f"  /  {row['rvol']:g}× volume" if row["rvol"] is not None else ""
                detail = f"Close {row['close']:,.2f}" + volume
            text((x + 18, y + 33), detail, 21, MUTED, width=panel_width - 36)
            y += 57

    market_panel(49, "Breakout watch", breakouts, GREEN)
    market_panel(572, "Risk review", report["risks"][:3], "#805214", risk=True)
    image.save(path, optimize=True)
