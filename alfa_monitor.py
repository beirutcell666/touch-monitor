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
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 430, "height": 2000})
        for tab in TABS:
            try:
                page.goto(f"{BASE}?tab={tab}", wait_until="networkidle")
                page.wait_for_timeout(2500)
                load_all(page)
                text = page.inner_text("body")
                nums = extract(text)
                print(f"{tab}: {len(nums)} numbers (default view)")
                print(f"--- page text ({tab}) ---")
                print(text[:500])
                page.screenshot(path=f"debug-alfa-{tab}.png", full_page=False)
                for n, label in nums.items():
                    found.setdefault(n, label or tab)

                if tab == "categorized":
                    for cat in CATEGORIES:
                        if not set_select(page, cat) and not (
                            cat == "Golden" and set_select(page, "Gold")
                        ):
                            print(f"categorized {cat}: could not pick category")
                            continue
                        load_all(page, 15)
                        n1 = extract(page.inner_text("body"))
                        print(f"categorized {cat}: {len(n1)} numbers")
                        for n, label in n1.items():
                            found.setdefault(n, label or cat)
                        for prefix in CAT_PREFIXES:
                            if not choose_prefix(page, prefix):
                                continue
                            load_all(page, 10)
                            n2 = extract(page.inner_text("body"))
                            print(f"categorized {cat} {prefix}: {len(n2)} numbers")
                            for n, label in n2.items():
                                found.setdefault(n, label or cat)
                        set_select(page, "Prefix")  # reset prefix before next category
                elif PREFIX_LOOP:
                    for prefix in PREFIXES:
                        if not choose_prefix(page, prefix):
                            print(f"{tab} {prefix}: could not pick prefix")
                            continue
                        load_all(page, 15)
                        n2 = extract(page.inner_text("body"))
                        print(f"{tab} {prefix}: {len(n2)} numbers")
                        for n, label in n2.items():
                            found.setdefault(n, label or tab)
            except Exception as e:
                print(f"{tab}: FAILED {e}")
        browser.close()
    return found


def send_long(header: str, lines: list[str], footer: str) -> None:
    """Send all lines, split into several Telegram messages (limit is 4096 chars)."""
    chunks, cur = [], header
    for line in lines:
        if len(cur) + len(line) + 1 > 3500:
            chunks.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + line
    chunks.append(cur + "\n\n" + footer)
    for i, c in enumerate(chunks):
        if len(chunks) > 1:
            c = f"({i + 1}/{len(chunks)})\n" + c
        telegram(c)
        time.sleep(1)


def main() -> None:
    current = scrape()
    print(f"TOTAL numbers found: {len(current)}")
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    first_run = not seen
    new = sorted(set(current) - seen)

    if first_run:
        if current:
            telegram(f"✅ Alfa monitor started. Baseline saved: {len(current)} numbers.")
    elif new:
        lines = [f"{n} ({current[n]})" for n in new]
        send_long(f"🆕 {len(new)} new Alfa number(s):", lines, BASE)

    if current:
        STATE.write_text(json.dumps(sorted(seen | set(current))))
    else:
        print("WARNING: no numbers found; see debug files", file=sys.stderr)


if __name__ == "__main__":
    main()
