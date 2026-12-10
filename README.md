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
2. Open **F1 > Applications > Power Mac**. The add-on copies the Mac OS ROM out of the CD, creates a formatted 8 GB Macintosh HD, and boots the CD.
3. Mac OS installs by itself: SheepShaver opens **Mac OS Install** on the CD and answers its dialogs, and Mac OS shuts down back to ES when it is done (10-20 minutes). If it gets stuck, finish by hand: run Mac OS Install, pick Macintosh HD, click Start, then Special > Shut Down. (ES option *Automatic Mac OS install* turns this off.)

## Which games run

Power Macintosh is for the **PowerPC era of the classic Mac OS: games from about 1994 to 2001** that run on Mac OS 9.0.4.

**Runs well**
- PowerPC games from about 1994 to 2000, which accept Mac OS 7.5–9.0.4: strategy, adventure, puzzle, RPG and arcade games, and CD-ROM titles.
- 3D games that draw in software: those made with QuickDraw 3D (Nanosaur, Bugdom) and games with a software-rendering option, where hardware 3D was optional.
- Carbon games (CarbonLib) that run on Mac OS 9.0.4.

**Won't run**
- **Games that require a 3D graphics card** (OpenGL, RAVE or Glide hardware acceleration): mostly 1999–2001 3D action and racing games, such as Cro-Mag Rally and Otto Matic. SheepShaver has no 3D card. Many of these have native Linux ports or Windows versions that run in Batocera instead.
- **Games that require Mac OS 9.1, 9.2 or later**: mostly 2001–2002 releases. SheepShaver stops at Mac OS 9.0.4, because it does not emulate the PowerPC's memory management unit.
- **Mac OS X-only games** (from about 2002): these are not Mac OS 9 games.

A game's box or listing (for example the "Mac OS versions" column of Wikipedia's *List of Mac games*) shows the Mac OS it needs: a minimum of Mac OS 9.0.4 or earlier, with no 3D card required, is a good sign.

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

**F1 > Power Mac Scraper** (and every newly added game, automatically) tries Mac art from every source. Art from another system's release (steps 6 and 7) is only used when you run the scraper yourself and answer yes; it lists the games first:

1. **LaunchBox Games Database**, Mac list (free, no account)
2. **MobyGames**, Mac releases (free API key)
3. **IGDB**, Mac releases (free Twitch app: Client ID + Client Secret from dev.twitch.tv)
4. **Macintosh Garden** (no key)
5. **SteamGridDB**: covers for games still without one, and logos and backgrounds (free API key)
6. **LaunchBox**, other platforms (Windows, Linux, DOS), if you say yes
7. **IGDB**, other platforms, if you say yes

Sources that need a key ask for it once when the scraper runs in its window, check it, and keep it (asked again only if the service rejects it; `scrape --new-key` to change them). A source without a key is skipped. Each game gets its front cover, a 3D box, back cover, screenshot, background, logo and details where the source has them.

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
