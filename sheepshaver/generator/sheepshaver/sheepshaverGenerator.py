from __future__ import annotations

from typing import TYPE_CHECKING

from ... import Command
from ..Generator import Generator

if TYPE_CHECKING:
    from ...types import HotkeysContext

_LAUNCHER = '/userdata/system/add-ons/sheepshaver/launcher'

# es_features options passed to the launcher as SHEEPSHAVER_<NAME> (system,
# per-game and global settings already merged by configgen).
_OPTIONS = (
    'sheepshaver_ram',
    'sheepshaver_resolution',
    'sheepshaver_jit',
    'sheepshaver_sound',
    'sheepshaver_idlewait',
    'sheepshaver_integer_scale',
    'sheepshaver_cdboot',
)


# configgen generator for SheepShaver (Batocera 40-43). The sheepshaver
# service links this folder into configgen/generators at boot.
class SheepshaverGenerator(Generator):

    def getHotkeysContext(self) -> HotkeysContext:
        # Ctrl+Esc is SheepShaver's own quit key (Hotkey+Start)
        return {
            "name": "sheepshaver",
            "keys": {"exit": ["KEY_LEFTCTRL", "KEY_ESC"]}
        }

    def getMouseMode(self, config, rom):
        return True

    def generate(self, system, rom, playersControllers, metadata, guns, wheels, gameResolution):
        env = {}
        for option in _OPTIONS:
            value = system.config.get(option)
            if value not in (None, ''):
                env['SHEEPSHAVER_' + option[len('sheepshaver_'):].upper()] = str(value)
        try:
            env['SHEEPSHAVER_SCREEN'] = f"{gameResolution['width']}x{gameResolution['height']}"
        except (KeyError, TypeError):
            pass

        return Command.Command(array=[_LAUNCHER, str(rom)], env=env)


# Name used by some configgen versions
SheepShaverGenerator = SheepshaverGenerator
