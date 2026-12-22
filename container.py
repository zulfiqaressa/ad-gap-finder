"""Reads a public Google Tag Manager container tag by tag.

Searching the file as plain text is not enough: it can't tell a live tag from a
paused one, or an every-page tag from one that fires on a single thank-you page.
"""
import json
import re

BUILT_IN = {"awct": "google_ads", "sp": "google_ads", "flc": "google_ads", "fls": "google_ads",
            "bzi": "linkedin", "baut": "microsoft_ads", "pntr": "pinterest", "twitter_website_tag": "x"}
PAGE_EVENTS = {"gtm.js", "gtm.dom", "gtm.load", "gtm.init", "gtm.init_consent"}
EVERY, SOME = "every page", "on certain triggers only"


def load(text):
    """The container's settings, or None if the file isn't in the expected shape."""
    start = text.find("var data")
    try:
        data, _ = json.JSONDecoder().raw_decode(text, text.index("{", start))
        data["resource"]["tags"], data["resource"]["rules"]
        return data
    except (ValueError, KeyError, TypeError):
        return None


def read(data, find_ids, hosts):
    """Return (live tags, paused platforms, paused tags we can't name, text of live tags).

    A live tag is {"platform", "ids", "when", "consent"}.
    """
    res = data["resource"]
    macros, preds = res.get("macros", []), res.get("predicates", [])
    code = {}
    for r in data.get("runtime") or []:
        code[r[1]] = json.dumps(r)
    for name, perms in (data.get("permissions") or {}).items():
        code[name] = code.get(name, "") + json.dumps(perms)

    def expand(value, depth=0):
        """A tag's settings as text, with any variables it uses filled in."""
        text = json.dumps(value)
        if depth < 3:
            for n in set(re.findall(r'\["macro", (\d+)\]', text)):
                if int(n) < len(macros):
                    text += expand(macros[int(n)], depth + 1)
        return text

    def is_page_view(n):
        p = preds[n]
        arg = p.get("arg0")
        on_event = (isinstance(arg, list) and arg[:1] == ["macro"] and arg[1] < len(macros)
                    and macros[arg[1]].get("function") == "__e")
        value = p.get("arg1")
        return on_event and isinstance(value, str) and (value in PAGE_EVENTS or value == ".*")

    every, triggered = set(), set()
    for rule in res["rules"]:
        parts = {}
        for c in rule:
            parts.setdefault(c[0], []).extend(c[1:])
        triggered.update(parts.get("add", []))
        if parts.get("if") and all(is_page_view(n) for n in parts["if"]) and not parts.get("unless"):
            every.update(parts.get("add", []))
    chained = set()
    for t in res["tags"]:
        for key in ("setup_tags", "teardown_tags"):
            chained.update(x[1] for x in t.get(key, [])[1:] if isinstance(x, list))

    live, paused, unnamed, live_text = [], set(), 0, ""
    for n, t in enumerate(res["tags"]):
        fn = str(t.get("function", ""))
        if fn == "__paused":
            kind = str(t.get("vtp_originalTagType", ""))
            if kind in BUILT_IN:
                paused.add(BUILT_IN[kind])
            elif kind == "html" or kind.startswith("cvt_"):
                unnamed += 1
            continue
        if n not in triggered and n not in chained:
            continue                                   # nothing can fire it
        text = expand(t)
        if fn != "__googtag":
            text += code.get(fn, "")                   # what a template or built-in tag loads
        live_text += text + "\n"
        ids = find_ids(text)
        settings = {k: json.dumps(v) for k, v in t.items() if k.startswith("vtp_")}
        def number(key, low, high):
            v = settings.get(key, "")
            v = expand(t[key]) if "macro" in v else v
            m = re.search(r"(?<!\d)\d{%d,%d}(?!\d)" % (low, high), v)
            return m.group(0) if m else ""
        platforms = {p for p, found in ids.items() if found}
        platforms |= {p for p, rx in hosts.items() if p != "google_ads" and re.search(rx, text)}
        platform = BUILT_IN.get(fn[2:])
        if platform:
            platforms.add(platform)
        if fn in ("__awct", "__sp"):
            num = number("vtp_conversionId", 8, 12)
            if num:
                ids["google_ads"].append("AW-" + num)
        elif fn in ("__flc", "__fls"):
            num = number("vtp_advertiserId", 6, 10)
            if num:
                ids["google_ads"].append("DC-" + num)
        elif fn == "__bzi":
            ids["linkedin"] += [x for x in [number("vtp_id", 4, 10)] if x]
        elif fn == "__baut":
            ids["microsoft_ads"] += [x for x in [number("vtp_tagId", 6, 10)] if x]
        elif fn.startswith("__cvt_") and "meta" in platforms and not ids["meta"]:
            ids["meta"] += [x for k in settings if "pixel" in k.lower() for x in [number(k, 12, 17)] if x]
        consent = bool(t.get("consent"))
        for p in platforms:
            live.append({"platform": p, "ids": list(dict.fromkeys(ids[p])),
                         "when": EVERY if n in every else SOME, "consent": consent})
    return live, paused, unnamed, live_text
