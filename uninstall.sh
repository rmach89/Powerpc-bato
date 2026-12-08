#!/bin/bash
# Power Mac Uninstall (SheepShaver). Removes the emulator, its service and the
# links it made, and the two Power Macintosh systems. Keeps your Mac OS ROM
# (/userdata/bios/sheepshaver), games (/userdata/roms/powermac*), saves and
# Mac OS disk (/userdata/saves/powermac) and the MobyGames settings.

ADDON_DIR="/userdata/system/add-ons/sheepshaver"
SERVICE="/userdata/system/services/sheepshaver"
ES_DIR="/userdata/system/configs/emulationstation"
CONF="/userdata/system/batocera.conf"

if [ -t 0 ] && [ -z "${SHEEPSHAVER_YES:-}" ]; then
    printf "Remove Power Mac (SheepShaver)? Your games and saves are kept. [y/N] "
    read -r answer
    case "${answer}" in y|Y|yes|YES) ;; *) echo "Nothing removed."; exit 0 ;; esac
fi

echo "Removing Power Mac (SheepShaver)..."
pkill -f "${ADDON_DIR}/SheepShaver" >/dev/null 2>&1

# Stopping the service removes its links and restores anything it backed up
batocera-services stop sheepshaver >/dev/null 2>&1
batocera-services disable sheepshaver >/dev/null 2>&1
[ -x "${SERVICE}" ] && "${SERVICE}" stop >/dev/null 2>&1
rm -f "${SERVICE}"

rm -rf "${ADDON_DIR:?}"
rm -f "${ES_DIR}/es_systems_powermac.cfg" "${ES_DIR}/es_features_powermac.cfg" \
      "${ES_DIR}/es_systems_powerpc.cfg" "${ES_DIR}/es_features_powerpc.cfg"
rm -f /userdata/system/logs/sheepshaver*.log

if [ -f "${CONF}" ]; then
    sed -i -E '/^(powermac|powermacinstall|powerpc)\.(emulator|core)=sheepshaver$/d; /^(powermac|powermacinstall|powerpc)\.bezel=none$/d' "${CONF}"
fi

echo "Power Mac has been removed. Your ROM, Mac OS disk, games and saves were kept."
killall -9 emulationstation 2>/dev/null
