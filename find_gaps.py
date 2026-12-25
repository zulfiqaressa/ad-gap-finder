#!/usr/bin/env python3
"""Find companies set up for paid ads that have a gap an ads agency could raise.

python3 find_gaps.py domains.txt results.csv
python3 find_gaps.py leads.csv results.csv --column domain
python3 find_gaps.py domains.txt new.csv --compare results.csv
python3 find_gaps.py domains.txt results.csv --chrome
"""
import argparse
import concurrent.futures as cf
import csv
import sys
from urllib.parse import quote

import agency_rules as rules
import chrome_check
from scanner import FOUND, MISSING, PAUSED, PLATFORMS, brand, clean_domain, scan

COLUMNS = ["domain", "result", "strength", "gap", "what_we_saw", "why_it_matters", "proof", "also_noticed",
           "business_type", "business_type_proof", *PLATFORMS, "when_tags_fire", "changes", "check_google_spend", "check_meta_spend", "notes"]


def names(keys):
    n = [PLATFORMS[k] for k in keys]
    return n[0] if len(n) == 1 else ", ".join(n[:-1]) + " and " + n[-1] if n else ""


def gaps(s):
    """Every gap as (name, what we saw, why it matters, proof, strength)."""
    tags, out = s["tags"], []
    have = [p for p in PLATFORMS if tags[p] == FOUND]
    off = [p for p in PLATFORMS if tags[p] == PAUSED]
    if off:
        out.append((f"Paused {names(off)} tag", f"{names(off)} tag switched off in Tag Manager."
                    + (f" Live tags for {names(have)}." if have else ""), rules.PAUSED_WHY,
                    "; ".join(f"paused {PLATFORMS[p]} tag in {s['paused'][p]}" for p in off), "strong"))
    for rule in rules.RULES:
        if rule["business"] not in ("any", s["business_type"]):
            continue
        seen = [p for p in rule["has"] if tags[p] == FOUND]
        if not seen or any(tags[p] != MISSING for p in rule["missing"]):
            continue
        proof = "; ".join(s["ids"][p][0] for p in seen)
        out.append((rule["name"], f"Tags for {names(have)}. No {names(rule['missing'])} tag.", rule["why"],
                    f"{proof}. No {names(rule['missing'])} tag in {', '.join(s['containers'])} or the homepage", rule["strength"]))
    accounts = s["google_accounts"]
    if len(accounts) >= rules.MANY_GOOGLE_ACCOUNTS:
        out.append(("Several Google Ads accounts", f"{len(accounts)} Google Ads accounts tagged on one site.",
                    rules.MANY_GOOGLE_WHY, ", ".join(accounts[:6]), "medium"))
    out.sort(key=lambda g: ("strong", "medium", "weak").index(g[4]))
    return out


def also(s, found):
    out = [g[0] for g in found[1:]]
    if s["paused_unnamed"]:
        out.append(f"{s['paused_unnamed']} paused custom tags we can't name")
    if s["old_analytics"]:
        out.append(f"{rules.OLD_ANALYTICS_NOTE} ({s['old_analytics']})")
    return "; ".join(out)


def compare(old, tags):
    """Only report a change when both scans were sure."""
    out = []
    for p, label in PLATFORMS.items():
        pair = (old.get(p), tags[p])
        if pair == (MISSING, FOUND):
            out.append("added " + label)
        elif pair == (FOUND, MISSING):
            out.append("removed " + label)
        elif pair == (FOUND, PAUSED):
            out.append("paused " + label)
        elif pair == (PAUSED, FOUND):
            out.append("restarted " + label)
    return "; ".join(out)


def to_row(s, old=None):
    found = gaps(s)
    have = any(v == FOUND for v in s["tags"].values())
    if s["status"] != "ok":
        result = "couldn't check"
    elif found:
        result = "gap"
    elif have:
        result = "ads tags, no gap"
    else:
        result = "no ad tags" if MISSING in s["tags"].values() else "couldn't check"
    top = found[0] if found else ("", "", "", "", "")
    if not found and have:
        first = [p for p in PLATFORMS if s["tags"][p] == FOUND]
        top = ("", f"Tags for {names(first)}.", "", "; ".join(s["ids"][p][0] for p in first), "")
    return {"domain": s["domain"], "result": result, "strength": top[4], "gap": top[0], "what_we_saw": top[1],
            "why_it_matters": top[2], "proof": top[3], "also_noticed": also(s, found),
            "business_type": s["business_type"] or "unknown", "business_type_proof": s["business_proof"],
            **s["tags"], "when_tags_fire": "; ".join(f"{PLATFORMS[p]}: {s['when'][p]}" for p in PLATFORMS if s["tags"][p] == FOUND and p in s["when"]),
            "check_google_spend": "https://adstransparency.google.com/?region=anywhere&domain=" + s["domain"],
            "check_meta_spend": "https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&search_type=keyword_unordered&q=" + quote(brand(s["domain"])),
            "changes": compare(old, s["tags"]) if old else "", "notes": "; ".join(s["notes"])}


def read_domains(path, column):
    with open(path, newline="", encoding="utf-8-sig") as f:
        if path.lower().endswith(".csv"):
            reader = csv.DictReader(f)
            if column not in (reader.fieldnames or []):
                sys.exit(f"No column called '{column}' in {path}. Use --column with one of: {', '.join(reader.fieldnames or [])}")
            raw = [row[column] for row in reader]
        else:
            raw = [line.split("#")[0] for line in f]
    raw = [x for x in raw if x and x.strip()]
    good = list(dict.fromkeys(d for d in map(clean_domain, raw) if d))
    bad = [x.strip() for x in raw if not clean_domain(x)]
    if bad:
        print("Skipped, not a domain:", ", ".join(bad[:10]), file=sys.stderr)
    return good


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("input"); a.add_argument("output")
    a.add_argument("--column", default="domain", help="domain column, if the input is a CSV")
    a.add_argument("--compare", metavar="OLD_CSV", help="earlier results, to show which tags were added or removed")
    a.add_argument("--workers", type=int, default=4, help="sites scanned at once (default 4)")
    a.add_argument("--chrome", action="store_true",
                   help="open sites with \"couldn't check\" answers in Google Chrome for a second look (about 15 seconds each)")
    args = a.parse_args()
    chrome = chrome_check.find_chrome() if args.chrome else ""
    if args.chrome and not chrome:
        sys.exit("--chrome needs Google Chrome. If it is installed somewhere unusual, set CHROME to its full path.")
    domains = read_domains(args.input, args.column)
    old = {}
    if args.compare:
        with open(args.compare, newline="", encoding="utf-8") as f:
            old = {r["domain"]: r for r in csv.DictReader(f)}
    rows = []
    workers = max(1, min(args.workers, 8))
    with cf.ThreadPoolExecutor(workers) as pool, cf.ThreadPoolExecutor(min(workers, 4)) as browsers:
        results = pool.map(scan, domains)
        if chrome:
            results = browsers.map(lambda s: chrome_check.recheck(s, chrome), results)
        for s in results:
            row = to_row(s, old.get(s["domain"]))
            rows.append(row)
            print(f"{row['domain']:28} {row['result']:18} {row['gap'] or row['notes']}", flush=True)
    order = {"gap": 0, "ads tags, no gap": 1, "no ad tags": 2, "couldn't check": 3}
    rows.sort(key=lambda r: (order[r["result"]], ["strong", "medium", "weak", ""].index(r["strength"])))
    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLUMNS); w.writeheader(); w.writerows(rows)
    print(f"\n{sum(r['result'] == 'gap' for r in rows)} of {len(rows)} have a gap. Saved to {args.output}")


if __name__ == "__main__":
    main()
