#!/usr/bin/env python3
"""LaunchBox Games Database scraper for the Power Macintosh system.

  launchbox.py scrape [--force] [--refresh] [GAME.sheep ...]

Free, no account: downloads LaunchBox's public database (Metadata.zip, about
100 MB, kept for 30 days), keeps the "Apple Mac OS" games from it, and for each
game in /userdata/roms/powermac saves into gamelist.xml and images/:
  thumbnail = front cover    boxback = back cover    cartridge = disc
  boxart / image = a 3D box rendered from the front, spine and back scans
  titleshot, fanart = screenshots    marquee = clear logo
  name, description, date, developer, publisher, genre, players, rating.
What ES shows as the game image is set by image= in
/userdata/system/configs/sheepshaver/scraper.conf (box3d, front or screenshot).
To pick a game by hand, add "launchbox <id>" to its .sheep file (the number in
the game's gamesdb.launchbox-app.com address).
Data and images: LaunchBox Games Database (gamesdb.launchbox-app.com).
"""
import difflib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mobygames as mg  # noqa: E402  (shared gamelist and image helpers)

CONF_DIR = "/userdata/system/configs/sheepshaver"
DATA_DIR = os.environ.get("SHEEPSHAVER_LAUNCHBOX_DIR", os.path.join(CONF_DIR, "launchbox"))
SCRAPER_CONF = os.environ.get("SHEEPSHAVER_SCRAPER_CONF", os.path.join(CONF_DIR, "scraper.conf"))
METADATA_URL = os.environ.get("LAUNCHBOX_METADATA_URL", "https://gamesdb.launchbox-app.com/Metadata.zip")
IMAGES_URL = os.environ.get("LAUNCHBOX_IMAGES_URL", "https://images.launchbox-app.com/")
PLATFORMS = {"Apple Mac OS", "Apple Macintosh", "Macintosh"}
INDEX = os.path.join(DATA_DIR, "mac-games.json")
# A Mac game LaunchBox only lists for another platform (Bugdom, say, is only
# under Windows there) still gets its box art from that entry
FALLBACK_PLATFORMS = {"Windows", "Linux", "Windows 3.X", "MS-DOS"}
OTHER_INDEX = os.path.join(DATA_DIR, "other-games.json")
KEEP_IMAGES = {"Box - Front", "Box - Front - Reconstructed", "Fanart - Box - Front", "Box - Back",
               "Box - Back - Reconstructed", "Fanart - Box - Back", "Box - Spine", "Disc", "Fanart - Disc",
               "Box - 3D", "Screenshot - Game Title", "Screenshot - Gameplay", "Screenshot",
               "Fanart - Background", "Screenshot - Game Select", "Clear Logo"}
OTHERS = {}
MAX_AGE = 30 * 86400
REGION_ORDER = ["north america", "united states", "", "world", "canada", "united kingdom",
                "europe", "australia", "germany", "france", "japan"]


class ScrapeError(Exception):
    pass


def read_conf():
    conf = {"image": "box3d"}
    for path in (SCRAPER_CONF, mg.CONF):
        try:
            with open(path) as f:
                for line in f:
                    line = line.split("#", 1)[0].strip()
                    if line.startswith("image="):
                        conf["image"] = line.split("=", 1)[1].strip() or "box3d"
                        return conf
        except FileNotFoundError:
            continue
    return conf


# ---------------------------------------------------------------- database

def download_metadata(dest):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    print("Downloading the LaunchBox Games Database (about 100 MB, once a month)...")
    req = urllib.request.Request(METADATA_URL, headers={"User-Agent": mg.USER_AGENT})
    tmp = dest + ".part"
    try:
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done, last = 0, 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total and done - last > total // 20:
                    last = done
                    print("  %d%%" % (done * 100 // total))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ScrapeError("could not download the LaunchBox database: %s" % e)
    os.replace(tmp, dest)


def text(el, tag):
    v = el.findtext(tag)
    return v.strip() if v else ""


def metadata_xml(zf):
    names = [n for n in zf.namelist() if n.lower().endswith("metadata.xml")]
    if not names:
        raise ScrapeError("Metadata.xml not found in the LaunchBox download")
    return names[0]


def top_level(f):
    """Yield each complete top-level record (Game, GameImage, ...), then free it."""
    depth = 0
    for event, el in ET.iterparse(f, events=("start", "end")):
        if event == "start":
            depth += 1
            continue
        depth -= 1
        if depth == 1:
            yield el
            el.clear()


def build_index(zip_path):
    """Two streaming passes over Metadata.xml: Mac games, then their names and images."""
    print("Reading the LaunchBox database for Mac games (a minute or two)...")
    games, others = {}, {}
    with zipfile.ZipFile(zip_path) as zf:
        member = metadata_xml(zf)
        with zf.open(member) as f:
            for el in top_level(f):
                platform = text(el, "Platform") if el.tag == "Game" else None
                if platform in PLATFORMS or platform in FALLBACK_PLATFORMS:
                    gid = text(el, "DatabaseID")
                    if gid:
                        (games if platform in PLATFORMS else others)[gid] = {
                            "platform": platform,
                            "id": gid, "name": text(el, "Name"), "alt": [],
                            "date": text(el, "ReleaseDate") or text(el, "ReleaseYear"),
                            "overview": text(el, "Overview"),
                            "developer": text(el, "Developer"),
                            "publisher": text(el, "Publisher"),
                            "genres": text(el, "Genres"),
                            "players": text(el, "MaxPlayers"),
                            "rating": text(el, "CommunityRating"),
                            "images": [],
                        }
        if not games:
            raise ScrapeError("no Apple Mac OS games found in the LaunchBox database")
        with zf.open(member) as f:
            for el in top_level(f):
                if el.tag == "GameAlternateName":
                    gid = text(el, "DatabaseID")
                    g = games.get(gid) or others.get(gid)
                    if g and text(el, "AlternateName"):
                        g["alt"].append(text(el, "AlternateName"))
                elif el.tag == "GameImage":
                    gid = text(el, "DatabaseID")
                    g = games.get(gid)
                    if g is None:
                        g = others.get(gid)
                        if g is not None and text(el, "Type") not in KEEP_IMAGES:
                            continue
                    if g and text(el, "FileName"):
                        g["images"].append([text(el, "Type"), text(el, "Region"), text(el, "FileName")])
    with_art = sum(1 for g in games.values() if g["images"])
    print("  %d Mac games, %d with images." % (len(games), with_art))
    others = {k: g for k, g in others.items() if g["images"]}      # only useful with art
    print("  %d games for other platforms with images, used when a Mac game isn't listed." % len(others))
    for path, data in ((OTHER_INDEX, others), (INDEX, games)):
        tmp = path + ".part"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    OTHERS.clear()
    OTHERS.update(others)
    return games


def load_index(refresh=False):
    zip_path = os.path.join(DATA_DIR, "Metadata.zip")
    fresh = (os.path.exists(INDEX) and os.path.exists(OTHER_INDEX)
             and time.time() - os.path.getmtime(INDEX) < MAX_AGE)
    if fresh and not refresh:
        with open(OTHER_INDEX) as f:
            OTHERS.clear()
            OTHERS.update(json.load(f))
        with open(INDEX) as f:
            return json.load(f)
    if refresh or not os.path.exists(zip_path) or time.time() - os.path.getmtime(zip_path) > MAX_AGE:
        download_metadata(zip_path)
    games = build_index(zip_path)
    try:
        os.remove(zip_path)               # the small index is all that is needed
    except OSError:
        pass
    return games


# ---------------------------------------------------------------- matching

def best_match(name, games, threshold=0.86):
    want = mg.norm(name)
    if not want:
        return None
    best, best_score = None, 0.0
    for g in games.values():
        for title in [g["name"]] + g["alt"]:
            t = mg.norm(title)
            if not t:
                continue
            score = 2.0 if t == want else difflib.SequenceMatcher(None, want, t).ratio()
            if score > best_score:
                best, best_score = g, score
    return best if best_score >= threshold else None


def sheep_id(path):
    try:
        with open(path, errors="replace") as f:
            for line in f:
                m = re.match(r"\s*launchbox\s+(\d+)", line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return None


def pick_image(images, *types):
    def region_rank(region):
        r = (region or "").lower()
        return REGION_ORDER.index(r) if r in REGION_ORDER else len(REGION_ORDER)
    for t in types:
        found = [i for i in images if i[0].lower() == t.lower()]
        if found:
            return sorted(found, key=lambda i: region_rank(i[1]))[0][2]
    return None


def image_url(filename):
    return IMAGES_URL + urllib.request.quote(filename)


def ext_of(name):
    ext = os.path.splitext(name)[1].lower()
    return ext if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp") else ".jpg"


# ---------------------------------------------------------------- scraping one game

MODE = "all"        # "mac": Mac entries only, "other": other platforms only


def scrape_one(games, tree, filename, conf, force):
    full = os.path.join(mg.ROMS, filename)
    node = mg.entry_for(tree, filename, create=False)
    if node is not None and not force and node.findtext("thumbnail"):
        print("%s: already scraped (use --force to redo)" % filename)
        return False
    name = mg.clean_title((node.findtext("name") if node is not None else None) or os.path.splitext(filename)[0])
    gid = sheep_id(full)
    if gid:
        game = games.get(gid) or OTHERS.get(gid)
    else:
        # the Mac entry first; then the same game for another platform (a
        # closer match is needed there, so a different game isn't picked)
        game = None
        if MODE in ("all", "mac"):
            game = best_match(name, games)
        if not game and MODE in ("all", "other"):
            game = best_match(name, OTHERS, 0.95)
    if not game:
        where = {"mac": " (Mac list)", "other": " (other platforms)"}.get(MODE, "")
        print("%s: \"%s\" not found in LaunchBox%s." % (filename, name, where))
        return False
    where = "" if game.get("platform") in PLATFORMS or not game.get("platform") else ", %s entry" % game["platform"]
    print("%s: %s (LaunchBox %s%s)" % (filename, game["name"], game["id"], where))
    if node is None:
        node = mg.entry_for(tree, filename)

    base = os.path.splitext(filename)[0]
    os.makedirs(mg.IMAGES, exist_ok=True)
    imgs = game["images"]
    wanted = {
        "front": pick_image(imgs, "Box - Front", "Box - Front - Reconstructed", "Fanart - Box - Front"),
        "back": pick_image(imgs, "Box - Back", "Box - Back - Reconstructed", "Fanart - Box - Back"),
        "spine": pick_image(imgs, "Box - Spine"),
        "disc": pick_image(imgs, "Disc", "Fanart - Disc"),
        "box3d_lb": pick_image(imgs, "Box - 3D"),
        "titleshot": pick_image(imgs, "Screenshot - Game Title"),
        "screenshot": pick_image(imgs, "Screenshot - Gameplay", "Screenshot"),
        "fanart": pick_image(imgs, "Fanart - Background", "Screenshot - Game Select"),
        "logo": pick_image(imgs, "Clear Logo"),
    }
    media = {}
    for key, fname in wanted.items():
        if fname:
            dest = os.path.join(mg.IMAGES, "%s-%s%s" % (base, key, ext_of(fname)))
            if mg.download(image_url(fname), dest):
                media[key] = dest

    if "front" in media:
        box = os.path.join(mg.IMAGES, "%s-box3d.png" % base)
        cmd = [sys.executable, os.path.join(HERE, "box3d.py"), media["front"], box]
        if "spine" in media:
            cmd += ["--spine", media["spine"]]
        if "back" in media:
            cmd += ["--back", media["back"]]
        if subprocess.call(cmd) == 0:
            media["box3d"] = box
    if "box3d" not in media and "box3d_lb" in media:
        media["box3d"] = media["box3d_lb"]

    date = game.get("date") or ""
    m = re.match(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", date)
    date = "%s%s%sT000000" % (m.group(1), m.group(2) or "01", m.group(3) or "01") if m else None
    rating = None
    try:
        if game.get("rating"):
            rating = "%.2f" % (float(game["rating"]) / 5.0)
    except ValueError:
        pass
    genres = ", ".join(g.strip() for g in (game.get("genres") or "").split(";") if g.strip())

    rel = lambda p: "./images/" + os.path.basename(p) if p else None
    shown = {"box3d": media.get("box3d") or media.get("front"),
             "front": media.get("front"),
             "screenshot": media.get("screenshot") or media.get("titleshot")}.get(conf.get("image", "box3d"))
    force_fields = force
    mg.set_field(node, "name", game["name"], force_fields)
    mg.set_field(node, "desc", game.get("overview"), force_fields)
    mg.set_field(node, "releasedate", date, force_fields)
    mg.set_field(node, "developer", game.get("developer"), force_fields)
    mg.set_field(node, "publisher", game.get("publisher"), force_fields)
    mg.set_field(node, "genre", genres, force_fields)
    mg.set_field(node, "players", game.get("players"), force_fields)
    mg.set_field(node, "rating", rating, force_fields)
    mg.set_image(node, rel(shown or media.get("screenshot")), force_fields)
    mg.set_field(node, "thumbnail", rel(media.get("front")), force_fields)
    mg.set_field(node, "boxart", rel(media.get("box3d")), force_fields)
    mg.set_field(node, "boxback", rel(media.get("back")), force_fields)
    mg.set_field(node, "cartridge", rel(media.get("disc")), force_fields)
    mg.set_field(node, "titleshot", rel(media.get("titleshot")), force_fields)
    mg.set_field(node, "fanart", rel(media.get("fanart") or media.get("screenshot")), force_fields)
    mg.set_field(node, "marquee", rel(media.get("logo")), force_fields)
    mg.set_field(node, "wheel", rel(media.get("logo")), force_fields)
    print("  saved: %s" % ", ".join(sorted(k for k in media if k not in ("spine", "box3d_lb"))))
    return True


def scrape(args):
    global MODE
    MODE = "mac" if "--mac-only" in args else ("other" if "--other-only" in args else "all")
    force = "--force" in args
    refresh = "--refresh" in args
    names = [a for a in args if not a.startswith("--")]
    games = load_index(refresh)
    conf = read_conf()
    if names:
        files = [os.path.basename(n) for n in names]
    else:
        files = sorted(f for f in os.listdir(mg.ROMS)
                       if f.lower().endswith(".sheep") and f.lower() not in mg.SKIP and not f.startswith("."))
    tree = mg.load_gamelist()
    done = 0
    for f in files:
        try:
            if scrape_one(games, tree, f, conf, force):
                done += 1
                mg.save_gamelist(tree)
        except Exception as e:  # noqa: BLE001 - keep going with the other games
            print("  %s: %s" % (f, e))
    mg.save_gamelist(tree)
    mg.reload_es()
    print("Done: %d game(s) scraped from the LaunchBox Games Database." % done)


def main(argv):
    if len(argv) < 2 or argv[1] != "scrape":
        print(__doc__)
        return 2
    try:
        scrape(argv[2:])
    except ScrapeError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
