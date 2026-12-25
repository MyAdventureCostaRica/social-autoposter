#!/usr/bin/env python3
"""
Pull Instagram insights for the WHOLE account -> metrics/insights.json.

Two phases:
  1) discover_media(): enumerate EVERY post on the IG account (paginated) and
     merge into metrics/posts.json. This backfills the entire history and keeps
     finding posts made by hand, outside the auto-poster.
  2) fetch insights for each post, resilient to Instagram's ever-changing metric
     set (impressions->views, plays deprecated, likes hidden, etc.). We try a
     broad metric set and fall back progressively so a single deprecated metric
     never blanks a post.

Older posts barely change once matured, so we refresh only the most recent posts
each run and cache the rest — every post still ends up in insights.json for the
learner to read. Needs META_ACCESS_TOKEN to carry instagram_manage_insights.
"""
import json, os, time, urllib.parse, urllib.request, urllib.error
import meta_token

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json")))
TOKEN = os.environ.get("META_ACCESS_TOKEN")
V = CFG.get("graph_version", "v23.0")
IG = CFG["ig_user_id"]
MET = os.path.join(HERE, "metrics")
POSTS = os.path.join(MET, "posts.json")
OUT = os.path.join(MET, "insights.json")

# Refresh insights for this many most-recent posts each run; older ones are
# pulled once and cached (their numbers have settled).
REFRESH_RECENT = 60

# Per media type, RICHEST set first. The API rejects the whole call if any metric
# is invalid for that type, so we try a comprehensive set and fall back — but we
# keep EVERY metric that comes back (we want every number we can get).
METRIC_SETS = {
    "feed": [
        "reach,likes,comments,saved,shares,total_interactions,views,profile_visits,follows",
        "reach,saved,shares,comments,likes,total_interactions,views",
        "reach,saved,likes,comments", "reach,likes,comments", "reach"],
    "reel": [
        "reach,likes,comments,saved,shares,total_interactions,views,ig_reels_avg_watch_time,ig_reels_video_view_total_time,clips_replays_count",
        "reach,likes,comments,saved,shares,total_interactions,views",
        "reach,likes,comments,views", "reach,views", "reach"],
    "story": [
        "reach,replies,shares,total_interactions,views,profile_visits,follows,navigation",
        "reach,replies,shares,total_interactions,views",
        "reach,replies,views", "reach"],
}


def metric_sets_for(fmt):
    if fmt == "reel":
        return METRIC_SETS["reel"]
    if fmt == "story":
        return METRIC_SETS["story"]
    return METRIC_SETS["feed"]


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return {"error": json.loads(e.read().decode()).get("error", {})}
        except Exception:
            return {"error": {"message": f"HTTP {e.code}"}}
    except Exception as e:
        return {"error": {"message": str(e)}}


def _api(path, params):
    return _get(f"https://graph.facebook.com/{V}/{path}?" + urllib.parse.urlencode(params))


def load_list(p):
    try:
        return json.load(open(p))
    except Exception:
        return []


def discover_media():
    """Walk the whole feed and merge every post into posts.json (dedupe by id)."""
    existing = load_list(POSTS)
    by_id = {p["id"]: p for p in existing if p.get("id")}
    url = f"https://graph.facebook.com/{V}/{IG}/media?" + urllib.parse.urlencode({
        "fields": "id,timestamp,media_type,media_product_type,caption,media_url,thumbnail_url,children{media_url,thumbnail_url}",
        "limit": "50", "access_token": TOKEN})
    pages, found = 0, 0
    while url and pages < 60:                      # up to ~3000 posts
        r = _get(url)
        if r.get("error"):
            print("discover error:", r["error"].get("message")); break
        for m in r.get("data", []):
            mid = m.get("id")
            if not mid:
                continue
            mt, pt = m.get("media_type"), m.get("media_product_type")
            fmt = ("reel" if pt == "REELS" else
                   "carousel" if mt == "CAROUSEL_ALBUM" else
                   "video" if mt == "VIDEO" else "single")
            # a displayable cover for the dashboard (real IG image/poster).
            # Carousels have no top-level media_url/thumbnail_url — use the first
            # child's image (this is why all 36 carousels showed no preview).
            thumb = m.get("thumbnail_url") or (m.get("media_url") if mt == "IMAGE" else "") or ""
            if not thumb and mt == "CAROUSEL_ALBUM":
                kids = ((m.get("children") or {}).get("data")) or []
                if kids:
                    thumb = kids[0].get("media_url") or kids[0].get("thumbnail_url") or ""
            ts = m.get("timestamp") or ""
            row = {"id": mid, "date": ts[:10], "ts": ts,
                   "base": "ig-" + mid[-6:], "format": fmt,
                   "caption": (m.get("caption") or "")[:140], "thumb": thumb}
            if mid in by_id:
                # refresh date/ts/caption/thumb each run (IG urls rotate); keep the
                # auto-poster's own base/format/category/pillar.
                e = by_id[mid]
                e["date"], e["ts"], e["caption"], e["thumb"] = row["date"], ts, row["caption"], thumb
                for k in ("base", "format"):
                    if not e.get(k):
                        e[k] = row[k]
            else:
                by_id[mid] = row; found += 1
        url = (r.get("paging") or {}).get("next")
        pages += 1
    out = sorted(by_id.values(), key=lambda p: p.get("date", ""))
    os.makedirs(MET, exist_ok=True)
    json.dump(out, open(POSTS, "w"), indent=1)
    def _imgcount(d, exts):
        try: return sum(1 for x in os.listdir(os.path.join(HERE, d)) if x.lower().endswith(exts))
        except Exception: return 0
    json.dump({"queued": _imgcount("source-photos", (".jpg", ".jpeg", ".png", ".heic", ".heif")),
               "posted": _imgcount("posted", (".jpg", ".jpeg", ".png"))},
              open(os.path.join(MET, "counts.json"), "w"))
    print(f"Discovered {found} new post(s); {len(out)} total in posts.json")
    return out


def pull_one(p):
    """Insights for one media id, trying metric sets until one sticks."""
    mid = p["id"]
    row = {"id": mid, "date": p.get("date"), "base": p.get("base"),
           "format": p.get("format"), "category": p.get("category"),
           "pillar": p.get("pillar")}
    last_err = None
    for mset in metric_sets_for(p.get("format")):
        r = _api(f"{mid}/insights", {"metric": mset, "access_token": TOKEN})
        if r.get("error"):
            last_err = r["error"].get("message"); continue
        for m in (r.get("data") or []):
            try:
                row[m["name"]] = m["values"][0]["value"]
            except Exception:
                pass
        last_err = None
        break
    if last_err:
        row["error"] = last_err
    # One comparable signal: interactions per reach (resilient to which metrics
    # exist), so posts from different eras can be ranked fairly.
    reach = row.get("reach") or 0
    inter = row.get("total_interactions")
    if inter is None:
        inter = (row.get("likes") or 0) + (row.get("comments") or 0) + \
                (row.get("saved") or 0) + (row.get("shares") or 0)
    row["interactions"] = inter
    row["eng_rate"] = round(inter / reach, 4) if reach else None
    return row


def pull_audience():
    """Account audience by COUNTRY — who we're actually reaching/engaging vs local.
    Best-effort: Instagram demographic metrics need 100+ followers + manage_insights."""
    attempts = [
        ("reached",   {"metric":"reached_audience_demographics","metric_type":"total_value","timeframe":"last_90_days","breakdown":"country","access_token":TOKEN}),
        ("engaged",   {"metric":"engaged_audience_demographics","metric_type":"total_value","timeframe":"last_90_days","breakdown":"country","access_token":TOKEN}),
        ("followers", {"metric":"follower_demographics","metric_type":"total_value","period":"lifetime","timeframe":"last_90_days","breakdown":"country","access_token":TOKEN}),
    ]
    for label, params in attempts:
        r = _api(f"{IG}/insights", params)
        if r.get("error"):
            print("audience", label, "skip:", (r["error"] or {}).get("message")); continue
        try:
            results = r["data"][0]["total_value"]["breakdowns"][0]["results"]
            rows = sorted(((x["dimension_values"][0], int(x["value"])) for x in results), key=lambda t: -t[1])
            total = sum(v for _, v in rows) or 1
            out = {"metric": label, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "total": total,
                   "countries": [{"code": c, "pct": round(v * 100.0 / total, 1), "value": v} for c, v in rows[:12]]}
            json.dump(out, open(os.path.join(MET, "audience.json"), "w"))
            # Daily HISTORY (audience.json alone is overwritten each run): one entry
            # per day+metric so the dashboard can chart how the country mix shifts.
            hp = os.path.join(MET, "audience-history.json")
            hist = [h for h in load_list(hp)
                    if not (h.get("date") == out["ts"][:10] and h.get("metric") == label)]
            hist.append({"date": out["ts"][:10], "metric": label, "total": total,
                         "countries": out["countries"]})
            json.dump(hist[-730:], open(hp, "w"), indent=1)   # ~2 years of dailies
            print(f"Audience ({label}) top:", out["countries"][:4]); return out
        except Exception as e:
            print("audience parse fail", label, e); continue
    print("Audience: no demographic data yet (needs 100+ followers / manage_insights).")
    return None


def pull_profile():
    """Account-level follower + media count — the growth north-star. Writes the
    exact followers_count into counts.json and appends a daily point to
    followers-history.json so the dashboard can show growth over time.
    Best-effort: never breaks the run."""
    r = _api(f"{IG}", {"fields": "followers_count,media_count", "access_token": TOKEN})
    if r.get("error"):
        print("profile skip:", (r["error"] or {}).get("message")); return
    fc, mc = r.get("followers_count"), r.get("media_count")
    cp = os.path.join(MET, "counts.json")
    try:
        c = json.load(open(cp))
    except Exception:
        c = {}
    if isinstance(fc, int): c["followers"] = fc
    if isinstance(mc, int): c["media_count"] = mc
    json.dump(c, open(cp, "w"))
    if isinstance(fc, int):
        hp = os.path.join(MET, "followers-history.json")
        d = time.strftime("%Y-%m-%d")
        h = [e for e in load_list(hp) if e.get("date") != d]
        h.append({"date": d, "followers": fc})
        json.dump(h[-730:], open(hp, "w"), indent=1)
    print(f"Profile: followers={fc} media={mc}")


def _rejected_clips():
    """Clips rejected from the dashboard live in Upstash (private). Best-effort."""
    url = os.environ.get("UPSTASH_REDIS_REST_URL")
    tok = os.environ.get("UPSTASH_REDIS_REST_TOKEN")
    if not (url and tok):
        return []
    try:
        req = urllib.request.Request(url.rstrip("/") + "/get/rejected_clips",
                                     headers={"Authorization": "Bearer " + tok})
        with urllib.request.urlopen(req, timeout=20) as r:
            j = json.loads(r.read().decode())
        return json.loads(j.get("result") or "[]") or []
    except Exception as e:
        print("rejected-clips lookup skipped:", e)
        return []


def count_reels():
    """How many CLIPS are waiting in Cloudinary — the video half of "what's in the
    tank" (source-photos/ is the photo half, counted in discover_media).

    Eligibility mirrors reel.py's next_clip() exactly: in the Reels folder, not yet
    tagged 'posted', at least reel_min_seconds long, and not rejected from the
    dashboard — so the number on the dashboard is what will actually post, not a raw
    file count. Writes reels_queued (+ reels_too_short) into counts.json.

    Best-effort by design: with no Cloudinary credentials or library the keys are
    left ABSENT and the dashboard shows a dash — never a wrong number."""
    try:
        import cloudinary, cloudinary.search
    except Exception:
        print("Reels count skipped: cloudinary library not installed."); return
    if os.environ.get("CLOUDINARY_API_KEY"):
        cloudinary.config(
            cloud_name=(os.environ.get("CLOUDINARY_CLOUD_NAME") or "").strip(),
            api_key=(os.environ.get("CLOUDINARY_API_KEY") or "").strip(),
            api_secret=(os.environ.get("CLOUDINARY_API_SECRET") or "").strip(),
            secure=True)
    elif os.environ.get("CLOUDINARY_URL"):
        v = os.environ["CLOUDINARY_URL"].strip().strip('"').strip("'")
        if "cloudinary://" in v:
            v = v[v.index("cloudinary://"):]
        os.environ["CLOUDINARY_URL"] = v
        cloudinary.config()
    else:
        print("Reels count skipped: no Cloudinary credentials in this job."); return
    min_s = float(CFG.get("reel_min_seconds", 5))
    rejected = set(_rejected_clips())
    try:
        r = (cloudinary.search.Search()
             .expression("resource_type:video AND (folder:Reels OR folder:reels) AND -tags:posted")
             .with_field("tags").sort_by("created_at", "asc").max_results(100).execute())
    except Exception as e:
        print("Reels count skipped (Cloudinary search):", e); return
    ready = short = 0
    for v in r.get("resources", []):
        if v.get("public_id") in rejected or "repeat" in (v.get("tags") or []):
            continue                         # rejected, or the same video as a posted reel
        dur = float(v.get("duration") or 0)
        if dur and dur < min_s:
            short += 1                       # too short to reach — reel.py evicts these
        else:
            ready += 1
    cp = os.path.join(MET, "counts.json")
    try:
        c = json.load(open(cp))
    except Exception:
        c = {}
    c["reels_queued"] = ready
    c["reels_too_short"] = short
    os.makedirs(MET, exist_ok=True)
    json.dump(c, open(cp, "w"))
    print(f"Reels waiting in Cloudinary: {ready} ready"
          + (f", {short} too short (<{min_s:g}s)" if short else ""))


def supply_ping():
    """Owner's ask (Sep 10 2026): he could only learn the tank was empty by looking.
    Now: an immediate warning the day a tank runs low (≤7 photos or ≤2 clips), plus a
    plain weekly stock note every Monday. Uses notify.py (WhatsApp + ntfy)."""
    try:
        c = json.load(open(os.path.join(MET, "counts.json")))
    except Exception:
        return
    photos, clips = c.get("queued"), c.get("reels_queued")
    low_p = isinstance(photos, int) and photos <= 7
    low_c = isinstance(clips, int) and clips <= 2
    monday = time.strftime("%a") == "Mon"
    if not (low_p or low_c or monday):
        return
    stock = (f"{photos if photos is not None else '?'} photos, "
             f"{clips if clips is not None else '?'} reel clips ready")
    if low_p or low_c:
        need = " and ".join(x for x, on in (("clips", low_c), ("photos", low_p)) if on)
        msg = f"⚠️ Running low — {stock}. Add {need} so the next slot doesn't skip."
    else:
        msg = f"Weekly stock: {stock}."
    import notify
    notify.send(msg)


def main():
    meta_token.require("Daily insights")
    if not TOKEN:
        raise SystemExit("Missing META_ACCESS_TOKEN.")
    posts = discover_media()
    if not posts:
        print("No posts found."); json.dump([], open(OUT, "w")); return

    cached = {x["id"]: x for x in load_list(OUT) if x.get("id")}
    recent_ids = {p["id"] for p in posts[-REFRESH_RECENT:]}
    out, fetched = {}, 0
    for p in posts:
        mid = p["id"]
        # Use the cached value for any post that isn't in the recent window — even
        # if it errored. Old posts (pre-business-account) never gain insights, so
        # re-pulling all ~670 of them every run is what made this take ~40 min.
        # We only re-fetch the most recent posts (numbers still maturing) + anything
        # we've never seen before.
        c = cached.get(mid)
        # Keep the cached value for any non-recent post, AND for a story we've
        # already captured — story numbers disappear after 24h, so we must never
        # re-pull and overwrite a good value with a later error.
        if c and (mid not in recent_ids
                  or (p.get("format") == "story" and not c.get("error"))):
            c.update({k: p.get(k) for k in ("date", "base", "format",
                                            "category", "pillar") if p.get(k)})
            out[mid] = c
            continue
        out[mid] = pull_one(p); fetched += 1
        time.sleep(0.5)

    rows = sorted(out.values(), key=lambda x: x.get("date") or "")
    json.dump(rows, open(OUT, "w"), indent=1)
    print(f"Insights: {len(rows)} posts ({fetched} freshly pulled) -> insights.json")
    try:
        pull_profile()
    except Exception as e:
        print("profile err:", e)
    try:
        pull_audience()
    except Exception as e:
        print("audience err:", e)
    try:
        count_reels()                        # how many clips are left to post
    except Exception as e:
        print("reels count err:", e)
    try:
        supply_ping()                        # tell the owner BEFORE a slot skips for lack of material
    except Exception as e:
        print("supply ping err:", e)

    ranked = sorted([x for x in rows if isinstance(x.get("eng_rate"), float)],
                    key=lambda x: -x["eng_rate"])[:5]
    if ranked:
        print("Top by engagement rate:")
        for t in ranked:
            print(f"  rate={t['eng_rate']}  reach={t.get('reach')}  "
                  f"saves={t.get('saved')}  {t.get('format')}  {t.get('date')}")
    elif rows and rows[-1].get("error"):
        print("Insights errored — token may lack instagram_manage_insights:",
              rows[-1]["error"])


if __name__ == "__main__":
    main()
