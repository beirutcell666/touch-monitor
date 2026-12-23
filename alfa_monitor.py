"""Watch Alfa estore Pick Your Number and send new numbers to Telegram."""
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
CATS = "Chrome,Bronze,Silver,Golden,Diamond B,Diamond A"
CATEGORIES = os.environ.get("ALFA_CATEGORIES", CATS).split(",")
CAT_PFX = "79,81,76,71,70,78,03"
CAT_PREFIXES = os.environ.get("ALFA_CAT_PREFIXES", CAT_PFX).split(",")
STATE = Path(os.environ.get("ALFA_STATE", "seen_alfa.json"))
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
        url = f"https://api.callmebot.com/whatsapp.php?{q}"
        urllib.request.urlopen(url, timeout=30)
        print("WhatsApp sent")
    except Exception as e:
        print("WhatsApp failed:", e, file=sys.stderr)


def notify(text: str) -> None:
    telegram(text)
    whatsapp(text)


def extract(text: str) -> dict[str, str]:
    """8-digit number line, then a label line (Regular / tier)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out: dict[str, str] = {}
    for i, ln in enumerate(lines):
        compact = ln.replace(" ", "")
        if NUM_LINE.match(compact):
            label = ""
            if i + 1 < len(lines):
                label = lines[i + 1]
            if NUM_LINE.match(label.replace(" ", "")):
                label = ""
            if len(label) > 25:
                label = ""
            out[compact] = label
    return out


def load_all(page, max_rounds: int = 25) -> None:
    """Scroll and press 'load more' buttons until the page stops growing."""
    page.mouse.move(400, 900)
    last = -1
    for _ in range(max_rounds):
        try:
            more = re.compile(r"(load|show|view) more", re.I)
            page.get_by_role("button", name=more).first.click(timeout=800)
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
            js = "e => Array.from(e.options).map(o => o.textContent.trim())"
            opts = sel.evaluate(js)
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
            page.get_by_role("option", name=prefix, exact=True).first.click(
                timeout=2000
            )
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
                        ok = set_select(page, cat)
                        if not ok and cat == "Golden":
                            ok = set_select(page, "Gold")
                        if not ok:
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
                        set_select(page, "Prefix")  # reset prefix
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
    """Send all lines, split into several Telegram messages."""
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
    # WhatsApp: one short message (first 40 numbers)
    wa = header + "\n" + "\n".join(lines[:40])
    if len(lines) > 40:
        wa += f"\n...and {len(lines) - 40} more (see Telegram)"
    whatsapp(wa)


WATCH_RAW = os.environ.get("ALFA_WATCH", "71909191")
WATCH = [w.strip() for w in WATCH_RAW.split(",") if w.strip()]
GONE_RUNS = int(os.environ.get("ALFA_GONE_RUNS", "999999"))


def load_state():
    """Returns (seen_all, cat, watch). seen_all = union of every
    seen_alfa*.json file; cat and watch come from this job's own file."""
    seen_all: set = set()
    for f in Path(".").glob("seen_alfa*.json"):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        seen_all |= set(d if isinstance(d, list) else d.get("seen", []))
    cat: dict = {}
    watch: dict = {}
    if STATE.exists():
        d = json.loads(STATE.read_text())
        if isinstance(d, dict):
            cat = dict(d.get("cat", {}))
            w = d.get("watch", {})
            if isinstance(w, list):
                w = {n: "regular" for n in w}
            watch = dict(w)
    return seen_all, cat, watch


def own_seen() -> set:
    if not STATE.exists():
        return set()
    d = json.loads(STATE.read_text())
    return set(d if isinstance(d, list) else d.get("seen", []))


def save_state(seen: set, cat: dict, watch: dict) -> None:
    data = {"seen": sorted(seen), "cat": cat, "watch": watch}
    STATE.write_text(json.dumps(data))


def is_cat(label: str) -> bool:
    return label.strip().lower() not in ("", "regular")


def main() -> None:
    current = scrape()
    print(f"TOTAL numbers found: {len(current)}")
    seen, cat, watch_prev = load_state()
    first_run = not seen
    new = sorted(set(current) - seen)
    scanned_cat = "categorized" in TABS

    # categorized numbers that left the site and came back
    back = []
    if scanned_cat:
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
        if current:
            msg = f"✅ Alfa monitor started. Baseline saved: {len(current)} numbers."
            notify(msg)
    else:
        if new:
            lines = [f"{n} ({current[n]})" for n in new]
            send_long(f"🆕 {len(new)} new Alfa number(s):", lines, BASE)
        back = [n for n in back if n not in new]
        if back:
            lines = [f"{n} ({current[n]})" for n in sorted(back)]
            head = f"🔁 {len(back)} categorized number(s) back on Alfa:"
            send_long(head, lines, BASE)

    # numbers you want: alert every time they appear (again)
    if current:
        here = {n for n in WATCH if n in current}
        for n in sorted(here - set(watch_prev)):
            head = "⭐ Your wanted Alfa number is available:"
            notify(f"{head}\n{n} ({current[n]})\n{BASE}")
        for n in list(watch_prev):
            tab = watch_prev[n]
            if tab in TABS and n not in current:
                del watch_prev[n]
        for n in here:
            watch_prev[n] = "categorized" if is_cat(current[n]) else "regular"

    if current:
        save_state(own_seen() | set(current), cat, watch_prev)
    else:
        print("WARNING: no numbers found; see debug files", file=sys.stderr)


if __name__ == "__main__":
    main()
