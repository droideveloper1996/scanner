import os, html, requests

def esc(x):
    return html.escape(str(x))

def send(text):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print(text); return
    parts, current = [], []
    length = 0
    for line in text.splitlines():
        if length + len(line) + 1 > 3800 and current:
            parts.append("\n".join(current))
            current, length = [], 0
        shortened = line if len(line) <= 3800 else esc(html.unescape(line)[:600])
        current.append(shortened)
        length += len(shortened) + 1
    if current:
        parts.append("\n".join(current))
    for part in parts:
        try:
            response = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20,
                                     json=dict(chat_id=chat, text=part, parse_mode="HTML",
                                               disable_web_page_preview=True))
        except requests.RequestException:
            raise RuntimeError("Telegram request failed") from None
        if not response.ok:
            raise RuntimeError(f"Telegram returned HTTP {response.status_code}")


def send_file(path, kind, caption):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("Telegram credentials are required to upload a report")
    method = {"photo": "sendPhoto", "document": "sendDocument"}[kind]
    try:
        with path.open("rb") as stream:
            response = requests.post(f"https://api.telegram.org/bot{token}/{method}", timeout=30,
                                     data={"chat_id": chat, "caption": caption}, files={kind: stream})
    except requests.RequestException:
        raise RuntimeError("Telegram file upload failed") from None
    if not response.ok or not response.json().get("ok"):
        raise RuntimeError(f"Telegram file upload returned HTTP {response.status_code}")
