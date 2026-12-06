# SheepShaver (Power Macintosh) for Batocera

A [Batocera Unofficial Add-ons](https://github.com/batocera-unofficial-addons/batocera-unofficial-addons) (BUA) add-on that adds a **Power Macintosh** system to EmulationStation, running Mac OS 7.5.2–9.0.4 software with [SheepShaver](https://github.com/kanjitalk755/macemu).

The `sheepshaver/` folder is laid out the way BUA expects, so it can be copied into the BUA repo unchanged. After that, all links point to the BUA repo.

## What it adds

- **Power Macintosh system in ES** (`powerpc`, uses the `macintosh` theme art) with its own settings in the ES menus (system-wide and per game): RAM, Mac screen resolution, integer scaling, JIT, sound, idle wait and boot from CD.
- **Controller support:** the left stick moves the mouse, A clicks, the D-pad and right stick are arrow keys, B is Return, Y is Cmd+period, and the shoulder buttons are Cmd/Option/Ctrl/Shift. **Hotkey+Start exits.** You can override the mapping in `/userdata/system/configs/evmapy/powerpc.keys`.
- **F1 > Applications > SheepShaver Setup**, which installs Mac OS 9 in a window.
- Works with Batocera 40–43 (configgen generator) and 44+ (batocera-launch emulator). x86_64 only.

## How it's put together

| Path | What |
|---|---|
| `/userdata/system/add-ons/sheepshaver/SheepShaver` | The emulator, at the root of the add-on folder and called directly |
| `/userdata/system/add-ons/sheepshaver/launcher` | Writes SheepShaver's prefs for each game from the ES settings, then runs it |
| `/userdata/system/add-ons/sheepshaver/setup`, `macimage.py` | Prepares Mac OS from your own install image: converts .dmg, copies out the ROM, creates a formatted Macintosh HD |
| `/userdata/system/add-ons/sheepshaver/rootfs/` | Files linked into `/` at boot: `usr/share/evmapy/powerpc.keys` and `usr/share/applications/SheepShaver.desktop` |
| `/userdata/system/add-ons/sheepshaver/generator/`, `launch/` | Emulator code for configgen (40–43) and batocera-launch (44+) |
| `/userdata/system/services/sheepshaver` | **Service** that symlinks all of the above into the live system at every boot and removes the links on stop. No `batocera-save-overlay`. It also points the ES system at `emulatorlauncher` or `batocera-launch` as needed, and puts back `powerpc.emulator/core` in `batocera.conf` if an update removed them. |
| `/userdata/system/configs/emulationstation/es_systems_powerpc.cfg`, `es_features_powerpc.cfg` | The ES system and its settings menu |

`batocera-services status sheepshaver` shows whether all the links are in place.

## Setting up Mac OS 9

You supply your own Mac OS 9 install CD image, version 9.0.4 or earlier (SheepShaver can't run 9.1 or later). It can be `.iso`, `.toast`, `.cdr`, `.img` or `.dmg`. There are three ways to point the add-on at it:

- **When installing:** the installer asks for a path on the Batocera machine or a link to your copy. You can also pass it in advance: `SHEEPSHAVER_OS=/userdata/MacOS904.iso`.
- **Drop it in** `/userdata/bios/sheepshaver/`.
- **From SSH or Xterm:** `/userdata/system/add-ons/sheepshaver/setup /path/to/image.iso` (a link also works).

From the image, the add-on does the rest on its own:
- converts a `.dmg` (zlib, bzip2, ADC or raw) to a `.toast`,
- **copies the `Mac OS ROM` file out of the CD** (HFS, HFS+, hybrid or partitioned discs),
- creates `System.dsk`, a **4 GB "Macintosh HD" that's already formatted**, so Mac OS doesn't ask to initialize a disk.

Then open **F1 > Applications > SheepShaver Setup**. It boots the CD; run **Mac OS Install**, pick **Macintosh HD** and click **Start**. When it finishes, choose **Special > Shut Down**. Setup notices Mac OS is installed and boots from the disk from then on, and `Mac OS 9` in the Power Macintosh system boots your Mac.

Already have a SheepShaver disk with Mac OS installed? Put it in the bios folder as `System.dsk`, along with its `Mac OS ROM` file.

## Adding games (`/userdata/roms/powerpc`)

- `.dsk .img .hfv .hda .dmg`: mounted as an extra disk next to Mac OS
- `.iso .toast .cdr .bin .cue`: mounted as a CD (turn on *Boot from CD* for bootable discs)
- `.sheep`: a text file of SheepShaver prefs lines, e.g. `disk Bugdom.dsk` and `cdrom Myst.iso`, with paths relative to the file. `Mac OS 9.sheep`, which just boots the Mac, is created for you.

To move files to and from the Mac, use `/userdata/saves/powerpc/shared`, which shows up on the Mac desktop as the "Unix" disk.

## Install

Once it's in BUA, install it from the BUA app. To test from this repo before then, run this in SSH/Xterm:

```bash
curl -L https://github.com/rmach89/Powerpc-bato/raw/main/sheepshaver/sheepshaver.sh | SHEEPSHAVER_BASE_URL=https://github.com/rmach89/Powerpc-bato/raw/main/sheepshaver bash
```

Uninstall (keeps your ROM, system disk, games and saves):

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

`sheepshaver/extra/SheepShaver` is SheepShaver 2.5, built for x86_64 with SDL2 from [kanjitalk755/macemu](https://github.com/kanjitalk755/macemu) commit `cd4d150`. It's GPL-2.0; see `sheepshaver/extra/COPYING`. It needs glibc 2.38 or newer (Batocera 40+). Rebuild it with `sheepshaver/extra/build-sheepshaver.sh`.
