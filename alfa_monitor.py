"""Watch Alfa 'Pick your number' (Regular + Categorized tiers) and send new numbers to Telegram."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://alfa.com.lb/en/pick-your-line/pickline"
PLANS = os.environ.get("ALFA_PLANS", "Prepaid").split(",")  # Prepaid,Postpaid
PREFIXES = os.environ.get("PREFIXES", "03,70,71,76,78,79,81").split(",")
NUMBER_TYPES = os.environ.get("NUMBER_TYPES", "Regular,Categorized").split(",")
TIERS = os.environ.get("TIERS", "Chrome,Bronze,Silver,Gold,Diamond B,Diamond A").split(",")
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


def click_label(page, label: str, regex: bool = False) -> bool:
    try:
        target = re.compile(rf"^\s*{label}\s*$", re.I) if regex else label
        page.get_by_text(target, exact=not regex).first.click(timeout=3000)
        page.wait_for_timeout(800)
        return True
    except Exception:
        return False


def pick_prefix(page, prefix: str) -> bool:
    try:
        page.locator("select").first.select_option(label=prefix, timeout=3000)
        return True
    except Exception:
        pass
    for opener in ("Choose a number", "Select prefix", "Prefix"):
        try:
            page.get_by_text(opener).first.click(timeout=2000)
            page.get_by_text(prefix, exact=True).first.click(timeout=3000)
            return True
        except Exception:
            continue
    return False


def run_search(page, plan: str, ntype: str, tier: str = "", prefix: str = ""):
    page.goto(URL, wait_until="networkidle")
    page.wait_for_timeout(1500)
    if plan:
        click_label(page, plan)
    click_label(page, ntype)
    if tier:
        pat = "Gold(en)?" if tier.lower() == "gold" else re.escape(tier)
        if not click_label(page, pat, regex=True):
            print(f"could not click tier {tier}")
    picked = pick_prefix(page, prefix) if prefix else False
    try:
        page.get_by_role("button", name=re.compile("search", re.I)).first.click(timeout=3000)
    except Exception:
        pass
    for _ in range(4):
        page.mouse.wheel(0, 2000)
        page.wait_for_timeout(400)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1500)
    text = page.inner_text("body")
    nums = {"".join(m.groups()) for m in NUM_RE.finditer(text)}
    return text, nums, picked


def scrape() -> dict[str, str]:
    found: dict[str, str] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 2000})
        for plan in PLANS:
            for ntype in NUMBER_TYPES:
                if ntype == "Regular":
                    for i, prefix in enumerate(PREFIXES):
                        label = f"{plan} Regular {prefix}"
                        try:
                            text, nums, picked = run_search(page, plan, ntype, "", prefix)
                            print(f"{label}: {len(nums)} numbers (prefix picked: {picked})")
                            if i == 0 or not nums:
                                print(f"--- page text ({label}) ---")
                                print(text[:600])
                                page.screenshot(
                                    path=f"debug-alfa-{plan}-Regular-{prefix}.png", full_page=True
                                )
                            for n in nums:
                                found.setdefault(n, f"{plan} Regular")
                        except Exception as e:
                            print(f"{label}: FAILED {e}")
                else:
                    for tier in TIERS:
                        label = f"{plan} {ntype} {tier}"
                        try:
                            text, nums, _ = run_search(page, plan, ntype, tier)
                            used_prefix = False
                            if not nums:
                                for prefix in PREFIXES:
                                    text, n, picked = run_search(page, plan, ntype, tier, prefix)
                                    nums |= n
                                    used_prefix = True
                                    if not picked:
                                        break
                            print(f"{label}: {len(nums)} numbers (prefix loop: {used_prefix})")
                            print(f"--- page text ({label}) ---")
                            print(text[:600])
                            page.screenshot(
                                path=f"debug-alfa-{plan}-{ntype}-{tier.replace(' ', '')}.png",
                                full_page=True,
                            )
                            for n in nums:
                                found.setdefault(n, f"{tier}")
                        except Exception as e:
                            print(f"{label}: FAILED {e}")
        browser.close()
    return found


def main() -> None:
    current = scrape()
    seen = set(json.loads(STATE.read_text())) if STATE.exists() else set()
    first_run = not seen
    new = sorted(set(current) - seen)

    if first_run:
        if current:
            telegram(f"✅ Alfa monitor started. Baseline saved: {len(current)} numbers.")
    elif new:
        shown = new[:50]
        lines = [f"{n} ({current[n]})" for n in shown]
        msg = f"🆕 {len(new)} new Alfa number(s):\n" + "\n".join(lines)
        if len(new) > 50:
            msg += f"\n…and {len(new) - 50} more"
        telegram(msg + f"\n\n{URL}")

    if current:
        STATE.write_text(json.dumps(sorted(seen | set(current))))
    else:
        print("WARNING: no numbers found; see debug files", file=sys.stderr)


if __name__ == "__main__":
    main()
