#!/usr/bin/env python3
"""
Post an Instagram Reel from a clip stored in Cloudinary — the format our own data
says wins.

Cloudinary is the video warehouse (no git, no file-size limits). You upload clips
into Cloudinary's Media Library; this job finds the oldest clip not yet tagged
"posted", captions it from a frame through the SAME brand captioner + learner the
photo poster uses, publishes it as a Reel (with status polling), tags it "posted"
in Cloudinary, and logs it. No video ever touches GitHub.

Secrets:
  META_ACCESS_TOKEN  (the permanent Page token — already set)
  CLOUDINARY_URL     (cloudinary://<key>:<secret>@<cloud> — repo secret)

Optional: give a clip a caption hint by setting a Cloudinary context field
`note` on the asset (Media Library → asset → Context). Otherwise it captions from
the frame alone.
"""
import datetime, io, os, json, time, urllib.request, urllib.parse, urllib.error
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageStat
import autopost as ap
import meta_token                       # caption_for, performance_brief, meta_post, CFG, TAGS

HERE = ap.HERE
TOKEN = ap.META_TOKEN
IG = ap.CFG["ig_user_id"]
V = ap.CFG.get("graph_version", "v23.0")


def get(path, params):
    url = f"https://graph.facebook.com/{V}/{path}?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read().decode())


def config_cloudinary():
    """Configure Cloudinary. Prefer three separate secrets (foolproof — no URL to
    assemble); fall back to a CLOUDINARY_URL, sanitised of common paste mistakes."""
    import cloudinary
    if os.environ.get("CLOUDINARY_API_KEY"):
        cloudinary.config(
            cloud_name=(os.environ.get("CLOUDINARY_CLOUD_NAME") or "").strip(),
            api_key=(os.environ.get("CLOUDINARY_API_KEY") or "").strip(),
            api_secret=(os.environ.get("CLOUDINARY_API_SECRET") or "").strip(),
            secure=True)
    elif os.environ.get("CLOUDINARY_URL"):
        v = os.environ["CLOUDINARY_URL"].strip().strip('"').strip("'")
        if "cloudinary://" in v:
            v = v[v.index("cloudinary://"):]          # drop any CLOUDINARY_URL= prefix
        os.environ["CLOUDINARY_URL"] = v
        cloudinary.config()
    else:
        raise SystemExit("No Cloudinary credentials. Add CLOUDINARY_CLOUD_NAME, "
                         "CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET as repo secrets.")


# ---------- the same video under another file name ----------
# "posted" is a tag on ONE Cloudinary file. One clip sat in the folder as 3 files with 3 names
# and went out 3 times (Oct 9, Oct 10 and Dec 25 2026). So a clip's pictures are compared with
# those of every clip already posted, and with the covers of the past year's reels.
FRAMES = os.path.join(HERE, "metrics", "reel_frames.json")    # hashes, so each clip is sampled once
SAME_BITS = 32         # of 256: two pictures this close are the same one
COVER_BITS = 20        # a cover is a single picture, so it has to be closer
COVER_DAYS = 365


def picture_hashes(jpg):
    """16x16 difference hashes of a frame: the whole picture and, when it is upright, its
    centred 16:9 band, where a landscape clip sits once it is padded to 9:16. Nearly flat
    pictures (black, plain fog) say nothing about a clip and are left out."""
    im = Image.open(io.BytesIO(jpg)).convert("L")
    w, h = im.size
    views = [im]
    if h > 1.2 * w:
        band = round(w * 9 / 16)
        views.append(im.crop((0, (h - band) // 2, w, (h + band) // 2)))
    out = []
    for v in views:
        small = v.resize((17, 16), Image.LANCZOS)
        if ImageStat.Stat(small).stddev[0] < 8:
            continue
        px = small.tobytes()
        out.append("%064x" % sum(1 << (r * 16 + c) for r in range(16) for c in range(16)
                                 if px[r * 17 + c] > px[r * 17 + c + 1]))
    return out


def near(a, b, bits):
    return bin(int(a, 16) ^ int(b, 16)).count("1") <= bits


def fetch_hashes(get_jpg, tries=3):
    """Hashes of one picture, [] for a flat one, None when it could not be fetched."""
    for i in range(tries):
        try:
            return picture_hashes(get_jpg())
        except Exception as e:
            err = e
            time.sleep(2 * (i + 1))
    print("picture not readable:", str(err)[:100])
    return None


def frames_of(clip, cache, step=1.0):
    """Frames of a Cloudinary clip as hashes, one every `step` seconds over its first 15. None
    when most of them could not be fetched, so that a bad connection is never read as "new
    clip". A clip keeps the frames it was first sampled with."""
    pid = clip["public_id"]
    if pid not in cache:
        n = max(1, int(min(15.0, float(clip.get("duration") or 8) - 0.1) / step) + 1)
        with ThreadPoolExecutor(6) as ex:
            got = list(ex.map(lambda i: fetch_hashes(lambda: thumb_bytes(pid, i * step, 320)), range(n)))
        if sum(g is None for g in got) * 2 > n:
            return None
        cache[pid] = [g for g in got if g]
    return cache[pid]


def past_covers(cache):
    """Covers of the past year's reels, the ones posted by hand included. Their addresses come
    from posts.json, which the daily insights job refreshes. Best effort: one that has expired
    is left out."""
    try:
        posts = json.load(open(os.path.join(HERE, "metrics", "posts.json")))
    except Exception:
        return []
    since = (datetime.date.today() - datetime.timedelta(days=COVER_DAYS)).isoformat()
    reels = [p for p in posts if p.get("format") in ("reel", "video") and p.get("thumb")
             and p.get("date", "") >= since]
    new = [p for p in reels if "ig:" + p["id"] not in cache]

    def load(p):
        with urllib.request.urlopen(p["thumb"], timeout=30) as r:
            return r.read()
    with ThreadPoolExecutor(6) as ex:
        for p, h in zip(new, ex.map(lambda p: fetch_hashes(lambda: load(p), tries=1), new)):
            if h is not None:
                cache["ig:" + p["id"]] = [h]
    return [(p["date"], cache["ig:" + p["id"]]) for p in reels if "ig:" + p["id"] in cache]


def already_posted(clip, posted, covers, cache):
    """What this clip repeats, in words, or None when it is new."""
    # The new clip is sampled 5 times a second and the posted ones once: a cut of the same
    # footage starts at another moment, and in a moving shot 1 second is another picture.
    mine = frames_of(clip, cache, step=0.2)
    length = float(clip.get("duration") or 8)
    if mine is None:
        raise RuntimeError(f"Cloudinary did not serve the frames of {clip['public_id']}: it can't "
                           "be compared with the reels already posted, so it is not posted")
    unseen = []
    for p in posted:
        theirs = frames_of(p, cache)
        if theirs is None:
            unseen.append(p["public_id"])
        if not theirs:
            continue
        same = sum(any(near(a, b, SAME_BITS) for a in g for f in mine for b in f) for g in theirs)
        shared = len(theirs) * min(1.0, length / float(p.get("duration") or length))
        if same >= max(3, round(shared / 2)):        # half of what the two can have in common
            return f"{p['public_id']} ({same} of its {len(theirs)} frames)"
    if unseen:
        print("Not compared, frames not served:", ", ".join(unseen))
        if len(unseen) > max(2, len(posted) // 5):       # too blind to call the clip new
            raise RuntimeError(f"Cloudinary did not serve the frames of {len(unseen)} of the "
                               f"{len(posted)} posted clips: nothing is posted on a guess")
    for date, cover in covers:
        if any(near(a, b, COVER_BITS) for f in mine for a in f for g in cover for b in g):
            return f"the reel of {date} (its cover is a frame of this clip)"
    return None


def next_clip():
    """Oldest video in the Cloudinary 'reels' folder not yet tagged 'posted', that is
    long enough and hasn't been rejected. Scoped to the folder ON PURPOSE so stock
    SAMPLE videos can never post. A clip shorter than reel_min_seconds (7 s, the owner's
    researched minimum) is DELETED from Cloudinary; a clip you've rejected from the
    dashboard is skipped."""
    import cloudinary, cloudinary.search
    min_s = float(ap.CFG.get("reel_min_seconds", 7))   # 7 s: the owner's researched minimum
    rejected = set(ap.rget("rejected_clips", []) or [])
    folder = "resource_type:video AND (folder:Reels OR folder:reels)"
    # The SAME expression as fetch_insights.count_reels(), which runs every day. From Oct 16
    # to Dec 24 2026 this one also carried "AND -tags:too-short": Cloudinary answers that
    # clause with 400 "Query Error", the error was swallowed here, and every reel slot ended
    # green with "No eligible clips" while 16 clips were waiting. So the too-short tag is
    # checked in Python below, and a failed search now fails the run (red + ❌ ping).
    try:
        r = (cloudinary.search.Search()
             .expression(folder + " AND -tags:posted")
             .with_field("tags").with_field("context")      # neither comes back unless asked for
             .sort_by("created_at", "asc").max_results(100).execute())
        posted = (cloudinary.search.Search().expression(folder + " AND tags:posted")
                  .sort_by("created_at", "desc").max_results(200).execute()).get("resources", [])
    except Exception as e:
        raise RuntimeError(f"Cloudinary search failed, no reel could be picked: {e}") from e
    try:
        cache = json.load(open(FRAMES))
    except Exception:
        cache = {}
    covers, repeats, chosen = None, [], None
    for v in r.get("resources", []):
        if {"too-short", "repeat"} & set(v.get("tags") or []):
            continue
        dur = float(v.get("duration") or 0)
        if dur and dur < min_s:
            # Owner's rule (Oct 16 2026): "If the video is under 7 seconds you erase them,
            # if it is above you use them." Delete it from Cloudinary. (Renaming the
            # public_id, the old way, never removed a clip from the folder, so the same
            # short clips were re-examined on every run.) If the delete fails, tag it so
            # the search skips it from now on.
            pid = v.get("public_id")
            print(f"Too-short clip ({dur:.1f}s < {min_s}s) — deleting it:", pid)
            try:
                import cloudinary.uploader
                res = cloudinary.uploader.destroy(pid, resource_type="video", invalidate=True)
                print("deleted:", res.get("result"))
            except Exception as e:
                print("delete failed, tagging it too-short instead:", e)
                try:
                    cloudinary.uploader.add_tag("too-short", [pid], resource_type="video")
                except Exception as e2:
                    print("tagging skipped (left in place):", e2)
            continue
        if v.get("public_id") in rejected:
            print("Skipping a rejected clip:", v.get("public_id")); continue
        if covers is None:
            covers = past_covers(cache)
            print(f"Repeat check: {len(posted)} posted clips, {len(covers)} covers of the past year")
        twin = already_posted(v, posted, covers, cache)
        if twin:
            pid = v["public_id"]
            print("Same video as one already posted, skipping:", pid, "=", twin)
            repeats.append(pid)
            try:
                import cloudinary.uploader
                cloudinary.uploader.add_tag("repeat", [pid], resource_type="video")
            except Exception as e:
                print("tag 'repeat' skipped (it is compared again next time):", e)
            continue
        chosen = v
        break
    json.dump(cache, open(FRAMES, "w"))
    if repeats:
        ap.wa_notify(f"♻️ {len(repeats)} clip(s) skipped, already posted under another file name: "
                     + ", ".join(p.split("/")[-1] for p in repeats)
                     + ". They stay in Cloudinary, tagged repeat.")
    return chosen


def clip_note(clip):
    """The clip's checked facts: the `note` field of its Cloudinary context. The Admin API
    nests it under "custom", the Search API may return it flat, so both shapes are read."""
    c = clip.get("context") or {}
    return str((c.get("custom") or {}).get("note") or c.get("note") or "").strip()


def caption_with_retry(*args, **kwargs):
    """ap.caption_for, with ONE 4-minute retry when every Gemini model answers 503/429
    (Oct 16 2026: a "high demand" spike at 12:16 CR killed the Friday reel slot, and the
    reel run had no second attempt inside it, unlike the daily post)."""
    try:
        return ap.caption_for(*args, **kwargs)
    except RuntimeError as e:
        if "caption models failed" not in str(e):
            raise
        print("Caption service unavailable — waiting 4 min and trying once more:", e)
        time.sleep(240)
        return ap.caption_for(*args, **kwargs)


def thumb_bytes(public_id, second=1, width=None):
    import cloudinary.utils
    size = {"width": width, "crop": "limit"} if width else {}
    url = cloudinary.utils.cloudinary_url(public_id, resource_type="video", format="jpg",
                                          start_offset=f"{second:g}", secure=True, **size)[0]
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def wait_until_ready(url, tries=12, wait=15):
    """Cloudinary builds the H.264 mp4 on the FIRST request for that delivery URL. Until
    it is done the URL answers 423/5xx — and Instagram, which fetches it exactly once,
    reports "Media upload has failed with error code 2207076" (Sep 11–12 2026, same clip
    two mornings running). So we ask for the first byte ourselves and only hand the URL
    to Instagram once it is actually servable."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Range": "bytes=0-0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status in (200, 206):
                    if i:
                        print(f"Video URL ready after ~{i * wait}s")
                    return True
                last = r.status
        except urllib.error.HTTPError as e:
            last = e.code
            if e.code not in (423, 425, 429, 500, 502, 503, 504):
                print(f"Video URL answered HTTP {e.code} — not a transcode wait, giving up")
                return False
        except Exception as e:
            last = str(e)[:80]
        print(f"Video not servable yet ({last}) — waiting {wait}s…")
        time.sleep(wait)
    return False


def publish_reel(video_url, caption, attempts=3):
    """Create the reel container, wait for Instagram to process it, publish. Retries the
    whole thing (a fresh container) on an upload/processing error — those are usually
    transient on Meta's side or a not-yet-transcoded delivery URL."""
    if not wait_until_ready(video_url):
        raise RuntimeError("video URL never became servable (Cloudinary transcode?) — "
                           "not handing it to Instagram")
    last_err = None
    for attempt in range(1, attempts + 1):
        try:
            cont = ap.meta_post(f"{IG}/media",
                                {"media_type": "REELS", "video_url": video_url,
                                 "caption": caption, "share_to_feed": "true",
                                 "access_token": TOKEN})
            cid = cont["id"]
            code, status = None, ""
            for _ in range(36):                   # reels transcode async; poll up to ~6 min
                time.sleep(10)
                st = get(cid, {"fields": "status_code,status", "access_token": TOKEN})
                code, status = st.get("status_code"), st.get("status")
                if code in ("FINISHED", "ERROR"):
                    break
            if code != "FINISHED":                # ERROR, or still processing after 6 min
                raise RuntimeError(f"Reel processing {'failed' if code == 'ERROR' else 'timed out'}: "
                                   f"{status or code}")
            pub = ap.meta_post(f"{IG}/media_publish",
                               {"creation_id": cid, "access_token": TOKEN})
            return pub.get("id")
        except Exception as e:
            last_err = e
            print(f"Reel publish attempt {attempt}/{attempts} failed: {e}")
            if attempt < attempts:
                time.sleep(45 * attempt)          # 45 s, then 90 s
    raise RuntimeError(f"Reel publish failed after {attempts} attempts: {last_err}")


def publish_fb_reel(video_url, caption):
    """Cross-post the same clip as a Facebook Page Reel (hosted-file upload:
    start -> upload-by-url -> finish/publish). Best-effort: never blocks the IG reel."""
    if "fb" not in ap.CFG.get("targets", []):
        return None
    page = ap.CFG["page_id"]
    try:
        start = ap.meta_post(f"{page}/video_reels",
                             {"upload_phase": "start", "access_token": TOKEN})
        vid, upload_url = start["video_id"], start["upload_url"]
        req = urllib.request.Request(
            upload_url, method="POST",
            headers={"Authorization": f"OAuth {TOKEN}", "file_url": video_url})
        with urllib.request.urlopen(req, timeout=120) as r:
            r.read()
        time.sleep(8)                              # let FB ingest the hosted file
        ap.meta_post(f"{page}/video_reels",
                     {"upload_phase": "finish", "video_id": vid,
                      "video_state": "PUBLISHED", "description": caption,
                      "access_token": TOKEN})
        print("Facebook Reel OK:", vid)
        return vid
    except Exception as e:
        print("Facebook Reel skipped:", e)
        return None


def log_post(mid, base, meta):
    mdir = os.path.join(HERE, "metrics"); os.makedirs(mdir, exist_ok=True)
    pj = os.path.join(mdir, "posts.json")
    posts = json.load(open(pj)) if os.path.exists(pj) else []
    posts.append({"id": mid, "date": time.strftime("%Y-%m-%d"), "base": base,
                  "format": "reel", "category": meta.get("category"),
                  "pillar": meta.get("pillar"),
                  "caption": (meta.get("caption_en") or "")[:120]})
    json.dump(posts, open(pj, "w"), indent=1)


def main():
    if not TOKEN:
        raise SystemExit("Missing META_ACCESS_TOKEN.")
    # Guard: one reel per day. We schedule a backup attempt, so skip if already done.
    lr = os.path.join(HERE, "metrics", "last_reel.txt")
    today = ap.cr_today()
    if os.path.exists(lr) and open(lr).read().strip() == today:
        print("Already posted a reel today; skipping."); return
    import cloudinary, cloudinary.uploader
    config_cloudinary()
    clip = next_clip()
    if not clip:
        print("No un-posted clips in Cloudinary. Nothing to do.")
        return
    pid = clip["public_id"]
    video_url = clip["secure_url"]
    note = clip_note(clip)
    print("Clip:", pid)

    learn = ap.performance_brief()
    want = ap.target_pillar()                 # the plan decides which kind of post this reel is
    print("Content plan — this reel's kind:", want)
    meta = caption_with_retry(thumb_bytes(pid), note, ap.TAGS, learn,
                          hint="This caption is for a REEL: 30 to 60 words only (long reel captions reduce "
                               "reach): one little-known true thing about the place, the wildlife or the sport, in "
                               "two or three plain sentences. Only an EXPEDITION reel names the expedition and ends "
                               "with 'Details in the bio.'; every other kind ends on a concrete thing. No tips, no morals.",
                          pillar=want)
    hashtags = " ".join("#" + t.lstrip("#") for t in meta.get("hashtags", []))
    mentions = " ".join(m if m.startswith("@") else "@" + m for m in meta.get("tags", []))
    caption = "\n\n".join(p for p in ap.caption_body(meta) + [mentions, hashtags] if p).strip()

    print("Publishing reel…")
    mid = publish_reel(video_url, caption)
    print("Reel published:", mid)
    publish_fb_reel(video_url, caption)            # cross-post to Facebook Reels

    cloudinary.uploader.add_tag("posted", pid, resource_type="video")
    base = pid.split("/")[-1]
    log_post(mid, base, meta)
    os.makedirs(os.path.join(HERE, "metrics"), exist_ok=True)
    open(os.path.join(HERE, "metrics", "last_reel.txt"), "w").write(today)
    ap.git_setup()
    ap.commit_push(f"Posted reel {base} [skip ci]")
    print("Done.")


def _do_publish_reel(state):
    """Actually publish a reel (IG + FB), tag it posted, log it, announce it live."""
    import cloudinary, cloudinary.uploader
    config_cloudinary()
    video_url, caption, pid = state["video_url"], state["caption"], state["public_id"]
    print("Publishing reel…")
    mid = publish_reel(video_url, caption)
    state["_ig_media_id"] = mid                       # marker: Instagram has it from here on
    print("Reel published:", mid)
    publish_fb_reel(video_url, caption)                # cross-post to Facebook Reels
    try:
        cloudinary.uploader.add_tag("posted", pid, resource_type="video")
    except Exception as e:
        print("tag 'posted' skipped:", e)
    base = state.get("base") or pid.split("/")[-1]
    log_post(mid, base, {"category": state.get("category"), "pillar": state.get("pillar"),
                         "caption_en": state.get("_caption_en", "")})
    os.makedirs(os.path.join(HERE, "metrics"), exist_ok=True)
    open(os.path.join(HERE, "metrics", "last_reel.txt"), "w").write(ap.cr_today())
    perm = ""
    try:
        with urllib.request.urlopen(
                f"https://graph.facebook.com/{V}/{mid}?fields=permalink&access_token={TOKEN}",
                timeout=30) as r:
            perm = (json.loads(r.read().decode()) or {}).get("permalink", "")
    except Exception as e:
        print("permalink skipped:", e)
    ap.rset("last_published", {"base": base, "pillar": state.get("pillar"), "format": "reel",
                               "image": state.get("thumb_url", ""), "media_id": mid,
                               "permalink": perm, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    ap.wa_notify(f"✅ Reel live — {(state.get('pillar') or 'reel').title()}. "
                 + (f"View: {perm}" if perm else "Check Instagram."))
    ap.git_setup()
    ap.commit_push(f"Posted reel {base} [skip ci]")
    print("Done.")


def stage_reel():
    """Find the next clip, caption it, and STAGE it for approval (publish now only if
    auto-approve is on). Never posts on its own."""
    if not TOKEN:
        raise SystemExit("Missing META_ACCESS_TOKEN.")
    meta_token.require("Reel")
    lr = os.path.join(HERE, "metrics", "last_reel.txt")
    today = ap.cr_today()                          # Costa Rica date, not the runner's UTC
    force = os.environ.get("FORCE_POST") == "1"
    if not force and os.path.exists(lr) and open(lr).read().strip() == today:
        print("Already staged/posted a reel today; skipping."); return
    config_cloudinary()
    ing = ap.rget("ingest_video", None)
    if ing and ing.get("public_id"):
        ap.rdel("ingest_video")
        import cloudinary.api, cloudinary.utils
        try: info = cloudinary.api.resource(ing["public_id"], resource_type="video")
        except Exception: info = {}
        # Always hand Instagram an H.264 .mp4 delivery URL. The browser-side compressor
        # may emit .webm, which Instagram will not accept; Cloudinary transcodes on delivery.
        clip = {"public_id": ing["public_id"],
                "secure_url": cloudinary.utils.cloudinary_url(
                    ing["public_id"], resource_type="video", secure=True,
                    format="mp4", video_codec="h264")[0],
                "duration": info.get("duration") or 0}
        print("Ingesting uploaded reel:", ing["public_id"])
    else:
        if not force and ap.late_backup_run(days=("Fri", "Sat")):     # reels go out Fri and Sat
            return
        clip = next_clip()
    if not clip:
        print("No eligible clips (none long enough, or all posted/rejected)."); return
    pid = clip["public_id"]
    dur = float(clip.get("duration") or 0)
    note = clip_note(clip)
    print("Clip:", pid, f"({dur:.1f}s)")
    learn = ap.performance_brief()
    want = ap.target_pillar()                 # the plan decides which kind of post this reel is
    print("Content plan — this reel's kind:", want)
    meta = caption_with_retry(thumb_bytes(pid), note, ap.TAGS, learn,
                          hint="This caption is for a REEL: 30 to 60 words only (long reel captions reduce "
                               "reach): one little-known true thing about the place, the wildlife or the sport, in "
                               "two or three plain sentences. Only an EXPEDITION reel names the expedition and ends "
                               "with 'Details in the bio.'; every other kind ends on a concrete thing. No tips, no morals.",
                          pillar=want)
    hashtags = " ".join("#" + t.lstrip("#") for t in meta.get("hashtags", []))
    mentions = " ".join(m if m.startswith("@") else "@" + m for m in meta.get("tags", []))
    caption = "\n\n".join(p for p in ap.caption_body(meta) + [mentions, hashtags] if p).strip()
    import cloudinary.utils
    thumb_url = cloudinary.utils.cloudinary_url(pid, resource_type="video", format="jpg",
                                                start_offset="1", secure=True)[0]
    state = {"type": "reel", "public_id": pid, "video_url": clip["secure_url"],
             "thumb_url": thumb_url, "duration": round(dur, 1), "caption": caption,
             "pillar": meta.get("pillar"), "category": meta.get("category"),
             "base": pid.split("/")[-1], "status": "pending",
             "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "_caption_en": meta.get("caption_en", "")}
    if (ap.rget("settings", {}) or {}).get("auto_approve"):
        # Owner's rule (Sep 28 2026): with auto-approve ON a reel goes out the moment there
        # is one — no morning hold, never left for the next day.
        print("Auto-approve ON — publishing reel now.")
        try:
            _do_publish_reel(state)
            # (this reel was never stored in the slot — an older undecided reel may still be
            #  waiting there; never wipe it)
        except Exception as e:
            err = str(e)[:300]
            if state.get("_ig_media_id"):
                # Instagram has it; only a follow-up step failed. Finish the bookkeeping so
                # the next reel slot cannot pick the same clip again (never post twice).
                print("Reel is live on Instagram; a follow-up step failed:", err)
                try:
                    import cloudinary.uploader
                    cloudinary.uploader.add_tag("posted", pid, resource_type="video")
                except Exception as e2:
                    print("tag 'posted' skipped again:", e2)
                os.makedirs(os.path.join(HERE, "metrics"), exist_ok=True)
                open(lr, "w").write(today)
                ap.git_setup()
                ap.commit_push(f"Posted reel {state.get('base') or pid} [skip ci]")
                ap.wa_notify(f"⚠️ Reel {state.get('base') or pid} is live on Instagram, but a "
                             f"follow-up step failed ({err}). Bookkeeping was completed, it "
                             f"will not be posted twice.")
            else:
                ap.wa_notify(f"❌ Today's reel ({state.get('base') or pid}) could not be "
                             f"published: {err}. The next reel slot retries automatically.")
                raise
    else:
        _requeue_prev_reel(state)                     # owner's queue rule
        ap.rset("pending_reel", state)
        ap.git_setup()
        open(os.path.join(HERE, "metrics", "last_reel.txt"), "w").write(today)  # don't double-stage
        ap.commit_push("Stage reel for review [skip ci]")
        ap.wa_notify(f"Reel ready to approve — {(meta.get('pillar') or 'reel').title()}, "
                     f"{round(dur, 1)}s. Review & approve: {ap.DASHBOARD_URL}")


def publish_pending_reel():
    """Publish the reel the owner APPROVED on the dashboard (read from Upstash)."""
    meta_token.require("Publish approved reel")
    state = ap.rget("pending_reel")
    if not state or state.get("status") != "approved":
        print("No approved reel to publish."); return
    try:                                              # (morning hold removed Sep 28 2026 — owner's rule)
        _do_publish_reel(state)
    except Exception as e:
        err = str(e)[:300]
        if state.get("_ig_media_id"):
            # Instagram already has the reel — only the follow-up failed. Never retry
            # (double post); free the slot and say what happened.
            ap.wa_notify(f"⚠️ Reel {state.get('base')} is live on Instagram but the follow-up "
                         f"failed ({err}). Check the run: {ap.DASHBOARD_URL}")
            ap.rdel("pending_reel"); _promote_next_reel()
        else:
            # Nothing posted. Hand it back to the owner WITH the reason — the card reappears
            # (Approve = retry, Reject, ↻ New caption) instead of failing silently at 08:05
            # every morning, which is what happened on Sep 11–12 2026.
            state["status"] = "pending"; state.pop("hold_until", None); state["last_error"] = err
            ap.rset("pending_reel", state)
            ap.wa_notify(f"❌ Reel {state.get('base')} could not be published: {err}. "
                         f"It's back on the dashboard — approve again to retry, or reject it. "
                         f"{ap.DASHBOARD_URL}")
        raise SystemExit(1)                       # keep the run red so the alert step fires too
    dec = ap.rget("post_decisions", []) or []
    dec.append({"base": state.get("base"), "pillar": state.get("pillar"), "format": "reel",
                "decision": "approved", "edited": bool(state.get("edited")),
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    ap.rset("post_decisions", dec[-200:])
    ap.rdel("pending_reel")
    _promote_next_reel()                              # next queued reel takes the slot
    print("Published approved reel:", state.get("base"))


def _promote_next_reel():
    q = ap.rget("pending_reel_queue", []) or []
    while q:
        nxt = q.pop(0)
        ap.rset("pending_reel_queue", q)
        if nxt:
            nxt["status"] = "pending"; nxt.pop("hold_until", None)
            ap.rset("pending_reel", nxt)
            ap.wa_notify("Next queued reel is waiting for your approval: " + ap.DASHBOARD_URL)
            print("Promoted queued reel:", nxt.get("base"))
            return
    ap.rset("pending_reel_queue", q)


def _requeue_prev_reel(state):
    """Owner's queue rule ("reel, carousel, post, any type — you queue"): staging a new
    reel never discards the one already in the slot — pending OR approved-and-held — it
    joins pending_reel_queue (FIFO, 5). The held path used to overwrite it: on Sep 10–11
    2026 three evening reels were staged and two vanished."""
    prev = ap.rget("pending_reel")
    if prev and prev.get("status") in ("pending", "approved") and prev.get("base") != state.get("base"):
        q = ap.rget("pending_reel_queue", []) or []
        if not any((p or {}).get("base") == prev.get("base") for p in q):
            prev = dict(prev); prev["status"] = "pending"; prev.pop("hold_until", None)
            q.append(prev)
            ap.rset("pending_reel_queue", q[-5:])
            print("Queued the previous reel:", prev.get("base"))


if __name__ == "__main__":
    import sys
    phase = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if phase == "publish_pending_reel":
        publish_pending_reel()
    elif phase == "all":
        main()                                    # legacy: find + publish immediately
    else:
        stage_reel()
