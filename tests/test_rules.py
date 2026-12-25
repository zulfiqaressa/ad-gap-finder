"""Offline checks. python3 tests/test_rules.py"""
import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from chrome_check import recheck
from find_gaps import compare, gaps, to_row
from scanner import FOUND, MISSING, PAUSED, UNKNOWN, clean_domain, scan

PAD = " " * 6000
AWCT = {"function": "__awct", "vtp_conversionId": "123456789"}
def html(code, **k): return {"function": "__html", "vtp_html": code, **k}
def box(*tags, rules=None, macros=(), runtime=(), loose=""):
    """A container file in the same layout Google serves."""
    res = {"macros": [{"function": "__e"}, *macros], "tags": list(tags),
           "predicates": [{"function": "_eq", "arg0": ["macro", 0], "arg1": "gtm.js"},
                          {"function": "_eq", "arg0": ["macro", 0], "arg1": "purchase"}],
           "rules": rules if rules is not None else [[["if", 0], ["add", *range(len(tags))]]]}
    return "// Copyright\n(function(){\nvar data = " + json.dumps({"resource": res, "runtime": list(runtime)}) + ";\n" + loose + "})()"
def site(page, files=None, code=200, final=None):
    files = files or {}
    def get(url, seconds=8):
        if url == "https://shop.com":
            return page, code, final or url
        for k, v in files.items():
            if k in url:
                return v + PAD, 200, url
        return "", 404, url
    return scan("shop.com", get)
def with_box(*tags, page="", **k): return site(GTM + page, {"GTM-ABC1234": box(*tags, **k)})

GTM = '<script>(function(){})("GTM-ABC1234")</script>'
class T(unittest.TestCase):
    def test_reads_container(self):
        s = site(GTM, {"GTM-ABC1234": box(AWCT)})
        self.assertEqual((s["tags"]["google_ads"], s["tags"]["linkedin"]), (FOUND, MISSING))
        self.assertIn("AW-123456789 in GTM-ABC1234", s["ids"]["google_ads"])
    def test_container_named_only_in_a_script(self):
        s = site('<script src="/a.js"></script>', {"/a.js": 'id:"GTM-ABC1234"', "gtm.js?id=GTM-ABC1234": box(html("https://snap.licdn.com/x.js"))})
        self.assertEqual(s["tags"]["linkedin"], FOUND)
    def test_blocked_is_never_not_found(self):
        for s in (site("<title>Client Challenge</title>"), site(GTM, code=403), site("")):
            self.assertEqual(set(s["tags"].values()), {UNKNOWN})
            self.assertEqual(to_row(s)["result"], "couldn't check")
    def test_hidden_loader_blocks_not_found(self):
        for extra in ('cloudfront.net/tag-manager/x.js', 'cdn.shopify.com/s/files/1/a.jpg', 'cdn.segment.com/analytics.js', '"/next-integrations/actions/"'):
            s = site(GTM + f"<script>{extra}</script>", {"GTM-ABC1234": box(AWCT)})
            self.assertEqual(s["tags"]["meta"], UNKNOWN, extra)
            self.assertEqual(gaps(s), [])
    def test_too_many_containers_blocks_not_found(self):
        ids = [f"GTM-ABC12{i:02}" for i in range(12)]
        s = site(" ".join(ids), {i: box() for i in ids})
        self.assertEqual(s["tags"]["meta"], UNKNOWN)
    def test_no_container_is_unknown(self):
        self.assertEqual(site("<p>hi</p>")["tags"]["meta"], UNKNOWN)
    def test_preload_hint_is_not_a_tag(self):
        s = site('<link rel="preconnect" href="https://snap.licdn.com">' + GTM, {"GTM-ABC1234": box()})
        self.assertEqual(s["tags"]["linkedin"], MISSING)
    def test_cookie_banner_list_is_not_a_tag(self):
        s = site('<script src="/c.js"></script>' + GTM, {"/c.js": 'block=["bat.bing.com"]', "GTM-ABC1234": box()})
        self.assertEqual(s["tags"]["microsoft_ads"], MISSING)
    def test_google_address_alone_is_not_an_ads_tag(self):
        s = site(GTM, {"GTM-ABC1234": box(loose="fls.doubleclick.net")})
        self.assertEqual(s["tags"]["google_ads"], MISSING)
    def test_b2b_gap(self):
        s = site(GTM + "<a>Book a demo</a>", {"GTM-ABC1234": box(AWCT)})
        r = to_row(s)
        self.assertEqual((r["result"], r["gap"]), ("gap", "B2B with no LinkedIn tag"))
        self.assertIn("GTM-ABC1234", r["proof"])
    def test_compare_needs_two_sure_answers(self):
        tags = dict.fromkeys(["google_ads", "meta", "linkedin", "tiktok", "microsoft_ads", "reddit", "x", "pinterest"], FOUND)
        old = {"google_ads": MISSING, "meta": UNKNOWN, "linkedin": FOUND}
        self.assertEqual(compare(old, tags), "added Google Ads")
    def test_clean_domain(self):
        self.assertEqual(clean_domain(" https://www.Shop.com/a?b=1 "), "shop.com")
        self.assertEqual(clean_domain("not a domain"), "")
        self.assertEqual(clean_domain("-o/etc/x.com"), "")
    # Paused and dead tags
    def test_paused_linkedin_is_paused_and_is_the_top_gap(self):
        s = with_box(AWCT, {"function": "__paused", "vtp_originalTagType": "bzi"})
        self.assertEqual(s["tags"]["linkedin"], PAUSED)
        self.assertEqual((to_row(s)["gap"], to_row(s)["strength"]), ("Paused LinkedIn tag", "strong"))
    def test_paused_custom_tag_is_noted_not_named(self):
        s = with_box(AWCT, {"function": "__paused", "vtp_originalTagType": "html"})
        self.assertEqual(s["tags"]["meta"], MISSING)
        self.assertIn("1 paused custom tags", to_row(s)["also_noticed"])
    def test_live_tag_beats_a_paused_one(self):
        s = with_box({"function": "__bzi", "vtp_id": "12345"}, {"function": "__paused", "vtp_originalTagType": "bzi"})
        self.assertEqual(s["tags"]["linkedin"], FOUND)
    def test_paused_but_other_loader_present_is_unknown(self):
        s = with_box({"function": "__paused", "vtp_originalTagType": "bzi"}, page="<script>cdn.segment.com/analytics.js</script>")
        self.assertEqual(s["tags"]["linkedin"], UNKNOWN)
    def test_tag_with_no_trigger_is_not_live(self):
        self.assertNotEqual(with_box(AWCT, rules=[])["tags"]["google_ads"], FOUND)
    def test_code_nobody_uses_is_unknown(self):
        s = with_box(AWCT, macros=[{"function": "__c", "vtp_value": "connect.facebook.net/en_US/fbevents.js"}])
        self.assertEqual(s["tags"]["meta"], UNKNOWN)
    # When a tag fires
    def test_when(self):
        self.assertEqual(with_box(AWCT)["when"]["google_ads"], "every page")
        s = with_box(AWCT, rules=[[["if", 1], ["add", 0]]])
        self.assertEqual(s["when"]["google_ads"], "on certain triggers only")
        s = with_box({**AWCT, "consent": ["list", "ad_storage"]})
        self.assertEqual(s["when"]["google_ads"], "every page, after consent")
    def test_id_kept_in_a_variable(self):
        s = with_box({"function": "__awct", "vtp_conversionId": ["macro", 1]}, macros=[{"function": "__c", "vtp_value": "987654321"}])
        self.assertIn("AW-987654321 in GTM-ABC1234", s["ids"]["google_ads"])
    def test_custom_template(self):
        s = with_box({"function": "__cvt_1_2", "vtp_pixelId": "1234567890123456"},
                     runtime=[[50, "__cvt_1_2", "https://connect.facebook.net/en_US/fbevents.js"]])
        self.assertIn("1234567890123456 in GTM-ABC1234", s["ids"]["meta"])
    def test_unreadable_container_is_unknown(self):
        self.assertEqual(site(GTM, {"GTM-ABC1234": "var data = {broken"})["tags"]["meta"], UNKNOWN)
    def test_code_in_googles_own_library_is_ignored(self):
        s = site(GTM, {"GTM-ABC1234": box(AWCT, loose='if(k==="https://www.facebook.com/tr/")return')})
        self.assertEqual(s["tags"]["meta"], MISSING)
    def test_built_in_pinterest(self):
        self.assertEqual(with_box({"function": "__pntr"})["tags"]["pinterest"], FOUND)
    def test_odd_site_does_not_stop_the_run(self):
        def boom(url, seconds=8): raise RuntimeError
        self.assertEqual(to_row(scan("shop.com", boom))["result"], "couldn't check")
    # Page traps
    def test_commented_out_or_shown_as_text_is_not_a_tag(self):
        px = "fbq('init', '1234567890123456')"
        for page in (f"<!-- <script>{px}</script> -->", f"<script>\n// {px}\n</script>", f"<script>/* {px} */</script>", f"<pre>{px}</pre>"):
            self.assertEqual(with_box(page=page)["tags"]["meta"], MISSING, page)
        self.assertEqual(with_box(page=f"<script>{px}</script>")["tags"]["meta"], FOUND)
    def test_other_company_or_parked(self):
        px = "<script>fbq('init', '1234567890123456')</script>"
        self.assertEqual(site(px, final="https://bigbuyer.com/")["tags"]["meta"], UNKNOWN)
        self.assertEqual(site(px, final="https://www.shop.io/")["tags"]["meta"], FOUND)
        self.assertEqual(site(px + "This domain is for sale")["status"], "parked")
        self.assertEqual(scan("play.google.com", None)["status"], "not a company site")
    def test_compare_paused(self):
        tags = dict.fromkeys(["google_ads", "meta", "linkedin", "tiktok", "microsoft_ads", "reddit", "x", "pinterest"], UNKNOWN)
        self.assertEqual(compare({"meta": FOUND, "x": PAUSED}, {**tags, "meta": PAUSED, "x": FOUND}), "paused Meta; restarted X")
    # The optional Chrome check
    def test_chrome_only_adds_found(self):
        s = with_box(AWCT, page="<script>cdn.segment.com/analytics.js</script>")
        urls = ["https://www.facebook.com/tr/?ev=PageView&id=1234567890123456"]
        recheck(s, "chrome", lambda c, d: (urls, "https://www.shop.com/", "Shop"))
        self.assertEqual((s["tags"]["meta"], s["tags"]["tiktok"]), (FOUND, UNKNOWN))
        self.assertIn("AW-123456789 in GTM-ABC1234", s["ids"]["google_ads"])
        self.assertEqual(s["ids"]["meta"], ["1234567890123456 seen firing in Chrome"])
        self.assertIn("Meta: fired", to_row(s)["when_tags_fire"])
    def test_chrome_ignores_other_companies_blocks_and_failures(self):
        urls = ["https://www.facebook.com/tr/?id=1234567890123456"]
        for result in ((urls, "https://bigbuyer.com/", "Big"), (urls, "https://shop.com/", "Just a moment..."),
                       (urls, "", ""), ([], "https://shop.com/", "Shop"), (urls, "chrome-error://chromewebdata/", "shop.com")):
            s = recheck(site("<p>hi</p>"), "chrome", lambda c, d: result)
            self.assertEqual(set(s["tags"].values()), {UNKNOWN}, result)
    def test_chrome_not_opened_when_blocked_or_already_sure(self):
        def never(c, d): raise AssertionError("opened Chrome")
        for s in (site("<title>Just a moment</title>"), site(GTM, code=403), with_box(AWCT), scan("play.google.com", None)):
            recheck(s, "chrome", never)
if __name__ == "__main__":
    unittest.main()
