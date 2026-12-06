#!/bin/bash
# Uninstaller for SheepShaver, installed by sheepshaver.sh.
# Removes the emulator, its service and the links it made, the Power
# Macintosh system and its settings. Keeps your Mac OS ROM and system disk
# (/userdata/bios/sheepshaver), games (/userdata/roms/powerpc) and the
# NVRAM and shared folder (/userdata/saves/powerpc).

APP_NAME="SheepShaver"
ADDON_DIR="/userdata/system/add-ons/sheepshaver"
SERVICE="/userdata/system/services/sheepshaver"
ES_DIR="/userdata/system/configs/emulationstation"
CONF="/userdata/system/batocera.conf"

echo "Removing ${APP_NAME}..."
pkill -f "${ADDON_DIR}/SheepShaver" >/dev/null 2>&1

# Stopping the service removes the links and restores anything it backed up
batocera-services stop sheepshaver >/dev/null 2>&1
batocera-services disable sheepshaver >/dev/null 2>&1
[ -x "${SERVICE}" ] && "${SERVICE}" stop >/dev/null 2>&1
rm -f "${SERVICE}"

rm -rf "${ADDON_DIR:?}"
rm -f "${ES_DIR}/es_systems_powerpc.cfg" "${ES_DIR}/es_features_powerpc.cfg"
rm -f /userdata/system/logs/sheepshaver.log /userdata/system/logs/sheepshaver-service.log
rm -f /userdata/bios/sheepshaver/_put_files_here.txt

if [ -f "${CONF}" ]; then
    sed -i '/^powerpc\.emulator=sheepshaver$/d; /^powerpc\.core=sheepshaver$/d; /^powerpc\.bezel=none$/d' "${CONF}"
fi

echo "${APP_NAME} has been removed. Your ROM, system disk, games and saves were kept."
killall -9 emulationstation
