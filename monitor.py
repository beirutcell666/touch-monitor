"""Watch touch.com.lb/en/book-number (Regular + Categorized tiers) and send new numbers to Telegram."""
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

URL = "https://touch.com.lb/en/book-number"
PREFIXES = os.environ.get("PREFIXES", "03,70,71,76,78,79,81").split(",")
NUMBER_TYPES = os.environ.get("NUMBER_TYPES", "Regular,Categorized").split(",")
TIERS = os.environ.get("TIERS", "Chrome,Bronze,Silver,Gold,Diamond B,Diamond A").split(",")
STATE = Path("seen.json")
TOKEN = "".join(os.environ["TELEGRAM_BOT_TOKEN"].split())
CHAT_ID = "".join(os.environ["TELEGRAM_CHAT_ID"].split())

NUM_RE = re.compile(r"(?<!\d)(03|70|71|76|78|79|81)[\s-]?(\d{3})[\s-]?(\d{3})(?!\d)")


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


def pick_prefix(page, prefix: str) -> bool:
    try:
        page.locator("select").first.select_option(label=prefix, timeout=3000)
        return True
    except Exception:
        pass
    try:
        page.get_by_text("Choose a number").first.click(timeout=3000)
        page.get_by_text(prefix, exact=True).first.click(timeout=3000)
        return True
    except Exception:
        return False


def select_type(page, ntype: str) -> None:
    try:
        page.get_by_label(ntype, exact=False).first.check(timeout=3000)
    except Exception:
        try:
            page.get_by_text(ntype, exact=True).first.click(timeout=3000)
        except Exception:
            print(f"could not select type {ntype}")


def click_tier(page, tier: str) -> None:
    pat = "Gold(en)?" if tier.lower() == "gold" else re.escape(tier)
    try:
        page.get_by_text(re.compile(rf"^\s*{pat}\s*$", re.I)).first.click(timeout=3000)
        page.wait_for_timeout(800)
    except Exception:
        print(f"could not click tier {tier}")


def run_search(page, ntype: str, tier: str = "", prefix: str = ""):
    page.goto(URL, wait_until="networkidle")
    select_type(page, ntype)
    page.wait_for_timeout(800)
    if tier:
        click_tier(page, tier)
    picked = pick_prefix(page, prefix) if prefix else False
    try:
        page.get_by_role("button", name=re.compile("search", re.I)).first.click(timeout=3000)
    except Exception:
        pass
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1500)
    text = page.inner_text("body")
    nums = {"".join(m.groups()) for m in NUM_RE.finditer(text)}
    return text, nums, picked


def scrape() -> dict[str, str]:
    found: dict[str, str] = {}
    pw = sync_playwright().start()
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 2000})
    for ntype in NUMBER_TYPES:
        if ntype == "Regular":
            for prefix in PREFIXES:
                try:
                    text, nums, picked = run_search(page, ntype, "", prefix)
                    print(f"Regular {prefix}: {len(nums)} numbers")
                    if not nums:
                        page.screenshot(path=f"debug-Regular-{prefix}.png", full_page=True)
                    for n in nums:
                        found.setdefault(n, "Regular")
                except Exception as e:
                    print(f"Regular {prefix}: FAILED {e}")
        else:
            for tier in TIERS:
                label = f"{ntype} {tier}"
                try:
                    text, nums, _ = run_search(page, ntype, tier)
                    used_prefix = False
                    if not nums:
                        # results may need a prefix to be chosen first
                        for prefix in PREFIXES:
                            text, n, picked = run_search(page, ntype, tier, prefix)
                            nums |= n
                            used_prefix = True
                            if not picked:
                                break
                    print(f"{label}: {len(nums)} numbers (prefix loop: {used_prefix})")
                    print(f"--- page text ({label}) ---")
                    print(text[:600])
                    page.screenshot(
                        path=f"debug-{ntype}-{tier.replace(' ', '')}.png", full_page=True
                    )
                    for n in nums:
                        found.setdefault(n, tier)
                except Exception as e:
                    print(f"{label}: FAILED {e}")
    browser.close()
    pw.stop()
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
    # WhatsApp: one short message (first 40 numbers); full list stays on Telegram
    wa = header + "\n" + "\n".join(lines[:40])
    if len(lines) > 40:
        wa += f"\n...and {len(lines) - 40} more (full list on Telegram)"
    whatsapp(wa)


GONE_RUNS = int(os.environ.get("TOUCH_GONE_RUNS", "999999"))


def load_state():
    """State: {"seen": [...], "cat": {number: runs_missing}}. Old list ok."""
    data = json.loads(STATE.read_text())
    if isinstance(data, list):
        return set(data), {}
    return set(data.get("seen", [])), dict(data.get("cat", {}))


def save_state(seen: set, cat: dict) -> None:
    data = {"seen": sorted(seen), "cat": cat}
    STATE.write_text(json.dumps(data))


def is_cat(label: str) -> bool:
    return label.strip().lower() not in ("", "regular")


def main() -> None:
    current = scrape()
    first_run = not STATE.exists()
    seen, cat = (set(), {}) if first_run else load_state()
    new = sorted(set(current) - seen)

    # categorized numbers that left the site and came back
    back = []
    for n, label in current.items():
        if is_cat(label):
            if cat.get(n, 0) >= GONE_RUNS:
                back.append(n)
            cat[n] = 0
    if current:
        for n in list(cat):
            if n not in current:
                cat[n] = min(cat[n] + 1, 1000)

    if first_run:
        msg = f"✅ Touch monitor started. Baseline saved: {len(current)} numbers."
        notify(msg)
    else:
        if new:
            lines = [f"{n} ({current[n]})" for n in new]
            send_long(f"🆕 {len(new)} new Touch number(s):", lines, URL)
        back = [n for n in back if n not in new]
        if back:
            lines = [f"{n} ({current[n]})" for n in sorted(back)]
            head = f"🔁 {len(back)} categorized number(s) back on Touch:"
            send_long(head, lines, URL)

    if current or first_run:
        save_state(seen | set(current), cat)
    if not current:
        print("WARNING: no numbers found; see debug screenshots", file=sys.stderr)


if __name__ == "__main__":
    main()
