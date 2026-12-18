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
            label = lines[i + 1] if i + 1 < len(lines) else ""
            if NUM_LINE.match(label.replace(" ", "")) or len(label) > 25:
                label = ""
            out[compact] = label
    return out


def load_all(page, max_rounds: int = 25) -> None:
    """Scroll and press 'load more' buttons until the page stops growing."""
    page.mouse.move(400, 900)
    last = -1
    for _ in range(max_rounds):
        try:
            page.get_by_role(
                "button", name=re.compile(r"(load|show|view) more", re.I)
            ).first.click(timeout=800)
        except Exception:
            pass
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(500)
        count = len(extract(page.inner_text("body")))
        if count == last:
            break
        last = count


def set_select(page, wanted: str) -> bool:
    """Pick an option in whichever native <select> contains it."""
    try:
        sels = page.locator("select")
        for i in range(sels.count()):
            sel = sels.nth(i)
            opts = sel.evaluate("e => Array.from(e.options).map(o => o.textContent.trim())")
            if wanted in opts:
                sel.select_option(label=wanted, timeout=3000)
                page.wait_for_timeout(1200)
                return True
    except Exception:
        pass
    return False


def choose_prefix(page, prefix: str) -> bool:
    if set_select(page, prefix):
        return True
    try:
        page.get_by_text("Prefix", exact=True).first.click(timeout=3000)
        page.wait_for_timeout(500)
        try:
            page.get_by_role("option", name=prefix, exact=True).first.click(timeout=2000)
        except Exception:
            page.get_by_text(prefix, exact=True).first.click(timeout=2000)
        page.wait_for_timeout(1200)
        return True
    except Exception:
        return False


def scrape() -> dict[str, str]:
    found: dict[str, str] = {}
    with sync
