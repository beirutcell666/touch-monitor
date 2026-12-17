"""Watch Alfa 'Pick your number' page and send new numbers to Telegram."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://estore.alfa.com.lb/special-numbers?tab=vanity"
PLANS = [x for x in os.environ.get("ALFA_PLANS", "").split(",") if x] or [""]
TYPES = [x for x in os.environ.get("ALFA_TYPES", "").split(",") if x] or [""]
STATE = Path("seen_alfa.json")
TOKEN = "".join(os.environ["TELEGRAM_BOT_TOKEN"].split())
CHAT_ID = "".join(os.environ["TELEGRAM_CHAT_ID"].split())

NUM_RE = re.compile(r"(?<!\d)(03|70|71|76|78|79|81)[\s/-]?(\d{3})[\s-]?(\d{3})(?!\d)")


def telegram(text: str) -> None:
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": text}).encode()
    try:
        urllib.request.urlopen(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=30
        )
    except urllib.error.HTTPError as e:
        print("Telegram error:", e.code, e.read().decode(), file=sys.stderr)
        raise


def click_text(page, label: str) -> None:
    if not label:
        return
    try:
        page.get_by_text(label, exact=True).first.click(timeout=3000)
        page.wait_for_timeout(1500)
    except Exception:
        print(f"could not click '{label}' (may already be selected)")


def scrape() -> set[str]:
    found: set[str] = set()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 2000})
        for plan in PLANS:
            for ntype in TYPES:
                page.goto(URL, wait_until="networkidle")
                page.wait_for_timeout(2000)
                click_text(page, plan)
                click_text(page, ntype)
                # scroll to trigger any lazy loading
                for _ in range(5):
                    page.mouse.wheel(0, 2000)
                    page.wait_for_timeout(500)
                page.wait_for_load_state("networkidle")
                text = page.inner_text("body")
                nums = {"".join(m.groups()) for m in NUM_RE.finditer(text)}
                print(f"{plan} {ntype}: {len(nums)} numbers")
                tag = f"{plan}-{ntype}".strip("-") or "main"
                Path(f"debug-alfa-{tag}.txt").write_text(text)
                page.screenshot(path=f"debug-alfa-{tag}.png", full_page=True)
                found |= nums
        browser.close()
    return found


def main() -> None:
    current = scrape()
    first_run = not STATE.exists()
    seen = set(json.loads(STATE.read_text())) if not first_run else set()
    new = sorted(current - seen)

    if first_run:
        telegram(f"✅ Alfa monitor started. Baseline saved: {len(current)} numbers.")
    elif new:
        shown = new[:50]
        msg = f"🆕 {len(new)} new Alfa number(s):\n" + "\n".join(shown)
        if len(new) > 50:
            msg += f"\n…and {len(new) - 50} more"
        telegram(msg + f"\n\n{URL}")

    STATE.write_text(json.dumps(sorted(seen | current)))
    if not current:
        print("WARNING: no numbers found; see debug files", file=sys.stderr)


if __name__ == "__main__":
    main()
