"""Render the NSE discovery digest as a Telegram-friendly table image."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH = 1080
FONT_DIRS = (Path("/usr/share/fonts/truetype/dejavu"), Path("/System/Library/Fonts/Supplemental"))
BG, PANEL, LINE = "#101714", "#18211c", "#35453b"
TEXT, MUTED, GREEN, AMBER = "#eff3e9", "#afc0b6", "#cde7a8", "#ffcc90"


def font(size, bold=False):
    names = ("DejaVuSans-Bold.ttf", "Arial Bold.ttf") if bold else ("DejaVuSans.ttf", "Arial.ttf")
    for root, name in zip(FONT_DIRS, names):
        if (root / name).exists():
            return ImageFont.truetype(str(root / name), size)
    return ImageFont.load_default(size=size)


def write_image(path, report):
    watches = report["watches"][:6]
    risks = report["risks"][:5]
    plans = report.get("display_plans", [])[:8]
    height = (580 + len(plans) * 59 if plans else 450) + (max(len(watches), 1) + max(len(risks), 1)) * 59
    image = Image.new("RGB", (WIDTH, height), BG)
    draw = ImageDraw.Draw(image)
    regular, strong, small = font(27), font(27, True), font(22)
    draw.text((48, 37), "NSE Market Discovery", font=font(53, True), fill=TEXT)
    draw.text((50, 111), report["date"] + "  /  Final exchange data", font=small, fill=MUTED)
    counts = report["summary"]
    draw.text((50, 149), f"{counts['listed']:,} checked  ·  {counts['low_price']:,} low-price  ·  "
                         f"{counts['watches']:,} watches  ·  {counts['risks']:,} risk flags", font=small, fill=GREEN)

    def fit(text, limit):
        shortened = text
        while shortened and draw.textlength(shortened, font=small) > limit:
            shortened = shortened[:-2] + "…" if not shortened.endswith("…") else shortened[:-3] + "…"
        return shortened

    def table(top, rows, title, tint, risk):
        draw.text((50, top), title, font=strong, fill=tint)
        y = top + 41
        draw.rounded_rectangle((46, y, WIDTH - 46, y + 45 + max(1, len(rows)) * 59),
                               radius=12, fill=PANEL)
        positions = (63, 372, 510, 665, 685)
        labels = ("Symbol", "Close (INR)", "Day move", "Volume", "Reason" if risk else "Setup")
        for index, (x, label) in enumerate(zip(positions, labels)):
            draw.text((x, y + 9), label, font=small, fill=MUTED, anchor="ra" if 1 <= index <= 3 else "la")
        y += 44
        if not rows:
            draw.text((63, y + 14), "No matches", font=regular, fill=MUTED)
        for row in rows:
            draw.line((62, y, WIDTH - 62, y), fill=LINE)
            volume = f"{row['rvol']:g}×" if row["rvol"] is not None else "—"
            desc = row["flags"][0] if risk else row["status"].replace(" watch", "").title()
            values = (row["symbol"], f"{row['close']:,.2f}", f"{row['day_pct']:+.2f}%", volume, fit(desc, 325))
            for index, (x, value) in enumerate(zip(positions, values)):
                draw.text((x, y + 12), value, font=strong if index == 0 else small if index == 4 else regular,
                          fill=tint if index == 2 else TEXT, anchor="ra" if 1 <= index <= 3 else "la")
            y += 59
        return y

    watch_top = 200
    if plans:
        draw.text((50, watch_top), "Next-session paper setups", font=strong, fill=GREEN)
        y = watch_top + 41
        draw.rounded_rectangle((46, y, WIDTH - 46, y + 45 + len(plans) * 59), radius=12, fill=PANEL)
        positions = (63, 379, 574, 762, 1006)
        for index, (x, label) in enumerate(zip(positions, ("Symbol", "Last (INR)", "Entry above", "Stop", "Target"))):
            draw.text((x, y + 9), label, font=small, fill=MUTED, anchor="ra" if index else "la")
        y += 44
        for plan in plans:
            draw.line((62, y, WIDTH - 62, y), fill=LINE)
            numbers = (plan["price"], plan["trigger"], plan["stop"], plan["target"])
            values = (plan["symbol"], *(f"{value:.2f}" if value is not None else "—" for value in numbers))
            for index, (x, value) in enumerate(zip(positions, values)):
                draw.text((x, y + 12), value, font=strong if index == 0 else regular,
                          fill=GREEN if index == 2 else TEXT, anchor="ra" if index else "la")
            y += 59
        watch_top = y + 26
    bottom = table(watch_top, watches, "Watch candidates", GREEN, False)
    bottom = table(bottom + 26, risks, "Risk review", AMBER, True)
    draw.text((50, bottom + 18), "Full coverage and all risk flags are in the CSV.", font=small, fill=MUTED)
    image.save(path, optimize=True)
