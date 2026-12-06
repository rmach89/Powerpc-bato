#!/bin/bash
# Installer for SheepShaver, a PowerPC Mac emulator (Mac OS 7.5.2 - 9.0.4).
# Adds a "Power Macintosh" system (powerpc) to EmulationStation with its own
# settings menu, a controller-as-mouse mapping and Hotkey+Start to exit, plus
# F1 > Applications > SheepShaver Setup to install Mac OS 9.
#
# Files:  /userdata/system/add-ons/sheepshaver   (emulator, launcher, links source)
#         /userdata/system/services/sheepshaver  (links them into the system at boot)
# Mac OS: the user's own Mac OS 9 install CD image (.iso .toast .cdr .img .dmg).
#         Asked for here (path or link), or SHEEPSHAVER_OS=<path or link>, or
#         dropped in /userdata/bios/sheepshaver later. The ROM is taken from it.
# Games:  /userdata/roms/powerpc
#
# Testing from a local copy of this folder: SHEEPSHAVER_SRC=/path/to/sheepshaver bash sheepshaver.sh

APP_NAME="SheepShaver"
ADDON_DIR="/userdata/system/add-ons/sheepshaver"
SERVICE="/userdata/system/services/sheepshaver"
ES_DIR="/userdata/system/configs/emulationstation"
ROM_DIR="/userdata/roms/powerpc"
BIOS_DIR="/userdata/bios/sheepshaver"
SAVES_DIR="/userdata/saves/powerpc"
# SHEEPSHAVER_BASE_URL is only for testing before the add-on is in the BUA repo
BASE_URL="${SHEEPSHAVER_BASE_URL:-https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/raw/main/sheepshaver}"
SRC="${SHEEPSHAVER_SRC:-}"
WORK_DIR="/userdata/system/.sheepshaver-install-tmp"

fail() {
    echo "ERROR: $1"
    rm -rf "${WORK_DIR}"
    dialog --title "${APP_NAME}" --msgbox "$1" 8 60 2>/dev/null
    exit 1
}

# fetch <path in add-on folder> <destination>
fetch() {
    mkdir -p "$(dirname "$2")"
    if [ -n "${SRC}" ]; then
        cp -f "${SRC}/$1" "$2" || fail "Missing $1 in ${SRC}."
    else
        wget -q --show-progress -O "$2" "${BASE_URL}/$1" || fail "Failed to download $1."
    fi
}

if [ "$(uname -m)" != "x86_64" ]; then
    fail "${APP_NAME} is only available for x86_64 (this machine is $(uname -m))."
fi

echo "Batocera version: $(batocera-version 2>/dev/null || echo unknown)"

# Stop an older install's service so its links are not in use while updating
if [ -x "${SERVICE}" ]; then
    batocera-services stop sheepshaver >/dev/null 2>&1 || "${SERVICE}" stop >/dev/null 2>&1
fi

echo "Downloading ${APP_NAME}..."
rm -rf "${WORK_DIR}"
mkdir -p "${WORK_DIR}"
fetch extra/SheepShaver "${WORK_DIR}/SheepShaver"
chmod +x "${WORK_DIR}/SheepShaver"
# Make sure it runs on this Batocera (needs glibc 2.38+ and SDL2)
if ! SDL_VIDEODRIVER=dummy "${WORK_DIR}/SheepShaver" --help >/dev/null 2>&1; then
    err="$(SDL_VIDEODRIVER=dummy "${WORK_DIR}/SheepShaver" --help 2>&1 | head -n3)"
    fail "${APP_NAME} cannot run on this Batocera version (40 or newer is needed): ${err}"
fi

echo "Installing to ${ADDON_DIR}..."
mkdir -p "${ADDON_DIR}"
mv -f "${WORK_DIR}/SheepShaver" "${ADDON_DIR}/SheepShaver"
rm -rf "${WORK_DIR}"

fetch extra/launcher "${ADDON_DIR}/launcher"
fetch extra/setup "${ADDON_DIR}/setup"
fetch extra/macimage.py "${ADDON_DIR}/macimage.py"
fetch extra/blank-system-4g.bin.xz "${ADDON_DIR}/blank-system-4g.bin.xz"
fetch extra/blank-game-1g.bin.xz "${ADDON_DIR}/blank-game-1g.bin.xz"
rm -f "${ADDON_DIR}/blank-hfsplus-4g.bin.xz"
chmod +x "${ADDON_DIR}/launcher" "${ADDON_DIR}/setup"
fetch extra/COPYING "${ADDON_DIR}/COPYING"
fetch extra/sheepshaver-logo.png "${ADDON_DIR}/sheepshaver-logo.png"

# Files the service links into the system at boot
rm -rf "${ADDON_DIR}/rootfs"
fetch extra/powerpc.keys "${ADDON_DIR}/rootfs/usr/share/evmapy/powerpc.keys"
fetch extra/SheepShaver.desktop "${ADDON_DIR}/rootfs/usr/share/applications/SheepShaver.desktop"

# Batocera 40-43 (configgen) and 44+ (batocera-launch) emulator code
fetch generator/sheepshaver/__init__.py "${ADDON_DIR}/generator/sheepshaver/__init__.py"
fetch generator/sheepshaver/sheepshaverGenerator.py "${ADDON_DIR}/generator/sheepshaver/sheepshaverGenerator.py"
fetch launch/batocera_launch_sheepshaver/__init__.py "${ADDON_DIR}/launch/batocera_launch_sheepshaver/__init__.py"
dist_info="${ADDON_DIR}/launch/batocera_launch_sheepshaver-1.0.dist-info"
mkdir -p "${dist_info}"
printf 'Metadata-Version: 2.1\nName: batocera-launch-sheepshaver\nVersion: 1.0\n' > "${dist_info}/METADATA"
printf '[batocera_launch.emulators]\nsheepshaver = batocera_launch_sheepshaver:SheepShaver\n' > "${dist_info}/entry_points.txt"

echo "Adding the Power Macintosh system to EmulationStation..."
fetch extra/es_systems_powerpc.cfg "${ES_DIR}/es_systems_powerpc.cfg"
fetch extra/es_features_powerpc.cfg "${ES_DIR}/es_features_powerpc.cfg"

# Folders (the ROM folder may be a link to another drive)
[ -L "${ROM_DIR}" ] || mkdir -p "${ROM_DIR}"
mkdir -p "${BIOS_DIR}" "${SAVES_DIR}/shared" "${SAVES_DIR}/games"
if [ ! -e "${ROM_DIR}/Mac OS 9.sheep" ]; then
    cat > "${ROM_DIR}/Mac OS 9.sheep" <<'EOF'
# Boots Mac OS 9 to the desktop with no extra disks.
# Games get their own .sheep files when you install them. Lines you can use:
#   disk /userdata/saves/powerpc/games/Myst.dsk
#   cdrom .media/Myst.iso
#   autostart Myst:Myst Folder:Myst      (Volume:Folder:Program to open)
EOF
fi
cat > "${BIOS_DIR}/_put_files_here.txt" <<'EOF'
SheepShaver (Power Macintosh) needs your own copy of Mac OS 9 (9.0.4 or earlier).

Put your Mac OS 9 install CD image here (.iso .toast .cdr .img or .dmg) and
open F1 > Applications > SheepShaver Setup. Automatically, it:
  - converts a .dmg to a .toast SheepShaver can read
  - copies the "Mac OS ROM" file out of the CD
  - creates a blank formatted 4 GB "Macintosh HD"
    (/userdata/saves/powerpc/System.dsk)
  - boots the CD. Run "Mac OS Install", pick Macintosh HD, click Start,
    then Special > Shut Down when it is done.
From a terminal you can also run:
  /userdata/system/add-ons/sheepshaver/setup /path/to/your/image.iso

Already have a SheepShaver Mac OS disk? Put it in /userdata/saves/powerpc
as System.dsk, and its "Mac OS ROM" file here.

Games: drop a game CD (.iso .toast .cdr .cue .dmg), archive (.sit .hqx .sea)
or game disk (.dsk .img) in /userdata/roms/powerpc and pick it in ES. Install
it on the disk named after the game and shut down: the game then gets its own
ES entry that opens it directly. Hotkey+Select shuts Mac OS down cleanly.

Files shared with the Mac (the "Unix" disk): /userdata/saves/powerpc/shared
EOF

echo "Installing the sheepshaver service..."
fetch extra/sheepshaver-service "${SERVICE}"
chmod +x "${SERVICE}"
batocera-services enable sheepshaver
batocera-services start sheepshaver || "${SERVICE}" start

# Mac OS: the user's own install CD image. SHEEPSHAVER_OS=<path or link>, or
# asked here. Blank skips it; it can be dropped in the bios folder later.
os_image="${SHEEPSHAVER_OS:-}"
if [ -z "${os_image}" ] && [ -z "$(find "${BIOS_DIR}" -maxdepth 1 -type f \( -iname '*.iso' -o -iname '*.toast' -o -iname '*.cdr' -o -iname '*.dmg' \) 2>/dev/null | head -n1)" ] \
        && command -v dialog >/dev/null 2>&1 && [ -r /dev/tty ]; then
    os_image="$(dialog --title "${APP_NAME}: Mac OS" --timeout 300 --inputbox \
        "SheepShaver needs your own Mac OS 9 (9.0.4 or earlier) install CD image.\n\nEnter its path on this machine (e.g. /userdata/MacOS904.iso) or a link to your copy (.iso .toast .cdr .img .dmg).\n\nLeave blank to skip: you can put it in ${BIOS_DIR} later." \
        16 70 3>&1 1>&2 2>&3 < /dev/tty)"
    clear
fi

echo
echo "${APP_NAME} is installed."
if [ -n "${os_image}" ] || [ -n "$(find "${BIOS_DIR}" -maxdepth 1 -type f \( -iname '*.iso' -o -iname '*.toast' -o -iname '*.cdr' -o -iname '*.dmg' \) | head -n1)" ]; then
    "${ADDON_DIR}/setup" ${os_image:+"${os_image}"} || echo "Mac OS setup did not finish; see the message above. Run ${ADDON_DIR}/setup again any time."
else
    echo "Next: put your Mac OS 9 install CD image in ${BIOS_DIR}"
    echo "and open F1 > Applications > SheepShaver Setup. The ROM is taken from it automatically."
fi
killall -9 emulationstation
exit 0
