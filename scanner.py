"""Reads a site's ad tags without a browser.

Each platform gets one of four answers:
  found           we saw the tag, with proof
  paused          the tag is in their Google Tag Manager setup but switched off
  not found       we read their Google Tag Manager setup and there is no live tag
  couldn't check  something was blocked, hidden or not readable
"""
import concurrent.futures as cf
import json
import re
import subprocess
import time
from html import unescape
from urllib.parse import urljoin, urlparse

import container

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
FOUND, PAUSED, MISSING, UNKNOWN = "found", "paused", "not found", "couldn't check"
SITE_BUDGET = 40      # seconds spent on one site before we stop fetching
MAX_SCRIPTS = 60
MAX_CONTAINERS = 10

PLATFORMS = {
    "google_ads": "Google Ads", "meta": "Meta", "linkedin": "LinkedIn", "tiktok": "TikTok",
    "microsoft_ads": "Microsoft Ads", "reddit": "Reddit", "x": "X", "pinterest": "Pinterest",
}

Q = r"""\\*["'](?:\\x22|\\x27)?"""   # a quote, however many times it has been escaped
# An ID in one of these shapes is good proof wherever it turns up.
IDS = {
    "google_ads": [r"\b(AW-\d{8,12})\b", r"\b(DC-\d{6,10})\b"],
    "meta": [r"fbq\(\s*" + Q + r"init" + Q + r"\s*,\s*" + Q + r"(\d{12,17})",
             r"pixel_id\\*\":\\*\"(\d{12,17})\\*\",\\*\"pixel_type\\*\":\\*\"facebook_pixel"],
    "linkedin": [r"_linkedin_partner_id\s*=\s*" + Q + r"(\d{4,10})"],
    "tiktok": [r"ttq\.load\(\s*" + Q + r"([A-Z0-9]{18,22})"],
    "microsoft_ads": [r"\bti\s*:\s*" + Q + r"(\d{6,10})" + Q + r"[^{}]{0,80}(?:enableAutoSpa|q\s*:|\})"],
    "reddit": [r"rdt\(\s*" + Q + r"init" + Q + r"\s*,\s*" + Q + r"((?:t2|a2)_\w+)"],
    "x": [r"twq\(\s*" + Q + r"(?:init|config)" + Q + r"\s*,\s*" + Q + r"(\w{4,8})"],
    "pinterest": [r"pintrk\(\s*" + Q + r"load" + Q + r"\s*,\s*" + Q + r"(\d{12,14})"],
}
# Script addresses. Trusted in the page and in a tag container, but not in other
# scripts: cookie banners ship lists of these addresses for sites that don't use them.
HOSTS = {
    "google_ads": r"googleadservices\.com/pagead|googleads\.g\.doubleclick\.net/pagead/viewthrough|fls\.doubleclick\.net",
    "meta": r"connect\.facebook\.net/[\w/]*fbevents\.js|connect\.facebook\.net/signals|facebook\.com/tr\b",
    "linkedin": r"snap\.licdn\.com|px\.ads\.linkedin\.com",
    "tiktok": r"analytics\.tiktok\.com",
    "microsoft_ads": r"bat\.bing\.(?:com|net)",
    "reddit": r"redditstatic\.com/ads|alb\.reddit\.com",
    "x": r"static\.ads-twitter\.com",
    "pinterest": r"s\.pinimg\.com/ct|ct\.pinterest\.com",
}
# Things that can load more tags where we cannot see them.
HIDDEN = {
    # Stores load tags through apps, custom pixels and headless setups we can't fully see.
    "Shopify": r"cdn\.shopify\.com/s/files|Shopify\.theme|webPixelsConfigList",
    "Segment": r"cdn\.segment\.com|api\.segment\.io|next-integrations/",
    "Tealium": r"tags\.tiqcdn\.com",
    "Adobe tags": r"assets\.adobedtm\.com",
    "Ensighten": r"nexus\.ensighten\.com",
    "a second tag manager": r"cloudfront\.net/tag-manager/",
    "RudderStack": r"rudderlabs\.com|rudderstack\.com/(?:v1|sourceConfig)",
    "mParticle": r"jssdks?(?:cdns)?\.mparticle\.com",
    "Elevar": r"getelevar\.com",
    "HubSpot ads pixel": r"js\.hsadspixel\.net",
}
BLOCKED = (r"<title>\s*(?:client challenge|just a moment|attention required|access denied|"
           r"access to this page|pardon our interruption|robot|are you a robot|security check)"
           r"|_Incapsula_Resource|cf-challenge|px-captcha")

PARKED = r"domain (?:name )?(?:is|may be) for sale|buy this domain|this domain is parked|sedoparking|parkingcrew"
# App stores, social pages and site hosts: the tags there belong to someone else.
SHARED = {"google.com", "apple.com", "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com",
          "youtube.com", "tiktok.com", "github.com", "medium.com", "notion.site", "linktr.ee", "ycombinator.com",
          "producthunt.com", "crunchbase.com", "carrd.co", "wixsite.com", "wordpress.com", "blogspot.com",
          "myshopify.com", "vercel.app", "netlify.app", "webflow.io", "github.io", "herokuapp.com", "substack.com"}

BUSINESS = [
    ("ecommerce", r"cdn\.shopify\.com/s/files|Shopify\.theme", "Shopify store code"),
    ("ecommerce", r"/wp-content/plugins/woocommerce/", "WooCommerce code"),
    ("ecommerce", r">\s*add to (?:cart|bag|basket)\s*<", "'Add to cart' button"),
    ("b2b", r">\s*(?:book|request|get|schedule|see) a (?:live |free |personali[sz]ed )?demo\b", "demo button on the homepage"),
    ("b2b", r">\s*(?:talk to|contact) (?:our )?sales\b", "'contact sales' button on the homepage"),
]


def clean_domain(value):
    v = (value or "").strip().lower()
    v = re.sub(r"^https?://", "", v).split("/")[0].split("?")[0].split(":")[0]
    v = v[4:] if v.startswith("www.") else v
    return v if re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z0-9-]{2,}", v) and not v.startswith("-") else ""


def brand(host):
    """example.co.uk and www.example.com both give 'example'."""
    parts = host.split(".")
    cut = 3 if len(parts) > 2 and parts[-2] in ("co", "com", "org", "net") else 2
    return parts[-cut] if len(parts) >= cut else host


def is_shared(domain):
    """True for play.google.com or name.webflow.io, but not for google.com itself."""
    return any(domain.endswith("." + s) for s in SHARED)


def page_code(page):
    """Only the parts of a page that run, so a code sample or a commented-out pixel isn't counted."""
    page = re.sub(r"<!--(?!\[if).*?-->", "", page, flags=re.S)
    parts = re.findall(r"<script\b[^>]*>.*?</script>|<noscript\b[^>]*>.*?</noscript>|<(?:img|iframe)\b[^>]*>", page, re.S | re.I)
    text = "\n".join(parts)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S) if len(text) < 3_000_000 else text
    return re.sub(r"(?m)^\s*//(?!\s*<!\[CDATA).*$", "", text)


def fetch(url, seconds=8):
    """Return (body, status code, final address). Never raises."""
    if not re.match(r"https?://", url):
        return "", 0, url
    try:
        out = subprocess.run(
            ["curl", "-sL", "--compressed", "--globoff", "--proto", "=http,https", "--max-redirs", "6",
             "--max-filesize", "8000000", "-m", str(seconds), "-A", UA,
             "-H", "Accept-Language: en-US,en;q=0.9", "-w", "\n%{http_code} %{url_effective}", "--", url],
            capture_output=True, timeout=seconds + 3).stdout.decode("utf-8", "ignore")
    except (subprocess.TimeoutExpired, OSError):
        return "", 0, url
    body, _, tail = out.rpartition("\n")
    code, _, final = tail.partition(" ")
    return body, int(code) if code.isdigit() else 0, final or url


def find_ids(text):
    return {p: list(dict.fromkeys(m for rx in rxs for m in re.findall(rx, text))) for p, rxs in IDS.items()}


def scan(domain, get=fetch):
    """Scan one site. An odd site must never stop the rest of the list."""
    try:
        return _scan(domain, get)
    except Exception as e:
        return {"domain": domain, "status": "error", "tags": dict.fromkeys(PLATFORMS, UNKNOWN), "ids": {}, "when": {},
                "notes": [f"scan error: {type(e).__name__}"], "containers": [], "google_accounts": [], "paused": {},
                "paused_unnamed": 0, "old_analytics": "", "business_type": "", "business_proof": ""}


def _scan(domain, get):
    start = time.time()
    left = lambda: SITE_BUDGET - (time.time() - start)
    r = {"domain": domain, "status": "ok", "paused": {}, "notes": [], "containers": [], "tags": {}, "ids": {},
         "google_accounts": [], "when": {}, "paused_unnamed": 0, "old_analytics": "", "business_type": "", "business_proof": ""}
    paused = {}
    proof = {p: [] for p in PLATFORMS}
    ids = {p: [] for p in PLATFORMS}

    def finish(default, why=""):
        for p in PLATFORMS:
            r["tags"][p] = FOUND if proof[p] else PAUSED if p in paused and default == MISSING else default
            r["ids"][p] = proof[p][:3]
        if why:
            r["notes"].insert(0, why)
        r["google_accounts"] = [i for i in ids["google_ads"] if i.startswith("AW-")]
        r["seconds"] = round(time.time() - start, 1)
        return r

    def add(platform, what, where):
        line = f"{what} in {where}"
        if line not in proof[platform]:
            proof[platform].append(line)

    if is_shared(domain):
        r["status"] = "not a company site"
        return finish(UNKNOWN, "shared site, so its tags aren't theirs")
    for address in ("https://" + domain, "https://www." + domain, "http://" + domain):
        page, code, final = get(address, 12)
        if page:
            break
    if not page:
        r["status"] = "unreachable"
        return finish(UNKNOWN, "site did not respond")
    if code >= 400 or re.search(BLOCKED, page[:20000], re.I):
        r["status"] = "blocked"
        return finish(UNKNOWN, "site blocked the scan")

    host = (urlparse(final).hostname or "").removeprefix("www.")
    if host and host != domain and not host.endswith("." + domain):
        if is_shared(host) or brand(host) != brand(domain):
            r["status"] = "redirects"
            return finish(UNKNOWN, f"redirects to {host}, which may be a different company")
        r["notes"].append(f"redirects to {host}")
    if len(page) < 60000 and re.search(PARKED, page, re.I):
        r["status"] = "parked"
        return finish(UNKNOWN, "domain looks parked or for sale")
    for kind, rx, why in BUSINESS:
        if re.search(rx, page, re.I):
            r["business_type"], r["business_proof"] = kind, why
            break

    body = page_code(page)

    srcs = [urljoin(final, unescape(s)) for s in re.findall(r"<script[^>]+?src=[\"']([^\"']+)", body, re.I)]
    srcs = [s for s in dict.fromkeys(srcs) if s.startswith("http") and "googletagmanager.com" not in s]
    scripts, failed = "", 0

    def get_script(url):
        for _ in range(2):                # one retry: a slow script should not cost us the answer
            text, c, _final = get(url, 8) if left() > 10 else ("", -1, url)
            if c not in (0, 429, 502, 503):
                break
        return text, c

    if len(srcs) > MAX_SCRIPTS:
        failed += len(srcs) - MAX_SCRIPTS
    with cf.ThreadPoolExecutor(8) as pool:
        for text, c in pool.map(get_script, srcs[:MAX_SCRIPTS]):
            if text and c == 200:
                scripts += "\n" + text
            else:
                failed += 1

    for where, text in (("the page", body), ("the site's scripts", scripts)):
        for p, found in find_ids(text).items():
            for i in found:
                ids[p].append(i)
                add(p, i, where)
                r["when"][p] = "in the site's own code"
    for p, rx in HOSTS.items():
        m = re.search(rx, body)
        if m and not proof[p]:
            add(p, m.group(0), "the page")
            r["when"][p] = "in the site's own code"

    # Read every tag container we can find, including ones named only in scripts.
    wanted = list(dict.fromkeys(re.findall(r"\bGTM-[A-Z0-9]{5,8}\b", body + scripts)))
    loose = set()
    unread, container_text = wanted[MAX_CONTAINERS:], ""   # any we skip count as unread
    for gtm in wanted[:MAX_CONTAINERS]:
        text, c, _ = get("https://www.googletagmanager.com/gtm.js?id=" + gtm, 10) if left() > 2 else ("", 0, "")
        if c == 404:
            continue                      # a leftover or example ID, not a live container
        if c != 200 or len(text) < 5000:
            unread.append(gtm)
            continue
        data = container.load(text)
        if not data:
            unread.append(gtm)
            continue
        r["containers"].append(gtm)
        live, off, unnamed, live_text = container.read(data, find_ids, HOSTS)
        container_text += live_text
        r["paused_unnamed"] += unnamed
        for p in off:
            paused.setdefault(p, gtm)
        for tag in live:
            p = tag["platform"]
            for i in tag["ids"] or [PLATFORMS[p] + " tag"]:
                ids[p].append(i)
                add(p, i, gtm)
            when = tag["when"] + (", after consent" if tag["consent"] else "")
            if p not in r["when"] or (when.startswith(container.EVERY) and r["when"][p].startswith(container.SOME)):
                r["when"][p] = when
        settings = json.dumps(data)       # not the whole file: Google's own code names facebook.com/tr
        for p, rx in HOSTS.items():       # named in the setup, but no live tag we can tie it to
            if p != "google_ads" and not any(t["platform"] == p for t in live) and re.search(rx, settings):
                loose.add(p)

    # A Google tag can have ad accounts linked to it on Google's side.
    everything = body + scripts + container_text
    for g in list(dict.fromkeys(re.findall(r"\b(G-[A-Z0-9]{8,12}|GT-[A-Z0-9]{6,12})\b", body + container_text)))[:4]:
        text, c, _ = get("https://www.googletagmanager.com/gtag/js?id=" + g, 8) if left() > 2 else ("", 0, "")
        for i in find_ids(text)["google_ads"] if c == 200 else []:
            ids["google_ads"].append(i)
            add("google_ads", i, "Google tag " + g)

    ids["google_ads"] = list(dict.fromkeys(ids["google_ads"]))
    r["paused"] = {p: g for p, g in paused.items() if not proof[p]}
    m = re.search(r"\bUA-\d{5,10}-\d{1,3}\b", body + container_text)
    r["old_analytics"] = m.group(0) if m else ""

    hidden = [name for name, rx in HIDDEN.items() if re.search(rx, everything)]
    if re.search(r'"function": "__zone"', container_text):
        hidden.append("linked GTM container")
    if unread:
        return finish(UNKNOWN, "could not read " + ", ".join(unread))
    if hidden:
        return finish(UNKNOWN, "other tags may load through " + ", ".join(hidden))
    if not r["containers"]:
        return finish(UNKNOWN, "no tag container to read, so we can't rule anything out")
    if failed > max(3, len(srcs) // 4):
        return finish(UNKNOWN, f"{failed} of the site's scripts could not be read")
    finish(MISSING)
    for p in loose:
        if r["tags"][p] == MISSING:
            r["tags"][p] = UNKNOWN
            r["notes"].append(PLATFORMS[p] + " code is in the container but no live tag clearly uses it")
    return r
