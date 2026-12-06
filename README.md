# SheepShaver (Power Macintosh) for Batocera

A [Batocera Unofficial Add-ons](https://github.com/batocera-unofficial-addons/batocera-unofficial-addons) (BUA) add-on that adds a **Power Macintosh** system to EmulationStation, running Mac OS 7.5.2–9.0.4 games with [SheepShaver](https://github.com/kanjitalk755/macemu).

The `sheepshaver/` folder is laid out the way BUA expects, so it can be copied into the BUA repo unchanged. After that, all links point to the BUA repo.

## What you get

- A **Power Macintosh** system in ES (`powerpc`, using the `macintosh` theme art and scraping).
- **Install a game once, then it launches from ES.** Drop a game CD, archive or disk into `/userdata/roms/powerpc`, install it, and it gets its own ES entry that boots straight into the game.
- **Settings in the ES menus** (system-wide and per game): RAM, Mac screen resolution, integer scaling, JIT, sound, idle wait and boot from CD.
- **Controller support.** The left stick moves the mouse and A clicks. The D-pad and right stick are arrow keys, B is Return, X is Space, Y is Cmd+period, Start is Esc and Select is Tab. L1/R1/L2/R2 are Cmd/Option/Ctrl/Shift.
  - **Hotkey+Select** shuts Mac OS down cleanly and returns to ES.
  - **Hotkey+Start** exits immediately.
  - You can override the mapping in `/userdata/system/configs/evmapy/powerpc.keys`.
- **F1 > Applications > SheepShaver Setup** installs Mac OS, and afterwards opens the Mac desktop in a window.
- A **shared folder** for moving files between the Mac and Batocera.
- Works with Batocera 40–43 (configgen) and 44+ (batocera-launch). x86_64 only.

## 1. Set up Mac OS (once)

You supply your own Mac OS 9 install CD image, version 9.0.4 or earlier (SheepShaver can't run 9.1 or later). It can be `.iso`, `.toast`, `.cdr`, `.img` or `.dmg`. There are three ways to point the add-on at it:

- **When installing:** the installer asks for a path on the Batocera machine or a link to your copy. You can also pass it in advance: `SHEEPSHAVER_OS=/userdata/MacOS904.iso`.
- **Drop it in** `/userdata/bios/sheepshaver/`.
- **From SSH or Xterm:** `/userdata/system/add-ons/sheepshaver/setup /path/to/image.iso` (a link also works).

From the image, the add-on does the rest on its own:
- converts a `.dmg` (zlib, bzip2, ADC or raw),
- **copies the `Mac OS ROM` file out of the CD**,
- creates a **4 GB "Macintosh HD" that's already formatted**.

Then open **F1 > Applications > SheepShaver Setup**. Run **Mac OS Install**, pick **Macintosh HD** and click **Start**. When it finishes, choose **Special > Shut Down**. From then on, `Mac OS 9` in the Power Macintosh system boots the Mac desktop.

Already have a SheepShaver disk with Mac OS installed? Put it at `/userdata/saves/powerpc/System.dsk` and its `Mac OS ROM` file in `/userdata/bios/sheepshaver/`.

## 2. Add games

Drop the game into `/userdata/roms/powerpc` and pick it in ES. What happens depends on what you dropped in:

| You drop in | What happens the first time |
|---|---|
| A game CD: `.iso` `.toast` `.cdr` `.cue`/`.bin` `.dmg` | Mac OS boots with the CD and a new, empty disk named after the game. Run the game's installer, choose that disk, then **Special > Shut Down** (or Hotkey+Select). |
| An archive: `.sit` `.hqx` `.sea` `.cpt`, MacBinary `.bin` | Same, with the archive on the **Unix** disk. Double-click it (StuffIt Expander unpacks it), put the game on the game's disk, and shut down. |
| A ready-made game disk: `.dsk` `.img` `.hfv` `.hda` with a game on it | Nothing to install. It's moved to the saves folder and the game opens. |

After you shut down, the add-on finds the game's program on its disk, or on the CD if the game runs from the CD. It makes **`Game.sheep`**, which ES shows as the game, and moves the installer into the hidden `roms/powerpc/.media` folder. From then on, **picking the game boots Mac OS and opens the game by itself**:
- The add-on writes a Mac alias into the System Folder's Startup Items before each launch.
- Quitting the game leaves you on the Mac desktop. Hotkey+Select takes you back to ES.

If it picked the wrong program, edit the `autostart` line in the game's `.sheep` file (`Volume:Folder:Program`). A `.sheep` file is plain text:

```
disk /userdata/saves/powerpc/games/Myst.dsk
cdrom .media/Myst.toast
autostart Myst:Myst:Myst
```

## Where things live

| Path | What |
|---|---|
| `/userdata/roms/powerpc/*.sheep` | Your games, as ES shows them |
| `/userdata/roms/powerpc/.media/` | Installer CDs and archives, kept for games that check for their CD |
| `/userdata/saves/powerpc/System.dsk` | Macintosh HD (Mac OS, and the Preferences where many games save) |
| `/userdata/saves/powerpc/games/` | One disk per installed game, with its saves |
| `/userdata/saves/powerpc/shared/` | Shows up on the Mac as the **Unix** disk, for moving files in and out |
| `/userdata/bios/sheepshaver/` | `Mac OS ROM` and your Mac OS install CD image |

Everything a game changes is under `/userdata/saves/powerpc`, so backing that folder up backs up all your Mac progress. Disks are sparse files, so a 4 GB disk only takes the space its files use on ext4/btrfs. On exFAT or NTFS drives they take their full size.

## How it's put together

| Path | What |
|---|---|
| `/userdata/system/add-ons/sheepshaver/SheepShaver` | The emulator, at the root of the add-on folder and called directly |
| `.../launcher` | Runs a game, an install session or a ready-made game disk; writes SheepShaver's prefs from the ES settings; sets the game to open at startup |
| `.../setup`, `.../macimage.py` | Mac disk tool: `.dmg` conversion, ROM extraction, blank disks, finding the game's program, and writing the Startup Items alias. It edits the Mac OS disk carefully, keeping an undo log and rolling back if a change doesn't check out. |
| `.../rootfs/` | Files linked into `/` at boot: `usr/share/evmapy/powerpc.keys` and `usr/share/applications/SheepShaver.desktop` |
| `.../generator/`, `.../launch/` | Emulator code for configgen (40–43) and batocera-launch (44+) |
| `/userdata/system/services/sheepshaver` | **Service** that symlinks the above into the live system at every boot and removes the links on stop. No `batocera-save-overlay`. It also points the ES system at `emulatorlauncher` or `batocera-launch` as needed, and puts back `powerpc.emulator/core` in `batocera.conf` if an update removed them. |
| `/userdata/system/configs/emulationstation/es_systems_powerpc.cfg`, `es_features_powerpc.cfg` | The ES system and its settings menu |

`batocera-services status sheepshaver` shows whether all the links are in place.

## Install

Once it's in BUA, install it from the BUA app. To test from this repo before then, run this in SSH/Xterm:

```bash
curl -L https://github.com/rmach89/Powerpc-bato/raw/main/sheepshaver/sheepshaver.sh | SHEEPSHAVER_BASE_URL=https://github.com/rmach89/Powerpc-bato/raw/main/sheepshaver bash
```

Uninstall (keeps your ROM, Mac OS disk, games and saves):

```bash
curl -L https://github.com/rmach89/Powerpc-bato/raw/main/sheepshaver/sheepshaver_uninstall.sh | bash
```

## Submitting to BUA

1. Copy `sheepshaver/` into the root of the BUA repo.
2. Add this entry to `app/apps_x86.json`:

```json
{
  "name": "SheepShaver",
  "description": "PowerPC Mac emulator (Mac OS 7.5.2 - 9.0.4) - adds a Power Macintosh system to EmulationStation.",
  "categories": ["Game Utilities"],
  "install": "curl -L https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/raw/refs/heads/main/sheepshaver/sheepshaver.sh | bash",
  "uninstall": "curl -Ls https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/raw/refs/heads/main/sheepshaver/sheepshaver_uninstall.sh | bash"
}
```

## The SheepShaver binary

`sheepshaver/extra/SheepShaver` is SheepShaver 2.5, built for x86_64 with SDL2 and BIN/CUE support from [kanjitalk755/macemu](https://github.com/kanjitalk755/macemu) commit `cd4d150`. It includes `clean-shutdown.patch`: on SIGUSR1 it presses the Mac's Power key and then Return, which is how Hotkey+Select shuts Mac OS down cleanly.

It's GPL-2.0; see `sheepshaver/extra/COPYING`. It needs glibc 2.38 or newer (Batocera 40+). Rebuild it with `sheepshaver/extra/build-sheepshaver.sh`.
