# Plan: singles join the focus dataset; clearing rules; Clear buttons

Drafted 2026-12-08, after on-sky testing showed that mixing single images with
a finished sequence was confusing. **Implemented 2026-12-08** (uncommitted):
all of section 4. The `focusGUI.html` changes are a draft for you to edit.
It still needs testing at the telescope.

## 1. The rules

1. **Clearing.** All images and FWHM data are cleared:
   - when a focus sequence starts (Grid, Auto, or Replay "Load"): at once,
     as now;
   - after **"Offset by ..."**: queued, and carried out when the next image
     arrives;
   - after **"Move to Target"**: queued in the same way;
   - when a **Clear** button is pressed: at once.
2. **Singles join the dataset.** A single image is added to the current
   dataset (a finished or interrupted sequence, or earlier singles). With no
   dataset, it starts one. Each single:
   - is listed in the Exposure drop-down, sorted by focus value (as now);
   - adds its FWHM data to the dataset's star selection;
   - is plotted on the focus curve and triggers a refit once there are at
     least three measured points.

   Taking singles one after another at focus values you choose is therefore
   a manual focus sequence.
3. **The Single tab's FWHM** describes the image shown in the image panel:
   the mean over the selected stars, if more than one is selected.
4. **Clear buttons** on the Single, Grid, Auto, and Replay tabs:
   - Single: `[Acquire | Clear]`, then "Mark centered" across the full width
     (as now);
   - Grid and Auto: `[Acquire | Clear]`, then "Interrupt" across the full
     width;
   - Replay: `[Load | Clear]`.

## 2. Decisions (questions answered 2026-12-08)

| # | Question | Decision |
|---|---|---|
| Q1 | A single's binning differs from the dataset's, so a pixel fit would mix scales. | **Start a new dataset.** Clear first, then add the single to a fresh dataset, and log why. An unknown binning, on either side, counts as a mismatch. |
| Q2 | Every refit writes the best focus into the Single tab's focus field, which would overwrite the value typed for the next manual step. | **Leave the field alone.** Only a finished Grid/Auto/Replay sequence sets it, as now. A refit after a single, or after adding or removing stars ('a'/'d'), logs the new best focus but doesn't touch the field. |
| Q3 | Which image the panel shows when a new one arrives. | **Singles are always shown.** A sequence step is shown only if the latest step is already on display (the current rule), so you can inspect earlier steps during a run. |
| Q4 | What a clear resets besides images, measurements, the curve, and the fit. | **The pending pointing offset** (it was measured on a cleared image) **and the Single tab's FWHM readout.** The **marked source ('m') is kept**; Move to Target still resets it, as now. |
| Q5 | A single while a Replay dataset is loaded. | **Start a new dataset.** Archived and live data never mix. |
| Q6 | Does a failed move or offset queue the clear? | **Yes, when it starts.** The telescope may have moved even if the command failed (e.g. the 2026-12-07 offset error). |
| Q7 | Moves made from the observer GUI. | **No.** Only this GUI's Move to Target and "Offset by ..." queue a clear. Watching POCOCMD for outside moves would need on-sky tests to rule out false triggers. |

**Defaults adopted without asking** (say if any is wrong):

- **When a queued clear happens:** when the next image's result arrives, not
  when the exposure starts. A failed exposure leaves the old data in place.
- **Clear buttons are enabled** whenever nothing is running, like Acquire,
  even if there's nothing to clear.
- **"Mark centered" queues no clear.** It changes poco's pointing zero point,
  not where the telescope points.
- **Fewer than three points:** after a single, log at info, e.g. "2 points;
  a fit needs 3". Today this is a warning; it shouldn't warn on every early
  single.

## 3. Why it's confusing today (findings)

- **The behavior depends on the image shown, not on the tab.**
  `ImagePanel.add_result` displays a new exposure only if the panel is
  showing the latest one (`tracking_latest`). After browsing to an earlier
  image, a new single goes into the drop-down without being shown.
- **Singles are a separate dataset.** `Controller.take_single_exposure`
  builds a throwaway `FocusSequence` (`_standalone_focus_sequence`).
  `_on_single_exposure_finished` seeds that sequence with the one result, and
  gives the single its own `StarSelection`, `_single_selection`. A single is
  never plotted or fit.
- **The Single tab's FWHM is the latest single's,** whatever is displayed.
- **Clearing is uneven.** A sequence start resets everything. A slew clears
  only the marked source and the pending offset, so old singles and old
  sequence images stay in the drop-down indefinitely.
- **Two selections everywhere.** Because there are two parallel selections,
  `_on_step_complete`, `_show_selection`, `_displayed_selection`,
  `reanalyze`, and the star add/remove handlers each branch on which one
  applies.

## 4. Code structure: one dataset

The main simplification is that the Controller holds **one dataset**:
`self.focus_sequence` (any `FocusSequence`) with **one** `StarSelection`
(`self._selection`). `_standalone_focus_sequence` and `_single_selection` go
away, and so do the branches above.

### `focus.py`

- **`FocusSequence.add_result(result)`** (new): append a result measured
  elsewhere (a single) to the bookkeeping lists: `observed_focus`,
  `exposures`, `img_quality`, `binnings`, `centroids`. It increments
  `step_iter` and returns the result with `index` set to its position in the
  dataset and `is_outlier` recomputed against the dataset's centroids
  (`FocusPlot.is_outlier`), using `dataclasses.replace`. This is the
  bookkeeping that `_on_single_exposure_finished` does by hand today.
- **`ManualFocusSequence(FocusSequence)`** (new): a dataset built only from
  singles. `continue_sequence()` returns False, `expected_steps` is None, and
  it has no hardware handles. `reanalyze` works on it unchanged, so marking
  a source with 'm' remeasures every single.
- **Taking a single doesn't change.** `take_single_exposure` keeps running
  on a throwaway, hardware-backed `FocusSequence`. Only the result goes into
  the dataset, which keeps the dataset independent of hardware (it may be a
  Replay).

### `gui/controller.py`

- **State:**
  - drop `_standalone_focus_sequence` and `_single_selection`;
  - add `_clear_pending` (bool) and `_single_sequence`, the hardware handle
    for the running single only.
- **`clear_data(reason=None)`** (new): the one place that clears. It drops
  the dataset and selection, then:
  - calls `image_panel.reset()` and `curve_panel.reset()`;
  - discards the pending pointing offset (`_clear_pointing_offset`);
  - resets the Single FWHM readout to dashes;
  - sets `_clear_pending = False`;
  - logs the reason ("Cleared the images and measurements (...)").

  It is used by `start_focus_sequence`, which replaces that method's
  piecemeal resets, by the Clear buttons, and by a queued clear.
- **`_queue_clear(reason)`** (new): sets `_clear_pending` and logs that the
  images and measurements will be cleared when the next image arrives.
  `move_to_target` and `apply_pointing_offset` call it once their checks
  pass and the worker is about to start (Q6).
- **`_on_single_exposure_finished(result)`** (rewritten):
  1. Start a new dataset if a clear is pending, there's no dataset, the
     dataset is an `ArchiveFocusSequence` (Q5), or the binnings don't match
     (Q1). Log which reason applies, then `clear_data(...)` and build a
     `ManualFocusSequence` with a new `StarSelection`.
  2. `result = focus_sequence.add_result(result)`, then
     `_selection.append(result)`.
  3. `image_panel.add_result(result, show=True)` (Q3), then
     `_show_selection()`.
  4. `_refit(quiet=True)`, which never touches the focus field (Q2).
  5. Re-fix the curve's limits from `_selection.plot_limits()`, so a single
     outside the old focus range is visible. Today the limits are fixed when
     a sequence ends.
  6. Log the exposure, as now.
- **`_refit`**: no longer calls `show_best_focus`; only
  `_on_focus_sequence_finished` does (Q2). Add a `quiet` mode so that too
  few points logs at info rather than warning.
- **`_on_step_complete`, `_show_selection`, `_displayed_selection`,
  `reanalyze`, `_on_star_added`, `_on_star_removed`**: simplified to the one
  dataset. In the step log, a dataset with no `expected_steps`, or with
  singles added, reads "Step n" or "Step n/len(exposures)", not "Step 7/5".
- **`_update_single_fwhm()`** (new): the displayed exposure's
  `_selection.mean_fwhm(index)`, in pixels and arcsec, or dashes when
  nothing is displayed or the exposure wasn't measured. It runs:
  - from `_show_selection` (adding or removing stars, reanalysis);
  - on the image panel's new `displayedResultChanged` signal (drop-down,
    new image, reset).
- **Connect `control_panel.clearRequested`** to a `clear()` action: refuse
  while busy, then `clear_data('Clear pressed')`.

### `gui/views/image_panel.py`

- **`add_result(result, show=False)`:** with `show=True` the result is
  displayed whatever is shown now (singles, Q3). Without it, the current
  tracking rule applies (sequence steps).
- **New signal `displayedResultChanged(object)`:** emitted with the shown
  `StepResult`, or None, from `show_result`, `_show_result_preserving_view`
  and `reset`.

### `gui/views/focus_control_panel.py`

- **New signal `clearRequested`**, and four buttons: `single_clear_button`,
  `grid_clear_button`, `auto_clear_button`, `replay_clear_button`.
- **Layouts:**
  - Single: `_button_row(acquire, clear)`, then `_button_row(mark)`;
  - Grid and Auto: `_button_row(acquire, clear)`, then
    `_button_row(interrupt)` across the full width.
    `_build_acquire_interrupt_row` becomes `_build_acquire_clear_rows`;
  - Replay: `_button_row(load, clear)`.
- **Enabling:** the Clear buttons are enabled when nothing is running (a
  `_clear_buttons` list in `set_running`). Interrupt keeps its own
  enabling.
- **`set_single_fwhm`:** the docstring says it describes the displayed
  exposure; `(None, None)` shows the dashes.
- **Help tab:** describe Clear, queued clears, and singles joining the
  dataset.

### Unchanged

- `FocusWorker`, `focus_curve_panel.py` (`fix_limits` and `reset` suffice),
  `selection.py`, and the slew and offset workers.

## 5. Use cases checked against the rules

| Case | Behavior under this plan |
|---|---|
| A Grid finishes, then "Acquire" at the best focus | The single joins the Grid dataset: it's shown, plotted, and refit. The point near the vertex improves the fit, and the focus field keeps the sequence's value. |
| Manual sequence: singles at 330, 340, 350, ... | The first single starts a `ManualFocusSequence`. From the third measured point there's a fit, and each new single refits. The focus field stays at what you type. |
| Singles, then Grid or Auto | Starting the sequence clears the singles (rule 1). Worth knowing: they're not carried into the sequence. |
| Move to Target, then a single | The old data stays visible, and 'm', 'a', 'd' still work on it, until the single arrives. Then it's cleared and the single starts a new dataset. |
| Pointing star: single, 'p', "Offset by ...", single | Applying the offset clears the pending offset (as now) and queues a clear. The next single starts a new dataset, centered (you hope). "Mark centered" queues nothing. |
| A Move to Target or offset that fails | The clear is still queued (Q6). |
| Offset from the observer GUI | No clear is queued (Q7). The next single joins the old dataset; press Clear if that's wrong. |
| A single at a different binning (e.g. 1×1 after a 2×2 Grid) | A new dataset is started, and the Log says why (Q1). |
| A single after a Replay | A new dataset is started (Q5). |
| A single that couldn't be measured | It's listed and shown, left out of the fit, and the FWHM readout shows dashes. It doesn't end the dataset. |
| Two singles at the same focus | Both are kept and both points are fit. |
| 'm' on a dataset that includes singles | The reanalysis remeasures every exposure, singles included, because they're in the dataset's lists. |
| Browsing an earlier step while a sequence runs | You aren't pulled to each new step (as now). A single is always shown (Q3). |
| Clear pressed | Images, measurements, curve, fit, pending offset, and the FWHM readout are cleared. The marked source and the focus field are kept. Clear is disabled while anything runs. |
| A clear queued, then Clear or Load pressed | It clears at once, and the queued flag is reset. |
| The binning changes mid-sequence (another GUI) | Not covered here: as today, the sequence's fit would mix binnings. See section 8. |

## 6. Implementation order

1. **Model:** `FocusSequence.add_result` and `ManualFocusSequence`, with
   unit tests.
2. **One dataset in the Controller:** remove the standalone sequence and the
   second selection; singles join the dataset; `_refit` no longer sets the
   focus field; curve limits are re-fixed after a single; the step log is
   updated.
3. **Clearing:** `clear_data`, `_queue_clear`, the binning and Replay checks,
   and the queued clear on Move to Target and "Offset by ...".
4. **Views:** `add_result(show=...)`, `displayedResultChanged`, the Single
   FWHM for the displayed image, and the Clear buttons and new layouts.
5. **Docs** (section 7).

Each step ends with the full test suite passing.

## 7. Tests and documentation

**Tests** (each assert with a message):

- **`test_focus_sequence.py`:**
  - `add_result` appends to every list, re-indexes, and recomputes
    `is_outlier`;
  - `ManualFocusSequence` never continues;
  - `reanalyze` covers added results.
- **`gui/test_controller.py`:**
  - a single joins a finished sequence: plotted, refit, focus field
    unchanged;
  - singles alone build a manual dataset that fits from the third point;
  - a queued clear after Move to Target and after an offset, including a
    failed one, takes effect only when the next single arrives;
  - a binning mismatch and a Replay dataset each start a new dataset;
  - Clear resets the images, curve, pending offset and FWHM readout, but not
    the marked source;
  - Clear is refused while busy;
  - the FWHM readout follows the displayed exposure and the selected stars;
  - a single is shown even while an earlier image is displayed.

  Existing tests that rely on `_standalone_focus_sequence`,
  `_single_selection`, or `show_best_focus` after a refit will be rewritten.
- **`gui/test_focus_control_panel.py`:**
  - the button inventory and layouts: Clear on four tabs, Interrupt across
    the full width below Grid's and Auto's buttons;
  - `clearRequested` is emitted;
  - enabling while running.
- **`gui/test_image_panel.py`:** `add_result(show=True)` and
  `displayedResultChanged`.
- **`gui/test_live_workflow_smoke.py`:** updated for the new buttons.

**Documentation:**

- **`claude/GUI_REFERENCE.md`:** the architecture rows for the Controller,
  image panel, and control panel; the data-flow notes; and a version-history
  entry.
- **The Help tab text.**
- **`docs/html/focusGUI.html`:** I draft the changes to the Single, Grid,
  Auto, and Replay sections, plus a description of clearing (decided
  2026-12-08), and you edit the text afterward. The draft is written in
  step 5, once the behavior is implemented, so the page never describes
  behavior that doesn't exist yet.

## 8. Out of scope and follow-ups

- **Clearing on moves made outside this GUI** (Q7). That needs a POCOCMD
  study at the telescope.
- **Binning changes within a sequence.** These could get the same
  new-dataset rule, or an arcsec fit, later.
- **Carrying singles into a new sequence** instead of clearing them.
- **A best-focus readout on the Single tab** (the alternative to Q2). Easy
  to add later, if the Log proves to be too out of the way.
