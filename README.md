# Power Mac for Batocera

Mac OS 9 games on Batocera (x86_64, version 40 or newer), powered by [SheepShaver](https://github.com/kanjitalk755/macemu). It adds two systems to EmulationStation:

- **Power Macintosh** (`/userdata/roms/powermac`): your games, ready to play.
- **Power Macintosh Install** (`/userdata/roms/powermacinstall`): drop games in here to add them. It works like Batocera's Windows installers.

## Install

In SSH or Xterm:

```bash
curl -L https://github.com/rmach89/Powerpc-bato/raw/main/install.sh | bash
```

Optional settings for the install command:
- `SHEEPSHAVER_OS=/path/or/link`: your Mac OS 9 CD image.
- `SHEEPSHAVER_MOBY_KEY=...`: your MobyGames API key, for the scraper.

To uninstall, use **F1 > Applications > Power Mac Uninstall**, or run `bash /userdata/system/add-ons/sheepshaver/uninstall.sh`. Your games, saves and Mac OS disk are kept.

## 1. Set up Mac OS (once)

You need your own Mac OS 9 install CD image, version 9.0.4 or earlier (`.iso`, `.toast`, `.cdr`, `.img` or `.dmg`).
1. Put it in `/userdata/bios/sheepshaver/`.
2. Open **F1 > Applications > Power Mac**. The add-on copies the Mac OS ROM out of the CD, creates an empty 8 GB hard disk, and boots the CD.
3. Mac OS says the new disk is unreadable: click **Initialize**, choose **Mac OS Extended**, name it Macintosh HD.
4. Run **Mac OS Install**, pick Macintosh HD, click **Options** and untick **Update Apple Hard Disk Drivers**, then **Start**. When it finishes, choose **Special > Shut Down**.

## 2. Add games

Copy a game into `/userdata/roms/powermacinstall`, refresh the game list, and pick it in **Power Macintosh Install**. The `info.txt` in each folder explains this too.

| You drop in | What happens |
|---|---|
| A ready-made game disk (`.dsk` `.hfv` `.hda`, or an `.img` with a game on it) | Added to Power Macintosh instantly. Nothing boots. |
| A CD whose game runs from the CD (`.iso` `.toast` `.cdr` `.img` `.dmg`) | Added instantly. Nothing boots. |
| A CD with an installer | Mac OS starts and **opens the installer for you**. Click through it; it installs on Macintosh HD. When the installer quits, Mac OS **shuts down by itself** and you're back in ES with the game in Power Macintosh. |
| A CD rip (`.cue` + `.bin`) | Mac OS starts with the CD. Install the game, then Special > Shut Down. |
| An archive (`.sit` `.hqx` `.sea` `.cpt`, MacBinary `.bin`) | Copied onto Macintosh HD; Mac OS starts, StuffIt Expander unpacks it and Mac OS shuts down by itself. If it held an installer, that opens next. |

`.dmg` images are converted automatically. Keep the CD images in the Install folder, because games that check for their CD use them.

## 3. Play

Pick a game in **Power Macintosh**. Mac OS boots, **opens the game by itself**, and when you quit the game, **shuts down and returns to ES**.

**Controller:**
- Left stick = mouse, A = click, D-pad and right stick = arrow keys, B = Return, X = Space, Y = Cmd+period, Start = Esc, Select = Tab.
- L1/R1/L2/R2 = Cmd/Option/Ctrl/Shift.
- **Hotkey+Select** shuts Mac OS down cleanly (and closes SheepShaver anyway after 20 s if Mac OS doesn't respond). **Hotkey+Start** and **Alt+F4** quit at once, even when Mac OS is stuck. Ctrl+Esc on a keyboard works too.

**Settings** (per system or per game in ES) include RAM, Mac screen resolution, integer scaling, "return to ES when the game quits", JIT, sound, **sound buffer** (Large is the default and steadiest), **audio driver** (Auto tries PulseAudio, then PipeWire, then ALSA), idle wait and boot from CD.

## Art

- **LaunchBox Games Database** (free, no account, used by default): newly added games get their art automatically. **F1 > Power Mac Scraper** scrapes everything. Each game gets:
  - front, back and disc scans
  - screenshots, a clear logo, description, date, developer, publisher, genre and rating
  - a **3D box** rendered from the front, spine and back scans. When a game has no spine scan, the spine is made from the cover.
  It downloads LaunchBox's public database once a month and keeps only the Mac games from it. If it picks the wrong game, add `launchbox <id>` to the game's `.sheep` file; the id is the number in the game's gamesdb.launchbox-app.com address.
- **MobyGames** (optional, needs your own API key): **F1 > Power Mac Scraper** asks for it (or put it in `/userdata/system/configs/sheepshaver/mobygames.conf`) and then also checks MobyGames for games LaunchBox doesn't have.
- **ES's built-in scrapers:** ScreenScraper has little classic Mac art. TheGamesDB (Batocera's Mac OS platform) is worth a try.
- System logos for themes that use `art/logos/<system>.png`, such as Carbon, are linked in automatically.

## Where things live

| Path | What |
|---|---|
| `/userdata/roms/powermac/` | Your games (`.sheep` files) and `Mac OS 9.sheep` (the desktop) |
| `/userdata/roms/powermacinstall/` | Game CDs, disks and archives to add |
| `/userdata/saves/powermac/System.dsk` | Macintosh HD: Mac OS, installed games and their saves |
| `/userdata/saves/powermac/games/` | Ready-made game disks, with their saves |
| `/userdata/saves/powermac/shared/` | The Mac's **Unix** disk, for moving files in and out |
| `/userdata/bios/sheepshaver/` | Mac OS ROM and your Mac OS install CD image |
| `/userdata/system/add-ons/sheepshaver/` | The emulator and the add-on's tools |
| `/userdata/system/services/sheepshaver` | Service that links the add-on into Batocera at every boot. No batocera-save-overlay. |

## How it's built

- `sheepshaver/extra/SheepShaver` is SheepShaver 2.5, built for x86_64 with SDL2 and BIN/CUE support from [kanjitalk755/macemu](https://github.com/kanjitalk755/macemu) commit `cd4d150`, with `batocera.patch`. The patch adds two things:
  - **Clean shutdown on a signal** (Hotkey+Select).
  - **Shutdown when a given program quits.** It watches Mac OS's current-program name in memory; this is how games and installers return you to ES.
- Rebuild it with `sheepshaver/extra/build-sheepshaver.sh`. It's GPL-2.0; see `sheepshaver/extra/COPYING`.
- To open a game at startup, `macimage.py` writes a Mac alias into Macintosh HD's Startup Items. It edits the disk with an undo log and rolls back if a change doesn't check out.

## Floppy with a question mark

The Mac found no disk it can start from. Run:

    python3 /userdata/system/add-ons/sheepshaver/macimage.py info /userdata/saves/powermac/System.dsk

The "startup check" at the end says what is wrong. The launcher repairs the two
common cases by itself before each start: a System Folder that isn't blessed, and
missing boot blocks (copied back from the disk's own System file).
