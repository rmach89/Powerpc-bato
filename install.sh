#!/bin/bash
# Power Mac for Batocera: SheepShaver (PowerPC Mac OS 7.5.2 - 9.0.4) with two
# EmulationStation systems, Power Macintosh (games) and Power Macintosh Install
# (drop games in to add them). Batocera 40+ on x86_64.
#
#   curl -L https://github.com/rmach89/Powerpc-bato/raw/main/install.sh | bash
#
# Options (environment):
#   SHEEPSHAVER_OS=<path or link>   your own Mac OS 9 install CD image
#   SHEEPSHAVER_MOBY_KEY=<key>      your MobyGames API key, for the scraper
#   SHEEPSHAVER_SRC=<folder>        install from a local copy of the repo
#   SHEEPSHAVER_NO_AUTOSETUP=1      don't start installing Mac OS right away
#
# Installs to /userdata/system/add-ons/sheepshaver and a service
# (/userdata/system/services/sheepshaver) that links it into the system at
# every boot. No batocera-save-overlay.

APP_NAME="Power Mac (SheepShaver)"
REPO="rmach89/Powerpc-bato"
REPO_URL="${SHEEPSHAVER_BASE_URL:-}"
ADDON_DIR="/userdata/system/add-ons/sheepshaver"
SERVICE="/userdata/system/services/sheepshaver"
ES_DIR="/userdata/system/configs/emulationstation"
ROM_DIR="/userdata/roms/powermac"
INSTALL_DIR="/userdata/roms/powermacinstall"
BIOS_DIR="/userdata/bios/sheepshaver"
SAVES_DIR="/userdata/saves/powermac"
MOBY_CONF="/userdata/system/configs/sheepshaver/mobygames.conf"
SRC="${SHEEPSHAVER_SRC:-}"
WORK_DIR="/userdata/system/.sheepshaver-install-tmp"
STEP=0
STEPS=33

fail() {
    echo "ERROR: $1"
    rm -rf "${WORK_DIR}"
    command -v dialog >/dev/null 2>&1 && [ -r /dev/tty ] && dialog --title "${APP_NAME}" --msgbox "$1" 10 64 < /dev/tty 2>/dev/null
    exit 1
}

# fetch <path in the repo> <destination> [big]: with a running count, and a
# progress bar for big files
fetch() {
    mkdir -p "$(dirname "$2")"
    STEP=$((STEP + 1))
    printf '  [%2d/%d] %s\n' "${STEP}" "${STEPS}" "$1"
    if [ -n "${SRC}" ]; then
        cp -f "${SRC}/$1" "$2" || fail "Missing $1 in ${SRC}."
    elif [ "${3:-}" = "big" ]; then
        wget -q --show-progress --progress=bar:force -O "$2" "${REPO_URL}/$1" 2>&1 || fail "Failed to download $1."
    else
        wget -q -O "$2" "${REPO_URL}/$1" || fail "Failed to download $1."
    fi
}

# Download from the newest commit itself: those addresses never change, so
# GitHub's cache cannot hand out an older copy right after an update.
pick_repo_url() {
    [ -n "${REPO_URL}" ] && return
    local sha
    sha="$(wget -q -O - "https://api.github.com/repos/${REPO}/commits/main" 2>/dev/null | grep -m1 '"sha"' | cut -d'"' -f4)"
    # The API allows 60 requests an hour; git's own ref list has no such limit
    [ -n "${sha}" ] || sha="$(wget -q -O - "https://github.com/${REPO}.git/info/refs?service=git-upload-pack" 2>/dev/null \
        | tr -d '\0' | grep -a -o '[0-9a-f]\{40\} refs/heads/main' | head -n1 | cut -c1-40)"
    if [ -n "${sha}" ]; then
        REPO_URL="https://raw.githubusercontent.com/${REPO}/${sha}"
        echo "Version: ${sha:0:7}"
    else
        REPO_URL="https://raw.githubusercontent.com/${REPO}/main"
        echo "Version: latest (GitHub may still hand out an older copy for a few minutes)"
    fi
}

main() {
    [ "$(uname -m)" = "x86_64" ] || fail "${APP_NAME} needs an x86_64 PC (this is $(uname -m))."
    echo "Batocera $(batocera-version 2>/dev/null || echo '(unknown version)')"

    if [ -x "${SERVICE}" ]; then
        batocera-services stop sheepshaver >/dev/null 2>&1 || "${SERVICE}" stop >/dev/null 2>&1
    fi

    pick_repo_url
    echo "Downloading SheepShaver..."
    rm -rf "${WORK_DIR}"
    mkdir -p "${WORK_DIR}"
    fetch sheepshaver/extra/SheepShaver "${WORK_DIR}/SheepShaver" big
    chmod +x "${WORK_DIR}/SheepShaver"
    # Only missing libraries are a problem here (SheepShaver may print its help and
    # then stop with an unrelated message, which is fine).
    check="$(SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy HOME="${WORK_DIR}" "${WORK_DIR}/SheepShaver" --help 2>&1 | head -n 5)"
    if echo "${check}" | grep -qiE "error while loading shared libraries|GLIBC_[0-9.]+' not found|cannot execute"; then
        fail "SheepShaver cannot run on this Batocera (40 or newer is needed): ${check}"
    fi

    echo "Installing to ${ADDON_DIR}..."
    old_conf_backup=""
    mkdir -p "${ADDON_DIR}"
    mv -f "${WORK_DIR}/SheepShaver" "${ADDON_DIR}/SheepShaver"
    rm -rf "${WORK_DIR}"
    rm -rf "${ADDON_DIR}/rootfs" "${ADDON_DIR}/art"

    for f in launcher setup quit scrape cleanup macimage.py macos9-meta.py mobygames.py launchbox.py artsources.py box3d.py blank-macos-hfs-8g.bin.gz COPYING; do
        fetch "sheepshaver/extra/${f}" "${ADDON_DIR}/${f}"
    done
    fetch uninstall.sh "${ADDON_DIR}/uninstall.sh"
    chmod +x "${ADDON_DIR}/launcher" "${ADDON_DIR}/setup" "${ADDON_DIR}/quit" "${ADDON_DIR}/scrape" "${ADDON_DIR}/cleanup" "${ADDON_DIR}/uninstall.sh"
    rm -f "${ADDON_DIR}/blank-system-8g.bin.gz" "${ADDON_DIR}/blank-system-8g.bin.xz" "${ADDON_DIR}/blank-hfsplus-4g.bin.xz" "${ADDON_DIR}/blank-system-4g.bin.xz" "${ADDON_DIR}/blank-game-1g.bin.xz" "${ADDON_DIR}/sheepshaver-logo.png"
    for f in logo-powermac.png logo-powermacinstall.png background-powermac.jpg icon-powermac.png icon-sheepshaver.png icon-uninstall.png; do
        fetch "sheepshaver/extra/art/${f}" "${ADDON_DIR}/art/${f}"
    done

    # Menu entries from older versions (now part of SheepShaver / Power Mac Scraper)
    for f in PowerMac-Setup PowerMac-LaunchBox; do
        [ -L "/usr/share/applications/${f}.desktop" ] && rm -f "/usr/share/applications/${f}.desktop"
    done

    # Files the service links into the system at every boot
    for sys in powermac powermacinstall; do
        fetch sheepshaver/extra/powermac.keys "${ADDON_DIR}/rootfs/usr/share/evmapy/${sys}.keys"
    done
    for f in SheepShaver PowerMac-Scraper PowerMac-Uninstall; do
        fetch "sheepshaver/extra/desktop/${f}.desktop" "${ADDON_DIR}/rootfs/usr/share/applications/${f}.desktop"
    done

    # Emulator code for Batocera 40-43 (configgen) and 44+ (batocera-launch)
    fetch sheepshaver/generator/sheepshaver/__init__.py "${ADDON_DIR}/generator/sheepshaver/__init__.py"
    fetch sheepshaver/generator/sheepshaver/sheepshaverGenerator.py "${ADDON_DIR}/generator/sheepshaver/sheepshaverGenerator.py"
    fetch sheepshaver/launch/batocera_launch_sheepshaver/__init__.py "${ADDON_DIR}/launch/batocera_launch_sheepshaver/__init__.py"
    dist_info="${ADDON_DIR}/launch/batocera_launch_sheepshaver-1.0.dist-info"
    mkdir -p "${dist_info}"
    printf 'Metadata-Version: 2.1\nName: batocera-launch-sheepshaver\nVersion: 1.0\n' > "${dist_info}/METADATA"
    printf '[batocera_launch.emulators]\nsheepshaver = batocera_launch_sheepshaver:SheepShaver\n' > "${dist_info}/entry_points.txt"

    echo "Adding the Power Macintosh systems to EmulationStation..."
    rm -f "${ES_DIR}/es_systems_powerpc.cfg" "${ES_DIR}/es_features_powerpc.cfg"
    fetch sheepshaver/extra/es_systems_powermac.cfg "${ES_DIR}/es_systems_powermac.cfg"
    fetch sheepshaver/extra/es_features_powermac.cfg "${ES_DIR}/es_features_powermac.cfg"

    # Folders, with a guide in each ROM folder (ROM folders may be links to other drives)
    [ -d /userdata/saves/powerpc ] && [ ! -e "${SAVES_DIR}" ] && mv /userdata/saves/powerpc "${SAVES_DIR}"
    for d in "${ROM_DIR}" "${INSTALL_DIR}"; do [ -L "${d}" ] || mkdir -p "${d}"; done
    mkdir -p "${BIOS_DIR}" "${SAVES_DIR}/shared" "${SAVES_DIR}/games"
    fetch sheepshaver/extra/info-powermac.txt "${ROM_DIR}/info.txt"
    fetch sheepshaver/extra/info-powermacinstall.txt "${INSTALL_DIR}/info.txt"
    if [ ! -e "${ROM_DIR}/Mac OS 9.sheep" ]; then
        printf '# Boots Mac OS 9 to the desktop.\n' > "${ROM_DIR}/Mac OS 9.sheep"
    fi
    # Its description, developer, date... in the game list (empty fields only)
    python3 "${ADDON_DIR}/macos9-meta.py" || echo "WARNING: could not add the Mac OS 9 details to the game list."
    cat > "${BIOS_DIR}/info.txt" <<'EOF'
Power Mac (SheepShaver) needs your own copy of Mac OS 9 (9.0.4 or earlier).

Put your Mac OS 9 install CD image here (.iso .toast .cdr .img or .dmg) and
open F1 > Applications > Power Mac. It converts a .dmg, copies the
"Mac OS ROM" file out of the CD, creates an empty 8 GB hard disk
(/userdata/saves/powermac/System.dsk) and boots the CD. In Mac OS: click
Initialize, choose Mac OS Extended, name it Macintosh HD; run "Mac OS Install",
pick Macintosh HD, click Options and untick "Update Apple Hard Disk Drivers",
click Start, then Special > Shut Down when it is done.
Remove the CD image from here afterwards.

Already have a SheepShaver Mac OS disk? Put it at
/userdata/saves/powermac/System.dsk, and its "Mac OS ROM" file here.
EOF
    rm -f "${BIOS_DIR}/_put_files_here.txt"

    # MobyGames scraper settings (your own key)
    mkdir -p "$(dirname "${MOBY_CONF}")"
    if [ ! -f "${MOBY_CONF}" ]; then
        printf '# MobyGames scraper for Power Macintosh\n# Your API key: mobygames.com > your profile > API\napi_key=\n# Game image in ES: box3d, front or screenshot\nimage=box3d\n# Seconds between API requests (free keys allow 360 an hour: 10)\ndelay=10\n' > "${MOBY_CONF}"
    fi
    [ -n "${SHEEPSHAVER_MOBY_KEY:-}" ] && sed -i "s|^api_key=.*|api_key=${SHEEPSHAVER_MOBY_KEY}|" "${MOBY_CONF}"

    echo "Installing the sheepshaver service..."
    fetch sheepshaver/extra/sheepshaver-service "${SERVICE}"
    chmod +x "${SERVICE}"
    batocera-services enable sheepshaver >/dev/null 2>&1
    batocera-services start sheepshaver || "${SERVICE}" start

    # Mac OS: the user's own install CD image (asked for when there is a terminal)
    os_image="${SHEEPSHAVER_OS:-}"
    have_os_image() { [ -n "$(find "${BIOS_DIR}" -maxdepth 1 -type f \( -iname '*.iso' -o -iname '*.toast' -o -iname '*.cdr' -o -iname '*.dmg' -o -iname '*.img' \) 2>/dev/null | head -n1)" ]; }
    if [ -z "${os_image}" ] && [ ! -f "${SAVES_DIR}/System.dsk" ] && ! have_os_image \
            && command -v dialog >/dev/null 2>&1 && [ -r /dev/tty ]; then
        os_image="$(dialog --title "${APP_NAME}: Mac OS" --timeout 300 --inputbox \
            "Power Mac needs your own Mac OS 9 (9.0.4 or earlier) install CD image.\n\nEnter its path on this machine (e.g. /userdata/MacOS904.iso) or a link to your copy (.iso .toast .cdr .img .dmg).\n\nLeave blank to skip: you can put it in ${BIOS_DIR} later." \
            16 70 3>&1 1>&2 2>&3 < /dev/tty)"
        clear
    fi

    echo
    echo "${APP_NAME} is installed."
    if [ -n "${os_image}" ] || have_os_image; then
        if "${ADDON_DIR}/setup" ${os_image:+"${os_image}"}; then
            # Mac OS not installed yet: start installing it straight away, through
            # ES once it is back up (the same as picking Mac OS 9 Desktop)
            if ! python3 "${ADDON_DIR}/macimage.py" has-system "${SAVES_DIR}/System.dsk" >/dev/null 2>&1 \
                    && [ -z "${SHEEPSHAVER_NO_AUTOSETUP:-}" ]; then
                echo
                echo "Mac OS will now install by itself on the TV (10-20 minutes) and return to"
                echo "EmulationStation when done. Leave the controller alone meanwhile."
                setsid bash -c '
                    for i in $(seq 1 90); do
                        sleep 2
                        curl -s -m 2 http://127.0.0.1:1234/runningGame >/dev/null 2>&1 && break
                    done
                    sleep 8
                    curl -s -m 5 http://127.0.0.1:1234/reloadgames >/dev/null 2>&1
                    sleep 6
                    curl -s -m 5 -X POST -d "$1" http://127.0.0.1:1234/launch >/dev/null 2>&1
                ' _ "${ROM_DIR}/Mac OS 9.sheep" </dev/null >/dev/null 2>&1 &
            fi
        else
            echo "Mac OS setup did not finish; see above. Run ${ADDON_DIR}/setup again any time."
        fi
    elif [ ! -f "${SAVES_DIR}/System.dsk" ]; then
        echo "Next: put your Mac OS 9 install CD image in ${BIOS_DIR}"
        echo "and open F1 > Applications > Power Mac."
    fi
    echo "Then drop games into ${INSTALL_DIR} (see info.txt there)."
    killall -9 emulationstation 2>/dev/null
    exit 0
}

# The whole script is read before anything runs (safe with "curl ... | bash")
main "$@" < /dev/null
