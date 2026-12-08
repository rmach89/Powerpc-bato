#!/usr/bin/env python3
"""More box art and game details for Power Macintosh games, after LaunchBox
and MobyGames:

  artsources.py igdb [--mac-only|--other-only] [--force] [game.sheep ...]
      IGDB (Twitch's game database). Needs a free Twitch app: client_id and
      client_secret in /userdata/system/configs/sheepshaver/igdb.conf
  artsources.py garden [--force] [game.sheep ...]
      Macintosh Garden (classic Mac games; no key). Reads the game's page.
  artsources.py steamgriddb [--force] [game.sheep ...]
      SteamGridDB: a cover for games that still have none, plus a logo and
      background art for every game missing them. Needs a free API key in
      /userdata/system/configs/sheepshaver/steamgriddb.conf
  artsources.py check-igdb <client_id> <client_secret>    exit 0 ok, 3 refused, 4 unreachable
  artsources.py check-steamgriddb <key>                   the same

Games that already have box art are skipped (unless --force). The Power Mac
Scraper (scrape) runs these in order: Mac art from every source first, then
other platforms' art for games still without any.
"""

import difflib
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mobygames as mg  # noqa: E402  (shared game-list and image helpers)

CONF_DIR = os.path.dirname(mg.CONF)
IGDB_CONF = os.path.join(CONF_DIR, "igdb.conf")
IGDB_TOKEN = os.path.join(CONF_DIR, "igdb-token.json")
SGDB_CONF = os.path.join(CONF_DIR, "steamgriddb.conf")
IGDB_MAC = 14                       # IGDB's platform id for the Mac
SGDB_API = "https://www.steamgriddb.com/api/v2"
GARDEN = "https://macintoshgarden.org"


class SourceError(Exception):
    pass


# ---------------------------------------------------------------- shared

def read_kv(path):
    out = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    return out


def http(url, data=None, headers=None, timeout=30):
    h = {"User-Agent": mg.USER_AGENT}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def score(want, title):
    a, b = mg.norm(want), mg.norm(title)
    if not a or not b:
        return 0.0
    return 2.0 if a == b else difflib.SequenceMatcher(None, a, b).ratio()


def game_files(names):
    if names:
        return [os.path.basename(n) for n in names]
    return sorted(f for f in os.listdir(mg.ROMS)
                  if f.lower().endswith(".sheep") and f.lower() not in mg.SKIP and not f.startswith("."))


def wanted_name(node, filename):
    return mg.clean_title((node.findtext("name") if node is not None else None)
                          or os.path.splitext(filename)[0])


def save_media(base, key, url):
    if not url:
        return None
    os.makedirs(mg.IMAGES, exist_ok=True)
    dest = os.path.join(mg.IMAGES, "%s-%s%s" % (base, key, mg.ext_of(url)))
    return mg.download(url, dest)


def make_box3d(base, media):
    if "front" not in media:
        return
    box = os.path.join(mg.IMAGES, "%s-box3d.png" % base)
    cmd = [sys.executable, os.path.join(HERE, "box3d.py"), media["front"], box]
    if "spine" in media:
        cmd += ["--spine", media["spine"]]
    if "back" in media:
        cmd += ["--back", media["back"]]
    if subprocess.call(cmd) == 0:
        media["box3d"] = box


def write_fields(node, media, info, force, image_pref="box3d"):
    rel = lambda p: "./images/" + os.path.basename(p) if p else None
    for tag in ("name", "desc", "releasedate", "developer", "publisher", "genre", "players", "rating"):
        mg.set_field(node, tag, info.get(tag), force)
    shown = {"box3d": media.get("box3d") or media.get("front"), "front": media.get("front"),
             "screenshot": media.get("screenshot")}.get(image_pref) or media.get("screenshot")
    mg.set_image(node, rel(shown), force)
    mg.set_field(node, "thumbnail", rel(media.get("front")), force)
    mg.set_field(node, "boxart", rel(media.get("box3d")), force)
    mg.set_field(node, "boxback", rel(media.get("back")), force)
    mg.set_field(node, "fanart", rel(media.get("fanart") or media.get("screenshot")), force)
    mg.set_field(node, "marquee", rel(media.get("logo")), force)
    mg.set_field(node, "wheel", rel(media.get("logo")), force)


def image_pref():
    return mg.read_conf().get("image", "box3d")


def run_games(label, args, one):
    """Run one(tree, node, filename, name, force) -> bool for each game that
    has no box art yet (or all with --force)."""
    force = "--force" in args
    names = [a for a in args if not a.startswith("--")]
    tree = mg.load_gamelist()
    done = 0
    for f in game_files(names):
        node = mg.entry_for(tree, f, create=False)
        if node is not None and not force and node.findtext("thumbnail"):
            continue
        try:
            if one(tree, node, f, wanted_name(node, f), force):
                done += 1
                mg.save_gamelist(tree)
        except SourceError:
            raise
        except Exception as e:  # noqa: BLE001 - one game must not stop the rest
            print("  %s: %s" % (f, e))
    mg.save_gamelist(tree)
    print("Done: %d game(s) from %s." % (done, label))
    return done


# ---------------------------------------------------------------- IGDB

def igdb_token(client_id, secret, refresh=False):
    if not refresh:
        try:
            with open(IGDB_TOKEN) as f:
                t = json.load(f)
            if t.get("client_id") == client_id and t.get("expires", 0) > time.time() + 3600:
                return t["token"]
        except (OSError, ValueError, KeyError):
            pass
    url = "https://id.twitch.tv/oauth2/token?" + urllib.parse.urlencode(
        {"client_id": client_id, "client_secret": secret, "grant_type": "client_credentials"})
    try:
        data = json.loads(http(url, data=b""))
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            raise SourceError("Twitch refused the IGDB client id / secret (HTTP %d). Check %s." % (e.code, IGDB_CONF))
        raise SourceError("Twitch error HTTP %d" % e.code)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SourceError("cannot reach Twitch: %s" % e)
    os.makedirs(CONF_DIR, exist_ok=True)
    with open(IGDB_TOKEN, "w") as f:
        json.dump({"client_id": client_id, "token": data["access_token"],
                   "expires": time.time() + int(data.get("expires_in", 0))}, f)
    return data["access_token"]


class Igdb:
    def __init__(self, client_id, secret):
        self.id, self.secret = client_id, secret
        self.token = igdb_token(client_id, secret)
        self.last = 0.0

    def query(self, endpoint, body):
        for attempt in range(3):
            wait = self.last + 0.3 - time.time()       # 4 requests a second allowed
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            try:
                return json.loads(http("https://api.igdb.com/v4/" + endpoint, data=body.encode(),
                                       headers={"Client-ID": self.id, "Authorization": "Bearer " + self.token}))
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0:
                    self.token = igdb_token(self.id, self.secret, refresh=True)
                    continue
                if e.code == 429:
                    time.sleep(2)
                    continue
                raise SourceError("IGDB error HTTP %d" % e.code)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt == 2:
                    raise SourceError("cannot reach IGDB: %s" % e)
                time.sleep(2)
        return []

    def find(self, name, mac):
        q = name.replace('"', " ")
        body = ('search "%s"; fields name,alternative_names.name,summary,first_release_date,'
                'genres.name,involved_companies.company.name,involved_companies.developer,'
                'involved_companies.publisher,cover.image_id,screenshots.image_id,artworks.image_id,'
                'total_rating,platforms,game_modes.name; limit 25;' % q)
        if mac:
            body += " where platforms = (%d);" % IGDB_MAC
        best, best_s = None, 0.0
        for g in self.query("games", body) or []:
            titles = [g.get("name", "")] + [a.get("name", "") for a in g.get("alternative_names") or []]
            s = max(score(name, t) for t in titles)
            if s > best_s:
                best, best_s = g, s
        return best if best_s >= (0.86 if mac else 0.95) else None


def igdb_img(image_id, size):
    return "https://images.igdb.com/igdb/image/upload/t_%s/%s.jpg" % (size, image_id) if image_id else None


def run_igdb(args):
    conf = read_kv(IGDB_CONF)
    cid, secret = conf.get("client_id"), conf.get("client_secret")
    if not cid or not secret:
        print("IGDB skipped: no client_id / client_secret in %s" % IGDB_CONF)
        return 0
    mac = "--other-only" not in args
    api = Igdb(cid, secret)
    pref = image_pref()

    def one(tree, node, filename, name, force):
        g = api.find(name, mac)
        if not g:
            print("%s: \"%s\" not found in IGDB%s." % (filename, name, " (Mac)" if mac else ""))
            return False
        print("%s: %s (IGDB %s%s)" % (filename, g.get("name"), g.get("id"), "" if mac else ", other platform"))
        base = os.path.splitext(filename)[0]
        media = {}
        for key, url in (("front", igdb_img((g.get("cover") or {}).get("image_id"), "cover_big_2x")),
                         ("screenshot", igdb_img(((g.get("screenshots") or [{}])[0]).get("image_id"), "screenshot_huge")),
                         ("fanart", igdb_img(((g.get("artworks") or [{}])[0]).get("image_id"), "1080p"))):
            got = save_media(base, key, url)
            if got:
                media[key] = got
        make_box3d(base, media)
        comps = g.get("involved_companies") or []
        date = None
        if g.get("first_release_date"):
            date = time.strftime("%Y%m%dT000000", time.gmtime(g["first_release_date"]))
        modes = " ".join(m.get("name", "") for m in g.get("game_modes") or [])
        info = {
            "name": g.get("name"), "desc": g.get("summary"), "releasedate": date,
            "developer": ", ".join(c["company"]["name"] for c in comps if c.get("developer") and c.get("company")),
            "publisher": ", ".join(c["company"]["name"] for c in comps if c.get("publisher") and c.get("company")),
            "genre": ", ".join(x.get("name", "") for x in g.get("genres") or []),
            "players": "1-4" if "Multiplayer" in modes else ("1" if modes else None),
            "rating": "%.2f" % (g["total_rating"] / 100.0) if g.get("total_rating") else None,
        }
        if node is None:
            node = mg.entry_for(tree, filename)
        write_fields(node, media, info, force, pref)
        print("  saved: %s" % ", ".join(sorted(media)))
        return bool(media)

    return run_games("IGDB", args, one)


def check_igdb(cid, secret):
    url = "https://id.twitch.tv/oauth2/token?" + urllib.parse.urlencode(
        {"client_id": cid, "client_secret": secret, "grant_type": "client_credentials"})
    try:
        http(url, data=b"", timeout=20)
        return 0
    except urllib.error.HTTPError as e:
        return 3 if e.code in (400, 401, 403) else 4
    except (urllib.error.URLError, TimeoutError, OSError):
        return 4


# ---------------------------------------------------------------- SteamGridDB

class Sgdb:
    def __init__(self, key):
        self.key = key

    def get(self, path):
        try:
            data = json.loads(http(SGDB_API + path, headers={"Authorization": "Bearer " + self.key}))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise SourceError("SteamGridDB refused the API key (HTTP %d). Check %s." % (e.code, SGDB_CONF))
            if e.code == 404:
                return []
            raise SourceError("SteamGridDB error HTTP %d" % e.code)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SourceError("cannot reach SteamGridDB: %s" % e)
        time.sleep(0.25)
        return data.get("data") or [] if data.get("success") else []

    def find(self, name):
        best, best_s = None, 0.0
        for g in self.get("/search/autocomplete/" + urllib.parse.quote(name)):
            s = score(name, g.get("name", ""))
            if s > best_s:
                best, best_s = g, s
        return best if best_s >= 0.9 else None

    def first(self, path):
        items = self.get(path)
        return items[0].get("url") if items else None


def run_steamgriddb(args):
    key = read_kv(SGDB_CONF).get("api_key")
    if not key:
        print("SteamGridDB skipped: no api_key in %s" % SGDB_CONF)
        return 0
    api = Sgdb(key)
    force = "--force" in args
    names = [a for a in args if not a.startswith("--")]
    pref = image_pref()
    tree = mg.load_gamelist()
    done = 0
    for f in game_files(names):
        node = mg.entry_for(tree, f, create=False)
        need_cover = force or node is None or not node.findtext("thumbnail")
        need_logo = force or node is None or not node.findtext("marquee")
        need_back = force or node is None or not node.findtext("fanart")
        if not (need_cover or need_logo or need_back):
            continue
        name = wanted_name(node, f)
        try:
            g = api.find(name)
            if not g:
                print("%s: \"%s\" not found in SteamGridDB." % (f, name))
                continue
            print("%s: %s (SteamGridDB %s)" % (f, g.get("name"), g.get("id")))
            base = os.path.splitext(f)[0]
            media = {}
            gid = g["id"]
            if need_cover:
                url = api.first("/grids/game/%d?dimensions=600x900,342x482,660x930&types=static&nsfw=false&humor=false" % gid)
                got = save_media(base, "front", url)
                if got:
                    media["front"] = got
                    make_box3d(base, media)
            if need_logo:
                got = save_media(base, "logo", api.first("/logos/game/%d?types=static&nsfw=false&humor=false" % gid))
                if got:
                    media["logo"] = got
            if need_back:
                got = save_media(base, "fanart", api.first("/heroes/game/%d?types=static&nsfw=false&humor=false" % gid))
                if got:
                    media["fanart"] = got
            if media:
                if node is None:
                    node = mg.entry_for(tree, f)
                write_fields(node, media, {}, force, pref)
                mg.save_gamelist(tree)
                done += 1
                print("  saved: %s" % ", ".join(sorted(media)))
        except SourceError:
            raise
        except Exception as e:  # noqa: BLE001
            print("  %s: %s" % (f, e))
    mg.save_gamelist(tree)
    print("Done: %d game(s) from SteamGridDB." % done)
    return done


def check_steamgriddb(key):
    try:
        http(SGDB_API + "/search/autocomplete/marathon", headers={"Authorization": "Bearer " + key}, timeout=20)
        return 0
    except urllib.error.HTTPError as e:
        return 3 if e.code in (401, 403) else 4
    except (urllib.error.URLError, TimeoutError, OSError):
        return 4


# ---------------------------------------------------------------- Macintosh Garden

GARDEN_SKIP = re.compile(r"/(misc|themes|modules|sites/all)/|logo|icon|avatar|picture-|badge|button|banner|rss|feed",
                         re.I)


def garden_get(url):
    time.sleep(1.5)                     # be gentle: one page at a time
    try:
        return http(url, timeout=30).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise SourceError("Macintosh Garden error HTTP %d" % e.code)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SourceError("cannot reach Macintosh Garden: %s" % e)


def garden_slugs(name):
    base = name.lower().replace("&", "and")
    base = re.sub(r"['’™®]", "", base)
    slug = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    out = [slug]
    if slug.startswith("the-"):
        out.append(slug[4:])
    return out


def garden_title(page):
    m = re.search(r'<meta property="og:title" content="([^"]+)"', page) or \
        re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S) or re.search(r"<title>(.*?)</title>", page, re.S)
    t = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))) if m else ""
    return t.split("|")[0].strip()


def garden_find(name):
    for slug in garden_slugs(name):
        page = garden_get("%s/games/%s" % (GARDEN, slug))
        if page and score(name, garden_title(page)) >= 0.86:
            return "%s/games/%s" % (GARDEN, slug), page
    # the site's search: the first game page whose title matches
    page = garden_get("%s/search/node/%s" % (GARDEN, urllib.parse.quote(name)))
    if page:
        for href, text in re.findall(r'href="((?:https?://macintoshgarden\.org)?/games/[^"#?]+)"[^>]*>(.*?)</a>', page, re.S):
            title = html.unescape(re.sub(r"<[^>]+>", "", text)).strip()
            if score(name, title) >= 0.86:
                url = href if href.startswith("http") else GARDEN + href
                got = garden_get(url)
                if got:
                    return url, got
    return None, None


def garden_images(page):
    """(covers, screenshots) as full-size URLs, in page order."""
    urls = []
    for u in re.findall(r'(?:src|href)="([^"]+\.(?:jpe?g|png|gif))"', page, re.I):
        u = html.unescape(u)
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("/"):
            u = GARDEN + u
        if "macintoshgarden.org" not in u or GARDEN_SKIP.search(u):
            continue
        u = re.sub(r"/imagecache/[^/]+/", "/", u)       # the original, not a thumbnail
        if u not in urls:
            urls.append(u)
    covers = [u for u in urls if re.search(r"box|cover|front|back|spine|cd[-_ ]?label|disc", os.path.basename(u), re.I)]
    shots = [u for u in urls if u not in covers]
    return covers, shots


def garden_field(text, *labels):
    for label in labels:
        m = re.search(r"%s\s*:?\s*([^\n]{2,80})" % label, text, re.I)
        if m:
            v = m.group(1).strip(" :|")
            if v and not re.match(r"(year|author|developer|publisher|category)\b", v, re.I):
                return v
    return None


def run_garden(args):
    pref = image_pref()

    def one(tree, node, filename, name, force):
        url, page = garden_find(name)
        if not page:
            print("%s: \"%s\" not found on Macintosh Garden." % (filename, name))
            return False
        print("%s: %s (%s)" % (filename, garden_title(page), url))
        covers, shots = garden_images(page)
        base = os.path.splitext(filename)[0]
        media = {}
        front = next((u for u in covers if not re.search(r"back|spine|cd|disc", os.path.basename(u), re.I)), None)
        back = next((u for u in covers if re.search(r"back", os.path.basename(u), re.I)), None)
        spine = next((u for u in covers if re.search(r"spine", os.path.basename(u), re.I)), None)
        for key, u in (("front", front), ("back", back), ("spine", spine),
                       ("screenshot", shots[0] if shots else None), ("fanart", shots[1] if len(shots) > 1 else None)):
            got = save_media(base, key, u)
            if got:
                media[key] = got
        make_box3d(base, media)
        text = html.unescape(re.sub(r"<[^>]+>", "\n", page))
        text = re.sub(r"\n\s*\n+", "\n", text)
        desc = None
        m = re.search(r'<meta (?:property="og:description"|name="description") content="([^"]{40,})"', page)
        if m:
            desc = html.unescape(m.group(1)).strip()
        year = None
        m = re.search(r"Year released\s*:?\s*\n?\s*(\d{4})", text, re.I)
        if m:
            year = m.group(1) + "0101T000000"
        info = {"name": garden_title(page) or None, "desc": desc, "releasedate": year,
                "developer": garden_field(text, "Developer", "Author"),
                "publisher": garden_field(text, "Publisher"),
                "genre": garden_field(text, "Category", "Genre")}
        if node is None:
            node = mg.entry_for(tree, filename)
        write_fields(node, media, info, force, pref)
        print("  saved: %s" % (", ".join(sorted(media)) or "details only"))
        return bool(media)

    return run_games("Macintosh Garden", args, one)


# ---------------------------------------------------------------- main

def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, args = argv[1], argv[2:]
    try:
        if cmd == "igdb":
            run_igdb(args)
        elif cmd == "steamgriddb":
            run_steamgriddb(args)
        elif cmd == "garden":
            run_garden(args)
        elif cmd == "check-igdb":
            return check_igdb(args[0], args[1])
        elif cmd == "check-steamgriddb":
            return check_steamgriddb(args[0])
        else:
            print(__doc__)
            return 2
    except SourceError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
