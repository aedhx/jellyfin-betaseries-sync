#!/usr/bin/env python3
"""
jellyfin-betaseries-sync
Marks episodes and movies as watched on BetaSeries when they are watched in Jellyfin.

Flow: Jellyfin Webhook plugin (PlaybackStop / UserDataSaved, "Send All Properties")
      -> POST /webhook -> BetaSeries API (episodes/watched, movies/movie).

Standard library only. Configuration through environment variables (see README).
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.2.0"
API = "https://api.betaseries.com"
API_VERSION = "3.0"

CID = os.environ.get("BS_CLIENT_ID", "").strip()
CSEC = os.environ.get("BS_CLIENT_SECRET", "").strip()
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")          # e.g. http://192.168.1.10:5090
REDIRECT = os.environ.get("BS_REDIRECT_URI", "").strip() or (PUBLIC_URL + "/auth/callback" if PUBLIC_URL else "")
JF_URL = os.environ.get("JF_URL", "").rstrip("/")
JF_KEY = os.environ.get("JF_API_KEY", "")
USERS = [u.strip().lower() for u in os.environ.get("JF_USERS", "").split(",") if u.strip()]
FALLBACK_DEFAULT = os.environ.get("FALLBACK_TO_DEFAULT", "true").lower() in ("1", "true", "yes")
SYNC_UNWATCH = os.environ.get("SYNC_UNWATCH", "true").lower() in ("1", "true", "yes")
MARK_DOWNLOADED = os.environ.get("MARK_DOWNLOADED", "true").lower() in ("1", "true", "yes")   # ItemAdded -> "downloaded" on BetaSeries
AUTO_FOLLOW = os.environ.get("AUTO_FOLLOW", "true").lower() in ("1", "true", "yes")           # add the show to the account if needed
DOWNLOAD_ACCOUNT = os.environ.get("DOWNLOAD_ACCOUNT", "default").lower()                       # account used for "downloaded" marks
SYNC_RATINGS = os.environ.get("SYNC_RATINGS", "true").lower() in ("1", "true", "yes")         # Jellyfin user rating -> BetaSeries note
DATA = os.environ.get("DATA_DIR", "/data")
PORT = int(os.environ.get("PORT", "5090"))
LOG_FILE = os.path.join(DATA, "sync.log")
TOKENS_DIR = os.path.join(DATA, "tokens")

_recent = {}
_lock = threading.Lock()


# ----------------------------------------------------------------------------- utils
def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 1_000_000:
            os.replace(LOG_FILE, LOG_FILE + ".1")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def token_path(user):
    return os.path.join(TOKENS_DIR, (user or "default").lower() + ".json")


def load_token(user):
    """Token for a Jellyfin username; falls back to 'default' (and to the legacy token.json)."""
    for p in [token_path(user)] + ([token_path("default")] if FALLBACK_DEFAULT else []) + [os.path.join(DATA, "token.json")]:
        try:
            with open(p, encoding="utf-8") as f:
                t = json.load(f)
            if t.get("access_token"):
                return t
        except Exception:
            continue
    return None


def list_tokens():
    out = {}
    try:
        for n in sorted(os.listdir(TOKENS_DIR)):
            if n.endswith(".json"):
                try:
                    with open(os.path.join(TOKENS_DIR, n), encoding="utf-8") as f:
                        out[n[:-5]] = json.load(f).get("login")
                except Exception:
                    out[n[:-5]] = "?"
    except FileNotFoundError:
        pass
    return out


def bs(method, path, params=None, token=None, retries=2):
    """Call the BetaSeries API. Returns (status, json)."""
    url = API + path
    data = None
    if method == "GET" and params:
        url += "?" + urllib.parse.urlencode(params)
    elif params:
        data = urllib.parse.urlencode(params).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("X-BetaSeries-Key", CID)
        req.add_header("X-BetaSeries-Version", API_VERSION)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "jellyfin-betaseries-sync/" + VERSION)
        if token:
            req.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read().decode())
            except Exception:
                body = {}
            if e.code < 500 or attempt == retries:
                return e.code, body
        except Exception as e:  # network error
            if attempt == retries:
                return 0, {"errors": [{"text": str(e)}]}
        time.sleep(2 * (attempt + 1))


def jf(path):
    req = urllib.request.Request(JF_URL + path, headers={"X-Emby-Token": JF_KEY})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


def series_tvdb(item_id, user_id):
    """Series TVDB id via the Jellyfin API (fallback when the episode has no TVDB id)."""
    if not (JF_URL and JF_KEY and item_id and user_id):
        return None
    try:
        it = jf("/Users/%s/Items/%s" % (user_id, item_id))
        sid = it.get("SeriesId")
        if not sid:
            return None
        return (jf("/Users/%s/Items/%s" % (user_id, sid)).get("ProviderIds") or {}).get("Tvdb")
    except Exception as e:
        log("  Jellyfin lookup failed: %s" % e)
        return None


def errors(r):
    return "; ".join(e.get("text", "") for e in (r.get("errors") or [])) if isinstance(r, dict) else ""


# ----------------------------------------------------------------------------- core
def should_handle(p):
    """Decide what to do with a webhook payload. Returns (handle, played) where played is True/False, or "downloaded"."""
    ntype = p.get("NotificationType")
    if p.get("ItemType") not in ("Episode", "Movie"):
        return False, None
    if ntype == "ItemAdded":
        return MARK_DOWNLOADED and p.get("ItemType") == "Episode", "downloaded"
    if ntype == "PlaybackStop":
        return p.get("PlayedToCompletion") is True, True
    if ntype == "UserDataSaved":
        if p.get("SaveReason") == "UpdateUserRating" and SYNC_RATINGS:
            return True, "rating"
        if p.get("SaveReason") not in ("TogglePlayed", "PlaybackFinished"):
            return False, None
        played = bool(p.get("Played", True))
        if not played and not SYNC_UNWATCH:
            return False, None
        return True, played
    return False, None


def find_episode(p, token):
    """BetaSeries episode id for a Jellyfin episode payload (TVDB id, then series TVDB id + S/E)."""
    if p.get("Provider_tvdb"):
        st, r = bs("GET", "/episodes/display", {"thetvdb_id": p["Provider_tvdb"]}, token)
        if st == 200 and (r.get("episode") or {}).get("id"):
            return r["episode"]["id"], r["episode"]
    stv = series_tvdb(p.get("ItemId"), p.get("UserId"))
    if stv:
        st, r = bs("GET", "/shows/episodes", {"thetvdb_id": stv, "season": p.get("SeasonNumber"), "episode": p.get("EpisodeNumber")}, token)
        eps = r.get("episodes") or []
        if eps:
            return eps[0]["id"], eps[0]
    return None, None


def mark_downloaded(p):
    """ItemAdded: flag the episode as downloaded on BetaSeries and follow the show if needed."""
    tok = load_token(DOWNLOAD_ACCOUNT)
    if not tok:
        log("  no BetaSeries token for downloads (account '%s')" % DOWNLOAD_ACCOUNT)
        return
    token = tok["access_token"]
    label = "%s S%sE%s" % (p.get("SeriesName"), p.get("SeasonNumber"), p.get("EpisodeNumber"))
    ep_id, ep = find_episode(p, token)
    if not ep_id:
        log("  not found on BetaSeries: %s" % label)
        return
    show = ep.get("show") or {}
    if AUTO_FOLLOW and show.get("id") and show.get("in_account") is False:
        st, r = bs("POST", "/shows/show", {"id": show["id"]}, token)
        log("  now following '%s' (%s) %s" % (show.get("title"), st, errors(r)))
    st, r = bs("POST", "/episodes/downloaded", {"id": ep_id}, token)
    log("  %s -> downloaded (%s) %s" % (label, st, errors(r)))


def mark(p, played):
    if played == "downloaded":
        return mark_downloaded(p)
    if played == "rating":
        import sync
        return sync.rate(p)
    user = (p.get("NotificationUsername") or "").lower()
    tok = load_token(user)
    if not tok:
        log("  no BetaSeries token for '%s': open %s/auth?user=%s" % (user, PUBLIC_URL or "http://<host>:%d" % PORT, user))
        return
    token = tok["access_token"]
    itype = p.get("ItemType")
    if itype == "Episode":
        label = "%s S%sE%s" % (p.get("SeriesName"), p.get("SeasonNumber"), p.get("EpisodeNumber"))
        ep_id, _ = find_episode(p, token)
        if not ep_id:
            log("  not found on BetaSeries: %s" % label)
            return
        if played:
            st, r = bs("POST", "/episodes/watched", {"id": ep_id, "bulk": "false"}, token)
        else:
            st, r = bs("DELETE", "/episodes/watched", {"id": ep_id}, token)
        log("  %s -> %s (%s) %s" % (label, "watched" if played else "unwatched", st, errors(r)))
    else:
        label = "%s (%s)" % (p.get("Name"), p.get("Year"))
        mid = None
        if p.get("Provider_tmdb"):
            st, r = bs("GET", "/movies/movie", {"tmdb_id": p["Provider_tmdb"]}, token)
            mid = (r.get("movie") or {}).get("id") if st == 200 else None
        if not mid and p.get("Provider_imdb"):
            st, r = bs("GET", "/movies/movie", {"imdb_id": p["Provider_imdb"]}, token)
            mid = (r.get("movie") or {}).get("id") if st == 200 else None
        if not mid:
            log("  not found on BetaSeries: %s" % label)
            return
        st, r = bs("POST", "/movies/movie", {"id": mid, "state": 1 if played else 0}, token)
        log("  %s -> %s (%s) %s" % (label, "watched" if played else "unwatched", st, errors(r)))


def tasks_summary():
    try:
        import sync
        last = sync.load_state().get("last_run", {})
        return ", ".join("%s%s" % (k, " (last: %s)" % last[k] if k in last else "") for k, v in sync.ENABLED.items() if v) or "none enabled"
    except Exception as e:
        return "unavailable: %s" % e


# ----------------------------------------------------------------------------- http
INDEX = """<!doctype html><meta charset="utf-8"><title>jellyfin-betaseries-sync</title>
<style>body{font:15px system-ui;margin:2em auto;max-width:720px;color:#222}code{background:#eee;padding:2px 5px;border-radius:4px}
.ok{color:#2a7}.ko{color:#c33}table{border-collapse:collapse}td,th{padding:6px 12px;border-bottom:1px solid #ddd;text-align:left}</style>
<h1>jellyfin-betaseries-sync <small>v%(version)s</small></h1>
<p>Client key: <b class="%(cfgcls)s">%(cfg)s</b> &middot; Redirect URI: <code>%(redirect)s</code></p>
<h2>Linked accounts</h2>%(table)s
<p>Link a Jellyfin user: <code>%(base)s/auth?user=&lt;jellyfin username&gt;</code> &mdash; or <a href="/auth">link a default account</a> used for every user.</p>
<h2>Scheduled tasks</h2><p>%(tasks)s &middot; <a href="/tasks">details</a></p>
<h2>Recent activity</h2><pre>%(log)s</pre>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/health":
            toks = list_tokens()
            self._send(200, json.dumps({"ok": True, "version": VERSION, "configured": bool(CID and CSEC), "accounts": toks}), "application/json")
        elif u.path == "/auth":
            if not CID or not REDIRECT:
                self._send(500, "BS_CLIENT_ID / PUBLIC_URL missing in environment")
                return
            user = (q.get("user") or ["default"])[0].lower()
            url = "https://www.betaseries.com/authorize?" + urllib.parse.urlencode({"client_id": CID, "redirect_uri": REDIRECT, "state": user})
            self.send_response(302)
            self.send_header("Location", url)
            self.end_headers()
        elif u.path == "/auth/callback":
            code = (q.get("code") or [""])[0]
            user = (q.get("state") or ["default"])[0].lower()
            st, r = bs("POST", "/members/access_token", {"client_id": CID, "client_secret": CSEC, "redirect_uri": REDIRECT, "code": code})
            token = r.get("access_token") or r.get("token")
            if st == 200 and token:
                login = (r.get("user") or {}).get("login")
                if not login:
                    st2, me = bs("GET", "/members/infos", {"summary": "true"}, token)
                    login = (me.get("member") or {}).get("login") if st2 == 200 else None
                os.makedirs(TOKENS_DIR, exist_ok=True)
                with open(token_path(user), "w", encoding="utf-8") as f:
                    json.dump({"access_token": token, "login": login, "linked_at": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
                try:
                    os.chmod(token_path(user), 0o600)
                except Exception:
                    pass
                log("linked Jellyfin user '%s' to BetaSeries account '%s'" % (user, login))
                self._send(200, "<h2>BetaSeries account <b>%s</b> linked to Jellyfin user <b>%s</b>.</h2><p>You can close this page.</p>" % (login, user))
            else:
                self._send(400, "<h2>Authorization failed</h2><pre>%s</pre>" % json.dumps(r, indent=1))
        elif u.path == "/tasks":
            import sync
            st = sync.load_state().get("last_run", {})
            self._send(200, json.dumps({"enabled": sync.ENABLED, "last_run": st, "interval_minutes": sync.INTERVAL}, indent=1), "application/json")
        elif u.path == "/log":
            try:
                with open(LOG_FILE, encoding="utf-8") as f:
                    body = f.read()[-20000:]
            except Exception:
                body = ""
            self._send(200, body, "text/plain; charset=utf-8")
        elif u.path == "/":
            toks = list_tokens()
            rows = "".join("<tr><td>%s</td><td>%s</td></tr>" % (k, v) for k, v in toks.items()) or "<tr><td colspan=2><i>none yet</i></td></tr>"
            try:
                with open(LOG_FILE, encoding="utf-8") as f:
                    tail = "\n".join(f.read().splitlines()[-15:])
            except Exception:
                tail = ""
            self._send(200, INDEX % {"version": VERSION, "cfg": "configured" if CID and CSEC else "MISSING", "cfgcls": "ok" if CID and CSEC else "ko",
                                     "redirect": REDIRECT or "(set PUBLIC_URL)", "table": "<table><tr><th>Jellyfin user</th><th>BetaSeries login</th></tr>%s</table>" % rows,
                                     "base": PUBLIC_URL or "http://<host>:%d" % PORT, "log": tail, "tasks": tasks_summary()})
        else:
            self._send(404, "not found")

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/tasks/run":
            import sync
            name = (urllib.parse.parse_qs(u.query).get("task") or [""])[0]
            if name not in sync.TASKS:
                self._send(400, "unknown task; one of: %s" % ", ".join(sync.TASKS))
                return
            threading.Thread(target=sync.run_task, args=(name, True), daemon=True).start()
            self._send(202, "task %s started, see /log" % name, "text/plain")
            return
        if u.path != "/webhook":
            self._send(404, "not found")
            return
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        self._send(200, "ok", "text/plain")
        try:
            p = json.loads(raw.decode() or "{}")
        except Exception:
            log("unreadable payload")
            return
        user = (p.get("NotificationUsername") or "").lower()
        if USERS and user not in USERS:
            return
        handle, played = should_handle(p)
        if not handle:
            return
        key = (user, p.get("ItemId"), played)
        with _lock:
            now = time.time()
            for k in [k for k, t in _recent.items() if now - t > 600]:
                _recent.pop(k, None)
            if key in _recent:
                return
            _recent[key] = now
        log("%s | %s | %s %s" % (p.get("NotificationType"), user or "?", p.get("ItemType"), p.get("SeriesName") or p.get("Name")))
        threading.Thread(target=mark, args=(p, played), daemon=True).start()


if __name__ == "__main__":
    os.makedirs(TOKENS_DIR, exist_ok=True)
    log("jellyfin-betaseries-sync %s listening on :%d | key=%s | accounts=%s" % (VERSION, PORT, "ok" if CID and CSEC else "MISSING", list(list_tokens())))
    import sync
    sync.start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
