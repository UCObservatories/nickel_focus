# On-telescope keyword test, 2026-11-23

> **Superseded (2026-12-02):** the pseudo-code and uncertainties below are resolved by
> `claude/telescope_test_20261202.md`. `slew_to` and `apply_offset` now implement the
> algorithms chosen there (option (a), POCOCMD completion; relative moves and a mark);
> `slew_to_refactor_a`/`_b`, `apply_offset_refactor` and the guider-offset path no longer exist.

How the observer GUIs move the telescope, offset it, mark it centered, and
change focus, worked out from two `watch_keywords` logs and the notes taken
during the test.

Sources:

- `testing_logs/README`: the notes taken during the test.
- `watch_keywords-20261123-162934.log`: target acquisitions and offsets.
- `watch_keywords-20261123-164407.log`: focus changes.
- `ktl_python/ktl_nickelpoco.txt`: keyword help text.

Times below are seconds since the log started, as the logs print them.

## Summary

1. **The GUI never uses POCGDIX/POCGDIY for offsets, and never sets
   POCGDFIN or POCMVFIN.** Each offset changes the running relative-offset
   totals (POCRARET/POCRARCT for RA, POCDERET for Dec). POCGDFIN stayed 0 and
   POCMVFIN stayed -1 through the whole test.
2. **"Mark target as centered" moves the accumulated offset into the guider
   correction.** POCDERET went from 10″ to 0, and POCGDY grew by 10.004″ at the
   same moment. This matches POCGDOT's help text ("the guide offsets should be
   set accordingly").
3. **POCGDX/POCGDY carry over from one target to the next.** They are large
   (about 696″ and 535″) and did not change across four acquisitions. They act
   as a pointing zero point. Relative offsets, by contrast, reset to zero on
   every new target.
4. **POCOCMD, not POCOT, signals that a move has finished.** POCOCMD went 1
   then 0 for every slew and every offset, and each 0 matches a "finished by"
   time in the README. POCOT measures distance from the *target* without the
   offsets. It stays 1 while any net offset is applied, even after the
   telescope has settled.
5. **Focus:** the GUI writes POCSECPD. POCSECLK goes off in the same
   millisecond and comes back on about 0.7 s after the secondary stops. The
   secondary stops 0.2–0.3 units from the requested position.

## Acquisitions and offsets (`162934.log`)

Watched: POCGDFIN, POCGDX, POCGDY, POCOT, POCMVFIN, POCGDITO, POCOCMD,
POCGDRT, POCGDDT, POCRARCT, POCRARET, POCDERET, POCRAT, POCDECT, POCRAC,
POCDECC.

### Initial state

| Keyword | Value | Interpretation |
|---|---|---|
| POCRAT / POCDECT | 20:40:20.00 / 38:07:36.0 | The target. |
| POCRAC / POCDECC | 20:40:20.85 / 38:07:36.0 | Commanded = target + relative offsets. |
| POCRARCT | 0.67 s | A 10″ E offset in plate coordinates (10″ / 15 = 0.667 s). |
| POCRARET | 0.85 s | The same offset in spherical coordinates: 0.667 s / cos(38.13°) = 0.848 s. |
| POCDERET | 0 | |
| POCGDX = POCGDRT | 0.00337418 rad (696.0″) | Accumulated guider correction in RA. |
| POCGDY = POCGDDT | 0.00259310 rad (534.9″) | Accumulated guider correction in Dec. |
| POCGDITO | guider | Guider corrections go into POCGDX/Y (not into the offset or target). |
| POCOT | 1 | "Not on target", because the 10″ E offset is applied. |
| POCOCMD | 0 | Settled at the commanded (offset) position. |
| POCGDFIN / POCMVFIN | 0 / -1 | Left over from earlier use; no one sets them during the test. |

This matches the README note "start with offset from target: 20:40:20.8 RA".
POCGDX equals POCGDRT and POCGDY equals POCGDDT throughout, so POCGDRT and
POCGDDT add nothing to the watch list.

### Step by step

| README step | Log time (s) | Broadcasts, in order | Interpretation |
|---|---|---|---|
| Move to 20:20:20.0 RA | 40.3–40.6 | POCRAC, POCRAT = 20:20:20.00; POCRARET, POCRARCT = 0; POCOCMD = 1 | A new target. Relative offsets reset to 0. |
| …finished by 80 s | 80.7, 80.9 | POCOCMD = 0, POCOT = 0 | Slew took 40 s. |
| Offset 10″ E | 112.0–112.5 | POCOCMD = 1; POCRAC = 20:20:20.85; POCRARET = 0.85 s; POCRARCT = 0.67 s; POCOT = 1 | A relative RA offset. POCOT goes to 1 and stays there. |
| …finished by 118 s | 118.3 | POCOCMD = 0 | Settled in 6.3 s. |
| Offset 10″ N | 144.0–144.2 | POCDECC = 38:07:46.0; POCOCMD = 1; POCDERET = 10″; POCRARCT = 0.67 s (same value) | A relative Dec offset. The POCRARCT repeat is explained below. |
| …finished by 151 s | 151.0 | POCOCMD = 0 | 7.0 s. |
| Offset 10″ W | 169.1–169.4 | POCRAC = 20:20:20.00; POCRARET, POCRARCT = **-0**:00:00.00; POCOCMD = 1 | RA offset back to (nearly) zero. |
| …finished by 175 s | 175.3 | POCOCMD = 0 | 5.9 s. |
| Offset 10″ S | 190.5–190.8 | POCDECC = 38:07:36.0; POCDERET = 0; POCRARCT = -0 (same value); POCOCMD = 1 | Dec offset back to zero. |
| …finished by 197 s | 197.5, 197.7 | POCOT = 0, POCOCMD = 0 | 7.0 s. POCOT returns to 0 only now, once the net offset is zero. |
| Mark target as centered | 220.9–221.1 | POCRAC (same value); POCRARET, POCRARCT: -0 → 0; POCGDX +0.047″; POCGDY +0.006″ | The tiny leftover RA offset moves into the guider correction. No move (POCOCMD doesn't change). |
| Move to 20:45:20.0 RA | 276.1–276.5 | POCRAC, POCRAT; POCOT = 1; POCOCMD = 1 | New target. Offsets already 0, so no offset broadcasts. |
| …finished by 311 s | 311.4, 311.6 | POCOCMD = 0, POCOT = 0 | 35 s. |
| Move to 35:07:36 Dec | 355.8–356.1 | POCDECC; POCOCMD = 1; POCDECT; POCOT = 1 | |
| …finished by 377 s | 377.3, 377.4 | POCOCMD = 0, POCOT = 0 | 21 s for 3°. |
| Move to 20:20:20.0, 38:07:36 | 431.6–431.9 | POCRAC, POCDECC; POCOCMD = 1; POCRAT, POCDECT; POCOT = 1 | |
| …finished by 473 s | 473.5, 473.7 | POCOT = 0, POCOCMD = 0 | 42 s. |
| Offset 10″ E | 497.6–498.1 | Same pattern as at 112 s | |
| …finished by 503 s | 503.9 | POCOCMD = 0 | 6.2 s. POCOT stays 1. |
| Move to 20:45:20.0, 35:07:36 | 547.5–547.8 | POCRAC, POCDECC; POCOCMD = 1; POCRAT, POCDECT; POCRARET, POCRARCT = 0 | New target. The E offset is cleared. |
| …finished by 582 s | 582.6, 582.8 | POCOCMD = 0, POCOT = 0 | 35 s. |
| Offset 10″ E (README) | 600.1–601.2 | **POCDERET = 10″; POCDECC = 35:07:46.0**; POCOCMD = 1; POCOT = 1 | **The log shows a 10″ *N* offset, not E.** Either the README note or the button pressed is wrong. |
| …finished by 607 s | 607.3 | POCOCMD = 0 | 7.0 s. |
| Mark target as centered | 627.8–628.1 | POCDECC = 35:07:36.0; POCDERET = 0; POCGDX -0.068″; **POCGDY +10.004″** | The 10″ N offset moves into the guider correction. |
| …finished by 632 s | 632.8 | POCOT = 0 | POCOT clears 4.7 s after the mark. POCOCMD doesn't change. |

### Interpretation

**How the GUI offsets.** Every offset moves the relative-offset totals and
nothing else, and POCGDX/Y don't change until the mark. The GUI therefore
writes one of these offset keywords:

- RA: POCRARC (plate coordinates) or POCRARE (spherical).
- Dec: POCDERE.
- It could also write the totals (POCRARCT/POCRARET, POCDERET) directly.

Two clues point to relative writes rather than absolute ones:

- After E then W, the RA total reads **-0:00:00.00**, a tiny negative
  round-off. Adding +x and then -x, with a cos(Dec) conversion somewhere, gives
  this. Writing an absolute 0 would give exactly 0.
- During Dec offsets, POCRARCT is broadcast again with its value unchanged,
  but only when it is non-zero (at 144 and 190 s, not at 600 or 628 s). This
  fits poco storing the spherical total, POCRARET, and recomputing the plate
  total POCRARCT = POCRARET × cos(Dec) whenever Dec changes. 0 × cos(Dec) is
  still exactly 0, so nothing is broadcast in that case.

The logs can't tell which RA keyword (POCRARC or POCRARE) the GUI writes. A
10″ E plate offset produces the same totals either way.

**Mark target as centered** is almost certainly POCGDOT, not POCSETAT. The
target (POCRAT/POCDECT) didn't change, as POCSETAT would have changed it.
Instead the relative offsets returned to 0 and the guider correction absorbed
them. The second mark makes this clear: POCDERET went 10″ → 0, and POCGDY grew
by 4.850e-5 rad = 10.004″. A +10″ N offset therefore raised POCGDY by +10″.
The test never marked an RA offset, so the sign of POCGDX relative to E is
still unmeasured.

The mark doesn't seem to move the telescope: POCOCMD doesn't change. POCRAC
and POCDECC go back to the bare target, so despite their help text ("includes
all corrections"), they leave out the guider correction.

**POCGDX/POCGDY are persistent.** They stayed constant through four new
targets, and only the two marks changed them. They hold the pointing zero
point, not a per-target guide correction. Anything written to POCGDIX/Y
carries over to later targets.

**Completion signals:**

- **POCOCMD** goes 1 then 0 for every slew and offset. It rises 0–0.35 s after
  the move starts (immediately for offsets, about 0.3 s for slews).
- **POCOT** reads 0 only when the telescope sits on the target *with zero net
  offset*. While any offset is applied it stays 1, including the whole span
  from 112 to 197 s and from 600 to 632 s.
- **POCGDFIN** and **POCMVFIN** only change when a client sets them, and the
  GUI never does.

Settling times: offsets take 6–7 s; slews take 21–42 s for these 3°–5° moves.

## Focus (`164407.log`)

Watched: POCSECLK, POCSECPD, POCSECPA.

| README step | Log time (s) | Broadcasts | Interpretation |
|---|---|---|---|
| Starts at 329.7 | 0 | POCSECLK = on; POCSECPD = 330; POCSECPA = 329.666 | Sitting 0.33 below the demand. |
| Request 340 | 75.377, 75.378 | POCSECPD = 340, then POCSECLK = off 1 ms later | The GUI writes POCSECPD. The lock release is either automatic in poco or a GUI write right after. |
| | 75.8–82.4 | POCSECPA every 1.10 s: 329.75 → 333.56 → 335.07 → 338.18 → 339.61 → 340.24 → 340.25 | About 2 units/s. Stops 0.25 past the demand. |
| …finished by 83 s | 83.1 | POCSECLK = on | Relocks 0.7 s after the last position update. |
| Request 330 | 117.330, 117.331 | POCSECPD = 330, POCSECLK = off | Same pattern. |
| | 117.7–123.2 | 339.63 → … → 329.81 → 329.80 | Stops 0.20 short of the demand. |
| …finished by 124 s | 124.7 | POCSECLK = on | |
| (after) | 195.4 | POCSECPA = 329.789 | Drifts 0.007 while locked. |

The broadcast order (POCSECPD, then POCSECLK = off) suggests writing
POCSECPD alone starts the move. `focus.py` and `check_secondary.py` unlock
first, then write the demand. The order is worth testing, because unlocking
first gives poco a moment where the lock could come back on before the demand
arrives. That could make the wait for POCSECLK = on return early.

The secondary stops 0.2–0.3 units from the demand. The focus fit should use
POCSECPA, the actual position, as its x value, not the requested value.

## What this means for nickel_focus

These need checking against the code before anything changes; they are not
yet confirmed failures.

1. **`Slew.slew` (`nickel_focus/slew.py`) requires POCOT == 0 before
   moving.** It would refuse to slew whenever a relative offset from the GUI
   is still applied (POCOT stays 1 while the telescope is settled). After the
   move it waits on POCOT == 0. POCOT goes to 1 only about 0.1–0.4 s after
   the command, so this wait could return at once if it reads POCOT before the
   change. POCOCMD (wait for 1, then for 0) avoids both problems.
2. **`set_pointing_demand` wrote POCORAD/POCODECD** (until 2026-11-24), the
   *observed* (apparent) coordinates. The GUI's new targets show up in
   POCRAT/POCDECT as exactly the typed coordinates. This test can't tell
   whether the GUI writes POCRAD/POCDECD or POCNXRA/POCNXDEC followed by
   POCTOTA. **Setting POCORAD fails** with
   `ERR_??? (-4016) <Unknown errnum>`, and Will has confirmed from poco's C
   code that a client write to POCORAD/POCODECD always does. The 2025
   `ktl/move_to_target.py`, from before the refactor, wrote POCRAD/POCDECD,
   and `set_pointing_demand` now does too (2026-11-24). A second slew
   method, `slew_to_refactor_b` (POCNX*, then POCTOTA), is ready in case
   POCRAD/POCDECD also fail. See the `slew_to` pseudo-code section below.
3. **`apply_offset` writes POCGDIX/POCGDIY and then POCGDOT.** That changes
   the persistent pointing zero point. The GUI does it differently: a
   relative offset (cleared on the next target), and only a mark makes it
   permanent. For offsets that shouldn't outlast the target, POCRARC/POCDERE
   would behave like the GUI, and POCOCMD would report when they finish. Two
   things remain untested: whether writing POCGDIX moves the telescope at
   all, and whether POCGDFIN works when we set it. `apply_offset_refactor`
   (2026-12-02) does the GUI's offset and mark; see the `apply_offset`
   pseudo-code section below.

## Keywords to watch next time

**The GUI's writes.** Every write-only keyword (`C2`, read=n) still has
`broadcast=y`. If subscribing to them works, the log would show exactly what
the GUI writes. Add these:

- Offsets: POCRARC, POCRARE, POCDERE, POCITIX, POCITIY.
- Marks: POCGDOT, POCSETAT, POCGDZST.
- Moves: POCTOTA.

**Acquisition.** To learn which keywords set a new target:

- POCRAD, POCDECD, POCORAD, POCODECD.
- POCNXRA, POCNXDEC, POCNXNME, POCNXEPO, POCNXEPT.
- POCOBJNA, POCEPOCH.
- POCMSG, POCMSER (poco's user messages, which may explain a failure).

**Actual position.** To check whether the telescope moves on a mark, and to
measure settling:

- POCORAA, POCODECA (frequent; run `--quiet` or filter afterward).
- POCENXER, POCENYER, POCRMS.

**Focus:** POCSMNH (secondary needs homing), POCPADBS (paddle buttons),
POCSTOP.

**Settings to read once** (in `show_state.py`): POCGDCR, POCGDSAJ, POCGDROT,
POCGDMI, POCGDMIA, POCGDRX, POCGDRY, POCTVCCD, POCTRCK.

Drop from future runs: POCGDRT and POCGDDT (they duplicate POCGDX/Y).

### Tests worth running

1. An **RA** offset followed by a mark, to fix the sign of POCGDX relative to
   E.
2. Our own POCGDIX write, with POCGDFIN set first, watching POCOCMD,
   POCGDX, and POCORAA. This shows whether the telescope moves and whether
   POCGDFIN finishes.
3. A focus change that writes only POCSECPD (no unlock first), to see whether
   poco unlocks and relocks on its own.
4. A move from `nickel_focus` with POCMVFIN set first, to see whether
   POCMVFIN covers slews and offsets as its help text says.

## Pseudo-code: `NickelTelescopePointing.slew_to`

**Update, 2026-11-24.** Will checked poco's C code and confirmed that a
client write to POCORAD/POCODECD **always** fails (the `ERR_??? (-4016)`
seen at the telescope). The target belongs in **POCRAD/POCDECD**, which is
what the pre-refactor `ktl/move_to_target.py` wrote in 2025. The code now
reflects this:

- `slew_to` (`NickelPoco.set_pointing_demand`) writes POCRAD/POCDECD, still
  as binary radians. Nothing else in it changed, so problems 2–6 below still
  apply.
- The old option (c), writing POCORAD/POCODECD with apparent coordinates
  computed by us, is removed from the expected algorithm.
- Two new methods implement the expected algorithm, so each can be tried at
  once if `slew_to` still fails:
  - `slew_to_refactor_a` uses option (a), POCRAD/POCDECD.
  - `slew_to_refactor_b` uses option (b), the next target and then POCTOTA.

  Both share the new gates, the POCOCMD completion and the target check.
  Run them with `check_precession.py --go --refactor a` (or `b`), with
  `watch_keywords --set motion` in a second terminal.

### Current algorithm

`nickel_focus/slew.py`, with the `NickelPoco` calls expanded to keywords.
POCSTOP, POCTRCK and POCOT are monitored from the moment `NickelPoco` is
constructed. Each `require(check(...))` waits for a condition with ktl
`waitFor`. If the condition doesn't hold, it reads the keyword once more, to
tell "false" (raise ValueError) from "no reply" (raise KTLTimeoutError).

```
slew_to(ra, dec):
    # Gates
    require POCSTOP == allowed            wait <= 0.5 s    "movement disabled"
    require POCTRCK == on                 wait <= 0.5 s    "tracking disabled"
    require POCOT   == 0                  wait <= 0.5 s    "not ready for a new target"

    coo = SkyCoord(ra, dec)               # no frame or epoch: used as given

    # Command (each write returns when poco reports it complete)
    write POCRAD  = coo.ra    (binary, radians)    # was POCORAD until 2026-11-24; problem 1
    write POCDECD = coo.dec   (binary, radians)    # was POCODECD

    # Completion
    require POCOT == 0                    wait <= 300 s    "failed to reach target"
```

Problems, given the 2026-11-23 logs:

1. **Setting POCORAD failed (fixed: now POCRAD).** At the telescope, the
   write was rejected:

   ```
   setting POCORAD = 19:40:23.50 (wait)
   Error setting POCORAD: POCORAD: ERR_??? (-4016) <Unknown errnum>
   ```

   The same error came back for every form of the value tried: a
   sexagesimal ascii value with `modify`; a bare number with `modify`
   (`POCORAD=5.082518577630528`, which `modify` read as decimal *hours*, the
   keyword's ascii unit, and reported as `05:04:57.07`); and binary radians
   from the Focus GUI's Python code.

   The keyword was the problem, not the value. The pre-refactor
   `ktl/move_to_target.py`, run at the telescope in July and August 2025,
   wrote **POCRAD**/**POCDECD** (as decimal hours and degrees through the
   ascii interface). The switch to POCORAD/POCODECD came with the new
   `slew.py` in commit 10d56ee (2026-08-26). Will has since confirmed from
   the C code that writing POCORAD/POCODECD always fails. `slew_to` now
   writes POCRAD/POCDECD. That write hasn't been tried since the refactor,
   and a successful one starts a slew, so test it on purpose, with the
   telescope ready and `watch_keywords --set motion` running. Binary
   radians should be equivalent to the 2025 ascii form; if the binary write
   is refused, `modify -s nickelpoco POCRAD=<hh:mm:ss.ss>` separates the
   value form from the keyword.
2. **The POCOT gate refuses valid slews.** POCOT stays 1 whenever a relative
   offset is applied, even once the telescope has settled (112–197 s and
   498–547 s in the log). At 547 s the GUI acquired a new target from exactly
   that state, so it isn't a reason to refuse.
3. **The completion wait can end before the slew starts.** The gate makes
   sure POCOT is 0 before the write, and it only changes to 1 about 0.1–0.4 s
   after the move begins (POCRAC at 276.139 s, POCOT = 1 at 276.258 s). The
   `waitFor('== 0')` can be satisfied by that stale 0, so `slew_to` returns
   while the telescope is still moving.
4. **A failed move waits the full 300 s.** POCOT = -1 (failed) never
   satisfies `== 0`, so the wait times out instead of returning at once.
5. **Frame unknown.** POCRAD/POCDECD's help says "where the user wants the
   telescope to go in sky coordinates", and that poco takes into account
   "all corrections enabled by poco". That reads as catalog coordinates that
   poco corrects, at the epoch in POCEPOCH, but it doesn't say so. `slew_to`
   passes the coordinates as given (J2000 from the starlist) and doesn't
   write POCEPOCH. `check_precession.py --go` compares where the telescope
   ends up with the J2000 and apparent positions.
6. **One move or two.** RA and Dec are separate writes. Whether writing
   POCRAD alone starts a move, followed by a second move on POCDECD, is
   unknown. In the log the GUI's RA+Dec acquisition (431.6 s) changed POCRAC
   and POCDECC in the same millisecond, so poco handled both coordinates at
   once.

### Expected algorithm

The steps marked [U*n*] depend on the uncertainties listed after the
pseudo-code.

```
slew_to(ra, dec, frame=FK5(J2000)):
    # Gates
    require POCSTOP == allowed            wait <= 0.5 s    "movement disabled"
    require POCTRCK == on                 wait <= 0.5 s    "tracking disabled"       [U7]
    require POCOCMD != 1                  wait <= 0.5 s    "telescope still moving"  [U4]
        # 0 = settled at the commanded (possibly offset) position;
        # -1 = previous move failed: allow, but log a warning.
        # POCOT is NOT a gate: it is 1 whenever an offset is applied.

    coo = SkyCoord(ra, dec, frame=frame)
    if coo is within ~1" of (POCRAT, POCDECT) and POCOCMD == 0
       and POCRARET == POCDERET == 0:
        return                                                                       [U6]

    # Command                                                                        [U1, U2, U3]
    one of:
      (a) write POCRAD = coo.ra, POCDECD = coo.dec   (catalog coordinates; POCEPOCH?)
          What the 2025 move_to_target.py wrote, and what slew_to now writes.
          Implemented, with this algorithm, as slew_to_refactor_a (below).
      (b) write POCNXRA, POCNXDEC (radians), POCNXEPO = 2000, POCNXEPT = 0 (Julian,
          FK5)[, POCNXNME]; then write POCTOTA                                       [U11]
          Implemented as slew_to_refactor_b (below).
    Each write is timed; record when POCOCMD goes to 1.                              [U9]

    # Completion: wait for the move to start, then to end                            [U4, U8]
    wait for a POCOCMD broadcast == 1     <= 5 s  (from a subscription made before the write)
        if none: raise "the slew did not start"  (unless the target was unchanged)   [U6]
    wait POCOCMD != 1                     <= 300 s                                   [U10]
    if POCOCMD == -1: raise "the slew failed"
    if timed out:     raise "the slew did not finish within 300 s"

    # Confirm
    check POCOT == 0                      wait <= 10 s
        # a new target clears relative offsets, so on target == settled; if not,
        # warn (an offset survived the new target).                                   [U5]
    check (POCRAT, POCDECT) ≈ coo
        # the target poco accepted is the one asked for.                             [U2, U11]
```

Alternative completion handshake [U8]: write POCMVFIN = 1, wait for it to
read 1, send the command, then wait POCMVFIN != 1, where -1 means failed.
POCMVFIN's help says it covers "new target aquisition or offsets". This
avoids the start race entirely, because the "1" is set before the move
begins.

### `slew_to_refactor_a` and `slew_to_refactor_b`, as implemented

`NickelTelescopePointing.slew_to_refactor_a(ra, dec)` and
`slew_to_refactor_b(ra, dec, epoch=2000., name=None)` follow the expected
algorithm with options (a) and (b). They differ only in the command, and
share everything else (`_slew`). They depart from the expected algorithm in
two ways. There's no early return before the command: a target that starts
no move is handled after the command instead. And the confirmation of the
target raises an error, while POCOT only warns. The timeouts are unverified
module constants in `slew.py` (`SLEW_START_TIMEOUT`, `SLEW_TIMEOUT`,
`SLEW_ON_TARGET_TIMEOUT`, `TARGET_MATCH`). Choose between them in
`check_precession.py --go` with `--refactor a` or `--refactor b`.

```
slew_to_refactor_a(ra, dec)  /  slew_to_refactor_b(ra, dec, epoch=2000, name=None):
    # Gates
    require POCSTOP == allowed            wait <= 0.5 s    "movement disabled"
    require POCTRCK == on                 wait <= 0.5 s    "tracking disabled"
    require POCOCMD != 1                  wait <= 0.5 s    "still moving"
    if POCOCMD == -1: warn "the previous move failed"

    coo = SkyCoord(ra, dec)
    subscribe to POCOCMD (once per NickelPoco); clear the "started" flag

    # Command
    (a)  write POCRAD   = coo.ra   (binary, radians)    # NickelPoco.set_pointing_demand
         write POCDECD  = coo.dec  (binary, radians)
    (b)  write POCNXRA  = coo.ra   (binary, radians)    # NickelPoco.set_next_target
         write POCNXDEC = coo.dec  (binary, radians)
         write POCNXEPO = epoch
         write POCNXEPT = 0                             # Julian (FK5)
         if name: write POCNXNME = name
         write POCTOTA  = 1                             # NickelPoco.move_to_target
    wait for a POCOCMD broadcast == 1     <= 5 s      (SLEW_START_TIMEOUT)

    if no move started:
        if (POCRAT, POCDECT) within 1" of coo and POCOT == 0 (0.5 s):
            log "already on the target"; return
        raise "did not start moving" (with poco's target and the requested one)

    # Completion
    require POCOCMD != 1                  wait <= 300 s    "did not finish"  (SLEW_TIMEOUT)
    if POCOCMD == -1: raise "failed to reach the target"

    # Confirm
    if (POCRAT, POCDECT) not within 1" of coo:
        raise "moved, but not to the requested target"
    check POCOT == 0                      wait <= 10 s     warn if not  (SLEW_ON_TARGET_TIMEOUT)
```

The POCOCMD subscription, made before the first write, is what avoids
problem 3. The "1" is caught even if the move starts, or finishes, before
the writes return (U9).

Each option has its own uncertainty, and the target check catches both:

- **(a):** RA and Dec are separate writes (U3). If the POCRAD write starts
  a move of its own, the "1" that is seen belongs to that move, and the
  wait for the end may stop when the RA move does. POCRAT/POCDECT would
  then not yet match, and `slew_to_refactor_a` raises. Whether POCRAD/POCDECD
  become POCRAT/POCDECT at all isn't documented either (U11).
- **(b):** How POCNX* becomes the target isn't documented. POCTOTA's help
  says only that it moves to the target position (U11). If POCTOTA ignores
  POCNX*, `slew_to_refactor_b` either moves back to the old target or
  doesn't move at all.

Either way the error gives poco's target next to the requested one.

### Uncertainties

| | Uncertainty | Why it matters | Resolved by |
|---|---|---|---|
| U1 | Which keywords the GUI writes for a new target (POCRAD/POCDECD or POCNX* + POCTOTA). | Choosing (a) or (b). POCORAD/POCODECD are ruled out (refused for clients, per the C code). | **`guide_gui_test` step 2.** If write-only keywords (POCTOTA) broadcast, the log names them. If not, the readable keywords narrow it down: which of POCNX* and POCRAD/POCDECD change, and in what order relative to POCRAT/POCRAC. Our own slews settle whether each option works: `check_precession.py --go --refactor a` for (a), `--go --refactor b` for (b). |
| U2 | The frame of POCRAD/POCRAT (catalog at POCEPOCH?) versus POCORAC (apparent). | Whether catalog coordinates are right; what to compare in the confirmation. | **Step 2**: compare the typed coordinates and epoch (put them in the step's note) with the new POCRAT/POCRAD and POCORAC, and with apparent coordinates computed for the same star (`check_precession.py` read-only mode). `check_precession.py --go` compares where the telescope ends up. |
| U3 | Whether writing RA and Dec separately starts two moves. | Option (a) writes two keywords, each of which may start a move. Option (b) commits with one POCTOTA. | Partly **step 2** (whether the GUI's RA and Dec changes arrive together, and how many POCOCMD 1→0 cycles there are). Settled only by our own slew: `check_precession.py --go` with `watch_keywords --set motion` running. |
| U4 | Whether POCOCMD is reliable as gate and completion signal for every slew, and what it reads after a failure. | The gate and the completion wait. | **Steps 2 and 8** (more slews, including one with an offset applied). A failure (-1) can't safely be caused, so the -1 handling stays untested. |
| U5 | Whether a new target clears a *Dec* offset as it does an RA offset, so POCOT returns to 0. | The POCOT confirmation. | **Step 8.** |
| U6 | Whether acquiring the same coordinates again moves the telescope or changes POCOCMD at all. | If POCOCMD never goes to 1, "the slew did not start" would be raised wrongly; that's the reason for the early return (and, in `slew_to_refactor_a`/`_b`, the "already on the target" check). | **Step 8.** |
| U7 | What POCOT and POCOCMD do with tracking off and after it resumes. | Whether POCTRCK must be a gate, and what the telescope's state is just after tracking resumes. | **Step 13.** |
| U8 | Whether POCMVFIN works as a handshake for slews when we set it. | The alternative to the POCOCMD start race. | **Not by `guide_gui_test`**: the GUI never sets POCMVFIN. Needs our own slew with POCMVFIN set first, e.g. a `--mvfin` option on `check_precession.py`. |
| U9 | Whether the coordinate (or POCTOTA) writes return at once or only after the slew. | If they block until the slew ends, a "wait for 1" begun after the write would miss the start. `slew_to_refactor_a`/`_b` subscribe first, so they don't depend on this. | **Not by `guide_gui_test`** (the GUI does the writes). The write times in our own slew (`check_precession.py --go`, with or without `--refactor`) answer it. |
| U10 | Slew time for the longest moves. | The 300 s timeout. | Steps 2 and 8 add data (3°–5° moves took 21–42 s). A cross-sky slew from our own script, or the GUI, settles it. |
| U11 | Whether the command makes the requested position poco's target (POCRAT/POCDECT), and when: POCRAD/POCDECD for (a), POCNX* then POCTOTA for (b). | Whether the option works at all, and whether the target check in `slew_to_refactor_a`/`_b` is valid. | **`check_precession.py --go --refactor a`** or **`b`**: each raises, giving poco's target and the requested one, if POCRAT/POCDECT don't become the requested target. Step 2 may also show POCNX* and POCRAT changing in the GUI's own acquisition. |

## Pseudo-code: `NickelTelescopePointing.apply_offset`

`apply_offset(east, north)` corrects the pointing. The observer measures how
far a star is from the image center, the telescope is offset by that amount,
and the new position is marked as on target. The Slew tab's "Offset by …"
button calls it. In the observer GUI, the same operation is an offset
followed by "Mark target as centered".

### Current algorithm

`nickel_focus/slew.py` and `NickelPoco.apply_guider_offset` /
`mark_guider_on_target`, with the module constants at their defaults:

- `GUIDER_OFFSET_IN_SERIES = False`
- `GUIDER_OFFSET_SIGN = (1, 1)`
- `GUIDER_OFFSET_COS_DEC = False`
- `GUIDER_MOVE_TIMEOUT = ON_TARGET_TIMEOUT = 60 s`

`east` and `north` are on-sky arcseconds.

```
apply_offset(east, north):
    # Gates
    require POCSTOP == allowed            wait <= 0.5 s    "movement disabled"
    require POCTRCK == on                 wait <= 0.5 s    "tracking disabled"

    # Offset, through the guider correction
    x = SIGN_X * east  (arcsec -> rad)    # / cos(POCODECA) if COS_DEC (reads POCORAA, POCODECA)
    y = SIGN_Y * north (arcsec -> rad)
    axes = [(POCGDIX, x), (POCGDIY, y)] without the zero ones
    if no axes: skip to the mark  (no keyword written)
    for each group (both axes together; or one at a time if IN_SERIES):
        write POCGDFIN = 1
        require POCGDFIN == 1             wait <= 60 s     "POCGDFIN did not arm"
        write POCGDIX = x / POCGDIY = y   (binary, radians)
        require POCGDFIN != 1             wait <= 60 s     "guider offset did not finish"
        read POCGDFIN; if != 0: raise     "guider offset failed"

    # Mark on target
    write POCGDOT = 1
    check POCOT == 0                      wait <= 60 s
        # not reached, or no reply: log a warning only; the offset succeeded
```

Problems, given the 2026-11-23 logs:

1. **The offset doesn't follow the GUI's path.** The GUI offsets with the
   relative-offset keywords (POCRARET/POCRARCT and POCDERET change; POCGDX/Y
   don't). Nobody has watched a POCGDIX write. It might move the telescope
   at once, or only change a correction that poco applies some other way.
   The guider handshake (POCGDFIN) has never been seen to change: it stayed
   0 all night, because nothing set it.
2. **POCGDFIN may not cover these writes.** Its help describes "a guider
   move". If writing POCGDIX/Y doesn't trigger that, POCGDFIN stays 1 and
   every offset fails after 60 s.
3. **The direction and scale are unverified:** `GUIDER_OFFSET_SIGN` and
   `GUIDER_OFFSET_COS_DEC` are guesses. The mark showed POCGDY rising by
   +10″ for a +10″ N offset, which fits a sign of +1 for Y. That's the
   result of a mark, though, not of a POCGDIY write. Nothing yet shows the
   sign for X.
4. **The mark's end state is uncertain.** POCGDOT folds the relative offsets
   into POCGDX/Y. After a POCGDIX write the relative offsets are already
   zero, so the mark should change little. Whether the end state matches
   "GUI offset + mark" isn't known.
5. **The POCOT wait is fine, but slow to clear.** In the log POCOT reached 0
   4.7 s after the mark, well inside 60 s. It reports 0 only with zero net
   offset, which is true after a mark.

### Expected algorithm

This reproduces the GUI's offset + "Mark target as centered". The net effect
is the one the log showed for the second mark: the relative offsets return
to 0, and POCGDX/POCGDY grow by the offset. That makes the correction
persist for later targets, which is what a pointing correction should do.

```
apply_offset(east, north):
    # Gates
    require POCSTOP == allowed            wait <= 0.5 s    "movement disabled"
    require POCTRCK == on                 wait <= 0.5 s    "tracking disabled"
        # relative moves have no effect with tracking off (POCRARC/POCDERE help)
    require POCOCMD != 1                  wait <= 0.5 s    "telescope still moving"     [O3]

    # Offset, one axis at a time (each a relative move)                              [O1, O2, O4]
    if east != 0:
        write POCRARC = east  (arcsec -> rad, binary; plate coordinates: poco
                               applies cos(Dec) itself, so no COS_DEC constant)
        wait_for_move()
    if north != 0:
        write POCDERE = north (arcsec -> rad, binary)
        wait_for_move()
    # now POCRARCT/POCDERET hold the offset (plus any earlier, unmarked offset)

    # Mark on target: fold the relative offsets into the guider correction          [O5, O6]
    write POCGDOT = 1
    require POCRARET == 0 and POCDERET == 0   wait <= 5 s    "mark did not take the offsets"
    check POCOT == 0                          wait <= 30 s
        # not reached: warn (as now)

wait_for_move():                                                                    [O3]
    wait for a POCOCMD broadcast == 1  since the write  <= 2 s
        if none: raise "the offset did not start"
    wait POCOCMD != 1                   <= 30 s     (offsets settled in 6-7 s)
    if POCOCMD == -1: raise "the offset failed"
    if timed out:     raise "the offset did not finish within 30 s"
```

Alternative (keep the guider path) [O7]: if POCGDIX/Y turn out to move the
telescope and POCGDFIN reports completion, the current sequence also works.
That path skips the relative offsets, so the mark has nothing to fold in and
the end state should be the same. It still depends on `GUIDER_OFFSET_SIGN`
and `GUIDER_OFFSET_COS_DEC`, which the relative path doesn't need.

### `apply_offset_refactor`, as implemented

`NickelTelescopePointing.apply_offset_refactor(east, north)` (2026-12-02)
follows the expected algorithm. `apply_offset` is unchanged, so the two can
be compared. The new method differs from the pseudo-code above in three
small ways:

- The mark check reads POCRARCT (plate coordinates, the same units as the
  POCRARC write) rather than POCRARET. Both go to 0 together.
- Because the totals are compared with a tolerance (`OFFSET_ZERO`, 0.01″),
  the "-0" round-off seen after E then W counts as zero.
- The change in POCGDX/POCGDY across the whole operation is logged, which
  gives the sign of POCGDX for an East offset (O5) from every run.

As with the slews, the POCOCMD subscription is made before each write, so
a move that starts, or finishes, before the write returns is still seen.
The timeouts are unverified module constants in `slew.py`
(`OFFSET_START_TIMEOUT`, `OFFSET_TIMEOUT`, `MARK_TIMEOUT`,
`MARK_ON_TARGET_TIMEOUT`, `OFFSET_ZERO`). Try it with
`check_guider_offset.py --go --refactor` (add `--undo` to offset back),
with `watch_keywords --set motion` in a second terminal.

```
apply_offset_refactor(east, north):
    # Gates
    require POCSTOP == allowed            wait <= 0.5 s    "movement disabled"
    require POCTRCK == on                 wait <= 0.5 s    "tracking disabled"
    require POCOCMD != 1                  wait <= 0.5 s    "still moving"
    read POCGDX, POCGDY                                    # to log the change

    # Offset, one axis at a time (NickelPoco.offset_ra / offset_dec)
    if east != 0:
        subscribe to POCOCMD (once per NickelPoco); clear the "started" flag
        write POCRARC = east  (arcsec -> rad, binary; plate coordinates)
        wait for a POCOCMD broadcast == 1     <= 2 s     "did not start moving"  (OFFSET_START_TIMEOUT)
        require POCOCMD != 1                  <= 30 s    "did not finish"        (OFFSET_TIMEOUT)
        if POCOCMD == -1: raise "the offset (POCRARC) failed"
    if north != 0:
        (the same, writing POCDERE = north)

    # Mark (NickelPoco.mark_on_target)
    write POCGDOT = 1
    poll POCRARCT, POCDERET (binary) every 0.1 s until both |value| <= 0.01"
        not within 5 s: raise "did not clear the relative offsets"      (MARK_TIMEOUT)
    read POCGDX, POCGDY; log the change
    check POCOT == 0                      wait <= 30 s     warn if not   (MARK_ON_TARGET_TIMEOUT)
```

What a run at the telescope shows, by uncertainty:

- **O2:** an exception "did not start moving" after the POCRARC write means
  poco didn't act on it. A KTLError from the write means poco refused it.
- **O3:** the POCOCMD broadcasts, which `check_guider_offset.py` lists.
- **O5:** the logged POCGDX change for an East offset.
- **O6:** POCOCMD and POCORAA after the mark, and how long POCOT takes.
- **O1** is still open. If POCRARC moves the telescope by the right
  amount, the GUI's choice no longer matters.

### Uncertainties

| | Uncertainty | Why it matters | Resolved by |
|---|---|---|---|
| O1 | Which RA keyword the GUI writes (POCRARC, plate, or POCRARE, spherical) and with what value. | Which keyword we write, and whether we must divide by cos(Dec). Both give the same totals for a GUI "10″ E", so the totals can't tell them apart. | **`guide_gui_test` steps 3 and 5**, if the write-only keywords broadcast. If they don't, POCRARC is the choice its help text supports ("plate coordinates", corrected for cos(Dec)). |
| O2 | Whether *our* writes to POCRARC/POCDERE are accepted. POCORAD's -4016 turned out to be specific to that keyword (refused for clients by design, per the C code), so this is less of a worry than it was, but still untested. | If poco refuses relative moves from our client, this path is out. | **Not by `guide_gui_test`** (the GUI does the writes). `check_guider_offset.py --go --refactor` (`apply_offset_refactor`) answers it, as would one `modify -s nickelpoco POCDERE=…` (a small Dec offset), with `watch_keywords --set motion` running. |
| O3 | Whether POCOCMD reliably goes 1 then 0 for every offset, and how soon after the write. | The start wait (2 s) and the completion wait. | Already seen for six offsets (POCOCMD rose within 0.01 s of the first broadcast; settled in 6–7 s). **Steps 3, 5, 7, 8 and 9** add more. |
| O4 | Whether one offset command can move both axes, and whether a second offset sent before the first settles is accepted. | Writing the axes one at a time costs 6–7 s per axis. | The GUI offsets one axis per click, so one command can't move both axes from the GUI. **Step 9** (N then E, and S then W, clicked in quick succession) shows whether a second offset sent mid-move is queued, ignored, or applied at once. If it's queued or applied cleanly, sending both axes before waiting is an option. Otherwise, or if the result is unclear, keep one axis at a time. Whether a single command moves both axes is still untested. |
| O5 | That the mark is POCGDOT (not POCSETAT), and the sign of POCGDX for an East offset. | The mark keyword; checking the result. | **Step 4** (POCGDX change for 10″ E; which mark keyword broadcasts); **step 6** (W mark undoes it). `apply_offset_refactor` logs the POCGDX change in every run. |
| O6 | Whether the mark moves the telescope, and how long POCOT takes to reach 0 afterward (4.7 s once). | The mark's timeout, and whether to wait for a move after it. | **Steps 4 and 6** (POCOCMD, POCORAA, POCOT after each mark). |
| O7 | Whether a POCGDIX/Y write moves the telescope, and whether POCGDFIN finishes for it. | Whether the current guider path works at all. | **Not by `guide_gui_test`**: the GUI never writes them. `check_guider_offset.py --go` (with `watch_keywords --set motion` running) answers it. |
