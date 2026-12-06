from __future__ import annotations

from batocera_common.dataclasses import cached_dataclass, cached_property
from batocera_launch import Command, Emulator, HotkeysContext

_LAUNCHER = '/userdata/system/add-ons/sheepshaver/launcher'


# batocera-launch emulator for SheepShaver (Batocera 44 and later, which have
# no configgen). The sheepshaver service links this package and its
# dist-info (the "sheepshaver" entry point) into Python's site-packages at
# boot. The launcher reads the ES options itself from batocera.conf.
@cached_dataclass
class SheepShaver(Emulator):

    @cached_property
    def hotkeygen_context(self) -> HotkeysContext:
        # Ctrl+Esc is SheepShaver's own quit key (Hotkey+Start)
        return {
            'name': 'sheepshaver',
            'keys': {'exit': ['KEY_LEFTCTRL', 'KEY_ESC']},
        }

    async def configure(self) -> Command:
        return Command([_LAUNCHER, str(self.rom)])
