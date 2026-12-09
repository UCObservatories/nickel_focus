# Telescope testing plan, 2026-12-02

The afternoon has four parts, all before dark except the last:

1. **Tests at the telescope.** Monitor keywords while the telescope moves:
   the observer-GUI walk-through, the slew methods, and the offset methods.
   No exposures.
2. **Assessment.** Claude reads the logs and decides which algorithm each
   operation should use.
3. **Implementation.** The final algorithms go into the code on a new
   branch, which is then installed at the telescope and tried in daylight.
4. **On-sky test** of the updated Focus GUI, to decide whether it's ready
   for observers.

Background: `claude/telescope_test_20261123.md` (the last session's results,
the pseudo-code, and the open questions U1–U11 for slews and O1–O7 for
offsets).

## What's already known

- **Focus sequences work**, using unlock-then-demand (`Focus.set_to`).
- **POCOCMD** goes 1 then 0 for every slew and offset done from the
  observer GUI. POCOT stays 1 while an offset is applied.
- **POCORAD/POCODECD can't be written by a client.** Will confirmed this
  from the C code. `slew_to` now writes POCRAD/POCDECD, which hasn't been
  tried yet.
- **The guider offset path (`apply_offset`) was run on 11-23**
  (`check_guider_offset-20261123-155803.log`, `-160346.log`), and the
  report missed it:
  - POCGDFIN armed and finished about 1.5 s after the POCGDIX write.
  - A 10″ E request changed POCGDX by only **+0.51″**, a factor of about
    0.05. The −10″ request changed it by −0.16″.
  - Both runs included a mark, so the numbers mix two effects. Still,
    POCGDIX moves the pointing by a small fraction of the request.
    POCGDSAJ, a guider scale factor that "should be 1.0 or less", is the
    likely cause.
  - So the guider path is probably not usable for pointing offsets as
    written. That makes `apply_offset_refactor` the main candidate.
- **The Dec sign:** `show_state` has only been run at +38° Dec, so a
  negative Dec is still unchecked.

## Assessment of the `tools/` scripts

Everything is run from `tools/telescope` as `kpython3 -m <script>`, and
each run logs to `tools/telescope/logs/`. `tools/deploy.sh`,
`write_version.py` and `reflow_docstrings.py` are for development and
deployment, not testing.

| Script | Use today | Why |
|---|---|---|
| `guide_gui_test.py` | **Yes (1A).** | The only record of what the observer GUIs write. It records the full "all" keyword set itself, so `watch_keywords` isn't needed alongside it. |
| `check_precession.py --go [--refactor a\|b]` | **Yes (1B).** | Runs `slew_to`, `slew_to_refactor_a` or `slew_to_refactor_b`. It also compares where the telescope ends up with the J2000 and apparent positions, which answers U2. |
| `check_guider_offset.py --go [--refactor]` | **Yes (1C).** | Runs `apply_offset_refactor`, or the guider sequence that `apply_offset` uses (with `--mark`). Its "take an image" pauses only need Enter; no image is required. |
| `watch_keywords.py --set motion` (or `focus`) | **Yes, in a second terminal** during 1B–1D. | The scripts record only a few keywords themselves. This captures everything else, such as POCRAT, the offset totals, POCMSG/POCMSER and POCMVFIN. Not needed during 1A. |
| `show_state.py` | **Yes, briefly**, at the start and end (0.2, 1E), and once at negative Dec if there's time (1B-6). | A snapshot to compare against: POCGDX/POCGDY (the pointing zero point, which the marks change), the target and the lock. It's also the Dec-sign check. |
| `check_secondary_unlock.py --go` | **Recommended (1D)**, about 5 min. | Settles whether `Focus.set_to` should keep unlocking before writing the demand. The current way works, so this is optional. |
| `check_secondary.py` | **Drop.** | **Fully redundant.** It times the same unlock-then-demand sequence that `check_secondary_unlock.py` runs as its "unlock" method, which also logs write-return times and the relock. |
| `check_read_timing.py` | **Optional, only if time is left over.** | Startup and read timing. Reads have caused no trouble in any session so far. If it is run, the only new information is its run during a slew (in the T1 terminal while a 1B slew runs in another). |
| `check_exposure.py` | **No; on-sky only.** | It takes exposures. |

## Part 1: Tests (about 2 hours)

Use two terminals on the telescope machine, both in `tools/telescope`:
**T1** for the test scripts and **T2** for `watch_keywords`. Run any
`--go` script once without `--go` first if you want to see its plan.

Keep a short notes file, as last time. The logs record every keyword
change, so the notes are for what they can't show: what you typed, what
the GUIs and the telescope did, and which log goes with which test. For
every test, note:

- [ ] The test ID (1A step N, B1–B7, C1–C4, 1D), the log file name (T1
      and T2) and the clock time.
- [ ] Anything done outside the script: hand `modify` commands and their
      results, restarts, repeated runs with different arguments, or a
      telescope that wasn't settled at the start.
- [ ] Any error dialog or message in a GUI, with its exact text.
- [ ] Whether the telescope visibly moved, if that's in doubt.

The sections below add short checklists for each group of tests.

The targets are near the meridian. LST is about 20ʰ30ᵐ at 16:00 PST on
Dec 2, so RA 20–21ʰ at Dec +35 to +38° (near the zenith) keeps the slews
short (3–5°, 20–45 s), as on 11-23. All coordinates are J2000.

### 0. Setup (10 min)

1. Update the telescope checkout to the `testing` branch (commit `d06f62f`
   or later, with any uncommitted work committed and pushed first), and
   reinstall it in the test environment (`kpython3 -m pip install
   ".[gui]"`).
2. `kpython3 -m show_state`. This is the baseline. Note POCGDX, POCGDY,
   POCSECPD and the pointing.
3. Check the state: movement allowed (POCSTOP), tracking on, camera Ready,
   and no exposures for the whole of Part 1.

### 1A. Observer-GUI walk-through: `guide_gui_test.py` (45 min)

```
kpython3 -m guide_gui_test
```

Do all 14 steps. `--list` shows them, and `--start N` resumes after an
interruption. No T2 is needed. How to run some of the steps:

- **Step 2:** acquire RA 20:30:00, Dec +35:00:00, epoch 2000 (U1, U2).
- **Steps 4 and 6** (marks): POCGDX after step 6 should equal POCGDX before
  step 4. This gives the sign of POCGDX for East (O5).
- **Step 8:** re-acquire exactly the step-2 coordinates (U5, U6).
- **Step 9:** click N then E within about 1 s (O4).
- **Step 13** (tracking off and on): give tracking a few seconds after it
  comes back before going on.

Checklist for the step notes:

- [ ] **Step 2:** the coordinates and epoch you typed, and the epoch
      options the GUI offered (D3).
- [ ] **Steps 2 and 8:** whether the GUI showed the slew finished when the
      telescope stopped, or earlier or later.
- [ ] **Step 8:** whether the telescope moved, or the GUI said it was
      already there (U6).
- [ ] **Steps 3–9:** whether the GUI's offset totals match what you asked
      for (10″, then 20″ N).
- [ ] **Step 9:** roughly how far apart the clicks were, and whether the
      GUI accepted the second click, disabled the buttons or warned (D6).
- [ ] **Steps 10–11:** whether the GUI showed the focus done before the
      secondary relocked (D7).
- [ ] **Step 12:** which paddle buttons you used, and for how long.
- [ ] **Step 13:** how long tracking was off, and anything the GUI did
      when it came back.

The log's first lines list the guider settings, including **POCGDSAJ**.
These test the scale explanation for the guider path.

### 1B. Slews: `check_precession.py` (30–40 min)

In T2: `kpython3 -m watch_keywords --set motion`. Restart it for each run,
or keep one log and note the times. Before each run, the telescope should
be settled (POCOCMD 0). B1 also needs **no relative offset applied**,
because `slew_to` still refuses to slew when POCOT is 1.

| # | Command (T1) | Tests | Expect |
|---|---|---|---|
| B1 | `check_precession --ra 20:20:00 --dec +38:00:00 --go` | `slew_to`, now writing POCRAD/POCDECD (problem 1). | No `-4016`; the telescope slews. Note whether the script returns before POCOCMD goes back to 0 (problem 3: a stale POCOT 0). |
| B2 | `check_precession --ra 20:45:00 --dec +35:00:00 --refactor a --go` | `slew_to_refactor_a` (U3, U4, U9, U11). | One POCOCMD 1→0 cycle, not two. POCRAT/POCDECT become the target, with no "not to the requested target" error. |
| B3 | The same command as B2. | Re-acquiring the same target (U6). | Either "already on the target" or a short move, with no error. |
| B4 | `check_precession --ra 20:20:00 --dec +38:00:00 --refactor b --go` | `slew_to_refactor_b` (U11 for POCNX* + POCTOTA). | The slew happens and POCRAT matches. Or the error message shows that POCTOTA ignored POCNX*. |
| B5 | In the observer GUI, offset 10″ E. Then `check_precession --ra 20:45:00 --dec +35:00:00 --refactor a --go`. | Slewing with an offset applied (problem 2, U5). | The refactor doesn't refuse. The offset is cleared and POCOT ends at 0. |
| B6 *(optional)* | `check_precession --ra 20:30:00 --dec -00:30:00 --refactor a --go`, then `show_state`, then slew back (B2's command). | The Dec sign between 0 and −1° (§5.1 #1). A longer slew (about 38°) gives U10 data. | POCODECA's ascii and binary agree on the sign. |
| B7 *(optional)* | `modify -s nickelpoco POCMVFIN=1`, then B2's command toward a new position (e.g. `--ra 20:35:00`). | The POCMVFIN handshake (U8). | In T2, POCMVFIN goes 1 → 0 with the slew. |

For U2: each `check_precession` run prints the J2000 and apparent
positions and where the telescope ended up. Keep that part of the log.

Checklist:

- [ ] For any run that raises: whether the telescope moved anyway (U4,
      D1, D2).
- [ ] **B1:** whether the script hung or returned, and roughly when
      relative to the telescope stopping.
- [ ] **B5:** that the GUI offset had finished before the slew started.
- [ ] **B6:** the Dec sign `show_state` printed, if it isn't obvious.
- [ ] If you ran the `modify … POCRAD=…` fallback: whether it slewed.

**If B1 fails:**
- **The POCRAD write raises:** run `modify -s nickelpoco POCRAD=20:20:00.00`
  once by hand, in the text form the 2025 script used. If that's accepted
  (it slews), the problem is the binary form, not the keyword.
- **The slew never finishes:** POCOT may be the problem rather than the
  slew. Carry on to B2, because the refactors don't use POCOT to decide
  completion.

If B2 and B4 both raise "did not start moving" but the telescope did move,
note the POCOCMD broadcasts in T2. That would mean POCOCMD doesn't report
our own slews (U4).

### 1C. Offsets: `check_guider_offset.py` (20 min)

Keep `watch_keywords --set motion` in T2. Start each run settled, on
target, with no offset applied. Press Enter at the "take an image" pauses.

| # | Command (T1) | Tests | Expect |
|---|---|---|---|
| C1 | `check_guider_offset --east 10 --refactor --undo --go` | `apply_offset_refactor`, RA (O2, O3, O5, O6). | POCRARC is accepted and POCOCMD goes 1→0 in 6–7 s. The mark clears POCRARCT. The log line "Guider correction … changed by +10.00″" gives the sign. The undo brings it back. |
| C2 | `check_guider_offset --east 0 --north 10 --refactor --undo --go` | Dec (POCDERE). | As C1, in POCDERET/POCGDY. POCGDY was +10″ for N on 11-23. |
| C3 | `check_guider_offset --east 5 --north 5 --refactor --undo --go` | Both axes in one call, one after the other. | Two POCOCMD cycles, then one mark. |
| C4 | `check_guider_offset --east 10 --mark --undo --go` | The current `apply_offset` guider path, with defaults (both axes together), with every keyword recorded. | Explains the 11-23 factor of about 0.05: compare the POCGDX change with POCGDSAJ from 1A. Whether the telescope moves at all shows in POCORAA. |

C1 and C2 are the critical ones. If C1's write raises (poco refuses
POCRARC from a client), try C2. If both fail, run one `modify -s
nickelpoco POCDERE=00:00:05.0` by hand, a 5″ N relative move, to separate
the client from the keyword.

Checklist:

- [ ] What you looked at during the "take an image" pauses, if anything
      (guider display, dome). Nothing is fine.
- [ ] **C4:** anything visible or odd, such as a jump or no motion at all.
- [ ] If you ran the `modify … POCDERE=…` fallback: whether it moved.

### 1D. Focus: `check_secondary_unlock.py` (5–10 min, recommended)

In T2: `kpython3 -m watch_keywords --set focus`.

```
kpython3 -m check_secondary_unlock --go
```

The defaults run an unlock with no demand change, then a 5-unit move out
and back writing the demand only, then the same with unlock first. It
leaves the focus at its starting demand, locked.

Checklist:

- [ ] Any secondary motion you heard or saw that didn't match the phase
      the script was in.

### 1E. Close out (5 min)

1. `kpython3 -m show_state`, with nothing else moving (note it if
   something was). Compare POCGDX/POCGDY with the 0.2 baseline:
   - Each mark–undo pair should cancel.
   - A difference of more than about 1″ means the pointing zero point has
     moved. Note it; the on-sky pointing check in Part 4 will show it.
2. Copy `tools/telescope/logs/*.log` from today, plus the notes file, to
   `/Users/westfall/Work/Lick/Nickel/testing_logs/`.

## Part 2: Assessment (about 30 min, Claude)

Claude reads the logs and the notes, and writes
`claude/telescope_test_20261202.md`: what happened, which uncertainties
are resolved, and a decision for each item below.

**Done.** See that report's "Decisions" section. Part 3 below follows it.

| Decision | From | Rule |
|---|---|---|
| **D1. Slew command:** (a) POCRAD/POCDECD, or (b) POCNX* + POCTOTA. | B1–B4, 1A step 2. | Use (a) if B2 succeeds with a single POCOCMD cycle and a matching target. Use (b) if (a) fails or moves twice and B4 succeeds. If both fail, slewing stays out of the release (see below). |
| **D2. Slew completion and gates:** POCOCMD (the refactor), or POCOT. | B1 versus B2, B5. | Use the refactor's gates and completion unless POCOCMD failed to report our own moves. |
| **D3. Coordinates:** pass J2000 as now, or something else. | U2: `check_precession` output, 1A step 2. | Keep J2000 if the telescope ended near the apparent position (poco precesses). Otherwise compute apparent coordinates or set the epoch. |
| **D4. The target check** (POCRAT/POCDECT ≈ requested). | B2–B4. | Keep it if POCRAT always matched. Drop it if the command doesn't update POCRAT. |
| **D5. Offset method:** relative moves + mark (`apply_offset_refactor`), or the guider path. | C1–C4, 1A steps 3–9. | Use the refactor if C1 and C2 succeed. Drop the guider path and its constants unless C4 shows a full-size move. |
| **D6. Offsets one axis at a time, or both at once.** | 1A step 9, C3. | Keep one at a time unless step 9 shows a second offset applied cleanly mid-move. |
| **D7. Focus:** unlock-first, or demand-only. | 1D, 1A steps 10–12. | Keep unlock-first unless demand-only is clearly cleaner, i.e. no early relock and similar end errors. |
| **D8. Timeouts.** | Measured times. | About 3–5× the longest time measured. Includes slew start and end, offset start and end, the mark clearing, and POCOT after a mark. |

## Part 3: Implementation (about 60–90 min)

The decisions are in `claude/telescope_test_20261202.md`: D1 (a), D2
POCOCMD, D3 J2000, D4 keep the target check, D5 relative moves, D6 both
axes then one wait, D7 unlock-first, and D8 (only `SLEW_START_TIMEOUT`
changes). Work on a new branch, `final_algorithms`, from `testing`.

**Claude:**

1. **Slews (`slew.py`, `services/nickelpoco.py`):**
   - `slew_to(ra, dec)` becomes `slew_to_refactor_a`'s algorithm, with
     `_slew` folded in. That means:
     - gates `movement_allowed`, `tracking` and `not_moving`;
     - `watch_move_start`, then the POCRAD/POCDECD writes;
     - a start wait, with "already on target" if no move starts;
     - `not_moving`, failing on −1;
     - the POCRAT/POCDECT check (1″), and a warning if not `on_target`.

     The name stays, so `SlewWorker`, `Controller.move_to_target` and
     `slew_to_nearest` don't change.
   - Remove `slew_to_refactor_a`, `slew_to_refactor_b`,
     `NickelPoco.set_next_target` and `NickelPoco.move_to_target`, the
     POCOT gate and POCOT completion wait, and `_slew`'s `move` argument.
   - `SLEW_START_TIMEOUT`: 5 s → 2 s. Update the constants' comment: the
     values are now measured, not unverified.
2. **Offsets (`slew.py`):** `apply_offset(east, north)` becomes
   `apply_offset_refactor`, with these changes:
   - **Check for stray offsets:** before anything moves, read
     `relative_offset()`. If its size (√(E² + N²)) is more than
     `pointing.MAX_POINTING_OFFSET` (300″, the GUI's limit on a measured
     pointing offset), refuse with a message to re-acquire the target
     first, because the mark would fold the offset into the pointing zero
     point. A smaller total is logged and then folded in by the mark.
     Today's B1 incident (about 196″) would *not* have been refused; the
     log line is what would show it.
   - **Both axes, then one wait (D6):**
     1. `watch_move_start()`.
     2. Write POCRARC and POCDERE back to back, skipping a zero axis.
     3. Wait `OFFSET_START_TIMEOUT` for the start, then `not_moving`
        (`OFFSET_TIMEOUT`), failing on −1.
     4. Then check that `relative_offset()` matches the starting totals
        plus the request (±0.05″). If it doesn't, the second axis started
        a second move after the first ended, so wait `not_moving` once
        more and check again. Raise if it still doesn't match.
   - **Mark:** as now. `mark_on_target`; wait for the totals to clear
     (`MARK_TIMEOUT`); log the guider-correction change; warn if not
     `on_target(MARK_ON_TARGET_TIMEOUT)`.
   - **Log on sky:** report the POCGDX change × cos δ as East arcsec, and
     the POCGDY change as North arcsec. POCGDX is in true-RA units.
   - Remove `apply_offset_refactor` and `_offset_axis` (now inside
     `apply_offset`).
   - From `NickelPoco`, remove `apply_guider_offset`, `_arm_guider_move`,
     `guider_offset_radians` and `mark_guider_on_target`, plus the
     `GUIDER_OFFSET_*`, `GUIDER_MOVE_TIMEOUT` and `ON_TARGET_TIMEOUT`
     constants if nothing else uses them.
3. **Focus:** no change (D7). `Focus.set_to` already unlocks first and
   allows 30 s for the relock.
4. **Fake telescope and tests:**
   - **The fake (`fake_ktl.py`) should act like today's poco:**
     - A POCRARC/POCDERE write arriving during a move merges into it: one
       POCOCMD cycle.
     - Tracking off accumulates drift in POCRARCT/POCRARET.
     - Writing POCTOTA doesn't load POCNX*.
     - Remove the POCGDFIN/POCGDIX simulation if nothing uses it.
   - **Tests:**
     - `test_slew.py`: the refactor-a tests become `slew_to` tests; drop
       the B tests and the POCOT-based tests.
     - `test_pointing.py`: the refactor tests become `apply_offset` tests,
       adding the stray-offset refusal, both axes in one cycle, both axes
       in two cycles, and the totals mismatch.
     - The GUI tests that mock the removed methods.
5. **Tools:**
   - `check_precession.py`: remove `--refactor`; it uses `slew_to`.
   - `check_guider_offset.py`: rename it `check_offset.py`. It keeps
     `--east`, `--north` and `--undo` and calls `apply_offset`; remove the
     guider options (`--series`, `--together`, `--sign`, `--cos-dec`,
     `--timeout`, `--mark`, `--refactor`).
   - Remove `check_secondary.py`.
   - Add POCORAC/POCODECC to `_keywords.FREQUENT`.
   - Update `tools/telescope/README.md` to match.
6. **Docs:**
   - `KTL_REFERENCE.md`:
     - §4's method rows; the removed keywords (POCNX*, POCTOTA, POCGDIX,
       POCGDFIN);
     - the meaning of POCGDX (true-RA units), POCMVFIN (a re-acquire
       command), and POCGDFIN's 1.5 s reset;
     - POCORAC/POCODECC streaming;
     - the tracking-off drift into POCRARCT;
     - a version-history row.
   - `GUI_REFERENCE.md`: the "Offset by…" refusal message is new
     behavior, so it gets a version-history line.
   - The 11-23 report: a note that its pseudo-code is superseded by the
     12-02 report.
   - Docstrings: describe the final algorithms only, with no references to
     the `claude/` documents.
7. **Check:** the full test suite passes. Then a smoke run of
   `check_precession --go` and `check_offset --go --undo` against the
   fake.

**You:**
0. **Restore the pointing zero point**, if it hasn't been done yet. Do it
   on the `testing` checkout, before switching branches. See "The pointing
   zero point" in `claude/telescope_test_20261202.md`:
   - first try `modify -s nickelpoco POCGDX=0.00137160 POCGDY=0.00136401`;
   - otherwise use the offset-and-mark command given there;
   - then check with `show_state`.
1. Review the diff. Commit and push the branch.
2. On the telescope machine: `git fetch`, check out the branch, and
   `kpython3 -m pip install ".[gui]"`.
3. **Daylight GUI dry run** (15 min), with `watch_keywords --set all` in a
   second terminal:
   - **Move to a target:** "Find nearest" with a Focusing star, then Move.
     It should finish, with no error and no early "done".
   - **Offset and mark:** the GUI's "Offset by…" needs a star marked ('p')
     on an image, so it can't be tried in daylight, and "Mark centered" is
     enabled only after it. Instead, start from a freshly acquired target
     and run `kpython3 -m check_offset --east 5 --north 5 --mark --undo --go`,
     which calls the same `apply_offset` and `mark_centered`. In the watch
     log, check for one POCOCMD cycle (or two, if the axes didn't merge)
     with POCRARCT/POCDERET at 5″ and no POCGDOT; then the mark, with
     POCRARCT/POCDERET back to 0 and POCGDX/POCGDY changed by about
     6.1″/5.0″ (at Dec +35°). Then the undo reverses both.
   - **Mark refusal:** in the observer GUI, offset 320″ E. Then
     `check_offset --east 5 --mark --go` should offset, then refuse the
     mark with the re-acquire message. Re-acquire the target in the
     observer GUI to clear it.

   The GUI's "Offset by…" and "Mark centered" buttons are first exercised
   on sky (Part 4, step 2).
   - **Focus:** one single focus move.

   If something fails here, fix it before dark, or fall back (see below).

## Part 4: On-sky test (after dark)

Using the Focus GUI as an observer would:

1. **Acquire a focus star:** Find nearest (Focusing), then Move. Check that
   the star is in the field.
2. **Pointing offset:** take an image, measure the star, then "Offset by"
   to center it. Take another image: the star should be centered, to
   within about 1″. This checks the sign and scale on the sky; daylight
   can't. Then press "Mark centered" (Single tab): it should be enabled
   after the offset, and disabled again once marked, with POCRARCT/POCDERET
   back to 0.
3. **Focus:** run a grid sequence and an auto sequence. Check the fit, and
   that the GUI ends at the best focus.
4. **Repeat** for a second star elsewhere on the sky, ideally at higher
   airmass or lower Dec.
5. *(Optional)* `check_exposure.py --go`: exposure timing, `--unrecorded`,
   `--settings`.

**Ready for release** if every step works without falling back to the
observer GUIs, the logs show no error or warning, and the pointing after
the offset is within about 1″.

## If something doesn't work

- **Neither slew method works:** release with slewing disabled. Observers
  acquire targets in the observer GUI, and the focus sequences (which work)
  stay usable. Record what failed for Will.
- **Relative offsets fail:** leave "Offset by…" disabled, and observers
  offset in the observer GUI.
- **Behind schedule:**
  - Drop, in this order: B7, B6, 1D, C4, B5, and in 1A steps 11–14.
  - Don't drop: 1A steps 1–9, B1, B2, B4, C1 and C2.

## Time budget

| Part | Time |
|---|---|
| 0 Setup | 10 min |
| 1A walk-through | 45 min |
| 1B slews | 30–40 min |
| 1C offsets | 20 min |
| 1D focus | 5–10 min |
| 1E close out | 5 min |
| 2 Assessment | 30 min |
| 3 Implementation, install, dry run | 75–105 min |
| **Before dark** | **about 3.5–4 hours** |
