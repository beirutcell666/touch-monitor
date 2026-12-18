"""Watch Alfa estore 'Pick Your Number' (Regular + Categorized) and send new numbers to Telegram."""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "https://estore.alfa.com.lb/pick-your-number"
TABS = os.environ.get("ALFA_TABS", "regular,categorized").split(",")
PREFIXES = os.environ.get("PREFIXES", "03,70,71,76,78,79,81").split(",")
PREFIX_LOOP = os.environ.get("ALFA_PREFIX_LOOP", "1") == "1"
CATEGORIES = os.environ.get("ALFA_CATEGORIES", "Chrome,Bronze,Silver,Golden,Diamond B,Diamond A").split(",")
CAT_PREFIXES = os.environ.get("ALFA_CAT_PREFIXES", "79,81,76,71,70,78,03").split(",")
STATE = Path("seen_alfa.json")
TOKEN = "".join(os.environ["TELEGRAM_BOT_TOKEN"].split())
CHAT_ID = "".join(os.environ["TELEGRAM_CHAT_ID"].split())

NUM_LINE = re.compile(r"^(03|70|71|76|78|79|81)\d{6}$")


def telegram(text: str) -> None:
    data = urllib.parse.urlencode(
        {"chat_id": CHAT_ID, "text": text, "disable_web_page_preview": "true"}
    ).encode()
    try:
        urllib.request.urlopen(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=30
        )
    except urllib.error.HTTPError as e:
        print("Telegram error:", e.code, e.read().decode(), file=sys.stderr)
        raise


WA_PHONE = "".join(os.environ.get("WHATSAPP_PHONE", "").split())
WA_KEY = "".join(os.environ.get("WHATSAPP_APIKEY", "").split())


def whatsapp(text: str) -> None:
    """Optional copy of the alert to WhatsApp via CallMeBot. Never breaks the run."""
    if not WA_PHONE or not WA_KEY:
        return
    try:
        q = urllib.parse.urlencode({"phone": WA_PHONE, "text": text, "apikey": WA_KEY})
        urllib.request.urlopen(f"https://api.callmebot.com/whatsapp.php?{q}", timeout=30)
        print("WhatsApp sent")
    except Exception as e:
        print("WhatsApp failed:", e, file=sys.stderr)


def notify(text: str) -> None:
    telegram(text)
    whatsapp(text)


def extract(text: str) -> dict[str, str]:
    """Numbers appear as a line with 8 digits, followed by a label line (Regular / tier)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out: dict[str, str] = {}
    for i, ln in enumerate(lines):
        compact = ln.replace(" ", "")
        if NUM_LINE.match(compact):
            label = lines[i + 1] if i + 1
