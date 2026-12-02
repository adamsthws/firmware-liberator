"""What a run checks of a device whatever its firmware, and however it is
reached: its relay switched and its meter read (relay_check, meter_check),
and the wait for it to answer (waits). Kept apart from tools/autoflash and
tools/ewelink, as both use it; it imports nothing of either.
"""
