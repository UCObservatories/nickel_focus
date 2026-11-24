# On-telescope keyword test, 2026-11-23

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
2. **`set_pointing_demand` writes POCORAD/POCODECD**, the *observed*
   (apparent) coordinates. The GUI's new targets show up in POCRAT/POCDECT as
   exactly the typed coordinates. This test can't tell whether the GUI writes
   POCRAD/POCDECD, POCORAD/POCODECD, or POCNXRA/POCNXDEC followed by POCTOTA.
   If catalog (J2000) coordinates go into POCORAD, precession alone puts the
   pointing off by tens of arcminutes. This needs testing.
3. **`apply_offset` writes POCGDIX/POCGDIY and then POCGDOT.** That changes
   the persistent pointing zero point. The GUI does it differently: a
   relative offset (cleared on the next target), and only a mark makes it
   permanent. For offsets that shouldn't outlast the target, POCRARC/POCDERE
   would behave like the GUI, and POCOCMD would report when they finish. Two
   things remain untested: whether writing POCGDIX moves the telescope at
   all, and whether POCGDFIN works when we set it.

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
