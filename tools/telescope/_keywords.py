"""
Named sets of ``nickelpoco`` keywords for the telescope check scripts.

The sets cover what the focus GUI depends on: moving to a target, offsetting,
marking the telescope centered, and changing focus.  The status, target and
offset keywords show what a command changed. The command keywords are the
ones a GUI writes. The settings change how guider offsets behave, so they
are read once rather than watched.
"""

STATUS = [
    'POCSTOP', 'POCTRCK', 'POCOT', 'POCOCMD', 'POCMVFIN', 'POCGDFIN', 'POCMSG', 'POCMSER',
]
"""Motion enabled, tracking, move-finished flags, and poco's messages."""

TARGET = [
    'POCRAT', 'POCDECT', 'POCRAC', 'POCDECC', 'POCRAD', 'POCDECD', 'POCORAD', 'POCODECD',
    'POCORAC', 'POCODECC', 'POCNXRA', 'POCNXDEC', 'POCNXNME', 'POCNXEPO', 'POCNXEPT',
    'POCOBJNA', 'POCEPOCH', 'POCEPOTY',
]
"""The target, the next target, and the desired and commanded positions."""

OFFSETS = [
    'POCRARCT', 'POCRARET', 'POCDERET', 'POCGDX', 'POCGDY', 'POCGDRX', 'POCGDRY', 'POCGDITO',
]
"""Relative-offset totals, the guider correction and rates, and where guider corrections go."""

COMMANDS = [
    'POCRARC', 'POCRARE', 'POCDERE', 'POCITIX', 'POCITIY', 'POCGDIX', 'POCGDIY', 'POCGDIPX',
    'POCGDIPY', 'POCGDOT', 'POCSETAT', 'POCTOTA', 'POCGDCL', 'POCGDZST', 'POCGDZRT',
]
"""
Write-only keywords (they can't be read).  Their help says they broadcast, so
subscribing may show what a GUI writes; if one can't be subscribed to, the
recorder says so and carries on.
"""

ACTUAL = ['POCRAA', 'POCDECA', 'POCORAA', 'POCODECA', 'POCENXER', 'POCENYER', 'POCRMS']
"""The actual position (catalog and observed frames) and position errors.  They broadcast continually."""

FOCUS = ['POCSECLK', 'POCSECPD', 'POCSECPA', 'POCSMNH', 'POCPADBS']
"""The secondary's lock, demand and position; whether it needs homing; its paddle buttons."""

SETTINGS = [
    'POCGDITO', 'POCGDCR', 'POCGDSAJ', 'POCGDROT', 'POCGDMI', 'POCGDMIA', 'POCGDSCX',
    'POCGDSCY', 'POCTVCCD', 'POCOTP', 'POCINSTR',
]
"""How guider corrections are routed, scaled, rotated and flipped; on-target tolerance."""

FREQUENT = ACTUAL + ['POCORAC', 'POCODECC']
"""
Keywords that broadcast too often to echo each value: the actual position
and its errors, and the apparent commanded position (POCORAC/POCODECC, about
every 0.12 s, even with tracking on).
"""

SETS = {
    'motion': STATUS + TARGET + OFFSETS + COMMANDS + ACTUAL,
    'focus': ['POCSTOP'] + FOCUS,
    'all': STATUS + TARGET + OFFSETS + COMMANDS + ACTUAL + FOCUS,
}
"""Sets that ``watch_keywords --set`` accepts."""
