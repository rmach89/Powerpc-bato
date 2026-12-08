#!/usr/bin/env python3
"""MobyGames scraper for the Power Macintosh system (Power Mac add-on).

  mobygames.py scrape [--force] [GAME ...]   scrape all games (or the named files)
  mobygames.py rename OLD NEW                move a game's gamelist entry (used by the launcher)

Needs your own MobyGames API key in /userdata/system/configs/sheepshaver/mobygames.conf:
  api_key=YOUR_KEY
  image=box3d        # what ES shows as the game image: box3d, front or screenshot
  delay=10           # seconds between API requests (free keys: 360/hour = 10)

Writes /userdata/roms/powermac/gamelist.xml and media in /userdata/roms/powermac/images:
front cover (thumbnail), back cover (boxback), disc (cartridge), screenshots
(image/titleshot/fanart) and a 3D box made from the front, spine and back scans
(boxart). Existing data is kept unless --force. To pick a game by hand, add
"mobygames <game id>" to its .sheep file (the number in the game's MobyGames URL).
"""
import difflib
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROMS = os.environ.get("SHEEPSHAVER_ROMS", "/userdata/roms/powermac")
CONF = os.environ.get("SHEEPSHAVER_MOBY_CONF", "/userdata/system/configs/sheepshaver/mobygames.conf")
CACHE = os.path.join(os.path.dirname(CONF), "mobygames-cache")
API = os.environ.get("MOBYGAMES_API", "https://api.mobygames.com/v1")
PLATFORM = 74                      # Macintosh
GAMELIST = os.path.join(ROMS, "gamelist.xml")
IMAGES = os.path.join(ROMS, "images")
EXTENSIONS = (".sheep",)
SKIP = {"mac os 9.sheep"}
HERE = os.path.dirname(os.path.abspath(__file__))
USER_AGENT = "Batocera-SheepShaver-addon/1.0"


class ScrapeError(Exception):
    pass


def read_conf():
    conf = {"api_key": "", "image": "box3d", "delay": "10"}
    try:
        with open(CONF) as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    conf[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    return conf


def write_default_conf():
    if os.path.exists(CONF):
        return
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    with open(CONF, "w") as f:
        f.write("# MobyGames scraper for the Power Macintosh system\n"
                "# Your API key: mobygames.com > your profile > API\n"
                "api_key=\n"
                "# Game image in ES: box3d, front or screenshot\n"
                "image=box3d\n"
                "# Seconds between API requests (free keys allow 360 an hour: 10)\n"
                "delay=10\n")


# ---------------------------------------------------------------- API

class Moby:
    def __init__(self, key, delay):
        self.key, self.delay, self.last = key, delay, 0.0
        os.makedirs(CACHE, exist_ok=True)

    def get(self, path, **params):
        params = {k: v for k, v in params.items() if v is not None}
        cache_key = hashlib.sha1((path + json.dumps(params, sort_keys=True)).encode()).hexdigest()
        cache_file = os.path.join(CACHE, cache_key + ".json")
        if os.path.exists(cache_file) and time.time() - os.path.getmtime(cache_file) < 30 * 86400:
            with open(cache_file) as f:
                return json.load(f)
        params["api_key"] = self.key
        url = "%s%s?%s" % (API, path, urllib.parse.urlencode(params, doseq=True))
        for attempt in range(4):
            wait = self.last + self.delay - time.time()
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = json.load(r)
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    print("  MobyGames rate limit reached; waiting a minute...")
                    time.sleep(60)
                    continue
                if e.code in (401, 403):
                    raise ScrapeError("MobyGames refused the API key (HTTP %d). Check api_key in %s." % (e.code, CONF))
                if e.code == 404:
                    return {}
                raise ScrapeError("MobyGames error HTTP %d" % e.code)
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt == 3:
                    raise ScrapeError("cannot reach MobyGames: %s" % e)
                time.sleep(5)
        else:
            raise ScrapeError("MobyGames kept refusing requests (rate limit)")
        with open(cache_file, "w") as f:
            json.dump(data, f)
        return data


# Some sites (Macintosh Garden) don't send the intermediate certificate of
# their HTTPS chain, so Python can't verify them though browsers can. Like a
# browser, fetch that certificate from the address in the site's own
# certificate (Authority Information Access) and verify the whole chain
# against the system's trusted roots as usual. Verification stays on.
_contexts = {}


def _aia_issuer_url(der):
    """The 'CA Issuers' URL in a DER certificate's AIA extension."""
    oid = bytes.fromhex("06082b06010505073002")          # 1.3.6.1.5.5.7.48.2
    i = der.find(oid)
    if i < 0:
        return None
    j = der.find(b"\x86", i + len(oid))                    # [6] uniformResourceIdentifier
    if j < 0 or j > i + len(oid) + 4:
        return None
    n = der[j + 1]
    return der[j + 2:j + 2 + n].decode("ascii", "replace")


def _context_with_issuer(host, port=443):
    import ssl
    if (host, port) in _contexts:
        return _contexts[(host, port)]
    pem = ssl.get_server_certificate((host, port), timeout=30)   # read only, to find its issuer
    url = _aia_issuer_url(ssl.PEM_cert_to_DER_cert(pem))
    if not url:
        return None
    cache = os.path.join(os.path.dirname(CONF), "certs",
                         re.sub(r"[^A-Za-z0-9.]+", "_", url.split("//", 1)[-1]))
    try:
        with open(cache, "rb") as f:
            issuer = f.read()
    except OSError:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}),
                                    timeout=30) as r:
            issuer = r.read()
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "wb") as f:
            f.write(issuer)
    ctx = ssl.create_default_context()
    # The fetched certificate only fills the gap in the chain: it must not be
    # trusted on its own, so the chain still has to end at a trusted root
    if hasattr(ssl, "VERIFY_X509_PARTIAL_CHAIN"):
        ctx.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
    if issuer.lstrip().startswith(b"-----BEGIN"):
        ctx.load_verify_locations(cadata=issuer.decode("ascii", "replace"))
    else:
        ctx.load_verify_locations(cadata=issuer)            # DER
    _contexts[(host, port)] = ctx
    return ctx


def urlopen(req, timeout=60):
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
        u = urllib.parse.urlparse(req.full_url)
        try:
            ctx = _context_with_issuer(u.hostname, u.port or 443)
        except (OSError, ValueError, urllib.error.URLError):
            ctx = None
        if ctx is None:
            raise
        return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def download(url, dest):
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest + ".part"
    try:
        with urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            f.write(r.read())
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print("  could not download %s: %s" % (url, e))
        return None
    os.replace(tmp, dest)
    return dest


# ---------------------------------------------------------------- matching

def clean_title(name):
    name = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", name)          # (USA) [v1.2]
    name = re.sub(r"[_\.]+", " ", name)
    name = re.sub(r"\b(v|ver|version)\s*\d[\d\.]*\b", " ", name, flags=re.I)
    name = re.sub(r"\b(cd|disc|disk)\s*\d+\b", " ", name, flags=re.I)
    # download-style names: "nanosaur-1x", "bugdom-1-2-3", "oni-mac" (a real
    # sequel number, "Marathon 2", has no hyphen and is kept)
    name = re.sub(r"(-\d+x?)+\s*$", " ", name, flags=re.I)
    name = re.sub(r"-(osx|os9|mac|ppc|carbon|classic|install(er)?)\s*$", " ", name, flags=re.I)
    name = name.replace("-", " ")
    return re.sub(r"\s+", " ", name).strip()


def norm(s):
    s = html.unescape(s).lower().replace("&", "and")
    s = re.sub(r"^(the|a|an) ", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def on_mac(game):
    return any(p.get("platform_id") == PLATFORM for p in game.get("platforms", []))


def best_match(name, games):
    want = norm(name)
    scored = []
    for g in games:
        titles = [g.get("title", "")] + [a.get("title", "") for a in g.get("alternate_titles", []) or []]
        score = max(difflib.SequenceMatcher(None, want, norm(t)).ratio() for t in titles)
        if any(norm(t) == want for t in titles):
            score += 1
        if on_mac(g):
            score += 0.5
        scored.append((score, g))
    scored.sort(key=lambda x: x[0], reverse=True)
    if scored and scored[0][0] >= 1.1:          # a close title on the Mac
        return scored[0][1]
    return None


def find_game(moby, name, game_id=None):
    if game_id:
        games = moby.get("/games", id=game_id, format="normal").get("games", [])
        return next((g for g in games if g.get("game_id") == game_id), games[0] if games else None)
    games = moby.get("/games", title=name[:128], platform=PLATFORM, format="normal", limit=25).get("games", [])
    match = best_match(name, games)
    if not match and ":" in name:                # "Myst: Masterpiece Edition" -> "Myst"
        short = name.split(":")[0].strip()
        games = moby.get("/games", title=short[:128], platform=PLATFORM, format="normal", limit=25).get("games", [])
        match = best_match(short, games) or best_match(name, games)
    return match


# ---------------------------------------------------------------- gamelist

def load_gamelist():
    if os.path.exists(GAMELIST):
        try:
            return ET.parse(GAMELIST)
        except ET.ParseError:
            os.replace(GAMELIST, GAMELIST + ".broken")
    return ET.ElementTree(ET.Element("gameList"))


def save_gamelist(tree):
    root = tree.getroot()
    try:
        ET.indent(tree, space="\t")
    except AttributeError:
        pass
    tmp = GAMELIST + ".part"
    tree.write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, GAMELIST)


def entry_for(tree, filename, create=True):
    path = "./" + filename
    for game in tree.getroot().findall("game"):
        if (game.findtext("path") or "").strip() == path:
            return game
    if not create:
        return None
    game = ET.SubElement(tree.getroot(), "game")
    ET.SubElement(game, "path").text = path
    return game


def set_field(game, tag, value, force):
    if value in (None, ""):
        return
    node = game.find(tag)
    if node is None:
        node = ET.SubElement(game, tag)
    elif node.text and not force:
        return
    node.text = str(value)


def set_image(game, value, force):
    """The game's main image: like set_field, but a box replaces a screenshot
    an earlier source put there when it had no box art."""
    cur = game.findtext("image") or ""
    if cur and re.search(r"-(screenshot|titleshot|fanart)\.", cur) and value and not re.search(r"-(screenshot|titleshot|fanart)\.", value):
        force = True
    set_field(game, "image", value, force)


def reload_es():
    try:
        urllib.request.urlopen("http://127.0.0.1:1234/reloadgames", timeout=5).read()
    except Exception:  # noqa: BLE001 - ES not running is fine
        pass


# ---------------------------------------------------------------- scraping one game

def strip_html(text):
    text = re.sub(r"<\s*(br|/p|/li)\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"<li[^>]*>", "- ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def pick_cover_group(groups):
    def rank(g):
        countries = [c.lower() for c in g.get("countries", [])]
        return (0 if "united states" in countries else 1 if "worldwide" in countries else 2)
    groups = [g for g in groups if g.get("covers")]
    return sorted(groups, key=rank)[0] if groups else None


def classify_covers(group):
    found = {}
    for c in group.get("covers", []) if group else []:
        kind = (c.get("scan_of") or "").lower()
        if "front" in kind and "inside" not in kind and "front" not in found:
            found["front"] = c
        elif "back" in kind and "inside" not in kind and "back" not in found:
            found["back"] = c
        elif ("spine" in kind or "side" in kind) and "spine" not in found:
            found["spine"] = c
        elif "media" in kind and "media" not in found:
            found["media"] = c
    return found


def ext_of(url):
    ext = os.path.splitext(urllib.parse.urlparse(url or "").path)[1].lower()
    return ext if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp") else ".jpg"


def directives(path):
    """mobygames <id> from a .sheep file."""
    if not path.lower().endswith(".sheep"):
        return None
    try:
        with open(path, errors="replace") as f:
            for line in f:
                m = re.match(r"\s*mobygames\s+(\d+)", line)
                if m:
                    return int(m.group(1))
    except OSError:
        pass
    return None


def scrape_one(moby, tree, filename, conf, force):
    full = os.path.join(ROMS, filename)
    game_node = entry_for(tree, filename, create=False)
    if game_node is not None and not force and game_node.findtext("thumbnail"):
        print("%s: already scraped (use --force to redo)" % filename)
        return False
    name = clean_title((game_node.findtext("name") if game_node is not None else None) or os.path.splitext(filename)[0])
    print("%s: searching MobyGames for \"%s\"..." % (filename, name))
    game = find_game(moby, name, directives(full))
    if not game:
        print("  not found. Add \"mobygames <id>\" to the game's .sheep file to pick it by hand.")
        return False
    gid = game["game_id"]
    if game_node is None:
        game_node = entry_for(tree, filename)
    print("  found: %s (%s)" % (game.get("title"), game.get("moby_url", gid)))

    base = os.path.splitext(filename)[0]
    os.makedirs(IMAGES, exist_ok=True)
    media = {}

    covers = moby.get("/games/%d/platforms/%d/covers" % (gid, PLATFORM)).get("cover_groups", [])
    chosen = classify_covers(pick_cover_group(covers))
    if "front" not in chosen and game.get("sample_cover"):
        chosen["front"] = game["sample_cover"]
    for kind, field in (("front", "thumbnail"), ("back", "boxback"), ("spine", None), ("media", "cartridge")):
        cover = chosen.get(kind)
        if cover:
            dest = os.path.join(IMAGES, "%s-%s%s" % (base, kind, ext_of(cover.get("image"))))
            if download(cover.get("image"), dest):
                media[kind] = dest

    shots = moby.get("/games/%d/platforms/%d/screenshots" % (gid, PLATFORM)).get("screenshots", [])
    if not shots:
        shots = game.get("sample_screenshots") or []
    title_shot = next((s for s in shots if "title" in (s.get("caption") or "").lower()), None)
    others = [s for s in shots if s is not title_shot]
    for key, shot in (("titleshot", title_shot), ("screenshot", others[0] if others else None),
                      ("fanart", others[1] if len(others) > 1 else None)):
        if shot:
            dest = os.path.join(IMAGES, "%s-%s%s" % (base, key, ext_of(shot.get("image"))))
            if download(shot.get("image"), dest):
                media[key] = dest

    if "front" in media:
        box = os.path.join(IMAGES, "%s-box3d.png" % base)
        cmd = [sys.executable, os.path.join(HERE, "box3d.py"), media["front"], box]
        if "spine" in media:
            cmd += ["--spine", media["spine"]]
        if "back" in media:
            cmd += ["--back", media["back"]]
        if subprocess.call(cmd) == 0:
            media["box3d"] = box

    details = moby.get("/games/%d/platforms/%d" % (gid, PLATFORM))
    developer = publisher = None
    for release in details.get("releases", []) or []:
        for company in release.get("companies", []) or []:
            role = (company.get("role") or "").lower()
            if not developer and "develop" in role:
                developer = company.get("company_name")
            if not publisher and "publish" in role:
                publisher = company.get("company_name")
    date = details.get("first_release_date") or next(
        (p.get("first_release_date") for p in game.get("platforms", []) if p.get("platform_id") == PLATFORM), None)
    if date:
        parts = (date.split("-") + ["01", "01"])[:3]
        date = "%s%s%sT000000" % (parts[0], parts[1].zfill(2), parts[2].zfill(2))

    genres = [g.get("genre_name") for g in game.get("genres", []) or []
              if (g.get("genre_category") or "").lower() in ("basic genres", "gameplay", "perspective")][:3]

    rel = lambda p: "./images/" + os.path.basename(p) if p else None
    image_choice = {"box3d": media.get("box3d") or media.get("front"),
                    "front": media.get("front"),
                    "screenshot": media.get("screenshot") or media.get("titleshot")}.get(conf.get("image", "box3d"))
    set_field(game_node, "name", html.unescape(game.get("title", "")), force)
    set_field(game_node, "desc", strip_html(game.get("description")), force)
    set_field(game_node, "releasedate", date, force)
    set_field(game_node, "developer", developer, force)
    set_field(game_node, "publisher", publisher, force)
    set_field(game_node, "genre", ", ".join(g for g in genres if g), force)
    if game.get("moby_score"):
        set_field(game_node, "rating", "%.2f" % (float(game["moby_score"]) / 10.0), force)
    set_image(game_node, rel(image_choice or media.get("screenshot")), force)
    set_field(game_node, "thumbnail", rel(media.get("front")), force)
    set_field(game_node, "boxart", rel(media.get("box3d")), force)
    set_field(game_node, "boxback", rel(media.get("back")), force)
    set_field(game_node, "cartridge", rel(media.get("media")), force)
    set_field(game_node, "titleshot", rel(media.get("titleshot")), force)
    set_field(game_node, "fanart", rel(media.get("fanart")), force)
    print("  saved: %s" % ", ".join(sorted(k for k in media if k != "spine")))
    return True


# ---------------------------------------------------------------- commands

def scrape(args):
    force = "--force" in args
    names = [a for a in args if a != "--force"]
    conf = read_conf()
    if not conf.get("api_key"):
        write_default_conf()
        raise ScrapeError("No MobyGames API key. Put yours in %s (api_key=...)." % CONF)
    try:
        delay = float(conf.get("delay") or 10)
    except ValueError:
        delay = 10.0
    moby = Moby(conf["api_key"], delay)
    if names:
        files = [os.path.basename(n) for n in names]
    else:
        files = sorted(f for f in os.listdir(ROMS)
                       if f.lower().endswith(EXTENSIONS) and f.lower() not in SKIP and not f.startswith("."))
    tree = load_gamelist()
    done = 0
    for f in files:
        try:
            if scrape_one(moby, tree, f, conf, force):
                done += 1
                save_gamelist(tree)          # keep progress if interrupted
        except ScrapeError:
            raise
        except Exception as e:  # noqa: BLE001 - one bad game should not stop the rest
            print("  %s: %s" % (f, e))
    save_gamelist(tree)
    reload_es()
    print("Done: %d game(s) scraped." % done)


def rename(old, new):
    if not os.path.exists(GAMELIST):
        return
    tree = load_gamelist()
    node = entry_for(tree, os.path.basename(old), create=False)
    if node is None:
        return
    if entry_for(tree, os.path.basename(new), create=False) is not None:
        return                                   # the new one already has data
    node.find("path").text = "./" + os.path.basename(new)
    save_gamelist(tree)


def check_key(key):
    """0: MobyGames accepts the key, 3: it refuses it, 4: MobyGames can't be reached."""
    url = "%s/platforms?%s" % (API, urllib.parse.urlencode({"api_key": key}))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read()
        return 0
    except urllib.error.HTTPError as e:
        return 3 if e.code in (401, 403) else (0 if e.code == 429 else 4)
    except (urllib.error.URLError, TimeoutError, OSError):
        return 4


def main(argv):
    if len(argv) >= 3 and argv[1] == "check-key":
        return check_key(argv[2])
    if len(argv) < 2 or argv[1] not in ("scrape", "rename"):
        print(__doc__)
        return 2
    try:
        if argv[1] == "scrape":
            scrape(argv[2:])
        else:
            rename(argv[2], argv[3])
    except ScrapeError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
