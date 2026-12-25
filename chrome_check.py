"""Optional second look, in real Chrome, at sites where some answers are "couldn't check".

It can only turn "couldn't check" into "found". A tag that stays silent in one
visit may be waiting for consent or for another page, so silence proves nothing.
Sites that blocked the scan are left alone: we don't try to get round a block.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
from urllib.parse import unquote, urlparse

from scanner import BLOCKED, FOUND, PLATFORMS, UNKNOWN, brand

PLACES = [os.environ.get("CHROME", ""), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
WAIT = 13             # seconds each page gets to load its tags
WHEN = "fired when we opened the homepage in Chrome"

# Requests that mean the tag really ran.
FIRED = {
    "google_ads": r"googletagmanager\.com/gtag/(?:js|destination)\?[^\s]*id=(?:AW|DC)-|googleadservices\.com/pagead/conversion|viewthroughconversion|fls\.doubleclick\.net",
    "meta": r"connect\.facebook\.net/.*(?:fbevents|signals)|facebook\.com/tr\b",
    "linkedin": r"snap\.licdn\.com|px\.ads\.linkedin\.com",
    "tiktok": r"analytics\.tiktok\.com",
    "microsoft_ads": r"bat\.bing\.(?:com|net)",
    "reddit": r"redditstatic\.com/ads|alb\.reddit\.com",
    "x": r"static\.ads-twitter\.com|ads-api\.twitter\.com|//t\.co/\d+/i/adsct",
    "pinterest": r"s\.pinimg\.com/ct|ct\.pinterest\.com",
}
# The account ID inside those requests.
ID = {
    "google_ads": r"[?&]id=((?:AW|DC)-\d+)|(?:viewthroughconversion|pagead/conversion)/(\d{8,12})",
    "meta": r"facebook\.com/tr/?\?(?:[^\s]*&)?id=(\d{12,17})|signals/config/(\d{12,17})",
    "linkedin": r"px\.ads\.linkedin\.com[^\s]*[?&]pid=(\d{4,10})",
    "tiktok": r"analytics\.tiktok\.com[^\s]*[?&]sdkid=([A-Z0-9]{18,22})",
    "microsoft_ads": r"bat\.bing\.(?:com|net)[^\s]*[?&]ti=(\d{6,10})",
    "reddit": r"alb\.reddit\.com[^\s]*[?&]id=((?:t2|a2)_\w+)",
    "x": r"[?&]txn_id=(\w{4,8})",
    "pinterest": r"ct\.pinterest\.com[^\s]*[?&]tid=(\d{12,14})",
}


def find_chrome():
    return next((p for c in PLACES if c for p in [shutil.which(c)] if p), "")


def visit(chrome, domain):
    """Return (every address the page requested, final page address, page title)."""
    tmp = tempfile.mkdtemp(prefix="adgap-")
    log, profile = os.path.join(tmp, "net.json"), os.path.join(tmp, "profile")
    final = title = ""
    p = None
    try:
        p = subprocess.Popen([chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--mute-audio",
                              "--user-data-dir=" + profile, "--log-net-log=" + log,
                              "--remote-debugging-port=0", "https://" + domain],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(WAIT)
        try:                              # ask Chrome where the page ended up
            with open(os.path.join(profile, "DevToolsActivePort")) as f:
                port = int(f.readline())
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as r:
                page = next(t for t in json.load(r) if t.get("type") == "page")
            final, title = page["url"], page["title"]
        except (OSError, ValueError, KeyError, StopIteration):
            pass
        p.terminate()                     # Chrome finishes the log as it closes
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            pass
        text = ""
        if os.path.exists(log):
            with open(log, errors="ignore") as f:
                text = f.read()
        return sorted(set(re.findall(r'"url":"(https?://[^"]+)"', text))), final, title
    finally:
        if p and p.poll() is None:
            p.kill()
            p.wait()
        shutil.rmtree(tmp, ignore_errors=True)


def wants_check(s):
    return s["status"] == "ok" and UNKNOWN in s["tags"].values()


def recheck(s, chrome, visit=visit):
    """Fill in "couldn't check" answers that Chrome can settle. Changes and returns s."""
    if not wants_check(s):
        return s
    try:
        urls, final, title = visit(chrome, s["domain"])
    except OSError as e:
        s["notes"].append(f"Chrome check failed: {type(e).__name__}")
        return s
    host = (urlparse(final).hostname or "").removeprefix("www.")
    if not host or not urls:
        s["notes"].append("Chrome check failed: the page did not load")
        return s
    if brand(host) != brand(s["domain"]):
        s["notes"].append(f"Chrome check skipped: it ended up on {host}")
        return s
    if re.search(BLOCKED, f"<title>{title}", re.I):
        s["notes"].append("Chrome check skipped: the site blocked it")
        return s
    text = "\n".join(urls)
    new = []
    for p, rx in FIRED.items():
        if s["tags"][p] != UNKNOWN or not re.search(rx, text):
            continue
        ids = ["".join(m) if isinstance(m, tuple) else m for m in re.findall(ID[p], unquote(text))]
        ids = list(dict.fromkeys("AW-" + i if p == "google_ads" and i.isdigit() else i for i in ids))
        s["tags"][p], s["when"][p] = FOUND, WHEN
        s["ids"][p] = [f"{i} seen firing in Chrome" for i in ids[:3] or [PLATFORMS[p] + " tag"]]
        if p == "google_ads":
            s["google_accounts"] = [i for i in ids if i.startswith("AW-")]
        new.append(PLATFORMS[p])
    s["notes"].append("Chrome also saw " + ", ".join(new) if new else "Chrome saw nothing more")
    return s
