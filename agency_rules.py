"""What counts as a gap worth raising, written for paid ads agencies.

Edit this file to change the judgement. The strongest match becomes
the main gap (ties go top to bottom), the rest go in also_noticed.

  strength  "strong", "medium" or "weak"
  business  "b2b", "ecommerce" or "any"
  has       at least one of these tags was found
  missing   all of these were checked and not found ("couldn't check" never counts)
  why       a reason to talk, worded as something to check with them. No statistics.
"""

RULES = [
    {"name": "B2B with no LinkedIn tag", "strength": "strong", "business": "b2b",
     "has": ["google_ads", "meta", "microsoft_ads"], "missing": ["linkedin"],
     "why": "They sell to businesses and are set up to track other paid channels, but not LinkedIn, "
            "where you can target by job title and company."},
    {"name": "Store with Google but no Meta tag", "strength": "strong", "business": "ecommerce",
     "has": ["google_ads"], "missing": ["meta"],
     "why": "They are set up to track Google ads but can't retarget store visitors on Facebook or Instagram "
            "from a browser tag."},
    {"name": "Social ads but no Google Ads tag", "strength": "medium", "business": "any",
     "has": ["meta", "tiktok", "linkedin"], "missing": ["google_ads"],
     "why": "They are set up to track paid social but not Google Ads, so people searching for them later "
            "may not be covered."},
    {"name": "Store with Meta but no TikTok tag", "strength": "weak", "business": "ecommerce",
     "has": ["meta"], "missing": ["tiktok"],
     "why": "They already track Meta ads, so there may be video creative they could test on TikTok."},
    {"name": "Google Ads but no Microsoft Ads tag", "strength": "weak", "business": "any",
     "has": ["google_ads"], "missing": ["microsoft_ads"],
     "why": "Google Ads campaigns can be imported into Microsoft Ads, so it is a small test to suggest."},
]

# A channel they once set up and then switched off on purpose.
PAUSED_WHY = ("They set this channel up and then switched the tag off. Worth asking what happened: "
              "stopped spending, poor results, or replaced by another setup.")

# These rest only on things we saw, so they work even when part of the site is hidden.
MANY_GOOGLE_ACCOUNTS = 3
MANY_GOOGLE_WHY = ("Several Google Ads accounts are tagged on one site. That can be deliberate, or left over "
                   "from past agencies. Worth asking which ones are live.")
# A side note only, never the main gap: it is common and a weak reason to get in touch.
OLD_ANALYTICS_NOTE = "Old Universal Analytics ID still in the setup"
