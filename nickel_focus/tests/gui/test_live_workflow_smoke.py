"""
End-to-end fake-hardware smoke test for the full live-mode feature set.

Unlike `test_controller.py`, which tests each live-mode action in
isolation, this drives one `Controller` through the full feature set
against `fake_hardware`, in the order an observer would actually use it:
take a single exposure to confirm the field (it starts a dataset of its
own) and mark a star on it (the 'm' key), start a real sequence that
measures that marked star (clearing the single exposure), move to its best
focus via the Single tab's auto-populated default (the exposure joins the
sequence), mark a *different* source (reanalyzing every exposure, the
single one included), take one more single exposure at a focus value
typed in, which a refit mustn't overwrite, and finally clear it all by
starting a fresh Automated sequence. If any of these actions don't compose
correctly with each other -- as opposed to each working fine alone -- this
is what would catch it.
"""
import pytest

from nickel_focus import focus
from nickel_focus.gui.qt import QtCore
from nickel_focus.gui.views.main_window import MainWindow
from nickel_focus.gui.controller import Controller
from nickel_focus.tests.gui.keyboard import type_and_enter


def _wait_for_focus_worker(controller, timeout_ms=5000):
    worker = controller.focus_worker
    if worker is None:
        return
    loop = QtCore.QEventLoop()
    worker.finished.connect(loop.quit)
    QtCore.QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()


def test_full_live_workflow(qapp, fake_hardware):
    window = MainWindow()
    controller = Controller(window)
    panel = window.control_panel

    # 1. Confirm the field with a single exposure from the Single tab --
    #    with nothing loaded, it starts a dataset of its own.
    panel.tabs.setCurrentWidget(panel.single_tab)
    panel.single_focus_spin.setValue(340)
    panel.single_acquire_button.click()
    _wait_for_focus_worker(controller)

    assert isinstance(controller.focus_sequence, focus.ManualFocusSequence), \
        'the single exposure should start a dataset of its own'
    assert len(window.image_panel._results) == 1, 'the single exposure should be displayed'
    assert len(window.curve_panel._results) == 1, 'the single exposure should be plotted'

    # 2. Mark a star on it (as if by the 'm' key): this reanalyzes the
    #    dataset, the single exposure, in place.
    controller._on_source_selected(50., 50.)
    _wait_for_focus_worker(controller)

    assert controller.method == (50., 50.), 'selecting a source should update the active method'
    assert len(window.image_panel._results) == 1, 'reanalysis should update in place, not duplicate'
    assert len(window.curve_panel._results) == 1, 'the reanalyzed point should stay plotted'

    # 3. Start a Grid sequence -- using the just-marked source as the
    #    active method -- which clears the single exposure.
    panel.tabs.setCurrentWidget(panel.grid_tab)
    panel.grid_start_spin.setValue(340)
    panel.grid_step_spin.setValue(5)
    panel.grid_nstep_spin.setValue(5)
    type_and_enter(panel.grid_exptime_spin, '5')
    panel.grid_acquire_button.click()
    _wait_for_focus_worker(controller)

    assert isinstance(controller.focus_sequence, focus.GridFocusSequence), \
        'setup: a Grid sequence should be loaded'
    assert controller.focus_sequence.method == (50., 50.), \
        'the sequence should have measured the marked source, not "brightest"'
    assert len(window.image_panel._results) == 5, \
        'one image per exposure, with the earlier single exposure cleared'
    assert len(window.curve_panel._results) == 5, 'one curve point per exposure'

    # 4. Move to best focus: the Single tab's focus value should now
    #    default to the fitted best focus. Acquiring it as-is is "move to
    #    best focus"; the exposure joins the sequence's data.
    panel.tabs.setCurrentWidget(panel.single_tab)
    best_focus = panel.single_focus_spin.value()
    assert best_focus == pytest.approx(fake_hardware['best_focus'], abs=5.), \
        'the Single tab should default to the fitted best focus'
    panel.single_acquire_button.click()
    _wait_for_focus_worker(controller)

    assert fake_hardware['sim'].focus == best_focus, \
        'the simulated focus should have been commanded to the (rounded) fitted best focus'
    assert isinstance(controller.focus_sequence, focus.GridFocusSequence), \
        'the single exposure should join the Grid sequence, not replace it'
    assert len(window.image_panel._results) == 6, 'the exposure should be displayed'
    assert len(window.curve_panel._results) == 6, 'the exposure should be plotted with the rest'
    assert f'{best_focus:.0f}' in panel.log_widget.toPlainText(), \
        'the result should be logged, and so shown on the Log tab'

    # 5. Mark a different source: every exposure is remeasured, the
    #    single one included.
    controller._on_source_selected(55., 55.)
    _wait_for_focus_worker(controller)

    assert controller.method == (55., 55.), 'selecting a source should update the active method'
    assert len(controller.focus_sequence.exposures) == 6, \
        "reanalysis updates in place, doesn't add"
    assert len(window.curve_panel._results) == 6, 'every exposure should have been remeasured'
    assert len(window.image_panel._results) == 6, 'no duplicates from reanalysis'

    # 6. Take one more single exposure at a focus value typed in: it joins
    #    the data and is refit, but the typed value is kept.  Then start a
    #    fresh Automated sequence, which clears it all.
    panel.single_focus_spin.setValue(370)
    panel.single_acquire_button.click()
    _wait_for_focus_worker(controller)
    assert len(controller.focus_sequence.exposures) == 7, \
        'setup: the single exposure should have joined the data'
    assert panel.single_focus_spin.value() == 370, \
        'a refit after a single exposure should not overwrite the focus value'

    panel.tabs.setCurrentWidget(panel.auto_tab)
    panel.auto_start_spin.setValue(340)
    panel.auto_step_spin.setValue(5)
    panel.auto_maxsteps_spin.setValue(12)
    panel.auto_acquire_button.click()
    _wait_for_focus_worker(controller)

    assert isinstance(controller.focus_sequence, focus.AutomatedFocusSequence), \
        'the new sequence should have replaced the old Grid sequence'
    assert len(window.image_panel._results) == len(controller.focus_sequence.exposures), \
        'only the new sequence\'s exposures should remain'
    assert panel.single_focus_spin.value() == pytest.approx(fake_hardware['best_focus'], abs=5), \
        'the adaptive search should converge near the known best focus'
