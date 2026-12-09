# On-telescope keyword test, 2026-12-02

Part 2 of `claude/telescope_testing_plan_02dec2026.md`: what the Part 1
tests showed, which uncertainties from `claude/telescope_test_20261123.md`
(U1–U11, O1–O7) they resolve, and a decision for each of D1–D8.

Logs: `/Users/westfall/Work/Lick/Nickel/testing_logs_02dec2026/` (after
the `KTLUnsupportedError` fix), with the README there as the session
notes. Times below are seconds from the start of the log named in each
section.

## Summary

1. **Slewing:**
   - **Option (a), POCRAD/POCDECD with completion from POCOCMD, works.**
     Each of the four `slew_to_refactor_a` runs that moved gave one
     POCOCMD 1→0 cycle, and POCRAT/POCDECT matched the requested target.
     The two runs to the current target returned "already on target". The
     current `slew_to` (B1) slews too, with the same writes.
   - **Option (b) does not work.** Writing POCNX* and then POCTOTA loaded
     the next target, but nothing moved.
2. **`slew_to` returns before the slew starts.** It returned after
   0.045 s while the telescope took 42 s to arrive (problem 3). It also
   refuses to slew when an offset is applied (problem 2): B1's first try.
3. **`apply_offset_refactor` works on both axes.** Poco accepts our
   POCRARC/POCDERE writes. Each moves the telescope in 5.5–7 s, the mark
   clears the totals, and every offset–undo pair restored POCGDX/POCGDY to
   within 0.35″.
4. **The guider path (POCGDIX) should go.** POCGDFIN resets about 1.5 s
   after it's armed, whether or not POCGDIX is written. So
   `apply_guider_offset` "finishes" before the move begins, and its second
   use timed out.
5. **Poco precesses J2000 itself.** POCORAD/POCODECD is the apparent
   position plus the guider correction (POCGDX/POCGDY), plus refraction.
   The telescope ended there to 0.01 s of RA.
6. **Focus needs unlock-first.**
   - Writing POCSECPD while locked never moves the secondary.
   - Unlocking resets POCSECPD to the actual position.
   - Unlock and then demand (the current `Focus.set_to`) works.
7. **The pointing zero point was changed by about 4′ during testing.** See
   below. **It must be restored before Part 4.**

## The pointing zero point (POCGDX/POCGDY) — action needed

| When | POCGDX (rad) | POCGDY (rad) |
|---|---|---|
| Start (`show_state-155616`) | 0.00137160 | 0.00136401 |
| After B1's GUI mark (`watch_keywords-161614`, 187.9 s) | 0.00253033 | 0.00140995 |
| End (`show_state-171332`) | 0.00252698 | 0.00141034 |

1A step 13 (tracking off for about 15 s) left a relative offset of
POCRARET = 15.95 s. That's because poco records tracking-off drift as a
relative offset (see U7). Step 9's 10″ N + 10″ E was still applied as
well.

When B1's first `slew_to` was refused, the GUI's "Mark target as
centered" folded all of that into the zero point:
- POCGDX: +0.00115538 rad = +238.3″ in true-RA units, about 195″ on sky at
  Dec +35°;
- POCGDY: +4.633e-5 rad = +9.6″.

All later changes net to −0.7″ in POCGDX and +0.1″ in POCGDY.

**To restore it before dark:**
1. Try `modify -s nickelpoco POCGDX=0.00137160` and `POCGDY=0.00136401`.
   POCGDX/POCGDY are documented as read-only, so this may be refused.
2. If it's refused, offset the telescope by the difference and mark. The
   mark folds POCRARET (true RA) into POCGDX, and POCRARC takes on-sky
   arcsec, so at the current Dec δ:
   ```
   kpython3 -m check_guider_offset --east <-238.31·cos δ> --north -9.56 --refactor --go
   ```
   - Use no `--undo`, and write the values as `--east=-194.79`, so the
     minus sign isn't read as an option. At δ = +35.17° the East value
     is −194.79.
   - Recompute both values from POCGDX/POCGDY at the time, if they've
     changed since `show_state-171332`.
   - Start settled, with POCRARCT/POCDERET at 0.
   - Then check with `show_state`: the target is POCGDX = 0.00137160 ± 0.00000005, POCGDY = 0.00136401 ± 0.00000005.

This assumes the start-of-day values were right; they came from an
earlier observer's marks. Part 4's first pointing check will confirm it.

## 1A: Observer GUI (`guide_gui_test-20261202-155906.log`)

All steps were done without pressing Enter between them, so the per-step
change lists aren't in the log. The timeline below comes from the
broadcasts and the README times.

**Starting state:**
- POCOT = 1, with POCRARCT = 01:48:55.93: the telescope had been idle with
  tracking off.
- POCGDSAJ = 1.0, so the 11-23 "guider correction scaled to 5%" theory is
  wrong.
- **POCORAC/POCODECC stream continuously (about every 0.117 s) even with
  tracking on**, as do POCORAA/POCODECA. POCORAC creeps slowly, because
  poco recomputes the apparent place.

| Step | Time (s) | What the keywords show |
|---|---|---|
| 2. Acquire Pointing20 (typed 20:37:04.56 +26:27:43.3, J2000) | 173.0–268.1 | POCRAC/DECC, then POCOCMD 1 (0.07 s later), POCRAT/DECT, POCRAD/DECD and POCORAD/ODECD set together. POCRARCT etc. → 0. POCOCMD 0 at 267.98 (**95 s** for about 12°), POCOT 0 at 268.12. POCNX* unchanged. |
| 3. 10″ E | 312.8–319.1 | POCRAC +0.74 s, POCRARET 0.74 s, POCRARCT 0.67 s (= 10″ on sky). POCOCMD 1→0 in 6.3 s. POCOT 1 and stays 1. |
| 4. Mark | 338.9–343.9 | POCRAC back to the target; totals → 0. POCGDX +5.361e-5 rad = **+11.06″ = 10″/cos δ** (true-RA units). No POCOCMD. POCOT 0 **5.0 s** after the mark. |
| 5–6. 10″ W, mark | 367.0–391.4 | The mirror image. POCGDX −11.22″; net −0.17″ for the pair. POCOT 0 5.1 s after the mark. |
| 7–8. 10″ N twice | 408.1–434.7 | POCDECC +10″, then +20″. POCDERET 10″, then 20″ (offsets add). One POCOCMD cycle each, 6.6 s. |
| 8. Re-acquire (typed 20:37:04.60 +26:27:43.0) | 452.8–460.8 | POCRAT set, **POCDERET → 0** (a new target clears a Dec offset). POCOCMD 1→0 in 7.7 s. POCOT 0 at 460.56, *before* POCOCMD 0 (460.80). |
| 9. N then E, about 0.6 s apart | 514.0–521.9 | POCDECC (514.05), POCOCMD 1 (514.17), POCDERET 10″ (514.30), POCRARCT 0.67 s (514.68), POCRAC (514.75), POCOCMD 0 (521.87). **One merged cycle, 7.7 s; both offsets fully applied.** S and W were not done. |
| 10. Focus 334.2 → 340 | 633.6–640.9 | POCSECPD 340, then POCSECLK off 1 ms later; moving 3.7 s; relock 7.4 s after the demand. End POCSECPA 339.787 (−0.21). |
| 11. Focus → 334 | 685.5–691.4 | The same; relock 5.9 s. End 334.256 (+0.26). |
| 12. GUI "increase" button | 715–760 | POCSECPD follows POCSECPA about once a second; POCPADBS 1 briefly. Went to about 350.1 (demand 348.14). Back to 334 at 788.9: relock 9.9 s, end 334.052. |
| 13. Tracking off and on | 827.9–850.1 | Off: POCOCMD 1→0 (7.4 s). **POCRAC and POCRARCT/POCRARET grow at the sidereal rate** (POCRARCT reached 14.28 s), POCDERET drifts to 9.5″. On (843.0): POCOCMD 1→0 (7.0 s); growth stops, **but the totals and POCOT = 1 remain**. The telescope stays where it drifted to. |

The GUI's offset and mark command keywords (POCRARC, POCGDOT, …) never
broadcast. The GUI's target command sets the name and both coordinates in
the same millisecond and adds a "Target: <name>" line to POCMSG, which our
POCRAD/POCDECD writes don't. Which keyword it uses is still unknown; it
isn't POCNX*/POCTOTA, because POCNXNME stayed `2023dxb` in step 2.

## 1B: Slews

| Test | Log(s) | Result |
|---|---|---|
| B1 `slew_to`, first try | `check_precession-161715` | Refused: "not ready", POCOT = 1 (the step-13 offset). **Problem 2 confirmed.** |
| B1 after the GUI mark | `check_precession-161949`, `watch-161614` | **No −4016**: the POCRAD/POCDECD writes slewed (one POCOCMD cycle, 216.06–257.63 s, 41.6 s). `slew_to` returned after **0.045 s**, because POCOT was already 0 before the slew. **Problem 3 confirmed.** |
| B2 refactor a | `check_precession-162322`, `watch-162309` | One cycle, 34.2 s. POCRAT/DECT matched. Returned after 34.5 s. |
| B3 the same again | `-162520`, `-162504` | No POCOCMD; poco recomputed POCORAD only. Returned "already on target" after **5.09 s**: the full start timeout. |
| B4 refactor b | `-162635`, `-162619` | POCNX* written (POCNXNME `given`). **POCTOTA moved nothing**: POCRAT stayed 20:45/+35. "did not start moving". **Option (b) fails.** |
| B5 offset, then refactor a | `watch-162814` | GUI 10″ E, then a GUI acquire with typed coordinates (20:20 +38; the name `given` came from B4's POCNX*), then 10″ E, then refactor a. It slewed with the offset applied; the offset cleared; POCOT 0 at the end (194.09 s, 0.23 s before POCOCMD 0). **Problem 2 solved by the refactor.** |
| B6 Dec −0:30 and back | `-163629`, `-163757`, `show_state-163724` | 42.4 s and 45.6 s for about 35.5°. POCODECA ascii and binary agree (−0.31436°). **Dec sign OK (§5.1 #1).** |
| B7 POCMVFIN | `watch-164012` | Writing POCMVFIN = 1 **itself started a 4.8 s move** (re-acquiring the current target). POCMVFIN went 1 → 0 with it. The following refactor-a run was "already on target" (5.18 s). |
| B8 by hand: `modify POCRAD=20:20:00.00` | `watch-164339` | Moved (RA only; POCOCMD 1 in the same millisecond as POCRAC; 39.4 s). POCMVFIN went to −1 as the move started. |

**Where the telescope goes** (`check_precession` output and the
POCORAD/ODECD broadcasts):
- POCORAA/ODECA matched POCORAD/ODECD to within 0.01 s and 0.1″.
- POCORAD − apparent(J2000) = POCGDX/15 in seconds of RA, to 0.3 s.
  POCODECD − apparent = POCGDY to about 3″; the rest is refraction, 49″ at
  Dec −0:30.

So **poco precesses J2000 coordinates itself (with POCEPOCH 2000)** and
then applies the guider correction. The 8.7′ "from apparent" in
`check_precession` is POCGDX/POCGDY, not a frame error.

**Formatting quirk:** our binary-radian writes show in POCMSG as e.g.
`RA=20:19:60.000000` / `Dec=37:59:60.000000`, a value a hair under the
round number. POCRAT/POCRAD display correctly. This is cosmetic.

## 1C: Offsets (`check_guider_offset`, with `watch_keywords --set motion`)

C1 was run four times, C3 twice. All `--refactor` runs behaved the same
way:

| | C1: 10″ E (×4) | C2: 10″ N | C3: 5″ E + 5″ N (×2) |
|---|---|---|---|
| Write returns | 0.042 s | 0.042 s | 0.042 s each |
| POCOCMD 1 after the write | 0.04–0.37 s | 0.12 s | 0.1–0.4 s per axis |
| Move (POCOCMD 1→0) | 5.9–6.3 s | 6.6–7.0 s | 5.5–5.9 s per axis, one after the other |
| Totals | POCRARCT ±0.67 s | POCDERET ±10.0″ | 0.33 s and 5.0″ |
| Mark: totals → 0 | ≤0.1 s | ≤0.1 s | ≤0.1 s |
| Mark: POCOT → 0 | 5.0–5.3 s | 5.2–5.4 s | 5.2–5.3 s |
| POCGDX/GDY change | +5.92e-5 rad = **+12.2″ = 10″/cos(35.17°)** | GDY +4.86e-5 = **+10.03″** | +6.1″ / +5.0″ |
| Undo leaves (POCGDX) | ≤0.17″ | 0.1″ | ≤0.33″ |

**C4, the guider path** (`check_guider_offset-170656`, `watch-170645`):
1. The POCGDFIN = 1 write returned after 1.5 s. POCGDFIN went 1 at
   19.37 s and back to 0 at 20.85 s, which is 1.48 s later.
2. The POCGDIX write landed at about 20.83 s, so GDFIN's return to 0 only
   looked like a response to it.
3. **POCGDIX did start a move:** POCOCMD 1 at 20.97 s, 0 at 26.12 s.
4. But `mark_guider_on_target` had already written POCGDOT at 20.92 s,
   before that move began. POCGDX didn't change, and the end position
   shows no 10″ (0.81 s) step in RA.
5. The undo's arm saw GDFIN go 1 → 0 entirely *during* its 1.5 s write
   (58.37 → 59.85 s). The `waitFor('== 1')` then waited 60 s and raised.

**POCGDFIN = 1 resets about 1.5 s later on its own.** It is not a "guider
move finished" handshake for our writes. The same 1.5 s showed on 11-23.

## 1D: Focus (`check_secondary_unlock-171046`)

| Way | Result |
|---|---|
| Unlock, no demand change | Poco **set POCSECPD to POCSECPA** (334.0086) and stayed unlocked for 10 s (no relock); the script locked it. |
| Demand alone, 334 → 339 (locked) | **No move in 10 s.** The script then unlocked: POCSECPD was reset to 334.0086, the secondary relocked 3 s later, and **the demand was lost**. |
| Demand alone, → 334 | No move; after the unlock it stayed unlocked for 30 s. |
| Unlock, then demand (`Focus.set_to`), 334 → 339 | Moved. The POCSECPD write **returned after the relock (5.5 s)**. End 338.796 (−0.20). |
| Unlock, then demand → 334 | Moved; relocked 5.9 s; end 333.877 (−0.12). |

With the GUI, POCSECPD = 340 broadcast 1 ms *before* POCSECLK = off, and
it wasn't reset. So the GUI doesn't seem to unlock first, but writing the
demand alone doesn't move it for us either. The GUI probably uses a
command we don't see. It doesn't matter: unlock-first works.

End errors range from −0.21 to +0.26 units (GUI and ours alike).

## Uncertainties from 11-23, resolved

| # | Result |
|---|---|
| U1 | The GUI sets the name and both coordinates in one operation with a command we can't see (not POCNX*/POCTOTA). Not needed, because (a) works. |
| U2 | POCRAD/POCRAT hold the catalog coordinates (J2000, POCEPOCH 2000). POCORAD/POCORAC are the apparent coordinates plus the guider correction. Poco precesses. |
| U3 | RA and Dec written about 25–50 ms apart gave **one** move in 5/5 runs (B1, B2, B5, B6 ×2), with POCOCMD rising 0.14–0.31 s after the RA write. A lone POCRAD write (B8) moves at once. Low risk: the Dec write always lands long before a move could end. |
| U4 | POCOCMD went 1 → 0 for every move: GUI and ours, slews, offsets, tracking off and on, POCMVFIN. A −1 was never seen. |
| U5 | Yes: a new target clears the Dec offset (step 8). |
| U6 | The same coordinates: no move, no POCOCMD. The refactor returns "already on target" after the 5 s start timeout. |
| U7 | Tracking off: POCOCMD cycles once, and the drift accumulates in POCRARCT/POCRARET (and POCDERET). Tracking on: one more POCOCMD cycle; **the totals and POCOT = 1 stay** until a new target. A mark after tracking off folds the drift into POCGDX: today's incident. |
| U8 | POCMVFIN = 1 *commands* a move to the current target, then reads 0 when done (and −1 when another command moves the telescope). It's a "re-acquire" command, not a handshake for our slews. Not needed. |
| U9 | Coordinate and offset writes return in about 0.04 s, before the move. The POCSECPD write (after an unlock) returns only after the relock. |
| U10 | The longest slew was 95 s (step 2, about 12°; the start state was unusual). 35° took 42–46 s. |
| U11 | POCRAD/POCDECD become POCRAT/POCDECT within about 0.1 s. POCNX* + POCTOTA does not change POCRAT. |
| O1 | The GUI's RA keyword didn't broadcast, but a GUI 10″ E and our POCRARC 10″ give the same totals (POCRARCT 0.67 s, POCRARET 0.74 s/cos δ). Equivalent. |
| O2 | Our POCRARC/POCDERE writes are accepted. |
| O3 | POCOCMD rises 0.04–0.37 s after the write and settles in 5.5–7.7 s. |
| O4 | A second offset sent about 0.6 s into the first merges into one 7.7 s move, with both applied (step 9). |
| O5 | The mark is POCGDOT (our writes work). **East → +POCGDX by 10″/cos δ** (true-RA units, not on sky); North → +POCGDY by 10″. |
| O6 | The mark doesn't move the telescope (no POCOCMD). POCOT → 0 5.0–5.4 s later. |
| O7 | POCGDIX does start a move, but POCGDFIN resets after 1.5 s regardless, so it can't be waited on, and the net offset wasn't measurable. Drop the path. |

## Decisions

| | Decision | Basis |
|---|---|---|
| **D1** Slew command | **(a) POCRAD/POCDECD.** Remove `slew_to_refactor_b`, `set_next_target` and `move_to_target`. | B1, B2, B5, B6 (one cycle; POCRAT matches); B4 (b moved nothing). |
| **D2** Gates and completion | **The refactor's:** `movement_allowed`, `tracking`, `not_moving`; `watch_move_start`; POCOCMD for completion. Drop the POCOT gate and the POCOT completion wait. | Problems 2 and 3 seen in B1; POCOCMD reliable (U4). |
| **D3** Coordinates | **Pass J2000 (epoch 2000) as now.** | Poco precesses (U2); position matches POCORAD. |
| **D4** Target check | **Keep** (POCRAT/POCDECT within 1″ of the request). | It matched in every (a) run (U11). |
| **D5** Offset method | **Relative moves + mark** (`apply_offset_refactor`). Remove `apply_guider_offset`, `mark_guider_on_target`, the guider constants, and `check_guider_offset`'s non-`--refactor` mode. | C1–C3; C4/O7. |
| **D6** Two axes | **Both, then wait once** (your choice). Write POCRARC and then POCDERE back to back. Wait for the start (one `watch_move_start` before the first write) and for `not_moving`. Then check that POCRARCT/POCDERET equal the request (±0.05″) before marking; if not, wait again up to `OFFSET_TIMEOUT`. | Step 9 (merged, both applied). The totals check covers a second axis that lands just after the first move ends (two cycles). |
| **D7** Focus | **Unlock-first**, as now. | 1D: demand alone never moves; unlocking after the demand discards it. |
| **D8** Timeouts | See below. | Measured times. |

**D8 timeouts** (`slew.py`, `focus.py`):

| Constant | Now | Measured | Recommend |
|---|---|---|---|
| `SLEW_START_TIMEOUT` | 5 s | 0.07–0.31 s | **2 s.** Cuts the "already there" wait (B3, B7) from 5 s to 2 s. |
| `SLEW_TIMEOUT` | 300 s | ≤95 s | 300 s (keep). |
| `SLEW_ON_TARGET_TIMEOUT` | 10 s | POCOT 0 within ±0.25 s of POCOCMD 0 | 10 s (keep). |
| `OFFSET_START_TIMEOUT` | 2 s | 0.04–0.37 s | 2 s (keep). |
| `OFFSET_TIMEOUT` | 30 s | ≤7.7 s for 5–10″; 19.9 s for 320″ (Part 3 dry run) | **60 s.** Raised after the dry run: move time grows with size, and "Offset by…" can send up to 300″ (`MAX_POINTING_OFFSET`). |
| `OFFSET_MATCH` | 0.05″ | exact for 5–10″ | **1% of the move or expected total, at least 0.05″** (`OFFSET_MATCH_FRACTION`), changed 2026-12-07. On sky, −246.67″ E with +262.74″ N read back POCRARCT = −246.73″; the offset was good, but the 0.05″ check failed it. |
| `OFFSET_SETTLE` (new) | — | moves start within 0.4 s | **3 s**, added 2026-12-07. Once a move stops short, wait only this long for a separate second move, not the rest of `OFFSET_TIMEOUT` (the failure above took the full 60 s). |
| `MARK_TIMEOUT` | 5 s | ≤0.1 s | 5 s (keep). |
| `MARK_ON_TARGET_TIMEOUT` | 30 s | 5.0–5.4 s | 30 s (keep). |
| Focus relock (`Focus.set_to`) | 30 s | 5.5–9.9 s (up to 16 units) | 30 s (keep); about 0.4 s per unit plus 3 s, so 30 s covers about 65 units. |

**Slew times and `SLEW_TIMEOUT`.** Each duration runs from POCOCMD 1 to 0. Each distance runs from the actual position to the new target's POCORAD/POCODECD.

| Move | Distance | Time |
|---|---|---|
| Relative offsets (C1–C3); re-acquire after 20″ (1A step 8) | ~0° | 5.5–7.7 s |
| B2, B5 (refactor a, GUI); B8 (RA only) | 5.1–5.9° | 34.2–39.4 s |
| B1 | 12.1° | 41.6 s |
| B6, to Dec −0:30 and back | 35.7° | 42.0, 45.3 s |
| 1A step 2, from Dec +38:20 | 11.7° | 94.9 s |

- **Overhead:** any real slew costs about 30–35 s, however short.
- **Extra time per degree:** small. B2 against B6 gives roughly 3°/s at full speed, from only two points.
- **The 95 s slew:** it started about 1° from the zenith (latitude +37.3°). There a small move on the sky can mean a large change in azimuth. If the dome follows the telescope, it may have needed a long rotation. This is a guess.
- **A 180° slew:** at the slowest long-slew average seen (0.79°/s, overhead included) it would take about 230 s. At the overhead plus 3°/s, about 95 s.
- **Decision:** `SLEW_TIMEOUT` stays at 300 s. No long slew, such as several hours of RA, has been timed.
- **Follow-up:** the support astronomers will watch for the timeout error in observer use. The error is "The telescope did not finish its move within 300 s." A timeout stops only the wait, not the telescope.

## Also for Part 3

1. **Guard the mark against stray offsets.** `apply_offset` marks
   automatically, so any relative offset present beforehand gets folded
   into the zero point: tracking-off drift (U7), or a GUI offset.
   - Read `relative_offset()` before offsetting.
   - Refuse if their size exceeds the GUI's limit,
     `pointing.MAX_POINTING_OFFSET` (300″), with a message to re-acquire
     the target first. That wouldn't have caught today's 196″, so the log
     line matters too.
   - Log the totals if they're smaller.
2. **Report the guider-correction change on sky.** The "Guider correction
   (POCGDX, POCGDY) changed by" line reports POCGDX in true-RA units
   (12.2″ for 10″ E at +35°). Multiply POCGDX's change by cos δ, or say
   "RA" rather than "East".
3. **Tools:**
   - Add POCORAC/POCODECC to `_keywords.FREQUENT`, which mutes them on the
     terminal but still records them.
   - Retire `--refactor` from `check_precession` and `check_guider_offset`.
   - Remove `check_secondary`.
4. **For Will (not blocking):**
   - Which keyword does the GUI use to acquire ("Target: <name>")?
   - How does a next target (POCNX*) become the target?
   - What does POCGDFIN's 1.5 s reset mean?
   - Why does a 12° slew sometimes take 95 s?
