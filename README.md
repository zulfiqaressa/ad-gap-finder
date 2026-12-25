# Ad gap finder

Give it a list of company domains. It tells you which ones are set up for paid ads, which channels they track, and where there is a gap an ads agency could raise, with the tag ID that backs it up.

No browser needed, no packages to install, no API key and no cost per domain. You need Python 3.9 or later and `curl`.

```bash
python3 find_gaps.py example-domains.txt results.csv
```

With a CSV, name the domain column:

```bash
python3 find_gaps.py leads.csv results.csv --column website
```

To see which tags were added or removed since an earlier scan:

```bash
python3 find_gaps.py leads.csv new.csv --column website --compare results.csv
```

To take a second look at sites with "couldn't check" answers, using the Google Chrome on your computer:

```bash
python3 find_gaps.py leads.csv results.csv --column website --chrome
```

This part is optional and slower: about 15 seconds for each site it opens, up to four at a time. It only opens a site when the normal scan left something unanswered, and it can only turn "couldn't check" into "found". Sites that blocked the scan are left alone.

## What you get

One row per company: the main gap, what we saw, why it matters, the proof, and one column for each of Google Ads, Meta, LinkedIn, TikTok, Microsoft Ads, Reddit, X and Pinterest. Each platform says one of:

- **found**: we saw the tag
- **paused**: the tag is in their Google Tag Manager setup but switched off
- **not found**: we read their Google Tag Manager setup and there is no live tag
- **couldn't check**: the site blocked us, or tags may load somewhere we can't see

A missing channel only counts as a gap when the answer is "not found" or "paused". "Couldn't check" is never used as a pitch.

`strength` says how good a reason to get in touch the gap is. `when_tags_fire` separates every-page tags from ones that wait for a certain trigger or for cookie consent. Two link columns open Google's and Meta's public ad libraries, so you can check whether they are spending now.

## Edge cases

| Case | What happens |
|---|---|
| Tag paused in Tag Manager (LinkedIn, Google Ads, Microsoft built-in tags) | Reported as paused, and used as the main gap |
| Tag paused in Tag Manager (custom HTML or template, which is how Meta is usually set up) | Not counted as live. Google removes the code and ID, so we can only say "a custom tag is paused" |
| Paused but never published | Still live on the site, so still found |
| Paused in Tag Manager but also hard-coded on the site | Found |
| Tag with nothing to trigger it | Not counted |
| Tag that fires only on some pages, or after consent | Found, with a note on when |
| Leftover pixel code no live tag clearly uses | Couldn't check |
| Pixel commented out, or shown as a code sample | Ignored |
| Pixel ID stored in a variable or custom template | Read |
| Domain redirects to a different company, is parked, or is an app store or social page | Couldn't check, with the reason |
| Shopify, Segment and other places tags can hide | Never "not found" |
| Tag still live but they stopped spending | **Can't be seen from the site.** Use the ad library links |
| Ad account closed or pixel deleted, tag still live | **Can't be seen from the site** |
| Trigger set to a condition that never happens, or a tag schedule that has ended | **Not detected**, shows as found on certain triggers |
| Tag seen only with `--chrome` | Found, with "seen firing in Chrome" as the proof |
| `--chrome` sees nothing | Stays "couldn't check". Tags can wait for consent or for another page |
| Tags sent only from a company's servers | **Can't be seen from outside** |

## Changing the rules

`agency_rules.py` holds what counts as a gap and why it matters. It is written for paid ads agencies. Edit it for anyone else.

## How well it works

Checked in December 2026 against real Chrome on 78 sites, 8 platforms each. The scanner was corrected between rounds, so these are the figures for the final version, not a blind test.

| Answer | Count | What Chrome showed |
|---|---|---|
| not found | 144 | none fired. On 68 of them Chrome saw no ad tags at all on that site, so that is weaker evidence |
| paused | 4 | none fired |
| found | 222 | 106 fired. The rest did not fire in a fresh visit |
| couldn't check | 254 | 54 did fire, so these are tags we missed but did not deny |

An early version wrongly said "not found" five times: four on a Shopify store and one on a site with Segment built into its own code. Both cases now give "couldn't check".

The `--chrome` option was added later and tried on 10 sites, picked mostly because the normal scan struggled with them. It opened six and filled in 8 answers across four of them.

## Limits

- A tag means they are **set up to track** ads, not that they are spending now. Check Google's or Meta's public ad library before you say they are running ads.
- "Found" can include tags that wait for cookie consent, fire only on certain pages, or were left behind. See `when_tags_fire`.
- It reads the homepage only.
- With `--chrome`, a tag inside an embedded widget from another company can be counted as the site's own.
- It often can't rule things out on Shopify stores, sites using Segment or similar, and sites that block scans.
- Missing-channel gaps are uncommon: most companies tested already had the main channels.
- Results can change between runs if a site blocks or slows a scan.

## Tests

```bash
python3 tests/test_rules.py
```

`tests/chrome_truth.py` and `tests/score.py` repeat the Chrome comparison. They need Google Chrome.

## Credit

The idea of reading ad pixels out of public Tag Manager containers without a browser came from a [tech stack detector on Apify](https://apify.com/spiky_closet/tech-stack-ad-pixel-detector). This is separate code with a different aim.

## Licence

MIT
