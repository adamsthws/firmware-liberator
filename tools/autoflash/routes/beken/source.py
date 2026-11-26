"""What a Beken device runs when a run starts, where what it answers as does
not say enough: firmware an earlier release ran part way, which no route of
this one's carries on, as Espressif's (routes/espressif/source.py). The device
is found, whatever its family, by routes/source.py.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

from tools.autoflash.errors import Abort

if TYPE_CHECKING:
    from tools.autoflash.context import Context

# A device found on the interim OpenBeken an earlier release ran part way
# through a conversion to ESPHome, which this release neither installs nor
# carries a run on from: its installer does all that firmware did. The
# device keeps its own data, and the interim firmware takes the release that
# sent it on to ESPHome as before.
EARLIER_PART_WAY = ("the device runs the interim firmware an earlier release of this tool ran part way through a "
                    "conversion to ESPHome, and this release does not carry such a run on: finish it with the "
                    "release that began it, then run this one to take the device on to another firmware")


def step_earlier_part_way(ctx: Context) -> dict[str, Any]:
    """A6 - a run an earlier release began from its interim firmware
    ("interim": routes.beken.EARLIER_SOURCES), carried on by this one: it
    stops here, nothing written, as a fresh run finding the device there
    does (routes/source.py), never ending as if converted."""
    raise Abort(EARLIER_PART_WAY)
