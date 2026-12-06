#!/bin/bash
# Installer for SheepShaver, a PowerPC Mac emulator (Mac OS 7.5.2 - 9.0.4).
# Adds a "Power Macintosh" system (powerpc) to EmulationStation with its own
# settings menu, a controller-as-mouse mapping and Hotkey+Start to exit, plus
# F1 > Applications > SheepShaver Setup to install Mac OS 9.
#
# Files:  /userdata/system/add-ons/sheepshaver   (emulator, launcher, links source)
#         /userdata/system/services/sheepshaver  (links them into the system at boot)
# You add: /userdata/bios/sheepshaver/"Mac OS ROM" (from a Mac OS 9 CD)
#          /userdata/bios/sheepshaver/<Mac OS 9.0.4 install CD>.iso (for setup)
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
chmod +x "${ADDON_DIR}/launcher"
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
mkdir -p "${BIOS_DIR}" "${SAVES_DIR}/shared"
if [ ! -e "${ROM_DIR}/Mac OS 9.sheep" ]; then
    cat > "${ROM_DIR}/Mac OS 9.sheep" <<'EOF'
# Boots Mac OS 9 from /userdata/bios/sheepshaver with no extra disks.
# Copy this file to make a launcher for a game, adding lines such as:
#   disk Bugdom.dsk
#   cdrom Myst.iso
# Paths are relative to this folder. Or just put .dsk/.img/.iso games here.
EOF
fi
cat > "${BIOS_DIR}/_put_files_here.txt" <<'EOF'
SheepShaver (Power Macintosh) needs:

  Mac OS ROM   The "Mac OS ROM" file from the System Folder of a Mac OS 9 CD
               (a New World ROM). Names also accepted: newworld86.rom, *.rom

  System.dsk   Your Mac OS 9.0.4 system disk. To make one, put a Mac OS 9.0.4
               install CD image (.iso/.toast/.cdr) here and open
               F1 > Applications > SheepShaver Setup. It creates a blank
               System.dsk, boots the CD; initialize the disk and install.
               Remove the CD image here when done.

Files shared with the Mac (the "Unix" disk): /userdata/saves/powerpc/shared
EOF

echo "Installing the sheepshaver service..."
fetch extra/sheepshaver-service "${SERVICE}"
chmod +x "${SERVICE}"
batocera-services enable sheepshaver
batocera-services start sheepshaver || "${SERVICE}" start

echo
echo "${APP_NAME} is installed."
echo "Next: put the Mac OS ROM file (and a Mac OS 9.0.4 install CD image) in ${BIOS_DIR},"
echo "then run F1 > Applications > SheepShaver Setup to install Mac OS 9."
killall -9 emulationstation
exit 0
