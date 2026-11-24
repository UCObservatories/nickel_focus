"""
Compare two ways of changing focus, timing each and recording the secondary's
lock (POCSECLK), demand (POCSECPD) and position (POCSECPA):

- unlock: unlock the secondary (POCSECLK = off) and then write the demand,
  then wait for poco to relock it.  This is Focus.set_to, which the focus GUI
  uses, and it is called here unchanged.
- demand: write only the demand, as the observer GUI appears to, and see
  whether poco unlocks, moves and relocks the secondary on its own.

Each method moves the focus out by --step and back, --repeat times.  If
writing the demand alone doesn't start a move within --start-timeout, the
script unlocks the secondary so that the move completes, and reports that
the demand alone wasn't enough.

It also checks, by default, whether poco relocks the secondary on its own
after an unlock with no demand change (--no-unlock-only skips this).  If poco
relocks before the demand arrives, the unlock-first sequence would see the
lock come back on too early.  If the secondary is still unlocked after
--unlock-wait, the script locks it again.

At the end, the focus is returned to its starting demand and the secondary
is left locked.  The camera must not be exposing, and no exposure is taken.
"""
import time

import _common
from _common import log
from nickel_focus.focus import Focus
from nickel_focus.services import require

FOCUS_RANGE = (165, 500)
"""The focus values Focus.set_to accepts."""

MOVE_THRESHOLD = 0.05
"""
A POCSECPA change (focus units) taken as the start of a move.  The
position drifts by less than about 0.01 while locked.
"""

QUIET_TIME = 3.
"""Seconds with no POCSECPA broadcast after which a move with no unlock is taken as done."""


def wait_until(condition, timeout, poll=0.05):
    """Poll ``condition`` until it returns True or ``timeout`` seconds pass; return the result."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(poll)
    return bool(condition())


class Move:
    """
    The recorded broadcasts of one focus change, and what they show.

    Parameters
    ----------
    recorder : :class:`_common.Recorder`
        Recording POCSECLK and POCSECPA.
    method : :obj:`str`
        How the move was made, for the report.
    target : :obj:`float`
        The demanded focus.
    """

    def __init__(self, recorder, method, target):
        self.recorder = recorder
        self.method = method
        self.target = target
        self.start = recorder.now()
        self.initial = float(recorder.last_before('nickelpoco.POCSECPA', self.start))
        self.write_time = None
        self.outcome = 'unfinished'
        self.end = None

    def close(self):
        """End the move: later broadcasts belong to the next one."""
        self.end = self.recorder.now()

    def _events(self, keyword):
        events = self.recorder.of(keyword, since=self.start)
        return events if self.end is None else [(t, v) for t, v in events if t <= self.end]

    def _lock_events(self):
        return self._events('nickelpoco.POCSECLK')

    def _positions(self):
        return [(t, float(v)) for t, v in self._events('nickelpoco.POCSECPA')]

    def unlocked_at(self):
        """When the secondary was first reported unlocked, or None."""
        return next((t for t, v in self._lock_events() if v.lower() == 'off'), None)

    def relocked_at(self):
        """When the secondary was first reported locked after being unlocked, or None."""
        unlocked = self.unlocked_at()
        if unlocked is None:
            return None
        return next((t for t, v in self._lock_events() if t > unlocked and v.lower() == 'on'), None)

    def moving_at(self):
        """When POCSECPA first moved more than :data:`MOVE_THRESHOLD`, or None."""
        return next(
            (t for t, v in self._positions() if abs(v - self.initial) > MOVE_THRESHOLD), None
        )

    def started(self):
        """Whether the secondary was unlocked or moved."""
        return self.unlocked_at() is not None or self.moving_at() is not None

    def finished(self):
        """
        Whether the move is over: relocked after an unlock, or, with no
        unlock, moved and then quiet for :data:`QUIET_TIME`.
        """
        if self.relocked_at() is not None:
            return True
        positions = self._positions()
        return (self.unlocked_at() is None and self.moving_at() is not None
                and self.recorder.now() - positions[-1][0] > QUIET_TIME)

    def report(self):
        """Log the move's timings (from its start) and where the secondary ended."""
        def since(t):
            return '-' if t is None else f'{t - self.start:.3f} s'

        positions = self._positions()
        final = positions[-1][1] if positions else self.initial
        log.info(f'  {self.method}: {self.initial:.3f} -> {self.target:g}: {self.outcome}')
        log.info(f'    write(s) returned after {self.write_time:.3f} s; '
                 f'unlocked {since(self.unlocked_at())}; moving {since(self.moving_at())}; '
                 f'last position {since(positions[-1][0] if positions else None)}; '
                 f'relocked {since(self.relocked_at())}')
        log.info(f'    final POCSECPA {final:.3f} (demand {final - self.target:+.3f}); '
                 f'{len(positions)} position broadcasts')
        lock = [(round(t - self.start, 3), v) for t, v in self._lock_events()]
        log.info(f'    POCSECLK broadcasts: {lock}')
        return final


def move_by_unlock(poco, recorder, target, timeout):
    """Change focus with Focus.set_to (unlock, then demand, then wait for the relock)."""
    move = Move(recorder, 'unlock', target)
    start = time.monotonic()
    try:
        Focus(poco).set_to(target)
        move.outcome = 'relocked'
    except ValueError as e:
        move.outcome = f'failed: {e}'
    move.write_time = time.monotonic() - start
    wait_until(move.finished, timeout)
    return move


def move_by_demand(poco, recorder, target, start_timeout, timeout):
    """
    Change focus by writing only POCSECPD.  If no move starts within
    ``start_timeout``, unlock the secondary so it completes.
    """
    move = Move(recorder, 'demand', target)
    start = time.monotonic()
    poco.set_secondary_demand(target)
    move.write_time = time.monotonic() - start
    if not wait_until(move.started, start_timeout):
        log.info(f'  Writing POCSECPD alone started no move within {start_timeout:g} s; '
                 'unlocking the secondary to finish it.')
        poco.set_secondary_lock(False)
        # Wait on the recorded broadcasts: POCSECLK reads "on" until the
        # unlock's broadcast arrives, so waiting for "on" could end at once.
        locked = wait_until(move.finished, timeout)
        move.outcome = f'demand alone did not move it; after unlocking, relocked: {locked}'
        return move
    if wait_until(move.finished, timeout):
        move.outcome = 'moved and relocked' if move.relocked_at() else 'moved without unlocking'
    else:
        move.outcome = f'moved, but did not finish within {timeout:g} s'
    return move


def unlock_only(poco, recorder, wait):
    """
    Unlock the secondary without changing the demand, and see whether poco
    relocks it within ``wait`` seconds; if not, lock it.
    """
    start = recorder.now()
    _common.timed('  POCSECLK = off (write returned)', poco.set_secondary_lock, False)
    relocked = wait_until(
        lambda: any(v.lower() == 'on' for t, v in recorder.of('nickelpoco.POCSECLK', since=start)
                    if t > start), wait
    )
    lock = [(round(t - start, 3), v) for t, v in recorder.of('nickelpoco.POCSECLK', since=start)]
    log.info(f'  POCSECLK broadcasts: {lock}')
    if relocked:
        log.info('  poco relocked the secondary on its own, with no demand change.')
    else:
        log.info(f'  Still unlocked after {wait:g} s; locking it.')
        poco.set_secondary_lock(True)
        log.info(f'  locked: {poco.secondary_locked(timeout=10)}')
    return relocked


def restore(poco, original):
    """Return the focus to ``original`` and make sure the secondary is locked."""
    log.info(f'Restoring the focus to {original}:')
    if abs(poco.secondary_demand() - original) >= .1:
        Focus(poco).set_to(original)
    if not poco.secondary_locked(timeout=1):
        log.info('  The secondary is unlocked; locking it.')
        poco.set_secondary_lock(True)
        poco.secondary_locked(timeout=10)
    log.info(f'  POCSECPD = {poco.secondary_demand()}, POCSECPA = {poco.secondary_position()}, '
             f'POCSECLK = {poco.read("POCSECLK")}')


def main():
    p = _common.parser(__doc__, actions=True)
    p.add_argument('--step', type=float, default=5., help='Focus step (focus units).')
    p.add_argument('--repeat', type=int, default=1, help='Out-and-back moves per method.')
    p.add_argument('--first', choices=['demand', 'unlock'], default='demand',
                   help='Which method to run first.')
    p.add_argument('--start-timeout', type=float, default=10.,
                   help='Seconds for writing POCSECPD alone to start a move.')
    p.add_argument('--timeout', type=float, default=30., help='Seconds for a move to finish.')
    p.add_argument('--no-unlock-only', action='store_true',
                   help='Skip the unlock with no demand change.')
    p.add_argument('--unlock-wait', type=float, default=10.,
                   help='Seconds to wait for poco to relock after an unlock alone.')
    args = p.parse_args()
    _common.start_log(__file__)

    poco, cam = _common.connect(read_only=not args.go)
    original = poco.secondary_demand()
    target = original + args.step
    log.info(f'POCSECPA = {poco.secondary_position()}, POCSECPD = {original}, '
             f'POCSECLK = {poco.read("POCSECLK")}')
    if not FOCUS_RANGE[0] <= target <= FOCUS_RANGE[1]:
        p.error(f'{original} + {args.step} is outside the focus range {FOCUS_RANGE}.')

    methods = ['demand', 'unlock'] if args.first == 'demand' else ['unlock', 'demand']
    steps = []
    if not args.no_unlock_only:
        steps.append(f'Unlock the secondary with no demand change; wait {args.unlock_wait:g} s '
                     'for poco to relock it, and lock it if poco does not.')
    for method in methods:
        how = ('write POCSECPD alone' if method == 'demand'
               else 'unlock, then write POCSECPD (Focus.set_to)')
        steps.append(f'{args.repeat} x: {how}, to {target:g} and back to {original:g}.')
    steps.append(f'Return the focus to {original:g} and leave the secondary locked.')
    _common.plan(args, steps)

    require(
        cam.exposure_state_is('Ready', 0.5), 'The camera is exposing; try again when it is Ready.',
        'No reply from nscicam.EXPSTATE.'
    )
    require(
        poco.movement_allowed(0.5), 'Telescope movement is disabled.',
        'No reply from nickelpoco.POCSTOP.'
    )
    recorder = _common.Recorder([(poco, ['POCSECLK', 'POCSECPD', 'POCSECPA'])])
    moves = []
    try:
        if not args.no_unlock_only:
            log.info('Unlock with no demand change:')
            unlock_only(poco, recorder, args.unlock_wait)
        for method in methods:
            for _ in range(args.repeat):
                for value in (target, original):
                    log.info(f'{method}: to {value:g}')
                    if method == 'demand':
                        move = move_by_demand(poco, recorder, value, args.start_timeout,
                                              args.timeout)
                    else:
                        move = move_by_unlock(poco, recorder, value, args.timeout)
                    move.close()
                    moves.append(move)
                    move.report()
    finally:
        restore(poco, original)
        log.info('Results:')
        for move in moves:
            move.report()
        recorder.summary()


if __name__ == '__main__':
    main()
