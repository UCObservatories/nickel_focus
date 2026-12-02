# Telescope checks

Short scripts for checking, at the telescope, behavior that `nickel_focus`
assumes but that can only be confirmed against the real services. Each
targets items in `claude/ktl_interface_refactor.md` §5.1/§5.2 and
`claude/pointing_offset_plan.md` §4/§10.

They use the installed `nickel_focus` package (its `NickelPoco`/`NSciCam`
services, so `ktl` only through its public API), and must run where `ktl` is
available. They aren't executable; run each as a module from this directory,
e.g. `kpython3 -m show_state`; `--help` describes each.

Each run logs to the terminal and to `logs/<script>-<date>-<time>.log` here
(not tracked by git), timestamped to the millisecond.

## Read only (safe at any time)

| Script | Checks |
|---|---|
| `show_state.py` | Every keyword we use, as ascii and binary. The Dec sign (§5.1 #1): run it pointed between 0 and −1° Dec. Scratch naming: `OBSNUM`, `OBSNUMMAX`, `FILENAME`, `FITSFILE`. |
| `check_read_timing.py` | Connection (priming) time; read times against the 1 s timeout (run idle, during a readout, and during a slew); 1 ms-timeout reads, for the notify flags. |
| `watch_keywords.py` | Logs every broadcast of a set of keywords (`SERVICE.KEYWORD` arguments, the named sets in `_keywords.py` with `--set motion`, `focus` or `all`, or a default set) until Ctrl-C or `--seconds`, then the intervals. Heartbeat periods, the position broadcast rate, callbacks on the real `ktl`, `EXPSTATE`/`FITSFILE` during an exposure, what a GUI action changes. Run it in a second terminal alongside anything else. |
| `guide_gui_test.py` | Walks you through acquiring a target, offsetting, marking the target centered, and changing focus in the observer GUIs, recording the `all` keyword set. After each step it lists every keyword that changed and asks for a note. `--list` shows the steps; `--start N` resumes. No exposures. | Which keywords the GUIs write for each operation; the sign of `POCGDX` for an East offset; whether a new target clears a Dec offset; whether a second offset sent mid-move is queued, ignored or applied at once; whether catalog or apparent coordinates land in `POCRAT`/`POCORAD`; focus lock behavior. |
| `check_precession.py` | A catalog target's J2000 and apparent coordinates (§5.1 #4). With `--go`, it slews there as the GUI does and compares where the telescope ends up. |

## Actions (nothing happens without `--go`)

Without `--go`, each says what it would do and stops. Each restores what it
changes.

| Script | Does | Checks |
|---|---|---|
| `check_precession.py --go` | Slews to the target with `slew_to` (`POCRAD`/`POCDECD`); with `--refactor a`, `slew_to_refactor_a` (`POCRAD`/`POCDECD`, completion from `POCOCMD`); with `--refactor b`, `slew_to_refactor_b` (`POCNX*`, then `POCTOTA`). | As above; with `--refactor`, whether the move starts, `POCOCMD`'s start and end, and whether poco's target (`POCRAT`/`POCDECT`) becomes the requested one. Run `watch_keywords --set motion` alongside. |
| `check_exposure.py --go` | Takes a short exposure (1 s, Fast, 4×4 by default), timing each settings write and each step. `--settings` changes each setting in turn, pausing so you can look at the data-acquisition GUI. `--unrecorded N` takes N exposures with `RECORD = No`. | Exposure completion and `FITSFILE` timing; whether `Start` is seen; write-completion times; whether the data-acquisition GUI follows our settings; scratch naming. |
| `check_secondary.py --go` | Moves the focus by `--step` (2) and back. | Write completion for `POCSECPD` against the relock. |
| `check_secondary_unlock.py --go` | Unlocks the secondary alone, then moves the focus by `--step` (5) and back, `--repeat` times, two ways: writing `POCSECPD` alone, and unlocking first (`Focus.set_to`). Finishes with the focus at its starting demand and the secondary locked. | Whether writing the demand alone moves and relocks the secondary; whether poco relocks after an unlock with no demand change; the timings and final position error for each way. |
| `check_guider_offset.py --go` | Applies a small offset (10″ E by default; `--east`, `--north`) through the guider keywords (`apply_guider_offset`); `--series`/`--together`, `--sign`, `--cos-dec`, `--timeout` override the unverified constants for the run; `--mark` writes `POCGDOT`. With `--refactor`, offsets instead with relative moves and a mark (`apply_offset_refactor`: `POCRARC`, `POCDERE`, then `POCGDOT`). `--undo` pauses for an image and offsets back. | The pointing-offset constants (pointing plan §4, §10). With `--refactor`: whether poco accepts our `POCRARC`/`POCDERE` writes, `POCOCMD` for each, whether the mark folds them into `POCGDX`/`POCGDY`, and the sign of `POCGDX` for East. Take an image before and after to see the direction. |

## Not covered

- `EXPSTATE == Error` and its `EXPRESULT`: there's no safe way to cause a
  camera failure. If one happens, `watch_keywords.py` captures it.
- Stale indicators when a dispatcher stops broadcasting (§5.1 #5): stopping
  one is a staff action.
