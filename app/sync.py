"""
Scheduled synchronisations between BetaSeries, Jellyfin, Seerr and Sonarr.
Imported by app.py. Every task is optional (see README) and idempotent.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import app as core  # shared helpers: bs(), jf(), log(), tokens

SEERR_URL = os.environ.get("SEERR_URL", "").rstrip("/")
SEERR_KEY = os.environ.get("SEERR_API_KEY", "")
SONARR_URL = os.environ.get("SONARR_URL", "").rstrip("/")
SONARR_KEY = os.environ.get("SONARR_API_KEY", "")
RADARR_URL = os.environ.get("RADARR_URL", "").rstrip("/")
RADARR_KEY = os.environ.get("RADARR_API_KEY", "")
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
DEFAULT_JF_USER = os.environ.get("DEFAULT_JELLYFIN_USER", "").lower()   # Jellyfin user behind the "default" BetaSeries account
INTERVAL = int(os.environ.get("SYNC_INTERVAL_MINUTES", "60"))
PLAYLIST_NAME = os.environ.get("PLAYLIST_NAME", "À voir (BetaSeries)")

ENABLED = {
    "import_watched": os.environ.get("IMPORT_WATCHED", "true").lower() in ("1", "true", "yes"),
    "follows_to_seerr": os.environ.get("FOLLOWS_TO_SEERR", "false").lower() in ("1", "true", "yes"),
    "archive_to_sonarr": os.environ.get("ARCHIVE_TO_SONARR", "false").lower() in ("1", "true", "yes"),
    "wishlist_to_seerr": os.environ.get("WISHLIST_TO_SEERR", "false").lower() in ("1", "true", "yes"),
    "next_up_playlist": os.environ.get("NEXT_UP_PLAYLIST", "true").lower() in ("1", "true", "yes"),
    "weekly_digest": os.environ.get("WEEKLY_DIGEST", "false").lower() in ("1", "true", "yes"),
}
STATE_FILE = os.path.join(core.DATA, "state.json")
_state_lock = threading.Lock()


# ----------------------------------------------------------------------------- state / http helpers
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(st):
    with _state_lock:
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        os.replace(tmp, STATE_FILE)


def http(method, url, headers=None, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Accept": "application/json"}
    if body is not None:
        h["Content-Type"] = "application/json"
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}
    except Exception as e:
        return 0, {"error": str(e)}


def jf_get(path, params=None):
    url = core.JF_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
    return http("GET", url, {"X-Emby-Token": core.JF_KEY})


def jf_post(path, params=None, body=None):
    url = core.JF_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
    return http("POST", url, {"X-Emby-Token": core.JF_KEY}, body)


def jf_delete(path, params=None):
    url = core.JF_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
    return http("DELETE", url, {"X-Emby-Token": core.JF_KEY})


def seerr(method, path, body=None):
    return http(method, SEERR_URL + "/api/v1" + path, {"X-Api-Key": SEERR_KEY}, body)


def arr(base, key, method, path, body=None):
    return http(method, base + "/api/v3" + path, {"X-Api-Key": key}, body)


def telegram(text):
    if not (TG_TOKEN and TG_CHAT):
        return
    http("POST", "https://api.telegram.org/bot%s/sendMessage" % TG_TOKEN, body={"chat_id": TG_CHAT, "text": text, "disable_web_page_preview": True})


# ----------------------------------------------------------------------------- jellyfin index
def jf_users():
    st, users = jf_get("/Users")
    return {u["Name"].lower(): u["Id"] for u in users} if st == 200 else {}


def jf_user_for_account(account, users):
    """Jellyfin user id behind a linked BetaSeries account name."""
    if account == "default":
        name = DEFAULT_JF_USER or (next(iter(users)) if len(users) == 1 else "")
        return users.get(name)
    return users.get(account)


def jf_index(user_id):
    """Index of the user's library: tvdb episode id -> item, tmdb movie id -> item, series tvdb -> series id."""
    idx = {"ep": {}, "movie": {}, "series": {}}
    for kind, key in (("Episode", "ep"), ("Movie", "movie"), ("Series", "series")):
        start = 0
        while True:
            st, r = jf_get("/Users/%s/Items" % user_id, {"IncludeItemTypes": kind, "Recursive": "true", "Fields": "ProviderIds,SeriesId,UserData", "StartIndex": start, "Limit": 500})
            if st != 200:
                break
            for it in r.get("Items", []):
                pid = it.get("ProviderIds") or {}
                p = pid.get("Tvdb") if kind != "Movie" else pid.get("Tmdb")
                if p:
                    idx[key][str(p)] = it
            start += 500
            if start >= r.get("TotalRecordCount", 0):
                break
    return idx


def jf_mark_played(uid, user_name, item_id):
    """Mark an item played in Jellyfin and pre-register the echo so the webhook does not send it back to BetaSeries."""
    with core._lock:
        core._recent[(user_name, item_id, True)] = time.time()
    st, _ = jf_post("/Users/%s/PlayedItems/%s" % (uid, item_id))
    return st in (200, 204)


# ----------------------------------------------------------------------------- tasks
def task_import_watched():
    """BetaSeries -> Jellyfin: mark as played in Jellyfin what is seen on BetaSeries (never un-marks)."""
    users = jf_users()
    total = 0
    for account, token in linked_accounts().items():
        uid = jf_user_for_account(account, users)
        if not uid:
            core.log("  import_watched: no Jellyfin user for account '%s' (set DEFAULT_JELLYFIN_USER)" % account)
            continue
        uname = next((n for n, i in users.items() if i == uid), "")
        idx = jf_index(uid)
        marked = 0
        # episodes: one BetaSeries call per series present in Jellyfin
        for tvdb, series in idx["series"].items():
            st, r = core.bs("GET", "/shows/episodes", {"thetvdb_id": tvdb}, token)
            if st != 200:
                continue
            for ep in r.get("episodes") or []:
                if not (ep.get("user") or {}).get("seen"):
                    continue
                it = idx["ep"].get(str(ep.get("thetvdb_id")))
                if it and not (it.get("UserData") or {}).get("Played"):
                    marked += jf_mark_played(uid, uname, it["Id"])
        # movies seen on BetaSeries
        start = 0
        while True:
            st, r = core.bs("GET", "/movies/member", {"state": 1, "start": start, "limit": 200}, token)
            movies = r.get("movies") or [] if st == 200 else []
            for m in movies:
                it = idx["movie"].get(str(m.get("tmdb_id")))
                if it and not (it.get("UserData") or {}).get("Played"):
                    marked += jf_mark_played(uid, uname, it["Id"])
            if len(movies) < 200:
                break
            start += 200
        core.log("  import_watched [%s]: %d item(s) marked played in Jellyfin" % (account, marked))
        total += marked
    return total


def _tmdb_for_show(show, token):
    tmdb = show.get("themoviedb_id") or show.get("tmdb_id")
    if tmdb:
        return tmdb
    if SONARR_URL and show.get("thetvdb_id"):
        st, r = arr(SONARR_URL, SONARR_KEY, "GET", "/series/lookup?term=tvdb:%s" % show["thetvdb_id"])
        if st == 200 and r:
            return r[0].get("tmdbId")
    return None


def task_follows_to_seerr():
    """New shows followed on BetaSeries -> Seerr request (baseline on first run, then only new follows)."""
    if not (SEERR_URL and SEERR_KEY):
        return 0
    state = load_state()
    done = 0
    for account, token in linked_accounts().items():
        st, r = core.bs("GET", "/shows/member", {"order": "last_seen"}, token)
        if st != 200:
            continue
        shows = [s for s in r.get("shows") or [] if not (s.get("user") or {}).get("archived")]
        key = "follows_seen_" + account
        seen = set(state.get(key) or [])
        if not seen:  # first run: baseline, request nothing
            state[key] = [s["id"] for s in shows]
            save_state(state)
            core.log("  follows_to_seerr [%s]: baseline of %d followed shows recorded" % (account, len(shows)))
            continue
        for s in shows:
            if s["id"] in seen:
                continue
            tmdb = _tmdb_for_show(s, token)
            if tmdb:
                st2, res = seerr("POST", "/request", {"mediaType": "tv", "mediaId": int(tmdb), "seasons": "all"})
                core.log("  follows_to_seerr [%s]: '%s' -> Seerr %s %s" % (account, s.get("title"), st2, (res.get("message") or "") if isinstance(res, dict) else ""))
                if st2 in (200, 201, 409):
                    done += 1
            else:
                core.log("  follows_to_seerr [%s]: no TMDB id for '%s', skipped" % (account, s.get("title")))
            seen.add(s["id"])
        state[key] = sorted(seen)
        save_state(state)
    return done


def task_archive_to_sonarr():
    """Shows archived on BetaSeries -> unmonitored in Sonarr."""
    if not (SONARR_URL and SONARR_KEY):
        return 0
    st, series = arr(SONARR_URL, SONARR_KEY, "GET", "/series")
    if st != 200:
        return 0
    by_tvdb = {str(s["tvdbId"]): s for s in series}
    done = 0
    for account, token in linked_accounts().items():
        st, r = core.bs("GET", "/shows/member", {"status": "archived"}, token)
        if st != 200:
            continue
        for s in r.get("shows") or []:
            if not (s.get("user") or {}).get("archived"):
                continue
            so = by_tvdb.get(str(s.get("thetvdb_id")))
            if so and so.get("monitored"):
                so["monitored"] = False
                st2, _ = arr(SONARR_URL, SONARR_KEY, "PUT", "/series/%d" % so["id"], so)
                core.log("  archive_to_sonarr [%s]: '%s' unmonitored (%s)" % (account, so["title"], st2))
                done += 1
    return done


def task_wishlist_to_seerr():
    """Movies 'to see' on BetaSeries -> Seerr request (baseline on first run)."""
    if not (SEERR_URL and SEERR_KEY):
        return 0
    state = load_state()
    done = 0
    for account, token in linked_accounts().items():
        st, r = core.bs("GET", "/movies/member", {"state": 0, "limit": 500}, token)
        if st != 200:
            continue
        movies = r.get("movies") or []
        key = "wishlist_seen_" + account
        seen = set(state.get(key) or [])
        if not seen:
            state[key] = [m["id"] for m in movies]
            save_state(state)
            core.log("  wishlist_to_seerr [%s]: baseline of %d movies to see recorded" % (account, len(movies)))
            continue
        for m in movies:
            if m["id"] in seen:
                continue
            if m.get("tmdb_id"):
                st2, res = seerr("POST", "/request", {"mediaType": "movie", "mediaId": int(m["tmdb_id"])})
                core.log("  wishlist_to_seerr [%s]: '%s' -> Seerr %s %s" % (account, m.get("title"), st2, (res.get("message") or "") if isinstance(res, dict) else ""))
                if st2 in (200, 201, 409):
                    done += 1
            seen.add(m["id"])
        state[key] = sorted(seen)
        save_state(state)
    return done


def task_next_up_playlist():
    """Jellyfin playlist with the next unseen episode of every BetaSeries show that is in the library."""
    users = jf_users()
    done = 0
    for account, token in linked_accounts().items():
        uid = jf_user_for_account(account, users)
        if not uid:
            continue
        st, r = core.bs("GET", "/episodes/list", {"limit": 1}, token)
        if st != 200:
            continue
        idx = jf_index(uid)
        wanted = []
        for show in r.get("shows") or []:
            for ep in show.get("unseen") or []:
                it = idx["ep"].get(str(ep.get("thetvdb_id")))
                if it:
                    wanted.append(it["Id"])
                break
        # find or create playlist
        st, pl = jf_get("/Users/%s/Items" % uid, {"IncludeItemTypes": "Playlist", "Recursive": "true", "SearchTerm": PLAYLIST_NAME})
        pid = next((p["Id"] for p in (pl.get("Items") or []) if p["Name"] == PLAYLIST_NAME), None) if st == 200 else None
        if not pid:
            st, res = jf_post("/Playlists", body={"Name": PLAYLIST_NAME, "Ids": wanted, "UserId": uid, "MediaType": "Video"})
            core.log("  next_up_playlist [%s]: playlist created with %d episode(s) (%s)" % (account, len(wanted), st))
            done += len(wanted)
            continue
        st, cur = jf_get("/Playlists/%s/Items" % pid, {"UserId": uid, "Fields": "Id"})
        entries = cur.get("Items") or [] if st == 200 else []
        current_ids = [e["Id"] for e in entries]
        if current_ids != wanted:
            if entries:
                jf_delete("/Playlists/%s/Items" % pid, {"EntryIds": ",".join(e["PlaylistItemId"] for e in entries)})
            if wanted:
                jf_post("/Playlists/%s/Items" % pid, {"Ids": ",".join(wanted), "UserId": uid})
            core.log("  next_up_playlist [%s]: playlist updated, %d episode(s)" % (account, len(wanted)))
        done += len(wanted)
    return done


def task_weekly_digest():
    """Weekly Telegram digest: new/trending shows on BetaSeries that are not in Sonarr."""
    if not (TG_TOKEN and TG_CHAT):
        return 0
    in_sonarr = set()
    if SONARR_URL:
        st, series = arr(SONARR_URL, SONARR_KEY, "GET", "/series")
        if st == 200:
            in_sonarr = {str(s["tvdbId"]) for s in series}
    lines = []
    for account, token in list(linked_accounts().items())[:1]:
        st, r = core.bs("GET", "/shows/discover", {"limit": 15, "type": "new"}, token)
        for s in (r.get("shows") or []) if st == 200 else []:
            if str(s.get("thetvdb_id")) in in_sonarr:
                continue
            genres = ", ".join(list((s.get("genres") or {}).values())[:2]) if isinstance(s.get("genres"), dict) else ""
            lines.append("• %s (%s) %s" % (s.get("title"), (s.get("creation") or "?"), ("- " + genres) if genres else ""))
    if lines:
        telegram("📺 BetaSeries, nouveautés de la semaine qui ne sont pas sur le NAS :\n" + "\n".join(lines[:12]))
    return len(lines)


def rate(payload):
    """UserDataSaved with reason UpdateUserRating -> BetaSeries note (1..5)."""
    user = (payload.get("NotificationUsername") or "").lower()
    tok = core.load_token(user)
    if not tok:
        return
    token = tok["access_token"]
    st, it = jf_get("/Users/%s/Items/%s" % (payload.get("UserId"), payload.get("ItemId")))
    if st != 200:
        return
    ud = it.get("UserData") or {}
    rating = ud.get("Rating")
    if rating is None:
        if ud.get("Likes") is True:
            rating = 8
        elif ud.get("Likes") is False:
            rating = 3
        else:
            return
    note = max(1, min(5, int(round(float(rating) / 2.0))))
    if payload.get("ItemType") == "Episode":
        ep_id, _ = core.find_episode(payload, token)
        if ep_id:
            st, r = core.bs("POST", "/episodes/note", {"id": ep_id, "note": note}, token)
            core.log("  rating %s S%sE%s -> %d/5 (%s)" % (payload.get("SeriesName"), payload.get("SeasonNumber"), payload.get("EpisodeNumber"), note, st))
    elif payload.get("ItemType") == "Movie" and payload.get("Provider_tmdb"):
        st, r = core.bs("GET", "/movies/movie", {"tmdb_id": payload["Provider_tmdb"]}, token)
        mid = (r.get("movie") or {}).get("id") if st == 200 else None
        if mid:
            st, r = core.bs("POST", "/movies/note", {"id": mid, "note": note}, token)
            core.log("  rating %s -> %d/5 (%s)" % (payload.get("Name"), note, st))


# ----------------------------------------------------------------------------- scheduler
TASKS = {
    "import_watched": (task_import_watched, INTERVAL),
    "follows_to_seerr": (task_follows_to_seerr, INTERVAL),
    "archive_to_sonarr": (task_archive_to_sonarr, INTERVAL),
    "wishlist_to_seerr": (task_wishlist_to_seerr, INTERVAL),
    "next_up_playlist": (task_next_up_playlist, INTERVAL),
    "weekly_digest": (task_weekly_digest, 7 * 24 * 60),
}
_running = set()


def linked_accounts():
    out = {}
    for name in core.list_tokens():
        tok = core.load_token(name)
        if tok:
            out[name] = tok["access_token"]
    return out


def run_task(name, force=False):
    fn, _ = TASKS[name]
    if name in _running:
        return "already running"
    if not force and not ENABLED.get(name):
        return "disabled"
    _running.add(name)
    t0 = time.time()
    try:
        core.log("task %s: start" % name)
        n = fn()
        core.log("task %s: done, %s item(s) in %.0fs" % (name, n, time.time() - t0))
        st = load_state()
        st.setdefault("last_run", {})[name] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_state(st)
        return "ok (%s)" % n
    except Exception as e:
        core.log("task %s: ERROR %s" % (name, e))
        return "error: %s" % e
    finally:
        _running.discard(name)


def scheduler():
    time.sleep(20)
    while True:
        st = load_state().get("last_run", {})
        for name, (fn, every) in TASKS.items():
            if not ENABLED.get(name):
                continue
            last = st.get(name)
            due = True
            if last:
                try:
                    due = time.time() - time.mktime(time.strptime(last, "%Y-%m-%d %H:%M:%S")) >= every * 60
                except Exception:
                    due = True
            if due and core.JF_URL and core.JF_KEY:
                threading.Thread(target=run_task, args=(name,), daemon=True).start()
                time.sleep(5)
        time.sleep(60)


def start():
    enabled = [k for k, v in ENABLED.items() if v]
    core.log("scheduled tasks: %s (every %d min)" % (", ".join(enabled) or "none", INTERVAL))
    threading.Thread(target=scheduler, daemon=True).start()
