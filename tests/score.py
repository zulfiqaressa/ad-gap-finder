"""Compare scanner results with what real Chrome requested. python3 tests/score.py results.csv truth.json"""
import csv, json, re, sys
sys.path.insert(0, __file__.rsplit("/", 2)[0])
from scanner import PLATFORMS

FIRED = {
    "google_ads": r"googletagmanager\.com/gtag/(?:js|destination)\?[^\s]*id=(?:AW|DC)-|googleadservices\.com/pagead/conversion|viewthroughconversion|fls\.doubleclick\.net",
    "meta": r"connect\.facebook\.net/.*(?:fbevents|signals)|facebook\.com/tr", "linkedin": r"snap\.licdn\.com|px\.ads\.linkedin",
    "tiktok": r"analytics\.tiktok\.com", "microsoft_ads": r"bat\.bing\.(?:com|net)",
    "reddit": r"redditstatic\.com/ads|alb\.reddit", "x": r"static\.ads-twitter|ads-api\.twitter|t\.co/\d+/i/adsct",
    "pinterest": r"s\.pinimg\.com/ct|ct\.pinterest\.com",
}
truth = json.load(open(sys.argv[2])); n = {}
for r in csv.DictReader(open(sys.argv[1])):
    urls = "\n".join(truth.get(r["domain"], [])); line = []
    for p in PLATFORMS:
        fired = bool(re.search(FIRED[p], urls)); k = (r[p], "fired" if fired else "silent"); n[k] = n.get(k, 0) + 1
        if k == ("not found", "fired"): line.append("WRONG NO " + p)
        if k == ("found", "silent"): line.append("not seen firing " + p)
        if k == ("couldn't check", "fired"): line.append("unsure, does fire " + p)
    print(r["domain"], len(truth.get(r["domain"], [])), "urls |", "; ".join(line), "|", r["notes"])
for k, v in sorted(n.items()): print(v, *k)
