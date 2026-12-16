"""Watch touch.com.lb/en/book-number and send new numbers to Telegram."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://touch.com.lb/en/book-number"
PREFIXES = os.environ.get("PREFIXES", "03,70,71,76,78,79,81").split(",")
NUMBER_TYPES = os.environ.get("NUMBER_TYPES", "Regular").split(",")
STATE = Path("seen.json")
TOKEN = "".join(os.environ["TELEGRAM_BOT_TOKEN"].split())
CHAT_ID = "".join(os.environ["TELEGRAM_CHAT_ID"].split())

NUM_RE = re.compile(r"(?<!\d)(03|70|71|76|78|79|81)[\s-]?(\d{3})[\s-]?(\d{3})(?!\d)")


def telegram(text: str) -> None:
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": text}).encode()
    try:
        urllib.request.urlopen(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=30
        )
    except urllib.error.HTTPError as e:
        print("Telegram error:", e.code, e.read().decode(), file=sys.stderr)
        raise


def scrape() -> set[str]:
    found: set[str] = set()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        for ntype in NUMBER_TYPES:
            for prefix in PREFIXES:
                page.goto(URL, wait_until="networkidle")
                try:
                    page.get_by_label(ntype, exact=False).first.check(timeout=3000)
                except Exception:
                    pass
                try:
                    page.locator("select").first.select_option(label=prefix, timeout=3000)
                except Exception:
                    page.get_by_text("Choose a number").first.click()
                    page.get_by_text(prefix, exact=True).first.click()
                page.get_by_role("button", name=re.compile("search", re.I)).first.click()
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(1500)
                text = page.inner_text("body")
                nums = {"".join(m.groups()) for m in NUM_RE.finditer(text)}
                print(f"{ntype} {prefix}: {len(nums)} numbers")
                if not nums:
                    page.screenshot(path=f"debug-{ntype}-{prefix}.png", full_page=True)
                found |= nums
        browser.close()
    return found


def main() -> None:
    current = scrape()
    first_run = not STATE.exists()
    seen = set(json.loads(STATE.read_text())) if not first_run else set()
    new = sorted(current - seen)

    if first_run:
        telegram(f"✅ Touch monitor started. Baseline saved: {len(current)} numbers.")
    elif new:
        shown = new[:50]
        msg = f"🆕 {len(new)} new Touch number(s):\n" + "\n".join(shown)
        if len(new) > 50:
            msg += f"\n…and {len(new) - 50} more"
        telegram(msg + f"\n\n{URL}")

    STATE.write_text(json.dumps(sorted(seen | current)))
    if not current:
        print("WARNING: no numbers found; see debug screenshots", file=sys.stderr)


if __name__ == "__main__":
    main()
