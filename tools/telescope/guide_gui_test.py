"""
Walk through the telescope operations the focus GUI depends on, done by hand
in the existing observer GUIs, while recording every broadcast of the motion
and focus keywords (the "all" set in _keywords.py).  Read only: this script
never writes a keyword, and no step takes an exposure.

For each step, the script says what to do and what the step should show.
Press Enter just before you act in the observer GUI, and Enter again once
the GUI shows the step finished.  The script then waits a few seconds
(--settle) for late broadcasts and lists every keyword that changed during
the step: each value with its time from the start of the step, or, for the
keywords that broadcast continually, the count and the first and last
values.  It then asks for an optional note (e.g. the coordinates you
entered).  Everything goes in the log.

At each step, "s" skips it and "q" ends the walk-through.  --list prints the
steps, and --start resumes at a given step.  The guider settings are read at
the start and the end, and any that changed are reported.

The marks (steps 4 and 6) change the pointing zero point (POCGDX/POCGDY).
Step 6 should undo step 4; compare POCGDX before step 4 with after step 6.
"""
from dataclasses import dataclass
import time

import _common
from _common import log
import _keywords
from nickel_focus.services import KTLError


@dataclass
class Step:
    title: str
    do: list
    shows: list


STEPS = [
    Step('Idle baseline', [
        'Touch nothing for about 30 s.',
    ], [
        'Which keywords broadcast on their own, and how often.',
    ]),
    Step('Acquire a catalog target', [
        'In the observer GUI, enter a star\'s catalog coordinates (RA, Dec, and the epoch the '
        'GUI asks for) and move there.  Note the coordinates and epoch at the end of the step.',
    ], [
        'Which keywords the GUI writes for a new target (POCRAD/POCDECD, or POCNX* and '
        'POCTOTA).',
        'Whether POCRAT/POCDECT and POCRAD/POCDECD hold the catalog coordinates and '
        'POCORAD/POCODECD (which clients can\'t write) the apparent ones.',
        'POCOCMD 1 then 0, and POCOT, through the slew.',
    ]),
    Step('Offset 10" E', [
        'Offset the telescope 10" East.',
    ], [
        'Which RA command keyword the GUI writes (POCRARC or POCRARE), if they broadcast.',
        'POCRARCT 0.67 s and POCRARET 0.67 s / cos(Dec); POCOCMD 1 then 0; POCOT 1.',
    ]),
    Step('Mark target as centered, with the E offset applied', [
        'Mark the target as centered.',
    ], [
        'The sign of the POCGDX change for an East offset (should be about 10" = 4.85e-5 rad).',
        'That POCRARCT/POCRARET return to 0.',
        'Whether the telescope moves (POCOCMD, POCORAA) and when POCOT returns to 0.',
        'Which keyword the mark writes (POCGDOT or POCSETAT), if they broadcast.',
    ]),
    Step('Offset 10" W', [
        'Offset the telescope 10" West.',
    ], [
        'POCRARCT -0.67 s; POCOCMD 1 then 0; POCOT 1.',
    ]),
    Step('Mark target as centered, with the W offset applied', [
        'Mark the target as centered.',
    ], [
        'POCGDX back to its value before step 4.',
    ]),
    Step('Offset 10" N', [
        'Offset the telescope 10" North.',
    ], [
        'Which Dec command keyword the GUI writes (POCDERE), if it broadcasts.',
        'POCDERET 10"; POCOCMD 1 then 0; POCOT 1.',
    ]),
    Step('Offset 10" N again, then re-acquire the same target', [
        'Offset the telescope another 10" North (20" in all).  When it has settled, move to the '
        'same target again, with the same coordinates.',
    ], [
        'Whether two offsets add (POCDERET 20").',
        'Whether a new target clears a Dec offset (POCDERET to 0), as it does an RA offset.',
        'Whether acquiring the same coordinates moves the telescope at all.',
    ]),
    Step('Offset N and E in quick succession, then S and W', [
        'Set the offset to 10".  Click N, then E as soon as you can (within about a second, '
        'well before the first offset settles).  When the telescope has settled, click S then W '
        'the same way, to return.  Note in the step\'s note roughly how far apart the clicks '
        'were.',
    ], [
        'Whether the GUI and poco queue the second offset (two POCOCMD 1 -> 0 cycles, the second '
        'starting after the first ends), ignore it (POCRARCT stays 0, or POCOCMD never rises '
        'again), or apply both at once (POCRARCT and POCDERET change together, one POCOCMD cycle).',
        'Whether the second click interrupts the first move (POCDERET short of 10", POCOCMD -1, '
        'or a message in POCMSG/POCMSER).',
        'That S and W return POCDERET and POCRARCT to 0.',
    ]),
    Step('Change focus by +5', [
        'In the GUI, set the focus 5 units above its current value.',
    ], [
        'The order of POCSECPD and POCSECLK = off, and whether the GUI writes POCSECLK.',
        'The POCSECPA updates, the relock, and how far POCSECPA ends from POCSECPD.',
    ]),
    Step('Change focus back', [
        'In the GUI, set the focus back to its value before step 10.',
    ], [
        'As step 10, moving the other way.',
    ]),
    Step('Focus with the paddle', [
        'Move the focus a little with the hand paddle\'s secondary buttons, then back.',
    ], [
        'POCPADBS, and whether paddle moves unlock and relock the secondary.',
    ]),
    Step('Tracking off and on', [
        'Turn tracking off, wait a few seconds, and turn it back on.',
    ], [
        'POCTRCK, and what POCOT and POCOCMD do with tracking off and after it resumes.',
    ]),
    Step('Idle end', [
        'Touch nothing for about 30 s.',
    ], [
        'That everything has settled.',
    ]),
]


def read_settings(poco):
    """The current value of each keyword in :data:`_keywords.SETTINGS`, or the error."""
    values = {}
    for name in _keywords.SETTINGS:
        try:
            values[name] = poco.read(name)
        except KTLError as e:
            values[name] = f'(could not be read: {e})'
    return values


def report(recorder, start):
    """Log every keyword that changed since ``start``, with the value before it."""
    frequent = {f'nickelpoco.{name}' for name in _keywords.FREQUENT}
    changed = False
    for keyword in recorder.keywords():
        events = recorder.of(keyword, since=start)
        if not events:
            continue
        changed = True
        before = recorder.last_before(keyword, start)
        if keyword in frequent:
            log.info(f'  {keyword}: {len(events)} broadcasts, {before!r} -> '
                     f'{events[0][1]!r} ({events[0][0] - start:.3f} s) ... '
                     f'{events[-1][1]!r} ({events[-1][0] - start:.3f} s)')
            continue
        log.info(f'  {keyword}: was {before!r}')
        for t, value in events:
            log.info(f'      {t - start:8.3f} s  {value!r}')
    if not changed:
        log.info('  Nothing changed.')


def ask(prompt):
    """Ask on the terminal and log the answer."""
    answer = input(f'  {prompt} ').strip()
    log.info(f'  [{prompt}] {answer!r}')
    return answer


def main():
    p = _common.parser(__doc__)
    p.add_argument('--start', type=int, default=1, help='Begin at this step.')
    p.add_argument('--list', action='store_true', help='List the steps and stop.')
    p.add_argument('--settle', type=float, default=5.,
                   help='Seconds to keep recording after a step is marked finished.')
    p.add_argument('--quiet', action='store_true',
                   help='Don\'t echo each broadcast as it arrives; only the step reports.')
    args = p.parse_args()

    if args.list:
        for i, step in enumerate(STEPS, start=1):
            print(f'{i:2d}. {step.title}')
        return
    if not 1 <= args.start <= len(STEPS):
        p.error(f'--start must be between 1 and {len(STEPS)}')

    _common.start_log(__file__)
    poco, _ = _common.connect(cam=False, read_only=True)
    settings = read_settings(poco)
    log.info('Guider settings:')
    for name, value in settings.items():
        log.info(f'  {name} = {value!r}')
    names = list(dict.fromkeys(_keywords.SETS['all']))
    log.info(f'Subscribing to {len(names)} keywords (write-only ones may each take a second):')
    recorder = _common.Recorder(
        [(poco, names)], echo=not args.quiet,
        mute=[f'nickelpoco.{name}' for name in _keywords.FREQUENT], tolerant=True
    )

    try:
        for number in range(args.start, len(STEPS) + 1):
            step = STEPS[number - 1]
            log.info('')
            log.info(f'=== Step {number}/{len(STEPS)}: {step.title} ===')
            for line in step.do:
                log.info(f'  Do: {line}')
            for line in step.shows:
                log.info(f'  Shows: {line}')
            answer = ask('Enter to start, s to skip, q to quit:').lower()
            if answer == 'q':
                break
            if answer == 's':
                continue
            start = recorder.now()
            log.info(f'  Started at {start:.3f} s.  Do the step now.')
            ask('Enter once the GUI shows the step finished:')
            log.info(f'  Finished after {recorder.now() - start:.3f} s; recording {args.settle:g} s '
                     'more.')
            time.sleep(args.settle)
            log.info(f'  Changes during step {number} (times from its start):')
            report(recorder, start)
            ask('Note for the log (Enter for none):')
    except KeyboardInterrupt:
        log.info('Interrupted.')
    finally:
        log.info('')
        for name, value in read_settings(poco).items():
            if value != settings[name]:
                log.info(f'Setting changed: {name} {settings[name]!r} -> {value!r}')
        recorder.summary()


if __name__ == '__main__':
    main()
