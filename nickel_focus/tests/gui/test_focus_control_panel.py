"""Tests for :mod:`gui.views.focus_control_panel`."""
import logging
from pathlib import Path

import pytest

from nickel_focus.gui.qt import QtCore, QtGui, QtWidgets
from nickel_focus.pkg.logger import LEVEL_COLORS, StreamFormatter, clear_text_color, color_text
from nickel_focus.gui.views.focus_control_panel import FocusControlPanel, LogView, RadioChoice
from nickel_focus.tests.gui.keyboard import press, type_and_enter, type_text


def test_tabs_exist_in_the_requested_order(qapp):
    panel = FocusControlPanel()
    titles = [panel.tabs.tabText(i) for i in range(panel.tabs.count())]
    assert titles == ['Slew', 'Single', 'Grid', 'Auto', 'Replay', 'Log', 'Help'], \
        'tabs should appear in the documented order, with Slew first'


def test_set_hardware_tabs_enabled_false_grays_out_and_switches_to_replay(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.grid_tab)

    panel.set_hardware_tabs_enabled(False)

    for tab in (panel.slew_tab, panel.single_tab, panel.grid_tab, panel.auto_tab):
        assert not panel.tabs.isTabEnabled(panel.tabs.indexOf(tab)), \
            f'{tab} should be disabled with no ktl connection'
    assert panel.tabs.isTabEnabled(panel.tabs.indexOf(panel.replay_tab)), \
        'Replay should stay enabled -- it never needs a ktl connection'
    assert panel.tabs.currentWidget() is panel.replay_tab, \
        'Replay should become the current tab once the others are disabled'


def test_set_hardware_tabs_enabled_true_leaves_every_tab_enabled(qapp):
    panel = FocusControlPanel()

    panel.set_hardware_tabs_enabled(True)

    for i in range(panel.tabs.count()):
        assert panel.tabs.isTabEnabled(i), f'tab {panel.tabs.tabText(i)!r} should be enabled'


def test_number_entry_boxes_have_no_increment_buttons(qapp):
    panel = FocusControlPanel()
    spin_boxes = (
        panel.single_focus_spin, panel.single_exptime_spin,
        panel.grid_start_spin, panel.grid_step_spin, panel.grid_nstep_spin,
        panel.grid_exptime_spin,
        panel.auto_start_spin, panel.auto_step_spin, panel.auto_maxsteps_spin,
        panel.auto_exptime_spin,
        panel.replay_obsnum_spin, panel.replay_obsnum_end_spin, panel.replay_start_spin,
        panel.replay_step_spin, panel.replay_nstep_spin,
    )
    for spin_box in spin_boxes:
        assert spin_box.buttonSymbols() == QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons, \
            f'{spin_box} should not show increment/decrement buttons'


def test_focus_value_entries_are_integers(qapp):
    # A focus value/step size is a whole-unit telescope position, even
    # though a best-fit focus can land on a fractional value (that gets
    # rounded before it's ever offered as the Single tab's default --
    # see the show_best_focus test below).
    panel = FocusControlPanel()
    integer_entries = (
        panel.single_focus_spin,
        panel.grid_start_spin, panel.grid_step_spin,
        panel.auto_start_spin, panel.auto_step_spin,
        panel.replay_start_spin, panel.replay_step_spin,
    )
    for spin_box in integer_entries:
        assert isinstance(spin_box, QtWidgets.QSpinBox), f'{spin_box} should be an integer entry'


def test_get_focus_sequence_type(qapp):
    panel = FocusControlPanel()

    panel.tabs.setCurrentWidget(panel.single_tab)
    assert panel.get_focus_sequence_type() is None, 'the Single tab should have no sequence type'
    panel.tabs.setCurrentWidget(panel.grid_tab)
    assert panel.get_focus_sequence_type() == 'grid', \
        "the Grid tab's sequence type should be 'grid'"
    panel.tabs.setCurrentWidget(panel.auto_tab)
    assert panel.get_focus_sequence_type() == 'automated', \
        "the Auto tab's sequence type should be 'automated'"
    panel.tabs.setCurrentWidget(panel.replay_tab)
    assert panel.get_focus_sequence_type() == 'archive', \
        "the Replay tab's sequence type should be 'archive'"
    panel.tabs.setCurrentWidget(panel.log_tab)
    assert panel.get_focus_sequence_type() is None, 'the Log tab should have no sequence type'
    panel.tabs.setCurrentWidget(panel.help_tab)
    assert panel.get_focus_sequence_type() is None, 'the Help tab should have no sequence type'


def test_get_focus_sequence_config_for_grid(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.grid_tab)
    panel.grid_start_spin.setValue(300)
    panel.grid_step_spin.setValue(2)
    panel.grid_nstep_spin.setValue(7)

    assert panel.get_focus_sequence_config() == {'start': 300, 'step': 2, 'nstep': 7}, \
        "the Grid tab's configuration should match its fields"


def test_get_focus_sequence_config_for_auto(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.auto_tab)
    panel.auto_start_spin.setValue(310)
    panel.auto_step_spin.setValue(3)
    panel.auto_maxsteps_spin.setValue(9)

    assert panel.get_focus_sequence_config() == {'start': 310, 'step': 3, 'maxsteps': 9}, \
        "the Auto tab's configuration should match its fields"


def test_get_focus_sequence_config_for_replay(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.replay_tab)
    panel.replay_datadir_edit.setText('/tmp/some/dir')
    panel.replay_prefix_edit.setText('x')
    panel.replay_suffix_edit.setText('.fit')
    panel.replay_obsnum_spin.setValue(1234)
    panel.replay_obsnum_end_spin.setValue(1240)
    panel.replay_start_spin.setValue(300)
    panel.replay_step_spin.setValue(2)
    panel.replay_nstep_spin.setValue(7)

    expected = {
        'datadir': Path('/tmp/some/dir'),
        'prefix': 'x',
        'suffix': '.fit',
        'focus_source': 'object',
        'obsnum': 1234,
        'obsnum_end': 1240,
        'start': 300,
        'step': 2,
        'nstep': 7,
    }
    assert panel.get_focus_sequence_config() == expected, \
        "the Replay tab's configuration should match its fields, reading focus from OBJECT"
    panel.replay_focus_source_choice.set_current(panel.REPLAY_FOCUS_ENTRY)
    assert panel.get_focus_sequence_config() == {**expected, 'focus_source': 'entry'}, \
        'choosing "Entry" should be reported as the focus source'


def _replay_enabled(panel):
    return {
        'obsnum': panel.replay_obsnum_spin.isEnabled(),
        'end': panel.replay_obsnum_end_spin.isEnabled(),
        'start': panel.replay_start_spin.isEnabled(),
        'step': panel.replay_step_spin.isEnabled(),
        'nstep': panel.replay_nstep_spin.isEnabled(),
    }


def test_replay_focus_source_defaults_to_object_name(qapp):
    panel = FocusControlPanel()

    assert panel.replay_focus_source_choice.options() == ['File OBJECT', 'Entry'], \
        'the focus source should offer "File OBJECT" and "Entry", in that order'
    assert panel.replay_focus_source_choice.current() == 'File OBJECT', \
        '"File OBJECT" should be chosen by default'
    assert _replay_enabled(panel) == {
        'obsnum': True, 'end': True, 'start': False, 'step': False, 'nstep': False,
    }, 'with "File OBJECT", both Obsnums apply and the focus grid is grayed out'


def test_replay_entry_enables_the_focus_grid(qapp):
    panel = FocusControlPanel()

    panel.replay_focus_source_choice.button('Entry').click()

    assert _replay_enabled(panel) == {
        'obsnum': True, 'end': False, 'start': True, 'step': True, 'nstep': True,
    }, 'with "Entry", the focus grid and only the starting Obsnum apply'
    panel.replay_focus_source_choice.button('File OBJECT').click()
    assert _replay_enabled(panel)['end'] and not _replay_enabled(panel)['start'], \
        'choosing "File OBJECT" again should restore its fields'


def test_replay_fields_are_disabled_while_running_and_restored_after(qapp):
    panel = FocusControlPanel()

    panel.set_running(True)
    assert not any(_replay_enabled(panel).values()), \
        'every Replay field should be disabled while running'
    assert not panel.replay_focus_source_choice.isEnabled(), \
        'the focus source should be disabled while running'
    panel.set_running(False)
    assert _replay_enabled(panel) == {
        'obsnum': True, 'end': True, 'start': False, 'step': False, 'nstep': False,
    }, 'after running, only the fields for the focus source should be enabled again'


def test_replay_obsnums_sit_between_the_focus_source_and_the_grid(qapp):
    panel = FocusControlPanel()
    form = panel.replay_start_spin.parentWidget().layout()

    rows = {
        name: form.getWidgetPosition(widget)[0]
        for name, widget in (('source', panel.replay_focus_source_choice),
                             ('start', panel.replay_start_spin))
    }
    obsnum_row = next(
        row for row in range(form.rowCount())
        if form.itemAt(row, QtWidgets.QFormLayout.ItemRole.FieldRole) is not None
        and form.itemAt(row, QtWidgets.QFormLayout.ItemRole.FieldRole).layout() is not None
        and form.itemAt(row, QtWidgets.QFormLayout.ItemRole.FieldRole).layout().indexOf(
            panel.replay_obsnum_spin) >= 0
    )
    assert rows['source'] == 0, '"Get focus from:" should be the first row'
    assert form.labelForField(panel.replay_focus_source_choice).text() == 'Get focus from:', \
        'the focus source should be labeled "Get focus from:"'
    assert obsnum_row == 1, 'the Obsnums should be just below the focus source'
    assert rows['start'] == 2, 'the focus grid should follow the Obsnums'
    assert panel.replay_obsnum_end_label.text() == 'End:', 'the ending Obsnum should be labeled'


def test_get_focus_sequence_config_is_empty_outside_grid_auto_replay(qapp):
    panel = FocusControlPanel()
    for tab in (panel.single_tab, panel.log_tab, panel.help_tab):
        panel.tabs.setCurrentWidget(tab)
        assert panel.get_focus_sequence_config() == {}, \
            'only Grid/Auto/Replay should have a sequence configuration'


def test_get_exposure_config_for_single_grid_auto(qapp):
    panel = FocusControlPanel()

    panel.tabs.setCurrentWidget(panel.single_tab)
    type_and_enter(panel.single_exptime_spin, '1.5')
    panel.single_speed_choice.button('Fast').click()
    panel.single_binning_choice.button('2,2').click()
    assert panel.get_exposure_config() == {'exptime': 1.5, 'speed': 'Fast', 'binning': '2,2'}, \
        "the Single tab's exposure configuration should match its fields"

    panel.tabs.setCurrentWidget(panel.grid_tab)
    type_and_enter(panel.grid_exptime_spin, '2.5')
    panel.grid_speed_choice.button('Slow').click()
    panel.grid_binning_choice.button('1,1').click()
    assert panel.get_exposure_config() == {'exptime': 2.5, 'speed': 'Slow', 'binning': '1,1'}, \
        "the Grid tab's exposure configuration should match its fields"

    panel.tabs.setCurrentWidget(panel.auto_tab)
    type_and_enter(panel.auto_exptime_spin, '3.5')
    panel.auto_speed_choice.button('Fast').click()
    panel.auto_binning_choice.button('4,4').click()
    assert panel.get_exposure_config() == {'exptime': 3.5, 'speed': 'Fast', 'binning': '4,4'}, \
        "the Auto tab's exposure configuration should match its fields"


def test_get_exposure_config_is_empty_for_replay_log_help(qapp):
    panel = FocusControlPanel()
    for tab in (panel.replay_tab, panel.log_tab, panel.help_tab):
        panel.tabs.setCurrentWidget(tab)
        assert panel.get_exposure_config() == {}, \
            'only Single/Grid/Auto should have an exposure configuration'


def test_each_tab_has_the_requested_buttons(qapp):
    panel = FocusControlPanel()

    def button_texts(tab):
        return sorted(b.text() for b in tab.findChildren(QtWidgets.QPushButton))

    assert button_texts(panel.slew_tab) == sorted([
        'Browse…', 'Move to Target', 'Get Finding Chart', 'Offset by —', 'Object', 'Pointing *',
        'Focusing *',
    ]), ('the Slew tab should have its file-browse, move, finding-chart, offset, and three '
         'find-nearest buttons')
    assert button_texts(panel.single_tab) == [
        'Acquire', 'Clear', 'Mark centered', 'Use current focus'
    ], 'the Single tab should have Acquire, Clear, Mark centered, and Use current focus'
    assert button_texts(panel.grid_tab) == ['Acquire', 'Clear', 'Interrupt'], \
        'the Grid tab should have Acquire, Clear, and Interrupt'
    assert button_texts(panel.auto_tab) == ['Acquire', 'Clear', 'Interrupt'], \
        'the Auto tab should have Acquire, Clear, and Interrupt'
    # Replay also has its pre-existing "Browse…" button, unrelated to
    # the acquisition action.
    assert button_texts(panel.replay_tab) == ['Browse…', 'Clear', 'Load'], \
        'the Replay tab should have Browse, Load, and Clear'
    assert button_texts(panel.log_tab) == [], 'the Log tab should have no buttons'
    assert button_texts(panel.help_tab) == [], 'the Help tab should have no buttons'


def _rect(widget, tab):
    """``widget``'s geometry in ``tab``'s coordinates."""
    return QtCore.QRect(widget.mapTo(tab, QtCore.QPoint(0, 0)), widget.size())


@pytest.mark.parametrize('tab, left, right, below', [
    ('single_tab', 'single_acquire_button', 'single_clear_button', 'single_mark_button'),
    ('grid_tab', 'grid_acquire_button', 'grid_clear_button', 'grid_interrupt_button'),
    ('auto_tab', 'auto_acquire_button', 'auto_clear_button', 'auto_interrupt_button'),
    ('replay_tab', 'replay_load_button', 'replay_clear_button', None),
])
def test_clear_sits_beside_the_action_button(qapp, tab, left, right, below):
    panel = FocusControlPanel()
    panel.resize(800, 300)
    panel.show()
    panel.tabs.setCurrentWidget(getattr(panel, tab))
    qapp.processEvents()
    page = getattr(panel, tab)
    left_rect, right_rect = _rect(getattr(panel, left), page), _rect(getattr(panel, right), page)

    assert left_rect.center().y() == right_rect.center().y(), \
        'Clear should be on the same row as the action button'
    assert left_rect.right() < right_rect.left(), 'Clear should be to the right of the action'
    if below is not None:
        below_rect = _rect(getattr(panel, below), page)
        assert below_rect.top() > left_rect.bottom(), \
            'the full-width button should sit below the Acquire/Clear row'
        assert below_rect.left() <= left_rect.left() and below_rect.right() >= right_rect.right(), \
            'the button below should span the width of both buttons above it'
    panel.close()


def test_every_clear_button_emits_clear_requested(qapp):
    panel = FocusControlPanel()
    clears = []
    panel.clearRequested.connect(lambda: clears.append(True))

    for button in (panel.single_clear_button, panel.grid_clear_button, panel.auto_clear_button,
                   panel.replay_clear_button):
        button.click()

    assert clears == [True] * 4, 'each Clear button should emit clearRequested once'


def test_clear_buttons_are_disabled_while_running(qapp):
    panel = FocusControlPanel()
    buttons = (panel.single_clear_button, panel.grid_clear_button, panel.auto_clear_button,
               panel.replay_clear_button)

    panel.set_running(True)
    assert not any(b.isEnabled() for b in buttons), 'Clear should be disabled while running'
    panel.set_running(False)
    assert all(b.isEnabled() for b in buttons), 'Clear should be enabled once nothing runs'


def test_single_tab_acquire_emits_take_single_exposure_requested(qapp):
    panel = FocusControlPanel()
    panel.single_focus_spin.setValue(356)
    singles = []
    panel.takeSingleExposureRequested.connect(singles.append)

    panel.single_acquire_button.click()

    assert singles == [356], 'Acquire should emit the configured focus value'


def test_grid_tab_acquire_and_interrupt_signals(qapp):
    panel = FocusControlPanel()
    starts, stops = [], []
    panel.startRequested.connect(lambda: starts.append(True))
    panel.stopRequested.connect(lambda: stops.append(True))

    panel.grid_acquire_button.click()
    assert starts == [True], 'Acquire should emit startRequested'

    # Interrupt starts disabled (nothing is running yet); a disabled
    # button doesn't emit clicked() at all, so put the panel in a
    # running state first, matching how the Controller will actually
    # use it.
    panel.set_running(True)
    panel.grid_interrupt_button.click()
    assert stops == [True], 'Interrupt should emit stopRequested'


def test_auto_tab_acquire_and_interrupt_signals(qapp):
    panel = FocusControlPanel()
    starts, stops = [], []
    panel.startRequested.connect(lambda: starts.append(True))
    panel.stopRequested.connect(lambda: stops.append(True))

    panel.auto_acquire_button.click()
    assert starts == [True], 'Acquire should emit startRequested'

    panel.set_running(True)
    panel.auto_interrupt_button.click()
    assert stops == [True], 'Interrupt should emit stopRequested'


def test_replay_tab_load_emits_start_requested(qapp):
    panel = FocusControlPanel()
    starts = []
    panel.startRequested.connect(lambda: starts.append(True))

    panel.replay_load_button.click()

    assert starts == [True], 'Load should emit startRequested'


def test_slew_move_button_emits_move_to_target_requested(qapp):
    panel = FocusControlPanel()
    panel.slew_target_ra_edit.setText('05:30:00')
    panel.slew_target_dec_edit.setText('+20:15:00')
    moves = []
    panel.moveToTargetRequested.connect(lambda ra, dec: moves.append((ra, dec)))

    panel.slew_move_button.click()

    assert moves == [('05:30:00', '+20:15:00')], \
        'Move to Target should emit the current target RA/Dec field text'


def test_slew_find_object_button_emits_file_and_search_text(qapp):
    panel = FocusControlPanel()
    panel.slew_file_edit.setText('/some/stars.txt')
    panel.slew_search_edit.setText('Pointing')
    requests = []
    panel.findNearestObjectRequested.connect(lambda file, search: requests.append((file, search)))

    panel.slew_find_object_button.click()

    assert requests == [('/some/stars.txt', 'Pointing')], \
        'Find nearest object should emit the current file/search field text'


def test_slew_find_pointing_and_focus_buttons_emit_their_signals(qapp):
    panel = FocusControlPanel()
    pointing_requests, focus_requests = [], []
    panel.findNearestPointingRequested.connect(lambda: pointing_requests.append(True))
    panel.findNearestFocusRequested.connect(lambda: focus_requests.append(True))

    panel.slew_find_pointing_button.click()
    panel.slew_find_focus_button.click()

    assert pointing_requests == [True], 'Find nearest pointing star should emit its own signal'
    assert focus_requests == [True], 'Find nearest focus star should emit its own signal'


def test_set_running_locks_config_widgets_and_acquire_buttons(qapp):
    panel = FocusControlPanel()

    panel.set_running(True)
    assert not panel.grid_start_spin.isEnabled(), 'config fields should be locked while running'
    assert not panel.slew_target_ra_edit.isEnabled(), \
        'the Slew tab target field should be locked while running'
    for button in (panel.single_acquire_button, panel.grid_acquire_button,
                   panel.auto_acquire_button, panel.replay_load_button,
                   panel.slew_move_button, panel.slew_find_object_button,
                   panel.slew_find_pointing_button, panel.slew_find_focus_button):
        assert not button.isEnabled(), f'{button.text()} should be disabled while running'
    for button in (panel.grid_interrupt_button, panel.auto_interrupt_button):
        assert button.isEnabled(), f'{button.text()} should be enabled while running'

    panel.set_running(False)
    assert panel.grid_start_spin.isEnabled(), 'config fields should unlock once stopped'
    assert panel.slew_target_ra_edit.isEnabled(), \
        'the Slew tab target field should unlock once stopped'
    for button in (panel.single_acquire_button, panel.grid_acquire_button,
                   panel.auto_acquire_button, panel.replay_load_button,
                   panel.slew_move_button, panel.slew_find_object_button,
                   panel.slew_find_pointing_button, panel.slew_find_focus_button):
        assert button.isEnabled(), f'{button.text()} should be re-enabled once stopped'
    for button in (panel.grid_interrupt_button, panel.auto_interrupt_button):
        assert not button.isEnabled(), f'{button.text()} should be disabled once stopped'


def test_tab_bar_stays_enabled_while_running(qapp):
    # The Log tab must stay reachable while a sequence runs.
    panel = FocusControlPanel()
    panel.set_running(True)
    assert panel.tabs.isEnabled(), 'the tab bar itself should never be disabled'


def test_set_stopping_disables_interrupt_buttons(qapp):
    panel = FocusControlPanel()
    panel.set_running(True)

    panel.set_stopping()

    assert not panel.grid_interrupt_button.isEnabled(), 'Interrupt should disable itself once clicked'
    assert not panel.auto_interrupt_button.isEnabled(), 'Interrupt should disable itself once clicked'


def test_show_best_focus_sets_the_single_tab_default(qapp):
    panel = FocusControlPanel()

    panel.show_best_focus(356.6)

    assert panel.single_focus_spin.value() == 357, \
        'the Single tab default should be the best focus, rounded to the nearest integer'


# -- the Log tab ----------------------------------------------------------------

def test_log_tab_holds_only_the_log(qapp):
    panel = FocusControlPanel()

    labels = panel.log_tab.widget().findChildren(QtWidgets.QLabel)

    assert labels == [], 'the Log tab should show only the log stream, no status or step lines'
    assert isinstance(panel.log_widget, LogView), 'the Log tab should be a LogView'


def _char_format_at(view, position):
    cursor = QtGui.QTextCursor(view.document())
    cursor.setPosition(position + 1)  # the format of the character before the cursor
    return cursor.charFormat()


def test_log_view_renders_console_colors(qapp):
    view = LogView()
    text = color_text('[WARNING]', LEVEL_COLORS['warning'], bold=True, nchar=10) + ' - careful'

    view.append_text(text)

    assert view.toPlainText() == ' [WARNING] - careful', \
        'the color codes should be rendered, not shown'
    level_format = _char_format_at(view, 2)
    message_format = _char_format_at(view, len(' [WARNING] - c'))
    assert level_format.foreground().color() == QtGui.QColor(*LEVEL_COLORS['warning']), \
        'the level tag should be shown in its console color'
    assert level_format.fontWeight() == QtGui.QFont.Weight.Bold, \
        'the level tag should be bold, as in the console'
    assert message_format.fontWeight() != QtGui.QFont.Weight.Bold, \
        'the color reset should return the message to plain text'


def test_log_view_matches_the_console_formatter(qapp):
    view = LogView()
    record = logging.LogRecord('nickel_focus', logging.INFO, __file__, 1, 'hello', (), None)

    view.append_text(StreamFormatter().format(record))

    assert view.toPlainText() == clear_text_color(StreamFormatter().format(record)), \
        'the Log tab should show exactly the console text, without the escape codes'


def test_log_view_appends_in_order(qapp):
    view = LogView()

    view.append_text('first')
    view.append_text('second\ntraceback line')

    assert view.toPlainText().splitlines() == ['first', 'second', 'traceback line'], \
        'records should be appended in order, one line each (or more, for multi-line text)'


def test_log_view_keeps_the_log_and_5000_lines(qapp):
    view = LogView()

    assert QtGui.QFontInfo(view.font()).fixedPitch(), 'the log should use a fixed-width font'
    assert view.maximumBlockCount() == 5000, 'the log should keep the most recent 5000 lines'


@pytest.mark.parametrize('width', [450, 600, 900])
def test_log_view_font_fits_about_80_columns(qapp, width):
    view = LogView()
    view.resize(width, 300)
    view.show()
    qapp.processEvents()

    # Font widths come in discrete steps, so the fit is approximate.
    assert 74 <= view.columns() <= 86, \
        f'at {width} px the font should fit about 80 columns, not {view.columns()}'
    view.close()


def test_log_view_font_size_is_bounded(qapp):
    view = LogView()
    view.resize(100, 300)
    view.show()
    qapp.processEvents()

    assert view.font().pointSizeF() == view.MIN_POINT_SIZE, \
        'a very narrow view should use the smallest font, not an unreadable one'
    view.close()


def test_browse_button_updates_datadir(qapp, monkeypatch):
    panel = FocusControlPanel()

    monkeypatch.setattr(QtWidgets.QFileDialog, 'getExistingDirectory',
                         lambda *a, **k: '/some/chosen/dir')
    panel._on_browse_clicked()
    assert panel.replay_datadir_edit.text() == '/some/chosen/dir', \
        'Browse should put the chosen directory in the data-directory field'

    # Canceling the dialog (empty string) should leave the field alone.
    monkeypatch.setattr(QtWidgets.QFileDialog, 'getExistingDirectory', lambda *a, **k: '')
    panel._on_browse_clicked()
    assert panel.replay_datadir_edit.text() == '/some/chosen/dir', 'canceling should not clear the field'


def test_slew_browse_button_updates_file_edit(qapp, monkeypatch):
    panel = FocusControlPanel()

    monkeypatch.setattr(QtWidgets.QFileDialog, 'getOpenFileName',
                         lambda *a, **k: ('/some/stars.txt', ''))
    panel._on_slew_browse_clicked()
    assert panel.slew_file_edit.text() == '/some/stars.txt', \
        'Browse should put the chosen file in the starlist field'

    # Canceling the dialog (empty string) should leave the field alone.
    monkeypatch.setattr(QtWidgets.QFileDialog, 'getOpenFileName', lambda *a, **k: ('', ''))
    panel._on_slew_browse_clicked()
    assert panel.slew_file_edit.text() == '/some/stars.txt', 'canceling should not clear the field'


def test_set_current_position_updates_labels(qapp):
    panel = FocusControlPanel()

    panel.set_current_position('05:30:00.00', '+20:15:00.00')

    assert panel.slew_current_ra_label.text() == '05:30:00.00', \
        'the current-RA label should show exactly what was passed in'
    assert panel.slew_current_dec_label.text() == '+20:15:00.00', \
        'the current-Dec label should show exactly what was passed in'


def test_show_nearest_target_populates_target_fields(qapp):
    panel = FocusControlPanel()

    panel.show_nearest_target('00:30:07.29', '+29:45:06.20', 'Pointing00')

    assert panel.slew_target_name_edit.text() == 'Pointing00', \
        'the target name field should be populated with the found target'
    assert panel.get_target_coordinates() == ('00:30:07.29', '+29:45:06.20'), \
        'the target RA/Dec fields should be populated with the found target'
    assert panel.get_target_name() == 'Pointing00', "the found target's name should be reported"


def test_target_name_can_be_edited(qapp):
    panel = FocusControlPanel()
    panel.show_nearest_target('00:30:07.29', '+29:45:06.20', 'Pointing00')

    type_and_enter(panel.slew_target_name_edit, 'My star')

    assert panel.get_target_name() == 'My star', 'the user should be able to edit the name'


def test_target_name_is_cleared_for_accepted_coordinates(qapp):
    panel = FocusControlPanel()
    assert panel.get_target_name() is None, 'with no target found, there is no name'

    panel.show_nearest_target('00:30:07.29', '+29:45:06.20', 'Pointing00')
    type_text(panel.slew_target_dec_edit, '+30:00:00')
    assert panel.get_target_name() == 'Pointing00', \
        'typing coordinates, before accepting them, should keep the name'
    press(panel.slew_target_dec_edit, QtCore.Qt.Key.Key_Escape)
    assert panel.get_target_name() == 'Pointing00', 'undoing the edit should keep the name'

    type_and_enter(panel.slew_target_dec_edit, '+30:00:00')
    assert panel.get_target_name() is None, \
        'accepting typed coordinates should clear the name: the target is no longer the one named'


def test_finding_a_target_again_restores_a_name(qapp):
    panel = FocusControlPanel()
    type_text(panel.slew_target_ra_edit, '01:00:00')

    panel.show_nearest_target('00:30:07.29', '+29:45:06.20', 'Focusing00')

    assert panel.get_target_name() == 'Focusing00', 'a newly found target should be named'


def test_target_section_is_labeled_target(qapp):
    panel = FocusControlPanel()

    texts = [label.text() for label in panel.slew_tab.widget().findChildren(QtWidgets.QLabel)]

    assert 'Target' in texts and 'Target coordinates' not in texts, \
        "the target section should be headed 'Target'"
    assert 'Name:' in texts, 'the target should have a Name field'


def test_preferred_height_excluding_help_ignores_the_tallest_page(qapp):
    panel = FocusControlPanel()

    height = panel.preferred_height_excluding_help()

    tab_bar_height = panel.tabs.tabBar().sizeHint().height()
    assert height < panel.help_tab.widget().minimumSizeHint().height() + tab_bar_height, \
        'excluding Help should give a smaller preferred height than including it would'
    other_tabs = (panel.slew_tab, panel.single_tab, panel.grid_tab, panel.auto_tab,
                  panel.replay_tab, panel.log_tab)
    for tab in other_tabs:
        assert height >= tab.widget().minimumSizeHint().height(), \
            'the preferred height should be tall enough for every tab except Help'


def test_help_tab_has_reminder_text(qapp):
    panel = FocusControlPanel()
    labels = panel.help_tab.findChildren(QtWidgets.QLabel)
    assert labels, 'the Help tab should contain some descriptive text'
    text = ' '.join(label.text() for label in labels)
    for keyword in ('Slew', 'Single', 'Grid', 'Auto', 'Replay', 'Log'):
        assert keyword in text, f'Help text should mention {keyword}'


def test_set_exposure_config_sets_every_exposure_tab(qapp):
    panel = FocusControlPanel()

    unmatched = panel.set_exposure_config({'exptime': 12.5, 'speed': 'Fast', 'binning': '1,1'})

    assert unmatched == [], 'every setting should match a GUI option'
    for tab in (panel.single_tab, panel.grid_tab, panel.auto_tab):
        panel.tabs.setCurrentWidget(tab)
        assert panel.get_exposure_config() == {
            'exptime': 12.5, 'speed': 'Fast', 'binning': '1,1'}, \
            'every exposure tab should show the given settings'


def test_set_exposure_config_adds_unknown_options(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.single_tab)
    before = panel.get_exposure_config()

    added = panel.set_exposure_config({'exptime': 7.0, 'binning': '3,3'})

    assert added == ['binning'], 'the unknown binning should be reported as added'
    after = panel.get_exposure_config()
    assert after['exptime'] == 7.0, 'the exposure time should be applied'
    assert after['binning'] == '3,3', 'an unknown binning should be added and shown'
    assert after['speed'] == before['speed'], 'a missing key should leave the field alone'
    for choice in (panel.single_binning_choice, panel.grid_binning_choice,
                   panel.auto_binning_choice):
        assert choice.options() == ['1,1', '2,2', '4,4', '3,3'], \
            'the new option should be added as a button on every exposure tab'


# -- exposure-time entry and exposure-setting edits ---------------------------

def _pending(spin):
    return spin.is_pending() and spin.styleSheet() == spin.PENDING_STYLE


def test_exposure_time_edit_is_pending_until_enter(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.single_tab)
    spin = panel.single_exptime_spin
    edits = []
    panel.exposureSettingEdited.connect(lambda key, value: edits.append((key, value)))

    type_text(spin, '12.5')

    assert _pending(spin), 'an edited, unentered exposure time should be shown light red'
    assert panel.get_exposure_config()['exptime'] == 5.0, \
        'an unentered exposure time should not be used'
    assert edits == [], 'nothing should be reported before Enter'

    press(spin, QtCore.Qt.Key.Key_Return)

    assert not _pending(spin), 'Enter should clear the light-red background'
    assert panel.get_exposure_config()['exptime'] == 12.5, 'Enter should commit the new value'
    assert edits == [('exptime', 12.5)], 'Enter should report the committed exposure time'


def test_arrow_key_steps_are_pending_too(qapp):
    panel = FocusControlPanel()
    spin = panel.single_exptime_spin

    press(spin, QtCore.Qt.Key.Key_Up)

    assert _pending(spin), 'an arrow-key step is an edit, pending until Enter'


def test_set_exposure_config_discards_a_pending_edit(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.single_tab)
    type_text(panel.single_exptime_spin, '99')

    panel.set_exposure_config({'exptime': 30.0})

    assert not _pending(panel.single_exptime_spin), \
        'a value set by the program should clear the pending state'
    assert panel.single_exptime_spin.value() == 30.0, 'the set value should be shown'


def test_choosing_a_speed_or_binning_is_reported_at_once(qapp):
    panel = FocusControlPanel()
    edits = []
    panel.exposureSettingEdited.connect(lambda key, value: edits.append((key, value)))

    panel.grid_speed_choice.button('Fast').click()
    panel.auto_binning_choice.button('4,4').click()

    assert edits == [('speed', 'Fast'), ('binning', '4,4')], \
        'clicking a speed or binning button should report it immediately'


def test_setting_fields_by_program_reports_nothing(qapp):
    panel = FocusControlPanel()
    edits = []
    panel.exposureSettingEdited.connect(lambda key, value: edits.append((key, value)))

    panel.set_exposure_config({'exptime': 30.0, 'speed': 'Fast', 'binning': '1,1'})

    assert edits == [], 'only user edits should be reported, not values set by the program'


# -- speed and binning buttons --------------------------------------------------

def test_speed_and_binning_are_rows_of_radio_buttons(qapp):
    panel = FocusControlPanel()

    for choice, options in ((panel.single_speed_choice, ['Slow', 'Fast']),
                            (panel.single_binning_choice, ['1,1', '2,2', '4,4'])):
        buttons = [choice.button(text) for text in options]
        assert all(isinstance(b, QtWidgets.QRadioButton) for b in buttons), \
            f'{options} should each be a radio button'
        assert choice.options() == options, f'the options should be {options}, in order'
        assert isinstance(choice.layout(), QtWidgets.QHBoxLayout), \
            'the buttons should be laid out side by side'


def test_radio_choice_is_exclusive_and_starts_at_the_first_option(qapp):
    choice = RadioChoice(['Slow', 'Fast'])
    assert choice.current() == 'Slow', 'the first option should be chosen initially'

    choice.button('Fast').click()

    assert choice.current() == 'Fast', 'clicking a button should choose its option'
    assert not choice.button('Slow').isChecked(), 'only one option can be chosen at a time'


def test_radio_choice_set_by_program_emits_nothing(qapp):
    choice = RadioChoice(['Slow', 'Fast'])
    chosen = []
    choice.chosen.connect(chosen.append)

    choice.set_current('Fast')
    choice.button('Slow').click()

    assert chosen == ['Slow'], 'only user clicks, not set_current, should emit chosen'


def test_choice_buttons_are_disabled_while_running(qapp):
    panel = FocusControlPanel()

    panel.set_running(True)

    assert not panel.grid_speed_choice.button('Fast').isEnabled(), \
        'the speed buttons should be disabled while anything runs'
    assert not panel.grid_binning_choice.button('4,4').isEnabled(), \
        'the binning buttons should be disabled while anything runs'


# -- Use current focus ----------------------------------------------------------

def test_use_current_focus_button_is_below_the_focus_value(qapp):
    panel = FocusControlPanel()
    button = panel.single_current_focus_button
    form = panel.single_focus_spin.parentWidget().layout()

    spin_row = form.getWidgetPosition(panel.single_focus_spin)[0]
    button_row = form.getWidgetPosition(button)[0]

    assert button.text() == 'Use current focus', 'the button should be labeled'
    assert button_row == spin_row + 1, 'the button should be directly below the focus value'


def _focus_form_shown(qapp):
    panel = FocusControlPanel()
    panel.resize(800, 300)
    panel.show()
    panel.tabs.setCurrentWidget(panel.single_tab)
    qapp.processEvents()
    return panel, panel.single_focus_spin.parentWidget().layout()


def test_focus_field_and_current_focus_are_labeled(qapp):
    panel, form = _focus_form_shown(qapp)

    assert form.labelForField(panel.single_focus_spin).text() == 'Set focus to:', \
        'the focus field should be labeled "Set focus to:"'
    assert form.labelForField(panel.single_current_focus_button) \
        is panel.single_current_focus_label, 'the current focus should label the button'
    assert panel.single_current_focus_label.text() == 'Focus —', \
        'with no focus value, the label should read "Focus —"'
    panel.close()


def test_focus_labels_are_right_justified_and_the_fields_aligned(qapp):
    panel, form = _focus_form_shown(qapp)
    spin, button = panel.single_focus_spin, panel.single_current_focus_button
    set_label = form.labelForField(spin)
    focus_label = panel.single_current_focus_label

    assert form.labelAlignment() & QtCore.Qt.AlignmentFlag.AlignRight, \
        'the labels should be right-justified against the field and button'
    assert focus_label.alignment() & QtCore.Qt.AlignmentFlag.AlignRight, \
        'the current focus text should be right-justified in its label'
    assert set_label.geometry().right() == focus_label.geometry().right(), \
        'both labels should end at the same place, next to the field and button'
    assert spin.x() == button.x(), 'the focus field and the button should start at the same x'
    panel.close()


def test_current_focus_value_does_not_move_the_field_or_button(qapp):
    panel, form = _focus_form_shown(qapp)
    before = (panel.single_focus_spin.geometry(), panel.single_current_focus_button.geometry())

    panel.set_current_focus('Focus 345.2')
    qapp.processEvents()

    assert panel.single_current_focus_label.text() == 'Focus 345.2', \
        'the label should show the current focus'
    assert (panel.single_focus_spin.geometry(),
            panel.single_current_focus_button.geometry()) == before, \
        'room should be reserved for the value, so the field and button stay put'
    panel.set_current_focus(None)
    assert panel.single_current_focus_label.text() == 'Focus —', \
        'with no value, the label should return to "Focus —"'
    panel.close()


def test_use_current_focus_button_emits_a_request(qapp):
    panel = FocusControlPanel()
    requests = []
    panel.useCurrentFocusRequested.connect(lambda: requests.append(True))

    panel.single_current_focus_button.click()

    assert requests == [True], 'clicking the button should request the current focus'


def test_set_single_focus_rounds(qapp):
    panel = FocusControlPanel()

    panel.set_single_focus(344.62)

    assert panel.single_focus_spin.value() == 345, \
        'the focus value should be the given focus, rounded to a whole unit'


def test_use_current_focus_button_is_disabled_while_running(qapp):
    panel = FocusControlPanel()

    panel.set_running(True)

    assert not panel.single_current_focus_button.isEnabled(), \
        'the button should be disabled while anything runs, like the field it fills'


# -- Pointing offset ------------------------------------------------------------

def test_chart_and_offset_buttons_are_below_move_to_target(qapp):
    panel = FocusControlPanel()
    layout = panel.slew_move_button.parentWidget().layout()
    rows = [layout.itemAt(i).layout() for i in range(layout.count())]
    move_row = next(i for i, row in enumerate(rows)
                    if row is not None and row.indexOf(panel.slew_move_button) >= 0)

    assert rows[move_row + 1].indexOf(panel.slew_chart_button) >= 0, \
        '"Get Finding Chart" should be in the row directly below Move to Target'
    assert rows[move_row + 2].indexOf(panel.slew_offset_button) >= 0, \
        'the offset button should be in the row below "Get Finding Chart"'


def test_the_current_coordinates_heading_is_gone(qapp):
    panel = FocusControlPanel()
    texts = [label.text() for label in panel.slew_tab.findChildren(QtWidgets.QLabel)]

    assert 'Current coordinates' not in texts, 'the Slew tab should have no "Current coordinates" heading'
    assert 'Target' in texts, 'the "Target" heading should stay'
    assert panel.slew_current_ra_label.isVisibleTo(panel.slew_tab), \
        "the telescope's current RA/Dec should still be shown"


def test_get_finding_chart_requests_the_accepted_target(qapp):
    panel = FocusControlPanel()
    requests, messages = [], []
    panel.findingChartRequested.connect(lambda ra, dec: requests.append((ra, dec)))
    panel.inputNotAccepted.connect(messages.append)
    panel.show_nearest_target('22:29:10.10', '+26:45:47.8', 'Pointing22')

    panel.slew_chart_button.click()
    type_text(panel.slew_target_dec_edit, '+30:00:00')
    panel.slew_chart_button.click()

    assert requests == [('22:29:10.10', '+26:45:47.8')], \
        'the chart should be requested for the accepted target, and refused with a pending edit'
    assert len(messages) == 1 and messages[0].startswith('"Dec" has an edit'), \
        'the refusal should name the box'


def test_finding_chart_progress_and_running(qapp):
    panel = FocusControlPanel()

    panel.set_finding_chart_progress(True)
    assert panel.slew_chart_button.text() == 'Getting finding chart ...', \
        'the button should say a chart is being retrieved'
    panel.set_finding_chart_progress(False)
    assert panel.slew_chart_button.text() == 'Get Finding Chart', 'the label should be restored'
    panel.set_running(True)
    assert not panel.slew_chart_button.isEnabled(), 'the button should be disabled while running'
    panel.set_running(False)
    assert panel.slew_chart_button.isEnabled(), 'the button should be enabled once nothing runs'


def test_mark_centered_is_below_single_acquire(qapp):
    panel = FocusControlPanel()
    layout = panel.single_acquire_button.parentWidget().layout()
    rows = [layout.itemAt(i).layout() for i in range(layout.count())]
    acquire_row = next(i for i, row in enumerate(rows)
                       if row is not None and row.indexOf(panel.single_acquire_button) >= 0)

    assert rows[acquire_row + 1].indexOf(panel.single_mark_button) >= 0, \
        '"Mark centered" should be in the row directly below the Single tab\'s Acquire'
    assert panel.single_mark_button.text() == 'Mark centered', 'the button should be labeled'


def test_mark_centered_follows_availability_and_running(qapp):
    panel = FocusControlPanel()
    panel.set_running(False)
    assert not panel.single_mark_button.isEnabled(), 'it should start disabled'

    received = []
    panel.markCenteredRequested.connect(lambda: received.append(True))
    panel.set_mark_centered_available(True)
    assert panel.single_mark_button.isEnabled(), 'it should be enabled when available'
    panel.single_mark_button.click()
    assert received == [True], 'a click should emit markCenteredRequested'

    panel.set_running(True)
    assert not panel.single_mark_button.isEnabled(), 'it should be disabled while running'
    panel.set_running(False)
    assert panel.single_mark_button.isEnabled(), 'it should come back when nothing runs'
    panel.set_mark_centered_available(False)
    assert not panel.single_mark_button.isEnabled(), 'it should be disabled when unavailable'


def test_offset_button_starts_with_the_placeholder_and_disabled(qapp):
    panel = FocusControlPanel()
    panel.set_running(False)

    assert panel.slew_offset_button.text() == 'Offset by —', \
        'with no offset pending, the button should show the placeholder'
    assert not panel.slew_offset_button.isEnabled(), \
        'with no offset pending, the button should be disabled'


def test_offset_button_shows_a_pending_offset(qapp):
    panel = FocusControlPanel()
    panel.set_running(False)

    panel.show_pointing_offset('12.3″ E, 4.5″ N')
    assert panel.slew_offset_button.text() == 'Offset by 12.3″ E, 4.5″ N', \
        'the button should show the pending offset'
    assert panel.slew_offset_button.isEnabled(), \
        'with an offset pending and nothing running, the button should be enabled'

    panel.set_running(True)
    assert not panel.slew_offset_button.isEnabled(), \
        'the button should be disabled while anything runs'
    panel.set_running(False)
    assert panel.slew_offset_button.isEnabled(), \
        'the button should be enabled again once nothing runs, with the offset still pending'

    panel.show_pointing_offset(None)
    assert panel.slew_offset_button.text() == 'Offset by —', \
        'clearing the offset should return the button to the placeholder'
    assert not panel.slew_offset_button.isEnabled(), \
        'clearing the offset should disable the button'


def test_offset_button_emits_a_request(qapp):
    panel = FocusControlPanel()
    panel.set_running(False)
    panel.show_pointing_offset('1.0″ E, 1.0″ N')
    requests = []
    panel.applyPointingOffsetRequested.connect(lambda: requests.append(True))

    panel.slew_offset_button.click()

    assert requests == [True], 'clicking the button should request the offset'


# -- Single-tab FWHM ---------------------------------------------------------------

def test_fwhm_label_is_below_use_current_focus(qapp):
    panel = FocusControlPanel()
    form = panel.single_focus_spin.parentWidget().layout()

    button_row = form.getWidgetPosition(panel.single_current_focus_button)[0]
    label_row, role = form.getWidgetPosition(panel.single_fwhm_label)

    assert label_row == button_row + 1, 'the FWHM should be directly below Use current focus'
    assert role == QtWidgets.QFormLayout.ItemRole.SpanningRole, \
        'the FWHM should span the row, so it starts under the labels'
    panel.resize(800, 300)
    panel.show()
    focus_label = form.labelForField(panel.single_focus_spin)
    assert panel.single_fwhm_label.x() == focus_label.x(), \
        'the FWHM should line up with the "Set focus to:" label'
    panel.close()
    assert panel.single_fwhm_label.text() == 'FWHM: — (pix); — (arcsec)', \
        'before any exposure, the FWHM should show placeholders'


def test_set_single_fwhm(qapp):
    panel = FocusControlPanel()

    panel.set_single_fwhm(3.214, 1.0702)
    assert panel.single_fwhm_label.text() == 'FWHM: 3.21 (pix); 1.07 (arcsec)', \
        'the FWHM should be shown in pixels and arcsec, to two decimals'

    panel.set_single_fwhm(3.214, None)
    assert panel.single_fwhm_label.text() == 'FWHM: 3.21 (pix); — (arcsec)', \
        'with an unknown binning, the arcsec value should be a placeholder'

    panel.set_single_fwhm(None, None)
    assert panel.single_fwhm_label.text() == 'FWHM: — (pix); — (arcsec)', \
        'with no measurement, both values should be placeholders'


# -- sequence progress on the start buttons -------------------------------------------

def test_sequence_progress_on_each_start_button(qapp):
    panel = FocusControlPanel()

    panel.show_sequence_progress('grid', 1, 5)
    panel.show_sequence_progress('automated', 3)
    panel.show_sequence_progress('archive', 2, 7)

    assert panel.grid_acquire_button.text() == 'Acquiring step 1/5 ...', \
        "Grid's Acquire should show the step and the total"
    assert panel.auto_acquire_button.text() == 'Acquiring step 3 ...', \
        "Auto's Acquire should show the step, with no total"
    assert panel.replay_load_button.text() == 'Loading image 2/7 ...', \
        "Replay's Load should show the image and the total"
    panel.reset_sequence_progress()
    assert [b.text() for b in (panel.grid_acquire_button, panel.auto_acquire_button,
                               panel.replay_load_button)] == ['Acquire', 'Acquire', 'Load'], \
        'resetting should restore the buttons\' labels'


# -- every entry box: accept with Enter, undo with Esc --------------------------------

def _edit_text(box, tmp_path):
    """A valid edit for ``box``."""
    if isinstance(box, QtWidgets.QAbstractSpinBox):
        return str(int(box.minimum()) + 1)
    return {
        'RA': '01:02:03', 'Dec': '-10:20:30', 'Starlist': str(tmp_path / 'stars.txt'),
        'Data directory': str(tmp_path),
    }.get(box.field_name, 'edited')


def _request_signals(panel):
    return [
        panel.startRequested, panel.stopRequested, panel.takeSingleExposureRequested,
        panel.moveToTargetRequested, panel.findNearestObjectRequested,
        panel.findNearestPointingRequested, panel.findNearestFocusRequested,
        panel.useCurrentFocusRequested, panel.applyPointingOffsetRequested,
        panel.markCenteredRequested, panel.clearRequested,
    ]


def test_every_entry_box_accepts_with_enter_and_undoes_with_esc(qapp, tmp_path):
    (tmp_path / 'stars.txt').write_text('')
    panel = FocusControlPanel()
    boxes = panel.entry_boxes()
    assert len(boxes) == 23, 'every entry box on every tab should accept edits with Enter'
    entries = [w for w in panel.findChildren(QtWidgets.QAbstractSpinBox)] + [
        w for w in panel.findChildren(QtWidgets.QLineEdit)
        if not isinstance(w.parentWidget(), QtWidgets.QAbstractSpinBox)
    ]
    assert set(entries) == set(boxes), 'no entry box should take edits without Enter'

    grid = (panel.replay_start_spin, panel.replay_step_spin, panel.replay_nstep_spin)
    for box in boxes:
        # A Replay box is only enabled with the focus source it applies to.
        panel.replay_focus_source_choice.set_current(
            panel.REPLAY_FOCUS_ENTRY if box in grid else panel.REPLAY_FOCUS_OBJECT
        )
        panel._update_replay_fields()
        assert box.isEnabled(), f'setup: "{box.field_name}" should be enabled'
        before = box.committed_value()
        text = _edit_text(box, tmp_path)
        type_text(box, text)
        assert _pending(box), f'an edit to "{box.field_name}" should be light red'
        assert box.committed_value() == before, \
            f'an edit to "{box.field_name}" should not be used before Enter'

        press(box, QtCore.Qt.Key.Key_Escape)
        assert not _pending(box) and box.committed_value() == before, \
            f'Esc should undo the edit to "{box.field_name}"'
        assert str(box._shown()) == str(before), \
            f'Esc should show the accepted value of "{box.field_name}" again'

        type_and_enter(box, text)
        assert not _pending(box), f'Enter should accept the edit to "{box.field_name}"'
        expected = float(text) if isinstance(box, QtWidgets.QAbstractSpinBox) else text
        assert box.committed_value() == expected, \
            f'Enter should make the edit to "{box.field_name}" the accepted value'


def test_values_set_by_the_program_are_accepted(qapp):
    panel = FocusControlPanel()
    type_text(panel.single_focus_spin, '360')

    panel.set_single_focus(352.4)
    panel.show_nearest_target('00:30:07.29', '+29:45:06.20', 'Pointing00')

    assert not _pending(panel.single_focus_spin) \
        and panel.single_focus_spin.committed_value() == 352, \
        'a value set by the program should replace a pending edit and be accepted'
    assert panel.get_target_coordinates() == ('00:30:07.29', '+29:45:06.20'), \
        'a found target should be accepted as it is filled in'


def test_enter_never_runs_a_command(qapp, tmp_path):
    (tmp_path / 'stars.txt').write_text('')
    panel = FocusControlPanel()
    panel.show()
    requests = []
    for signal in _request_signals(panel):
        signal.connect(lambda *args, signal=signal: requests.append(signal))

    for box in panel.entry_boxes():
        press(box, QtCore.Qt.Key.Key_Return)   # nothing to accept
        type_and_enter(box, _edit_text(box, tmp_path))
    for button in panel.findChildren(QtWidgets.QPushButton):
        assert not button.autoDefault() and not button.isDefault(), \
            f'"{button.text()}" should not be clicked by Enter'
        press(button, QtCore.Qt.Key.Key_Return)
        press(button, QtCore.Qt.Key.Key_Enter)

    assert requests == [], 'Enter should only accept edits, never request an action'
    panel.close()


@pytest.mark.parametrize('box, button, signal, name', [
    ('single_focus_spin', 'single_acquire_button', 'takeSingleExposureRequested',
     'Set focus to'),
    ('single_exptime_spin', 'single_acquire_button', 'takeSingleExposureRequested',
     'Exposure time'),
    ('grid_nstep_spin', 'grid_acquire_button', 'startRequested', 'Number of steps'),
    ('auto_exptime_spin', 'auto_acquire_button', 'startRequested', 'Exposure time'),
    ('replay_obsnum_end_spin', 'replay_load_button', 'startRequested', 'End'),
    ('slew_target_ra_edit', 'slew_move_button', 'moveToTargetRequested', 'RA'),
    ('slew_search_edit', 'slew_find_object_button', 'findNearestObjectRequested',
     'Target pattern'),
])
def test_a_pending_edit_refuses_the_button(qapp, box, button, signal, name):
    panel = FocusControlPanel()
    requests, messages = [], []
    getattr(panel, signal).connect(lambda *args: requests.append(args))
    panel.inputNotAccepted.connect(messages.append)

    type_text(getattr(panel, box), '7')
    getattr(panel, button).click()

    assert requests == [], 'a button should not run while a box it uses has a pending edit'
    assert messages == [
        f'"{name}" has an edit that hasn\'t been accepted: press Enter to accept, or Esc to '
        'undo.'
    ], 'the refusal should name the box and say how to resolve it'

    press(getattr(panel, box), QtCore.Qt.Key.Key_Escape)
    getattr(panel, button).click()
    assert len(requests) == 1, 'once the edit is undone, the button should work'


def test_only_the_replay_boxes_in_use_refuse_load(qapp):
    panel = FocusControlPanel()
    panel.tabs.setCurrentWidget(panel.replay_tab)
    starts = []
    panel.startRequested.connect(lambda: starts.append(True))
    type_text(panel.replay_start_spin, '300')  # a grid box, not used with File OBJECT

    panel.replay_load_button.click()

    assert starts == [True], 'a pending edit in a box that does not apply should not refuse Load'


@pytest.mark.parametrize('box, text, reason', [
    ('slew_target_ra_edit', 'abc', 'RA "abc" is not valid'),
    ('slew_target_ra_edit', '25:00:00', 'RA "25:00:00" is not valid'),
    ('slew_target_ra_edit', '-01:00:00', 'RA "-01:00:00" is out of range'),
    ('slew_target_dec_edit', '+95:00:00', 'Dec "+95:00:00" is out of range'),
    ('slew_file_edit', '/no/such/starlist.txt', 'No file "/no/such/starlist.txt"'),
    ('replay_datadir_edit', '/no/such/dir', 'No directory "/no/such/dir"'),
])
def test_an_unacceptable_value_stays_pending(qapp, box, text, reason):
    panel = FocusControlPanel()
    widget = getattr(panel, box)
    before = widget.committed_value()
    messages = []
    panel.inputNotAccepted.connect(messages.append)

    type_and_enter(widget, text)

    assert _pending(widget), 'an unacceptable value should stay light red'
    assert widget.committed_value() == before, 'an unacceptable value should not be accepted'
    assert len(messages) == 1 and messages[0].startswith(reason), \
        'the reason should be reported'


def test_acceptable_coordinates_and_paths(qapp, tmp_path):
    starlist = tmp_path / 'stars.txt'
    starlist.write_text('')
    panel = FocusControlPanel()

    for box, text in (('slew_target_ra_edit', '23:59:59.9'), ('slew_target_dec_edit', '-90:00:00'),
                      ('slew_file_edit', str(starlist)), ('replay_datadir_edit', str(tmp_path))):
        type_and_enter(getattr(panel, box), text)
        assert getattr(panel, box).committed_value() == text, f'{text!r} should be accepted'

    panel.slew_target_ra_edit.selectAll()
    press(panel.slew_target_ra_edit, QtCore.Qt.Key.Key_Backspace)
    press(panel.slew_target_ra_edit, QtCore.Qt.Key.Key_Return)
    assert panel.slew_target_ra_edit.committed_value() == '', 'an emptied RA should be accepted'
