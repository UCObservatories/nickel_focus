"""
Apply a small, known pointing offset as the focus GUI's "Offset by ..." does
(NickelTelescopePointing.apply_offset): relative moves (POCRARC and POCDERE,
written back to back), waited for on POCOCMD.  With --mark, then mark the
target centered as the focus GUI's "Mark centered" does
(NickelTelescopePointing.mark_centered: POCGDOT), folding the offset into the
pointing zero point (POCGDX/POCGDY).  Optionally (--undo) pause for an image
and apply the opposite offset the same way.

Each write's return time is logged, with the POCOCMD, POCRARCT, POCDERET
and POCOT broadcasts and POCGDX/POCGDY after each offset.  Take an image
before and after (in the data-acquisition GUI) to see the stars move: a
positive East offset points the telescope further East, so the stars move
West.

With --mark and without --undo, the offset stays in the pointing zero point.
This is the way to restore the zero point by hand: re-acquire the target (so
no other relative offset is applied), then offset by the difference with
--mark.  The East offset is on the sky; POCGDX changes by it over cos(Dec).
"""
import time

import _common
from _common import log
from nickel_focus import slew


def timed_writes(poco):
    """Log how long each keyword write takes to return."""
    write = poco.write

    def timed_write(name, value, binary=False):
        start = time.monotonic()
        try:
            return write(name, value, binary=binary)
        finally:
            log.info(f'  write {name} = {value}: returned after {time.monotonic() - start:.3f} s')

    poco.write = timed_write


def offset(poco, recorder, east, north, mark):
    """Apply one offset with apply_offset (and mark_centered), reporting what was seen."""
    start = recorder.now()
    log.info(f'Offset {east:+.2f}" E, {north:+.2f}" N')
    telescope = slew.NickelTelescopePointing(poco)
    _common.timed('  apply_offset', telescope.apply_offset, east, north)
    if mark:
        _common.timed('  mark_centered', telescope.mark_centered)
    for keyword in ('POCOCMD', 'POCRARCT', 'POCDERET', 'POCOT'):
        log.info(f'  {keyword} broadcasts: {_since(recorder, f"nickelpoco.{keyword}", start)}')
    log.info(f'  POCGDX = {poco.read("POCGDX")}, POCGDY = {poco.read("POCGDY")}')
    log.info(f'  position: RA {poco.read("POCORAA")}, Dec {poco.read("POCODECA")}')


def _since(recorder, keyword, start):
    return [(round(t - start, 3), v) for t, v in recorder.of(keyword, since=start)]


def main():
    p = _common.parser(__doc__, actions=True)
    p.add_argument('--east', type=float, default=10.,
                   help='East offset (arcsec on the sky).  Write a negative value as '
                        '--east=-5, so it isn\'t read as an option.')
    p.add_argument('--north', type=float, default=0., help='North offset (arcsec).')
    p.add_argument('--mark', action='store_true',
                   help='Mark the target centered after each offset (mark_centered: POCGDOT), '
                        'folding it into the pointing zero point.')
    p.add_argument('--undo', action='store_true',
                   help='Then (after a pause for an image) apply the opposite offset.')
    args = p.parse_args()
    _common.start_log(__file__)

    poco, _ = _common.connect(cam=False, read_only=not args.go)
    log.info(f'POCGDX = {poco.read("POCGDX")}, POCGDY = {poco.read("POCGDY")}')
    steps = [
        'Pause while you take an image, for comparison.',
        f'Offset {args.east:+.2f}" E, {args.north:+.2f}" N (apply_offset: POCRARC and POCDERE, '
        'waited for on POCOCMD).',
    ]
    if args.mark:
        steps.append('Mark the target centered (mark_centered: POCGDOT; wait for '
                     'POCRARCT/POCDERET = 0, then POCOT = 0).')
    if args.undo:
        steps.append('Pause for an image, then offset back the same way.')
    _common.plan(args, steps)

    timed_writes(poco)
    recorder = _common.Recorder(
        [(poco, ['POCOT', 'POCOCMD', 'POCGDX', 'POCGDY', 'POCRARCT', 'POCDERET',
                 'POCORAA', 'POCODECA'])], echo=False
    )
    _common.pause('Take an image now, before the offset.')
    try:
        offset(poco, recorder, args.east, args.north, args.mark)
        if args.undo:
            _common.pause('Take an image now to see where the stars moved.')
            offset(poco, recorder, -args.east, -args.north, args.mark)
    finally:
        recorder.summary()


if __name__ == '__main__':
    main()
