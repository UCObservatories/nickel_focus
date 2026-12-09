"""
Tabbed telescope/focus-sequence configuration and controls.

One tab per action (Slew, Single, Grid, Auto, Replay), plus Log and Help.
This view only exposes configuration and emits signals for requested
actions; it never constructs a :class:`~nickel_focus.focus.FocusSequence` or
talks to :class:`~nickel_focus.gui.model.focus_worker.FocusWorker` itself --
that's the Controller's job.
"""
from pathlib import Path
import re

from astropy.coordinates import Angle

from nickel_focus.gui.qt import QtCore, QtGui, QtWidgets


PENDING_COLOR = '#ffcdd2'
"""The background (light red) of an entry box holding an edit not yet accepted."""


class _AcceptedEdit:
    """
    The accept/undo behavior shared by every entry box (see
    :class:`AcceptedSpinBox`, :class:`ExposureTimeSpinBox`,
    :class:`AcceptedLineEdit`), like the data-acquisition GUI's exposure
    time.

    - **Pending:** an edit by the user turns the background light red
      (:data:`PENDING_COLOR`); the box still shows it, but
      :meth:`committed_value` -- what every request uses -- is unchanged.
    - **Enter** accepts a pending edit: the value is checked (see
      :meth:`_check`), and, if it's acceptable, committed (the red clears and
      ``valueCommitted`` is emitted), or else left pending, with
      ``valueRejected`` emitted with the reason.  Enter is consumed either
      way, so it never reaches anything else (e.g. a button).
    - **Esc** undoes a pending edit, restoring the committed value.
    - **Values set by the program** (``setValue``/``setText``,
      :meth:`set_committed_value`) are committed as they're set.

    A box only *records* the value: committing it changes nothing else,
    unless something is connected to ``valueCommitted`` (as the exposure
    time is, to the camera).  Subclasses define the ``valueCommitted`` and
    ``valueRejected`` signals, :attr:`PENDING_STYLE`, and the value accessors
    :meth:`_shown` and :meth:`_show`, and call :meth:`_init_accepted` once
    the box shows its initial value.

    Attributes
    ----------
    field_name : :obj:`str`
        The box's name for messages, e.g. ``'Start focus'``.
    """

    def _init_accepted(self, field_name):
        self.field_name = field_name
        self._committed = self._shown()
        self._pending = False

    def committed_value(self):
        """The last committed value (ignoring any pending edit)."""
        return self._committed

    def is_pending(self):
        """Whether the box holds an edit that hasn't been accepted."""
        return self._pending

    def set_committed_value(self, value):
        """Show ``value`` as the committed value, discarding any pending edit."""
        self._show(value)
        self._committed = self._shown()
        self._set_pending(False)

    def _on_user_edit(self, *_):
        self._set_pending(True)

    def _set_pending(self, pending):
        self._pending = pending
        self.setStyleSheet(self.PENDING_STYLE if pending else '')

    def _check(self, value):
        """Why ``value`` can't be accepted, or None if it can (always, by default)."""
        return None

    def _accept(self):
        """Commit the pending edit, if it passes :meth:`_check`."""
        value = self._shown()
        error = self._check(value)
        if error is not None:
            self.valueRejected.emit(error)
            return
        self._committed = value
        self._set_pending(False)
        self.valueCommitted.emit(value)

    def _key_pressed(self, event, base):
        """
        Handle Enter and Esc as described in the class docstring; pass every
        other key to ``base`` (the Qt class's ``keyPressEvent``).
        """
        key = event.key()
        if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
            base(self, event)  # e.g. a spin box interprets its text
            if self._pending:
                self._accept()
            event.accept()
            return
        if key == QtCore.Qt.Key.Key_Escape and self._pending:
            self.set_committed_value(self._committed)
            event.accept()
            return
        base(self, event)


class AcceptedSpinBox(_AcceptedEdit, QtWidgets.QSpinBox):
    """
    A whole-number entry box (e.g. a focus value or a number of steps), with
    no increment/decrement buttons, whose edits take effect only when
    accepted with Enter (see :class:`_AcceptedEdit`).

    Parameters
    ----------
    minimum, maximum, value : :obj:`int`
        The range and initial value.
    field_name : :obj:`str`
        The box's name for messages.

    Attributes
    ----------
    valueCommitted : :class:`PySide6.QtCore.Signal`
        Emitted with the value when the user accepts an edit.
    valueRejected : :class:`PySide6.QtCore.Signal`
        Never emitted: any value in range is acceptable.
    """
    valueCommitted = QtCore.Signal(int)
    valueRejected = QtCore.Signal(str)

    PENDING_STYLE = f'QSpinBox {{ background-color: {PENDING_COLOR}; }}'
    """Style sheet for a box with a pending edit (light red)."""

    def __init__(self, minimum, maximum, value, field_name, parent=None):
        super().__init__(parent)
        self.setRange(minimum, maximum)
        QtWidgets.QSpinBox.setValue(self, value)
        self.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self._init_accepted(field_name)
        self.lineEdit().textEdited.connect(self._on_user_edit)

    def _shown(self):
        return self.value()

    def _show(self, value):
        QtWidgets.QSpinBox.setValue(self, value)

    def setValue(self, value):
        """Set and commit ``value`` (a value set by the program)."""
        self.set_committed_value(value)

    def stepBy(self, steps):
        """Arrow-key/wheel steps are edits like any other: pending until Enter."""
        super().stepBy(steps)
        self._set_pending(True)

    def keyPressEvent(self, event):
        """Accept with Enter, undo with Esc (see :class:`_AcceptedEdit`)."""
        self._key_pressed(event, QtWidgets.QSpinBox.keyPressEvent)


class ExposureTimeSpinBox(_AcceptedEdit, QtWidgets.QDoubleSpinBox):
    """
    An exposure-time box (seconds, to the millisecond, as the camera reports
    them), with no increment/decrement buttons, whose edits take effect only
    when accepted with Enter (see :class:`_AcceptedEdit`), like the
    data-acquisition GUI's.

    Parameters
    ----------
    minimum, maximum, value : :obj:`float`
        The range and initial value.
    field_name : :obj:`str`, optional
        The box's name for messages.

    Attributes
    ----------
    valueCommitted : :class:`PySide6.QtCore.Signal`
        Emitted with the value when the user accepts an edit.
    valueRejected : :class:`PySide6.QtCore.Signal`
        Never emitted: any value in range is acceptable.
    """
    valueCommitted = QtCore.Signal(float)
    valueRejected = QtCore.Signal(str)

    PENDING_STYLE = f'QDoubleSpinBox {{ background-color: {PENDING_COLOR}; }}'
    """Style sheet for a box with a pending edit (light red)."""

    def __init__(self, minimum, maximum, value, field_name='Exposure time', parent=None):
        super().__init__(parent)
        self.setRange(minimum, maximum)
        # The camera reports exposure times to the millisecond.
        self.setDecimals(3)
        QtWidgets.QDoubleSpinBox.setValue(self, value)
        self.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self._init_accepted(field_name)
        self.lineEdit().textEdited.connect(self._on_user_edit)

    def _shown(self):
        return self.value()

    def _show(self, value):
        QtWidgets.QDoubleSpinBox.setValue(self, value)

    def setValue(self, value):
        """Set and commit ``value`` (a value set by the program)."""
        self.set_committed_value(value)

    def stepBy(self, steps):
        """Arrow-key/wheel steps are edits like any other: pending until Enter."""
        super().stepBy(steps)
        self._set_pending(True)

    def keyPressEvent(self, event):
        """Accept with Enter, undo with Esc (see :class:`_AcceptedEdit`)."""
        self._key_pressed(event, QtWidgets.QDoubleSpinBox.keyPressEvent)


class AcceptedLineEdit(_AcceptedEdit, QtWidgets.QLineEdit):
    """
    A text entry box whose edits take effect only when accepted with Enter
    (see :class:`_AcceptedEdit`), optionally only if they pass a check.

    Parameters
    ----------
    text : :obj:`str`
        The initial text.
    field_name : :obj:`str`
        The box's name for messages.
    check : callable, optional
        Called with the text when an edit is accepted; returns why it can't
        be accepted (a :obj:`str`), or None if it can.

    Attributes
    ----------
    valueCommitted : :class:`PySide6.QtCore.Signal`
        Emitted with the text when the user accepts an edit.
    valueRejected : :class:`PySide6.QtCore.Signal`
        Emitted with the reason when an edit fails ``check``.
    """
    valueCommitted = QtCore.Signal(str)
    valueRejected = QtCore.Signal(str)

    PENDING_STYLE = f'QLineEdit {{ background-color: {PENDING_COLOR}; }}'
    """Style sheet for a box with a pending edit (light red)."""

    def __init__(self, text, field_name, check=None, parent=None):
        super().__init__(text, parent)
        self._text_check = check
        self._init_accepted(field_name)
        self.textEdited.connect(self._on_user_edit)

    def _shown(self):
        return self.text()

    def _show(self, value):
        QtWidgets.QLineEdit.setText(self, value)

    def setText(self, text):
        """Set and commit ``text`` (text set by the program)."""
        self.set_committed_value(text)

    def _check(self, value):
        return None if self._text_check is None else self._text_check(value)

    def keyPressEvent(self, event):
        """Accept with Enter, undo with Esc (see :class:`_AcceptedEdit`)."""
        self._key_pressed(event, QtWidgets.QLineEdit.keyPressEvent)


def _check_angle(text, name, unit, low, high, example):
    """
    Why ``text`` isn't an acceptable sexagesimal ``name``, or None if it is
    (or is empty: nothing entered yet).
    """
    if text.strip() == '':
        return None
    try:
        value = Angle(text, unit=unit).to_value(unit)
    except (ValueError, TypeError):
        return f'{name} "{text}" is not valid (e.g. {example}).'
    if not low <= value < high:
        return f'{name} "{text}" is out of range.'
    return None


def _check_ra(text):
    """Why ``text`` isn't an acceptable RA (hours), or None."""
    return _check_angle(text, 'RA', 'hourangle', 0., 24., '05:30:00')


def _check_dec(text):
    """Why ``text`` isn't an acceptable Dec (degrees), or None."""
    return _check_angle(text, 'Dec', 'deg', -90., 90.0000001, '+20:15:00')


def _check_file(text):
    """Why ``text`` isn't an existing file, or None (also if empty)."""
    if text.strip() == '' or Path(text).expanduser().is_file():
        return None
    return f'No file "{text}".'


def _check_directory(text):
    """Why ``text`` isn't an existing directory, or None."""
    if Path(text).expanduser().is_dir():
        return None
    return f'No directory "{text}".'


class LogView(QtWidgets.QPlainTextEdit):
    """
    A read-only, console-like view of log output.

    - **Font:** the system's fixed-width font, sized to fit about
      :attr:`TARGET_COLUMNS` characters across the view whenever it's resized
      (within :attr:`MIN_POINT_SIZE` to :attr:`MAX_POINT_SIZE`).
    - **Colors:** text is expected as the console's log formatter writes it,
      with ANSI escape codes for color and bold (see
      :func:`~nickel_focus.pkg.logger.color_text`); :meth:`append_text`
      renders them rather than showing them.
    - **History:** the most recent :attr:`MAX_LINES` lines are kept; the view
      stays scrolled to the newest line unless the user has scrolled up.
    """

    TARGET_COLUMNS = 80
    """The number of characters the font is sized to fit across the view."""

    MIN_POINT_SIZE = 6.
    """The smallest font size, in points, however narrow the view."""

    MAX_POINT_SIZE = 18.
    """The largest font size, in points, however wide the view."""

    MAX_LINES = 5000
    """The number of most recent lines kept."""

    _ANSI = re.compile('\x1b\\[([0-9;]*)m')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        # The style hint and fixed pitch make Qt pick a monospace face even
        # where the system names only a generic family (e.g. "monospace")
        # it can't resolve.
        font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        font.setStyleHint(QtGui.QFont.StyleHint.Monospace)
        font.setFixedPitch(True)
        self.setFont(font)
        # A QPlainTextEdit grows without bound by default; only the oldest
        # lines are dropped.
        self.setMaximumBlockCount(self.MAX_LINES)

    def columns(self):
        """How many characters currently fit across the view."""
        width = self.viewport().width() - 2 * self.document().documentMargin()
        return int(width // QtGui.QFontMetricsF(self.font()).horizontalAdvance('M'))

    def resizeEvent(self, event):
        """Resize the font to fit :attr:`TARGET_COLUMNS` characters across."""
        super().resizeEvent(event)
        self._fit_font()

    def _fit_font(self):
        width = self.viewport().width() - 2 * self.document().documentMargin()
        if width <= 0:
            return
        font = QtGui.QFont(self.font())

        def fits(size):
            font.setPointSizeF(size)
            advance = QtGui.QFontMetricsF(font).horizontalAdvance('M')
            return advance * self.TARGET_COLUMNS <= width

        # Start from a proportional estimate, then step (in quarter points)
        # to the largest size that still fits: glyph widths change in
        # discrete steps, so the estimate alone can land either side.
        advance = QtGui.QFontMetricsF(font).horizontalAdvance('M')
        size = font.pointSizeF() * width / (self.TARGET_COLUMNS * advance)
        size = round(min(max(size, self.MIN_POINT_SIZE), self.MAX_POINT_SIZE) * 4) / 4
        while size < self.MAX_POINT_SIZE and fits(size + 0.25):
            size += 0.25
        while size > self.MIN_POINT_SIZE and not fits(size):
            size -= 0.25
        if size != self.font().pointSizeF():
            font.setPointSizeF(size)
            self.setFont(font)

    def append_text(self, text):
        """
        Append ``text`` (one log record, possibly several lines) as a new line,
        rendering its ANSI color and bold codes.
        """
        scrollbar = self.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum()

        document = self.document()
        cursor = QtGui.QTextCursor(document)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        if not document.isEmpty():
            cursor.insertBlock()
        char_format = QtGui.QTextCharFormat()
        position = 0
        for match in self._ANSI.finditer(text):
            if match.start() > position:
                cursor.insertText(text[position:match.start()], char_format)
            char_format = self._apply_codes(char_format, match.group(1))
            position = match.end()
        if position < len(text):
            cursor.insertText(text[position:], char_format)

        if at_bottom:
            scrollbar.setValue(scrollbar.maximum())

    @staticmethod
    def _apply_codes(char_format, codes):
        """
        The text format after the ANSI SGR ``codes`` (e.g. ``'1;38;2;253;174;97'``):
        ``0`` (or none) resets, ``1`` is bold, ``38;2;r;g;b`` sets the color.
        Other codes are ignored.
        """
        values = [int(v) for v in codes.split(';') if v != '']
        new_format = QtGui.QTextCharFormat(char_format)
        i = 0
        if not values:
            return QtGui.QTextCharFormat()
        while i < len(values):
            value = values[i]
            if value == 0:
                new_format = QtGui.QTextCharFormat()
            elif value == 1:
                new_format.setFontWeight(QtGui.QFont.Weight.Bold)
            elif value == 38 and values[i + 1:i + 2] == [2] and len(values) >= i + 5:
                new_format.setForeground(QtGui.QColor(*values[i + 2:i + 5]))
                i += 4
            i += 1
        return new_format


class RadioChoice(QtWidgets.QWidget):
    """
    A choice among a few options, shown as a row of mutually exclusive radio
    buttons side by side.

    Parameters
    ----------
    options : iterable of :obj:`str`
        The options, in order.  The first is chosen initially.
    parent : :class:`PySide6.QtWidgets.QWidget`, optional
        Passed through to the base class.

    Attributes
    ----------
    chosen : :class:`PySide6.QtCore.Signal`
        Emitted with the option's text when the user clicks one of the
        buttons -- never when the choice is set by the program
        (:meth:`set_current`).
    """
    chosen = QtCore.Signal(str)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self._layout = QtWidgets.QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addStretch(1)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.buttonClicked.connect(lambda button: self.chosen.emit(button.text()))
        for option in options:
            self.add_option(option)
        self._group.buttons()[0].setChecked(True)

    def options(self):
        """The options, in order."""
        return [button.text() for button in self._group.buttons()]

    def add_option(self, text):
        """Add an option (after the existing ones), not chosen."""
        button = QtWidgets.QRadioButton(text)
        self._group.addButton(button)
        self._layout.insertWidget(self._layout.count() - 1, button)

    def button(self, text):
        """The radio button for option ``text``, or None if there isn't one."""
        for button in self._group.buttons():
            if button.text() == text:
                return button
        return None

    def current(self):
        """The chosen option's text."""
        return self._group.checkedButton().text()

    def set_current(self, text):
        """Choose option ``text`` (which must exist), without emitting :attr:`chosen`."""
        self.button(text).setChecked(True)


def _exposure_field_rows():
    """
    Build exposure-time/speed/binning fields, used identically by the Single,
    Grid, and Auto tabs (all of which take real exposures).

    Returns
    -------
    tuple
        ``(rows, exptime_spin, speed_choice, binning_choice)``, where ``rows``
        is a list of ``(label, widget)`` pairs suitable for
        :func:`~nickel_focus.gui.views.focus_control_panel._group_box`,
        ``exptime_spin`` is an :class:`ExposureTimeSpinBox`, and the choices
        are :class:`RadioChoice` rows.
    """
    exptime_spin = ExposureTimeSpinBox(0.1, 600., 5.)
    speed_choice = RadioChoice(['Slow', 'Fast'])
    binning_choice = RadioChoice(['1,1', '2,2', '4,4'])
    rows = [
        ('Exposure time (s):', exptime_spin),
        ('Speed:', speed_choice),
        ('Binning:', binning_choice),
    ]
    return rows, exptime_spin, speed_choice, binning_choice


def _two_column_row(left_rows, right_rows):
    r"""
    Lay ``left_rows``/``right_rows`` (each a list of ``(label, widget)`` pairs)
    out as two side-by-side :class:`PySide6.QtWidgets.QFormLayout` objects, so
    related fields share one row instead of stacking -- e.g. the Slew tab's RA
    and Dec fields.

    Returns
    -------
    :class:`PySide6.QtWidgets.QHBoxLayout`
    """
    # QFormLayout is a layout specialized for exactly this
    # "label: field" arrangement -- addRow() places each label to the
    # left of its widget and keeps every label in the form the same
    # width, so the fields line up in a column even though the labels
    # themselves are different lengths.
    left_form = QtWidgets.QFormLayout()
    for label, widget in left_rows:
        left_form.addRow(label, widget)
    right_form = QtWidgets.QFormLayout()
    for label, widget in right_rows:
        right_form.addRow(label, widget)

    row = QtWidgets.QHBoxLayout()
    row.addLayout(left_form)
    row.addLayout(right_form)
    return row


def _tighten_margins(widget):
    """
    Shrink ``widget``'s layout margins and inter-row spacing from the style's
    defaults (11px margins, 6px spacing -- sized to comfortably fit a titled
    group box's title, and to keep rows from ever looking crowded even when a
    form has just one or two of them) down to a tighter 6px/2px -- used
    throughout this panel's group boxes and tab pages to cut down on unused
    white space, since otherwise that default padding is repeated on every box
    and between every row.

    Parameters
    ----------
    widget : :class:`PySide6.QtWidgets.QWidget`
        The widget whose layout's margins/spacing should be tightened; must
        already have a layout set.
    """
    layout = widget.layout()
    layout.setContentsMargins(6, 6, 6, 6)
    layout.setSpacing(2)


def _group_box(rows):
    """
    A titleless :class:`PySide6.QtWidgets.QGroupBox` containing ``rows`` laid
    out as a :class:`PySide6.QtWidgets.QFormLayout` -- the border alone groups
    the fields.  Every action tab splits its fields into side-by-side, untitled
    group boxes like this; no title is needed, since each box's own fields
    already identify its purpose and the tab title says what the whole page is
    for.

    Parameters
    ----------
    rows : list
        ``(label, field)`` pairs, in the order they should appear; ``field`` may
        be a widget or a layout (a :class:`PySide6.QtWidgets.QFormLayout` row
        accepts either).  With ``label`` None, ``field`` spans the whole row,
        starting under the labels rather than the fields.

    Returns
    -------
    :class:`PySide6.QtWidgets.QGroupBox`
    """
    form = QtWidgets.QFormLayout()
    for label, field in rows:
        if label is None:
            form.addRow(field)
        else:
            form.addRow(label, field)
    group = QtWidgets.QGroupBox()
    group.setLayout(form)
    _tighten_margins(group)
    return group


def _button_row(*buttons):
    """
    A :class:`PySide6.QtWidgets.QHBoxLayout` containing each of ``buttons``, in
    order.
    """
    row = QtWidgets.QHBoxLayout()
    for button in buttons:
        row.addWidget(button)
    return row


def _add_centered_label(layout, text):
    """
    Add a :class:`PySide6.QtWidgets.QLabel` to ``layout``, horizontally centered
    over whatever ``layout`` holds below it, rather than stretched to its full
    width or left-aligned.

    Parameters
    ----------
    layout : :class:`PySide6.QtWidgets.QBoxLayout`
        The layout to add the label to.
    text : :obj:`str`
        The label's text.
    """
    layout.addWidget(QtWidgets.QLabel(text), alignment=QtCore.Qt.AlignmentFlag.AlignHCenter)


def _tab_widget(layout):
    """
    Wrap ``layout`` in a scrollable page, ready to hand to
    :meth:`PySide6.QtWidgets.QTabWidget.addTab` -- every ``_build_*_tab`` method
    below ends by returning this.

    Scrollable (rather than a bare :class:`PySide6.QtWidgets.QWidget`) so a tab
    whose content doesn't fit the available height scrolls internally, keeping
    the tab bar itself fixed in place instead of scrolling out of view along
    with everything else; this is also why
    :class:`~nickel_focus.gui.views.main_window.MainWindow` doesn't need to size
    the control panel around its tallest page (Help).  The frame is turned off since the surrounding
    :class:`PySide6.QtWidgets.QTabWidget` already visually frames each page;
    without this, a page would show two nested borders.
    """
    widget = QtWidgets.QWidget()
    widget.setLayout(layout)
    _tighten_margins(widget)

    scroll = QtWidgets.QScrollArea()
    scroll.setWidget(widget)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    return scroll


class FocusControlPanel(QtWidgets.QWidget):
    """
    Sequence configuration/action tabs -- plus live status/history on the Log
    tab and short usage reminders on the Help tab.

    One tab per action -- Slew, Single, Grid, Auto, Replay -- each showing only
    the fields relevant to it.  Single/Grid/Auto/Replay each lay their fields
    out as two side-by-side, titleless :class:`PySide6.QtWidgets.QGroupBox`
    sub-panels (see
    :func:`~nickel_focus.gui.views.focus_control_panel._group_box`) -- exposure
    parameters (or, for Replay, on-disk file input) on the left, the focus
    value(s) that define the sequence on the right -- with its own acquisition
    button(s) below both, spanning the full tab width rather than belonging to
    either sub-panel: Single has "Acquire" and "Clear", and below them "Mark
    centered" (see
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_mark_centered_available`);
    Grid and Auto have "Acquire" and "Clear", and below them "Interrupt";
    Replay has "Load" and "Clear".  Every "Clear" emits
    :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.clearRequested`.
    Log and Help have no action buttons.
    Because a :class:`PySide6.QtWidgets.QTabWidget` only lets the user interact
    with the currently visible page, each button unambiguously means "do this
    tab's action" -- there's no need to track which tab is active to decide what
    a click means, only to decide what
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.get_focus_sequence_type`/
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.get_focus_sequence_config`
    should return once a click has already happened.

    The Slew tab (first in the list) is a small control panel around
    :class:`~nickel_focus.slew.NickelTelescopePointing`/
    :func:`~nickel_focus.slew.find_nearest_target`, mirroring
    :class:`~nickel_focus.scripts.slew_to_nearest.NickelSlewToNearest`: a live
    "current position" display and a manually-editable RA/Dec target with its
    own "Move to Target" button on the left, with "Get Finding Chart" below it
    (see :attr:`findingChartRequested`), and below that an "Offset by ..."
    button that applies a pending pointing offset (see
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.show_pointing_offset`);
    a starlist file/browse field, an
    object-name search string, and the three "Find nearest..." buttons (which
    populate the target fields rather than moving the telescope themselves) on
    the right.  Unlike the other tabs, it has no ``get_*_config`` counterpart --
    each button emits its own request signal with exactly the text fields it
    needs, since there is no single "the currently active tab's config" to read
    (this tab is never in competition with Single/Grid/Auto/Replay for what
    :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.startRequested`
    means).

    The Single, Grid, and Auto tabs each have the same exposure fields
    (exposure time, speed, binning), which show -- and set -- the camera's
    current settings.  Choosing a speed or binning, or entering an exposure
    time and pressing Enter, emits
    :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.exposureSettingEdited`;
    an exposure time that's been edited but not entered is shown light red
    (see :class:`ExposureTimeSpinBox`).  Keeping the three tabs in step, and
    the camera in step with them, is the Controller's job (via
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_exposure_config`).

    Every entry box, on every tab, takes an edit only when it's accepted with
    Enter (and Esc undoes it; see :class:`_AcceptedEdit`): until then it's
    light red and every request uses its last accepted value.  Accepting a
    value only records it for the next request -- except the exposure time,
    which is the camera's setting (above).  A button whose request uses a
    box holding an edit that hasn't been accepted does nothing but report it
    (:attr:`inputNotAccepted`; see :meth:`_if_accepted`), as does an Enter on
    a value that can't be accepted (an invalid RA or Dec, or a starlist file
    or data directory that doesn't exist).  Enter never clicks a button.

    The Single tab doubles as "move to best focus": its focus field defaults to
    the most recent live (Grid or Auto) sequence's fitted best focus (via
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.show_best_focus`),
    so acquiring a single exposure there with the default value *is* moving to
    best focus; changing the value first tests any other focus instead.  There
    is no separate confirmation step -- reviewing/editing the value before
    pressing Acquire is the confirmation.

    Every measurement uses the brightest detected source by default; hovering
    over a different source in the image and pressing 'm' measures that one
    instead (see :class:`~nickel_focus.gui.views.image_panel.ImagePanel`),
    until a move is started from the Slew tab (see
    :meth:`~nickel_focus.gui.controller.Controller.move_to_target`).  Either way, the coordinates actually measured are logged, and so appear
    on the Log tab.

    The Log tab is a :class:`LogView` repeating the console's log output
    (see
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.append_log_line`).

    Attributes
    ----------
    startRequested : :class:`PySide6.QtCore.Signal`
        Emitted when Grid/Auto's "Acquire" or Replay's "Load" is clicked; the
        Controller should read
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.get_focus_sequence_type`
        and
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.get_focus_sequence_config`
        (and
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.get_exposure_config`
        for Grid/Auto) to build and run the sequence.
    stopRequested : :class:`PySide6.QtCore.Signal`
        Emitted when Grid/Auto's "Interrupt" is clicked.
    takeSingleExposureRequested : :class:`PySide6.QtCore.Signal`
        Emitted with a focus value when Single's "Acquire" is clicked.
    findingChartRequested : :class:`PySide6.QtCore.Signal`
        Emitted with ``(ra_text, dec_text)`` when the Slew tab's "Get Finding
        Chart" is clicked; the Controller should retrieve a finding chart
        centered there (named by :meth:`get_target_name`).
    moveToTargetRequested : :class:`PySide6.QtCore.Signal`
        Emitted with ``(ra_text, dec_text)`` when the Slew tab's "Move to
        Target" is clicked; the Controller should parse these and call
        :meth:`~nickel_focus.slew.NickelTelescopePointing.slew_to`.
    findNearestObjectRequested : :class:`PySide6.QtCore.Signal`
        Emitted with ``(file_text, search_text)`` when the Slew tab's "Find
        nearest object" is clicked -- either may be an empty string, meaning
        "use the default" (see :func:`~nickel_focus.slew.find_nearest_target`).
    findNearestPointingRequested : :class:`PySide6.QtCore.Signal`
        Emitted when the Slew tab's "Find nearest pointing star" is clicked; the
        Controller should search the packaged default catalog with
        ``obj_search_str='Pointing'``, ignoring whatever is currently in the
        file/search fields.
    findNearestFocusRequested : :class:`PySide6.QtCore.Signal`
        Emitted when the Slew tab's "Find nearest focus star" is clicked; like
        ``findNearestPointingRequested``, but with
        ``obj_search_str='Focusing'``.
    applyPointingOffsetRequested : :class:`PySide6.QtCore.Signal`
        Emitted when the Slew tab's "Offset by ..." button is clicked; the
        Controller should apply its pending pointing offset (see
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.show_pointing_offset`).
    inputNotAccepted : :class:`PySide6.QtCore.Signal`
        Emitted with a message when an entry box's edit can't be accepted
        (see :class:`_AcceptedEdit`), or a button is refused because a box it
        uses holds an edit that hasn't been accepted; the Controller logs it.
    clearRequested : :class:`PySide6.QtCore.Signal`
        Emitted when "Clear" is clicked on the Single, Grid, Auto, or Replay
        tab; the Controller should clear the images and measurements.
    markCenteredRequested : :class:`PySide6.QtCore.Signal`
        Emitted when the Single tab's "Mark centered" button is clicked; the
        Controller should mark the telescope centered on its target (see
        :meth:`~nickel_focus.slew.NickelTelescopePointing.mark_centered`).
    useCurrentFocusRequested : :class:`PySide6.QtCore.Signal`
        Emitted when the Single tab's "Use current focus" is clicked; the
        Controller should fill the focus value with the telescope's current
        focus (see
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_single_focus`).
    exposureSettingEdited : :class:`PySide6.QtCore.Signal`
        Emitted with ``(key, value)`` when the user commits an exposure setting
        on the Single, Grid, or Auto tab: ``('exptime', float)`` when an
        exposure time is entered, or ``('speed', str)``/``('binning', str)``
        when a speed or binning button is clicked.
    """
    startRequested = QtCore.Signal()
    stopRequested = QtCore.Signal()
    takeSingleExposureRequested = QtCore.Signal(float)
    moveToTargetRequested = QtCore.Signal(str, str)
    findingChartRequested = QtCore.Signal(str, str)
    findNearestObjectRequested = QtCore.Signal(str, str)
    findNearestPointingRequested = QtCore.Signal()
    findNearestFocusRequested = QtCore.Signal()
    useCurrentFocusRequested = QtCore.Signal()
    applyPointingOffsetRequested = QtCore.Signal()
    markCenteredRequested = QtCore.Signal()
    clearRequested = QtCore.Signal()
    inputNotAccepted = QtCore.Signal(str)
    exposureSettingEdited = QtCore.Signal(str, object)

    NO_POINTING_OFFSET = 'Offset by —'
    """The pointing-offset button's label while no offset is pending."""

    REPLAY_FOCUS_OBJECT = 'File OBJECT'
    """The Replay tab's focus source that reads each exposure's ``OBJECT`` (the default)."""

    REPLAY_FOCUS_ENTRY = 'Entry'
    """The Replay tab's focus source that takes the focus grid as entered."""

    FINDING_CHART_TEXT = 'Get Finding Chart'
    """The Slew tab's finding-chart button's label (see :meth:`set_finding_chart_progress`)."""

    NO_CURRENT_FOCUS = 'Focus —'
    """The Single tab's current-focus label while there is no focus value."""

    CURRENT_FOCUS_RESERVE = 'Focus 999.9'
    """
    Text whose width the Single tab's current-focus label always keeps, so the
    focus field and "Use current focus" don't shift when a value appears.
    """


    def __init__(self, parent=None):
        super().__init__(parent)

        # Whether something is running, whether a pointing offset is pending,
        # and whether the target can be marked centered: the pointing-offset
        # and "Mark centered" buttons depend on them (see
        # _update_offset_button).
        self._running = False
        self._offset_pending = False
        self._mark_available = False

        self.slew_tab = self._build_slew_tab()
        self.single_tab = self._build_single_tab()
        self.grid_tab = self._build_grid_tab()
        self.auto_tab = self._build_auto_tab()
        self.replay_tab = self._build_replay_tab()
        self.log_tab = self._build_log_tab()
        self.help_tab = self._build_help_tab()

        # QTabWidget shows exactly one of its pages (each an ordinary
        # widget, built above) at a time, switched via the row of tabs
        # it draws automatically from the label given to addTab().
        # Pages that aren't currently showing still exist as real
        # widgets in memory -- their state (a spin box's value, etc.)
        # isn't lost when you switch away -- they're just not painted or
        # interactive until their tab is selected again.
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self.slew_tab, 'Slew')
        self.tabs.addTab(self.single_tab, 'Single')
        self.tabs.addTab(self.grid_tab, 'Grid')
        self.tabs.addTab(self.auto_tab, 'Auto')
        self.tabs.addTab(self.replay_tab, 'Replay')
        self.tabs.addTab(self.log_tab, 'Log')
        self.tabs.addTab(self.help_tab, 'Help')

        # Report committed exposure-setting edits from any of the three
        # tabs that take exposures. RadioChoice.chosen fires only for the
        # user's own clicks, never for set_exposure_config.
        for exptime_spin, speed_choice, binning_choice in self._exposure_widgets():
            exptime_spin.valueCommitted.connect(
                lambda value: self.exposureSettingEdited.emit('exptime', value)
            )
            speed_choice.chosen.connect(
                lambda text: self.exposureSettingEdited.emit('speed', text)
            )
            binning_choice.chosen.connect(
                lambda text: self.exposureSettingEdited.emit('binning', text)
            )

        # Every input widget across the five actionable tabs, locked
        # uniformly while anything is running (hardware exclusivity:
        # only one operation at a time, so there's no reason to allow
        # editing a different tab's configuration meanwhile). The tab
        # bar itself is deliberately never disabled, so the Log tab
        # stays reachable while a sequence runs.
        self._config_widgets = [
            self.slew_target_name_edit, self.slew_target_ra_edit, self.slew_target_dec_edit,
            self.slew_file_edit, self.single_current_focus_button,
            self.slew_browse_button, self.slew_search_edit, self.single_focus_spin,
            self.single_exptime_spin, self.single_speed_choice, self.single_binning_choice,
            self.grid_start_spin, self.grid_step_spin, self.grid_nstep_spin,
            self.grid_exptime_spin, self.grid_speed_choice, self.grid_binning_choice,
            self.auto_start_spin, self.auto_step_spin, self.auto_maxsteps_spin,
            self.auto_exptime_spin, self.auto_speed_choice, self.auto_binning_choice,
            self.replay_datadir_edit, self.replay_browse_button, self.replay_prefix_edit,
            self.replay_suffix_edit, self.replay_obsnum_spin, self.replay_focus_source_choice,
        ]
        # The Replay fields that apply to only one focus source (see
        # _update_replay_fields) are enabled there instead.
        # The "go" buttons on the five actionable tabs, disabled while
        # anything is running.
        self._acquire_buttons = [
            self.slew_move_button, self.slew_chart_button, self.slew_find_object_button,
            self.slew_find_pointing_button, self.slew_find_focus_button,
            self.single_acquire_button, self.grid_acquire_button,
            self.auto_acquire_button, self.replay_load_button,
        ]
        # The "Clear" buttons, disabled while anything is running.
        self._clear_buttons = [
            self.single_clear_button, self.grid_clear_button, self.auto_clear_button,
            self.replay_clear_button,
        ]
        # The "stop" buttons on Grid/Auto, enabled only while something
        # is running -- either one works, since `stopRequested` always
        # targets whatever's actually running, regardless of which tab
        # is currently visible.
        self._interrupt_buttons = [self.grid_interrupt_button, self.auto_interrupt_button]

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.setContentsMargins(0, 0, 0, 0)
        self._update_replay_fields()

        # Enter only ever accepts an entry box's edit: no button is a
        # "default" button that Enter would click.
        for button in self.findChildren(QtWidgets.QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        for box in self.entry_boxes():
            box.valueRejected.connect(self.inputNotAccepted.emit)

    # -- widget construction ----------------------------------------------

    def _if_accepted(self, boxes, action):
        """
        A slot for a button that runs ``action`` -- unless any of ``boxes()``
        (the entry boxes the action uses) holds an edit that hasn't been
        accepted, in which case nothing runs and
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.inputNotAccepted`
        says which, so an action never uses a value the user didn't accept.
        """
        def slot():
            pending = [box.field_name for box in boxes() if box.is_pending()]
            if not pending:
                action()
                return
            names = ', '.join(f'"{name}"' for name in pending)
            have = 'has an edit' if len(pending) == 1 else 'have edits'
            self.inputNotAccepted.emit(
                f"{names} {have} that hasn't been accepted: press Enter to accept, or Esc to "
                'undo.'
            )
        return slot

    def entry_boxes(self):
        """Every entry box (see :class:`_AcceptedEdit`), on every tab."""
        return [box for box in self.findChildren(QtWidgets.QWidget)
                if isinstance(box, _AcceptedEdit)]

    def _replay_boxes(self):
        """The Replay entry boxes that apply to its focus source (see :meth:`_update_replay_fields`)."""
        boxes = [self.replay_datadir_edit, self.replay_prefix_edit, self.replay_suffix_edit,
                 self.replay_obsnum_spin]
        if self.replay_focus_source_choice.current() == self.REPLAY_FOCUS_ENTRY:
            boxes += [self.replay_start_spin, self.replay_step_spin, self.replay_nstep_spin]
        else:
            boxes.append(self.replay_obsnum_end_spin)
        return boxes

    def _build_clear_button(self):
        """A "Clear" button wired to :attr:`clearRequested`."""
        button = QtWidgets.QPushButton('Clear')
        button.clicked.connect(self.clearRequested.emit)
        return button

    def _build_acquire_clear_rows(self, boxes):
        """
        The Grid and Auto tabs' buttons (the only two tabs with a running,
        interruptible sequence): an "Acquire"/"Clear" pair, with "Acquire"
        wired to
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.startRequested`,
        and below them "Interrupt", across the full width, wired to
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.stopRequested`.
        Interrupt starts disabled; see
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_running`/
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_stopping`
        for how the buttons' enabled states are actually managed once the
        panel is in use.  "Acquire" is refused while any of ``boxes`` (the
        tab's entry boxes) holds an edit that hasn't been accepted (see
        :meth:`_if_accepted`).

        Parameters
        ----------
        boxes : :obj:`tuple`
            The tab's entry boxes.

        Returns
        -------
        tuple
            ``(button_rows, acquire_button, clear_button, interrupt_button)``,
            where ``button_rows`` is a list of the two rows' layouts.
        """
        acquire_button = QtWidgets.QPushButton('Acquire')
        # Connecting a button's `clicked` signal straight to another
        # signal's `.emit` -- rather than to a Python method that then
        # calls `.emit()` itself -- is a common Qt shorthand: `.emit` is
        # itself just a callable, so anything that can be a slot
        # (including it) can be connected directly.
        acquire_button.clicked.connect(
            self._if_accepted(lambda: boxes, self.startRequested.emit)
        )
        clear_button = self._build_clear_button()
        interrupt_button = QtWidgets.QPushButton('Interrupt')
        interrupt_button.setEnabled(False)
        interrupt_button.clicked.connect(self.stopRequested.emit)
        rows = [_button_row(acquire_button, clear_button), _button_row(interrupt_button)]
        return rows, acquire_button, clear_button, interrupt_button

    def _build_slew_tab(self):
        """
        Build the Slew tab as two untitled :class:`PySide6.QtWidgets.QGroupBox`
        sub-panels: current RA-Dec, the target (name, RA-Dec), "Move to
        Target", and "Offset by ..." on the left; starlist file/browse, a target-name search
        pattern, and a single row of three "Find nearest ..." buttons
        ("Object", "Pointing *", "Focusing *" -- ``*`` standing in for "star")
        on the right.  Unlike the other action
        tabs, the two panels here are separate sub-workflows (move to a known
        position vs. find a target), and each ends in its own button(s) rather
        than sharing one row below both.
        """
        # Short "RA:"/"Dec:" field labels, not "Current RA:"/"Target RA:"
        # etc. -- those are wide enough (with two side-by-side columns
        # per row) to noticeably widen this tab beyond every other one,
        # and with it the whole window's minimum width; a short section
        # header above each row disambiguates instead, at a fraction of
        # the width cost.
        self.slew_current_ra_label = QtWidgets.QLabel('—')
        self.slew_current_dec_label = QtWidgets.QLabel('—')
        self.slew_target_name_edit = AcceptedLineEdit('', 'Name')
        self.slew_target_ra_edit = AcceptedLineEdit('', 'RA', check=_check_ra)
        self.slew_target_dec_edit = AcceptedLineEdit('', 'Dec', check=_check_dec)
        # The name is filled in by "Find nearest ..." and can be edited.
        # Accepting typed coordinates (valueCommitted fires only for the
        # user's own edits) means the target is no longer the one named, so
        # the name is cleared.
        for edit in (self.slew_target_ra_edit, self.slew_target_dec_edit):
            edit.valueCommitted.connect(lambda text: self.slew_target_name_edit.setText(''))
        # Wide enough for a full sexagesimal value (e.g. '+00:00:00.0')
        # to show without scrolling -- a bare default QLineEdit is only
        # wide enough for a few characters. `sizeHint()` on a QLineEdit
        # already containing that text turned out to reserve much more
        # than the text itself needs (a fixed, style-dependent margin,
        # not something proportional to the text); the font metrics'
        # bare advance for the text plus a small fixed pad is tighter
        # and still leaves room to spare (confirmed against
        # `cursorRect()` with the text entered).
        coord_width = (
            self.slew_target_ra_edit.fontMetrics().horizontalAdvance('+00:00:00.0') + 10
        )
        self.slew_target_ra_edit.setMinimumWidth(coord_width)
        self.slew_target_dec_edit.setMinimumWidth(coord_width)
        current_row = _two_column_row(
            [('RA:', self.slew_current_ra_label)],
            [('Dec:', self.slew_current_dec_label)],
        )
        name_row = QtWidgets.QFormLayout()
        name_row.addRow('Name:', self.slew_target_name_edit)
        target_row = _two_column_row(
            [('RA:', self.slew_target_ra_edit)],
            [('Dec:', self.slew_target_dec_edit)],
        )
        self.slew_move_button = QtWidgets.QPushButton('Move to Target')
        self.slew_move_button.clicked.connect(self._if_accepted(
            lambda: (self.slew_target_name_edit, self.slew_target_ra_edit,
                     self.slew_target_dec_edit),
            lambda: self.moveToTargetRequested.emit(*self.get_target_coordinates()),
        ))

        # Gets a finding chart around the target (see findingChartRequested).
        self.slew_chart_button = QtWidgets.QPushButton(self.FINDING_CHART_TEXT)
        self.slew_chart_button.clicked.connect(self._if_accepted(
            lambda: (self.slew_target_name_edit, self.slew_target_ra_edit,
                     self.slew_target_dec_edit),
            lambda: self.findingChartRequested.emit(*self.get_target_coordinates()),
        ))

        position_layout = QtWidgets.QVBoxLayout()
        # The current position, with no heading: the "Target" heading below
        # sets the target fields apart from it.
        position_layout.addLayout(current_row)
        _add_centered_label(position_layout, 'Target')
        position_layout.addLayout(name_row)
        position_layout.addLayout(target_row)
        # Applies a pending pointing offset; disabled until there is one
        # (see show_pointing_offset), and labeled with it.
        self.slew_offset_button = QtWidgets.QPushButton(self.NO_POINTING_OFFSET)
        self.slew_offset_button.setEnabled(False)
        self.slew_offset_button.clicked.connect(self.applyPointingOffsetRequested.emit)

        position_layout.addLayout(_button_row(self.slew_move_button))
        position_layout.addLayout(_button_row(self.slew_chart_button))
        position_layout.addLayout(_button_row(self.slew_offset_button))
        position_layout.addStretch(1)
        position_group = QtWidgets.QGroupBox()
        position_group.setLayout(position_layout)
        _tighten_margins(position_group)

        self.slew_file_edit = AcceptedLineEdit('', 'Starlist', check=_check_file)
        self.slew_browse_button = QtWidgets.QPushButton('Browse…')
        self.slew_browse_button.clicked.connect(self._on_slew_browse_clicked)
        file_row = QtWidgets.QHBoxLayout()
        file_row.addWidget(self.slew_file_edit, 1)
        file_row.addWidget(self.slew_browse_button)

        self.slew_search_edit = AcceptedLineEdit('', 'Target pattern')

        # Short button labels ("Object"/"Pointing */"Focusing *", the
        # asterisk standing in for "star") so the three fit in one row
        # instead of stacking -- the "Find nearest ..." label above
        # supplies the words those labels leave out.
        self.slew_find_object_button = QtWidgets.QPushButton('Object')
        self.slew_find_object_button.clicked.connect(self._if_accepted(
            lambda: (self.slew_file_edit, self.slew_search_edit),
            lambda: self.findNearestObjectRequested.emit(
                self.slew_file_edit.committed_value(), self.slew_search_edit.committed_value()
            ),
        ))
        self.slew_find_pointing_button = QtWidgets.QPushButton('Pointing *')
        self.slew_find_pointing_button.clicked.connect(self.findNearestPointingRequested.emit)
        self.slew_find_focus_button = QtWidgets.QPushButton('Focusing *')
        self.slew_find_focus_button.clicked.connect(self.findNearestFocusRequested.emit)

        find_row = _button_row(
            self.slew_find_object_button, self.slew_find_pointing_button,
            self.slew_find_focus_button
        )
        # Tighter than the default gap between widgets in a layout --
        # frees up width for the Position panel next to it without
        # actually shrinking any button.
        find_row.setSpacing(2)

        # Narrow enough that neither dictates the Search panel's width
        # on its own -- that's the button row above, now the widest
        # thing here. Still wide enough to show a short search pattern
        # or filename without immediately scrolling.
        text_width = QtWidgets.QLineEdit('M' * 8).sizeHint().width()
        self.slew_file_edit.setMinimumWidth(text_width)
        self.slew_search_edit.setMinimumWidth(text_width)

        search_layout = QtWidgets.QVBoxLayout()
        _add_centered_label(search_layout, 'Starlist')
        search_layout.addLayout(file_row)
        _add_centered_label(search_layout, 'Target pattern')
        search_layout.addWidget(self.slew_search_edit)
        _add_centered_label(search_layout, 'Find nearest ...')
        search_layout.addLayout(find_row)
        search_layout.addStretch(1)
        search_group = QtWidgets.QGroupBox()
        search_group.setLayout(search_layout)
        _tighten_margins(search_group)

        layout = QtWidgets.QHBoxLayout()
        layout.addWidget(position_group, 1)
        layout.addWidget(search_group, 1)
        return _tab_widget(layout)

    def _build_single_tab(self):
        """
        Build the Single tab as two side-by-side sub-panels -- exposure
        settings, and the focus: the focus value ("Set focus to:"), with a
        "Use current focus" button below it labeled with the current focus
        (see
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_current_focus`;
        both labels right-justified against the field and button, which stay
        aligned), and the displayed exposure's FWHM below that --
        with "Acquire" and "Clear" below both, and "Mark centered" below
        those, each row spanning the full tab width rather than belonging to
        either one.
        """
        self.single_focus_spin = AcceptedSpinBox(165, 500, 340, 'Set focus to')
        (
            exposure_rows, self.single_exptime_spin, self.single_speed_choice,
            self.single_binning_choice
        ) = _exposure_field_rows()
        self.single_current_focus_button = QtWidgets.QPushButton('Use current focus')
        self.single_current_focus_button.clicked.connect(self.useCurrentFocusRequested.emit)
        # The current focus (see set_current_focus), as the button's label.
        self.single_current_focus_label = QtWidgets.QLabel(self.NO_CURRENT_FOCUS)
        self.single_current_focus_label.setAlignment(
            QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        )
        self.single_current_focus_label.setMinimumWidth(
            self.single_current_focus_label.fontMetrics().horizontalAdvance(
                self.CURRENT_FOCUS_RESERVE
            )
        )
        # The displayed exposure's FWHM (see set_single_fwhm).
        self.single_fwhm_label = QtWidgets.QLabel()
        self.set_single_fwhm(None, None)
        focus_rows = [
            ('Set focus to:', self.single_focus_spin),
            (self.single_current_focus_label, self.single_current_focus_button),
            # The whole row, so it starts under the labels.
            (None, self.single_fwhm_label),
        ]

        self.single_acquire_button = QtWidgets.QPushButton('Acquire')
        self.single_acquire_button.clicked.connect(self._if_accepted(
            lambda: (self.single_exptime_spin, self.single_focus_spin),
            lambda: self.takeSingleExposureRequested.emit(
                self.single_focus_spin.committed_value()
            ),
        ))
        self.single_clear_button = self._build_clear_button()

        # Disabled until set_mark_centered_available says otherwise.
        self.single_mark_button = QtWidgets.QPushButton('Mark centered')
        self.single_mark_button.setEnabled(False)
        self.single_mark_button.clicked.connect(self.markCenteredRequested.emit)

        focus_group = _group_box(focus_rows)
        focus_group.layout().setLabelAlignment(
            QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter
        )

        columns = QtWidgets.QHBoxLayout()
        columns.addWidget(_group_box(exposure_rows), 1)
        columns.addWidget(focus_group, 1)

        layout = QtWidgets.QVBoxLayout()
        layout.addLayout(columns)
        layout.addLayout(_button_row(self.single_acquire_button, self.single_clear_button))
        layout.addLayout(_button_row(self.single_mark_button))
        layout.addStretch(1)
        return _tab_widget(layout)

    def _build_grid_tab(self):
        """
        Build the Grid tab as two side-by-side sub-panels -- exposure settings,
        start focus/step size/number of steps -- with Acquire/Clear below
        both, and Interrupt below those, spanning the full tab width.
        """
        self.grid_start_spin = AcceptedSpinBox(165, 500, 340, 'Start focus')
        self.grid_step_spin = AcceptedSpinBox(1, 100, 5, 'Step size')
        self.grid_nstep_spin = AcceptedSpinBox(3, 100, 5, 'Number of steps')
        (
            exposure_rows, self.grid_exptime_spin, self.grid_speed_choice,
            self.grid_binning_choice
        ) = _exposure_field_rows()
        focus_rows = [
            ('Start focus:', self.grid_start_spin),
            ('Step size:', self.grid_step_spin),
            ('Number of steps:', self.grid_nstep_spin),
        ]
        (
            button_rows, self.grid_acquire_button, self.grid_clear_button,
            self.grid_interrupt_button
        ) = self._build_acquire_clear_rows((
            self.grid_exptime_spin, self.grid_start_spin, self.grid_step_spin,
            self.grid_nstep_spin,
        ))

        columns = QtWidgets.QHBoxLayout()
        columns.addWidget(_group_box(exposure_rows), 1)
        columns.addWidget(_group_box(focus_rows), 1)

        layout = QtWidgets.QVBoxLayout()
        layout.addLayout(columns)
        for row in button_rows:
            layout.addLayout(row)
        layout.addStretch(1)
        return _tab_widget(layout)

    def _build_auto_tab(self):
        """
        Build the Auto tab as two side-by-side sub-panels -- exposure settings,
        start focus/step size/max steps -- with Acquire/Clear below both, and
        Interrupt below those, spanning the full tab width.
        """
        self.auto_start_spin = AcceptedSpinBox(165, 500, 340, 'Start focus')
        self.auto_step_spin = AcceptedSpinBox(1, 100, 5, 'Step size')
        self.auto_maxsteps_spin = AcceptedSpinBox(2, 100, 12, 'Max steps')
        (
            exposure_rows, self.auto_exptime_spin, self.auto_speed_choice,
            self.auto_binning_choice
        ) = _exposure_field_rows()
        focus_rows = [
            ('Start focus:', self.auto_start_spin),
            ('Step size:', self.auto_step_spin),
            ('Max steps:', self.auto_maxsteps_spin),
        ]
        (
            button_rows, self.auto_acquire_button, self.auto_clear_button,
            self.auto_interrupt_button
        ) = self._build_acquire_clear_rows((
            self.auto_exptime_spin, self.auto_start_spin, self.auto_step_spin,
            self.auto_maxsteps_spin,
        ))

        columns = QtWidgets.QHBoxLayout()
        columns.addWidget(_group_box(exposure_rows), 1)
        columns.addWidget(_group_box(focus_rows), 1)

        layout = QtWidgets.QVBoxLayout()
        layout.addLayout(columns)
        for row in button_rows:
            layout.addLayout(row)
        layout.addStretch(1)
        return _tab_widget(layout)

    def _build_replay_tab(self):
        """
        Build the Replay tab as two side-by-side sub-panels -- on-disk file
        input (data directory, file name prefix and suffix), and the sequence
        to replay: where its focus values come from ("Get focus from:",
        "File OBJECT" -- each exposure's ``OBJECT`` -- or "Entry"), its
        observation numbers ("Obsnum Start:" and "End:"), and the focus grid
        ("Start focus:", "Step size:", "Number of steps:") -- with "Load" and
        "Clear" below both, spanning the full tab width.  Which fields apply
        depends on the focus source; see
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel._update_replay_fields`.
        """
        self.replay_datadir_edit = AcceptedLineEdit('.', 'Data directory', check=_check_directory)
        self.replay_browse_button = QtWidgets.QPushButton('Browse…')
        self.replay_browse_button.clicked.connect(self._on_browse_clicked)
        self.replay_prefix_edit = AcceptedLineEdit('n', 'Prefix')
        self.replay_suffix_edit = AcceptedLineEdit('.fits', 'Suffix')
        self.replay_obsnum_spin = AcceptedSpinBox(0, 999999, 0, 'Obsnum Start')
        self.replay_obsnum_end_spin = AcceptedSpinBox(0, 999999, 4, 'End')
        self.replay_obsnum_end_label = QtWidgets.QLabel('End:')
        self.replay_focus_source_choice = RadioChoice(
            [self.REPLAY_FOCUS_OBJECT, self.REPLAY_FOCUS_ENTRY]
        )
        self.replay_focus_source_choice.chosen.connect(self._update_replay_fields)
        self.replay_start_spin = AcceptedSpinBox(165, 500, 340, 'Start focus')
        self.replay_step_spin = AcceptedSpinBox(1, 100, 5, 'Step size')
        self.replay_nstep_spin = AcceptedSpinBox(3, 100, 5, 'Number of steps')

        datadir_row = QtWidgets.QHBoxLayout()
        datadir_row.addWidget(self.replay_datadir_edit, 1)
        datadir_row.addWidget(self.replay_browse_button)

        # "Data directory" centered above the text box/browse button,
        # rather than a QFormLayout label beside them -- matching the
        # Slew tab's "Starlist" field (see `_build_slew_tab`).
        file_layout = QtWidgets.QVBoxLayout()
        _add_centered_label(file_layout, 'Data directory')
        file_layout.addLayout(datadir_row)
        filename_form = QtWidgets.QFormLayout()
        filename_form.addRow('Prefix:', self.replay_prefix_edit)
        filename_form.addRow('Suffix:', self.replay_suffix_edit)
        file_layout.addLayout(filename_form)
        file_group = QtWidgets.QGroupBox()
        file_group.setLayout(file_layout)
        _tighten_margins(file_group)

        obsnum_row = QtWidgets.QHBoxLayout()
        obsnum_row.addWidget(self.replay_obsnum_spin, 1)
        obsnum_row.addWidget(self.replay_obsnum_end_label)
        obsnum_row.addWidget(self.replay_obsnum_end_spin, 1)
        focus_rows = [
            ('Get focus from:', self.replay_focus_source_choice),
            ('Obsnum Start:', obsnum_row),
            ('Start focus:', self.replay_start_spin),
            ('Step size:', self.replay_step_spin),
            ('Number of steps:', self.replay_nstep_spin),
        ]
        self._replay_focus_group = _group_box(focus_rows)

        self.replay_load_button = QtWidgets.QPushButton('Load')
        self.replay_load_button.clicked.connect(
            self._if_accepted(self._replay_boxes, self.startRequested.emit)
        )
        self.replay_clear_button = self._build_clear_button()

        columns = QtWidgets.QHBoxLayout()
        columns.addWidget(file_group, 1)
        columns.addWidget(self._replay_focus_group, 1)

        layout = QtWidgets.QVBoxLayout()
        layout.addLayout(columns)
        layout.addLayout(_button_row(self.replay_load_button, self.replay_clear_button))
        layout.addStretch(1)
        return _tab_widget(layout)

    def _build_log_tab(self):
        """
        Build the Log tab: a :class:`LogView` repeating the console's log
        output, and nothing else.
        """
        self.log_widget = LogView()

        layout = QtWidgets.QVBoxLayout()
        layout.addWidget(self.log_widget)
        return _tab_widget(layout)

    def _build_help_tab(self):
        """
        Build the Help tab: a single block of short, rich-text usage reminders.
        """
        text = (
            '<b>Slew</b> — move the telescope to a target. Enter RA/Dec '
            'directly, or use "Find nearest..." to search a starlist '
            '(the packaged pointing/focus catalog by default) and fill '
            'them in, then press "Move to Target." "Get Finding Chart" '
            'shows an 18\u2032 survey image around the target in the image '
            'panel (it needs an internet connection), with the CCD field '
            'boxed, to help find the target if it is outside the field. With '
            'the pointer on the chart where the center of your exposure '
            'falls, the box beside it gives the offset that would center the '
            'target.<br><br>'
            '<b>Pointing offset</b> — after a Single exposure, hover over '
            "the star that should be at the center of the image and press 'p'. "
            'A line from the star to the image center shows the offset, which '
            'the Slew tab\'s "Offset by ..." button then applies. Take another '
            'Single exposure to check, and repeat if needed. Once the star is '
            'centered, press "Mark centered" on the Single tab to make the '
            'offset part of the pointing for later targets; a new target '
            'without the mark discards it.<br><br>'
            '<b>Single</b> — take one exposure at the given focus. '
            'Defaults to the best focus of the most recent Grid or Auto '
            'sequence (not a Replay, whose exposures may be from another '
            'night), so acquiring it as-is moves to best focus; '
            'change the value first to test any other focus, or press "Use '
            'current focus" to expose at the focus the telescope is at now. '
            'Each exposure is added to the images already loaded, plotted on '
            'the focus curve, and refit (from three points), so a series of '
            'Single exposures is a focus sequence of its own; the focus value '
            'you enter is never overwritten by these fits. It starts a new '
            'set instead after a move or offset, after a Replay, or if the '
            'binning differs. The FWHM of the displayed image (the mean of '
            'its selected stars) is shown below "Use current focus".<br><br>'
            '<b>Exposure settings</b> (Single, Grid, Auto) — show the '
            "camera's current settings, including changes made from other "
            'programs, and are the same on all three tabs. Choosing a speed '
            'or binning changes the camera immediately; a new exposure time '
            'is sent to the camera when you press Enter.<br><br>'
            '<b>Entry boxes</b> (every tab) — an edit turns the box light '
            'red until you press Enter to accept it (or Esc to undo it). '
            'Accepting a value only sets it for the next command; nothing '
            'moves (only the exposure time goes to the camera at once). A '
            'button that would use a light-red box does nothing and says so '
            'in the Log, and Enter never clicks a button.<br><br>'
            '<b>Grid</b> — step through an evenly spaced focus grid.<br>'
            '<b>Auto</b> — adaptively search for the best focus.<br>'
            '<b>Replay</b> — reprocess an existing set of exposures from disk, '
            'numbered consecutively from Obsnum Start. With "File OBJECT", '
            'each focus value is read from the exposure\'s object name (as '
            'this GUI records it, e.g. "Focusing03: focus=345.0"), up to '
            'Obsnum End; with "Entry", enter the focus grid the sequence was '
            'taken with instead.<br>'
            '<b>Log</b> — the log, as shown in the terminal.<br><br>'
            '<b>Source selection</b> — the brightest star is measured '
            "automatically by default (see the Log for its coordinates); "
            "hover over a different star in the image and press 'm' to "
            'measure that one instead. The marked star is used until you '
            'start a move from the Slew tab (a slew started from another '
            'program does not clear it). Press \'a\' over another star to '
            'add it to the focus curve (or, on a star already there, to '
            'match it again across the exposures), and \'d\' to remove one; '
            'the curve is refit to every selected star. Pressing \'a\' and '
            '\'d\' in turn on a star shows which points are its. Press '
            '\'r\' over the image to fit the whole frame in view '
            'again. The keys work while the image has a light-blue frame '
            '(and the pointer over it is a red crosshair); moving the pointer '
            'onto the image gives it the keys, unless a light-red box is '
            'waiting for Enter. A gray frame means something is running, '
            'and only \'r\' works.<br><br>'
            '<b>Acquire / Load</b> — run the action configured in that '
            'tab. While a Grid, Auto, or Replay sequence runs, the button '
            'shows the step under way (e.g. "Acquiring step 2/5 ...").<br>'
            '<b>Clear</b> — remove all images and FWHM measurements (and a '
            'pending pointing offset). Starting a Grid, Auto, or Replay '
            'sequence also clears them; "Move to Target" and "Offset by ..." '
            'clear them when the next image is taken.<br>'
            '<b>Interrupt</b> — stop a running Grid/Auto sequence between '
            'steps (does not abort the current exposure).<br><br>'
            '<b>Status bar</b> (above the image) — green is ready, yellow '
            'needs attention, red is an error or unavailable (all red '
            'without a telescope connection). Slew: telescope motion '
            'allowed. Track: tracking on. On Target: on target (yellow while '
            'moving). Focus: current focus value; green when the secondary '
            'is locked. Exp: camera ready.'
        )
        label = QtWidgets.QLabel(text)
        label.setWordWrap(True)
        # A QLabel treats its text as plain text by default -- this is
        # what makes it interpret the <b>/<br> tags above as HTML markup
        # instead of displaying them as literal characters.
        label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignTop)

        layout = QtWidgets.QVBoxLayout()
        layout.addWidget(label)
        layout.addStretch(1)
        return _tab_widget(layout)

    # -- public API used by the Controller/MainWindow -----------------------

    def preferred_height_excluding_help(self):
        """
        The tallest *minimum* height among every tab page except Help, plus the
        tab bar -- i.e.  how tall this panel should start out so every
        *interactive* tab displays without scrolling by default.

        Not a hard floor: every tab page is individually scrollable (see
        :func:`~nickel_focus.gui.views.focus_control_panel._tab_widget`), so
        this panel can be shrunk well below this value -- any tab that no longer
        fits just scrolls internally, and the tab bar itself (outside all of
        that scrolling) stays put either way.  Help is excluded because it's a
        large block of static reference text that's taller than every other tab
        combined with the tab bar; sizing the *initial* height around it too
        would waste space under the six shorter tabs every time the window
        opens, for the sake of a tab that's fine to need a scrollbar
        immediately.

        Each candidate tab's *content widget*
        :meth:`PySide6.QtWidgets.QWidget.minimumSizeHint` is used here, not the
        tab page's own (a :class:`PySide6.QtWidgets.QScrollArea`, whose
        :meth:`PySide6.QtWidgets.QWidget.sizeHint` reflects a generically
        "comfortable" size that can run well past what its content actually
        needs -- e.g.  the Log tab's :class:`LogView`,
        which is happy to be much shorter than its
        :meth:`PySide6.QtWidgets.QWidget.sizeHint`, and would otherwise count
        as the tallest tab here).

        Returns
        -------
        :obj:`int`
            Preferred height, in pixels, that fits every tab page except Help
            without scrolling.
        """
        other_tabs = [
            self.slew_tab, self.single_tab, self.grid_tab, self.auto_tab, self.replay_tab,
            self.log_tab
        ]
        tallest_other = max(tab.widget().minimumSizeHint().height() for tab in other_tabs)
        tab_bar_height = self.tabs.tabBar().sizeHint().height()
        # `QTabWidget` reserves a couple more pixels around the page
        # itself (its pane frame) beyond just the tab bar -- without
        # this, the tallest tab ends up a hair short of fitting and gets
        # an unnecessary, barely-there scrollbar (confirmed against the
        # actual rendered tab: a couple of pixels was all it took).
        return tallest_other + tab_bar_height + 4

    def get_focus_sequence_type(self):
        """
        The sequence type for the currently active tab, as ``'grid'``,
        ``'automated'``, or ``'archive'`` -- or ``None`` for any other tab
        (Slew, Single, Log, Help; none of which can have triggered
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.startRequested`
        in the first place).
        """
        tab = self.tabs.currentWidget()
        if tab is self.grid_tab:
            return 'grid'
        if tab is self.auto_tab:
            return 'automated'
        if tab is self.replay_tab:
            return 'archive'
        return None

    def get_focus_sequence_config(self):
        """
        Return the currently active tab's configuration as a :obj:`dict`. Only
        includes keys relevant to that tab -- e.g.  a Grid config has no
        ``datadir``, an Auto config has ``maxsteps`` instead of ``nstep`` --
        matching the CLI arguments of
        :class:`~nickel_focus.scripts.focus.NickelFocus`. Empty for any other
        tab (Slew, Single, Log, Help).
        """
        tab = self.tabs.currentWidget()
        if tab is self.grid_tab:
            return {
                'start': self.grid_start_spin.committed_value(),
                'step': self.grid_step_spin.committed_value(),
                'nstep': self.grid_nstep_spin.committed_value(),
            }
        if tab is self.auto_tab:
            return {
                'start': self.auto_start_spin.committed_value(),
                'step': self.auto_step_spin.committed_value(),
                'maxsteps': self.auto_maxsteps_spin.committed_value(),
            }
        if tab is self.replay_tab:
            source = self.replay_focus_source_choice.current()
            return {
                'datadir': Path(self.replay_datadir_edit.committed_value()),
                'prefix': self.replay_prefix_edit.committed_value(),
                'suffix': self.replay_suffix_edit.committed_value(),
                'focus_source': 'object' if source == self.REPLAY_FOCUS_OBJECT else 'entry',
                'obsnum': self.replay_obsnum_spin.committed_value(),
                'obsnum_end': self.replay_obsnum_end_spin.committed_value(),
                'start': self.replay_start_spin.committed_value(),
                'step': self.replay_step_spin.committed_value(),
                'nstep': self.replay_nstep_spin.committed_value(),
            }
        return {}

    def _exposure_widgets(self):
        """The ``(exptime_spin, speed_choice, binning_choice)`` of Single, Grid, and Auto."""
        return (
            (self.single_exptime_spin, self.single_speed_choice, self.single_binning_choice),
            (self.grid_exptime_spin, self.grid_speed_choice, self.grid_binning_choice),
            (self.auto_exptime_spin, self.auto_speed_choice, self.auto_binning_choice),
        )

    def get_exposure_config(self):
        """
        Return the currently active tab's exposure settings as a :obj:`dict`
        with keys ``exptime`` (:obj:`float`), ``speed``, ``binning``
        (:obj:`str`) -- passed to
        :meth:`~nickel_focus.services.nscicam.ExposureConfig.configure` before a live
        exposure.  The exposure time is the committed one: an edit that hasn't
        been entered is ignored.  Empty for any tab other than Single, Grid, or
        Auto, since those are the only ones that take new exposures.
        """
        tab = self.tabs.currentWidget()
        if tab is self.single_tab:
            exptime, speed, binning = (
                self.single_exptime_spin, self.single_speed_choice, self.single_binning_choice
            )
        elif tab is self.grid_tab:
            exptime, speed, binning = (
                self.grid_exptime_spin, self.grid_speed_choice, self.grid_binning_choice
            )
        elif tab is self.auto_tab:
            exptime, speed, binning = (
                self.auto_exptime_spin, self.auto_speed_choice, self.auto_binning_choice
            )
        else:
            return {}
        return {
            'exptime': exptime.committed_value(), 'speed': speed.current(),
            'binning': binning.current()
        }

    def set_exposure_config(self, config):
        """
        Set the exposure fields on every tab that takes exposures (Single, Grid,
        Auto) -- e.g. to the camera's current settings.  An exposure time set
        this way is committed (see :class:`ExposureTimeSpinBox`), discarding
        any uncommitted edit.  Nothing is emitted.

        Parameters
        ----------
        config : :obj:`dict`
            Any subset of the keys returned by
            :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.get_exposure_config`:
            ``exptime`` (:obj:`float`), ``speed``, ``binning`` (:obj:`str`).
            Missing keys are left unchanged.

        Returns
        -------
        :obj:`list`
            The keys (``speed``/``binning``) whose value wasn't one of the
            options, and so was added as a new button.  An ``exptime``
            outside the field's range is clamped to it rather than reported.
        """
        exposure_widgets = self._exposure_widgets()
        added = []
        for key, index in (('speed', 1), ('binning', 2)):
            if key in config and exposure_widgets[0][index].button(config[key]) is None:
                added.append(key)
                for widgets in exposure_widgets:
                    widgets[index].add_option(config[key])
        for exptime_spin, speed_choice, binning_choice in exposure_widgets:
            if 'exptime' in config:
                exptime_spin.set_committed_value(config['exptime'])
            if 'speed' in config:
                speed_choice.set_current(config['speed'])
            if 'binning' in config:
                binning_choice.set_current(config['binning'])
        return added

    def set_hardware_tabs_enabled(self, enabled):
        """
        Enable or disable the four tabs that need a live ``ktl`` connection to
        do anything (Slew, Single, Grid, Auto) -- called once from
        :meth:`~nickel_focus.gui.controller.Controller.__init__` (see there for
        how ``enabled`` is decided). This is a one-time, ``ktl``-availability
        toggle, independent of
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_running`'s
        per-action running state.

        Disabling a tab via :meth:`PySide6.QtWidgets.QTabWidget.setTabEnabled`
        grays it out and disables every widget on it, so it stays visible but
        can't be clicked into or interacted with; the Replay tab -- the only one
        that works with no ``ktl`` connection at all -- is left alone, and
        becomes the tab shown when the window first opens.

        Parameters
        ----------
        enabled : :obj:`bool`
            Whether the four ``ktl``-driven tabs should be enabled.
        """
        for tab in (self.slew_tab, self.single_tab, self.grid_tab, self.auto_tab):
            self.tabs.setTabEnabled(self.tabs.indexOf(tab), enabled)
        if not enabled:
            self.tabs.setCurrentWidget(self.replay_tab)

    def set_running(self, running):
        """Toggle widget states for whether an action is currently running."""
        self._running = running
        for widget in self._config_widgets:
            widget.setEnabled(not running)
        for button in self._acquire_buttons + self._clear_buttons:
            button.setEnabled(not running)
        for button in self._interrupt_buttons:
            button.setEnabled(running)
        self._update_offset_button()
        self._update_replay_fields()

    def _update_replay_fields(self, *_):
        """
        Enable only the Replay fields that apply to its focus source, and none
        while anything is running: with "File OBJECT", the ending Obsnum (the
        focus values are read from the exposures); with "Entry", the focus
        grid (start focus, step size, number of steps, which also give the
        number of exposures).  Also the slot for the focus source's
        :attr:`RadioChoice.chosen`.
        """
        entry = self.replay_focus_source_choice.current() == self.REPLAY_FOCUS_ENTRY
        form = self._replay_focus_group.layout()
        for spin in (self.replay_start_spin, self.replay_step_spin, self.replay_nstep_spin):
            spin.setEnabled(entry and not self._running)
            form.labelForField(spin).setEnabled(entry and not self._running)
        for widget in (self.replay_obsnum_end_spin, self.replay_obsnum_end_label):
            widget.setEnabled(not entry and not self._running)

    def show_pointing_offset(self, text):
        """
        Show a pending pointing offset on the Slew tab's offset button, e.g.
        ``'Offset by 12.3″ E, 4.5″ N'``, enabling it while nothing is running;
        or, with ``text`` None, return it to
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.NO_POINTING_OFFSET`
        and disable it.

        Parameters
        ----------
        text : :obj:`str` or None
            The offset, already formatted (see
            :meth:`~nickel_focus.pointing.PointingOffset.text`), or None if
            no offset is pending.
        """
        self._offset_pending = text is not None
        self.slew_offset_button.setText(
            self.NO_POINTING_OFFSET if text is None else f'Offset by {text}'
        )
        self._update_offset_button()

    def set_mark_centered_available(self, available):
        """
        Enable the Single tab's "Mark centered" button (while nothing is
        running), or disable it.  The Controller decides when marking makes
        sense: after a pointing offset, while the telescope is still offset.

        Parameters
        ----------
        available : :obj:`bool`
            Whether the target can be marked centered.
        """
        self._mark_available = available
        self._update_offset_button()

    def _update_offset_button(self):
        """
        Enable the offset button only with an offset pending, and the "Mark
        centered" button only when marking is available, each only while
        nothing is running.
        """
        self.slew_offset_button.setEnabled(self._offset_pending and not self._running)
        self.single_mark_button.setEnabled(self._mark_available and not self._running)

    def show_sequence_progress(self, sequence_type, step, total=None):
        """
        Show a running sequence's progress on its tab's (disabled) start
        button: ``'Acquiring step 2/5 ...'`` on Grid's Acquire,
        ``'Acquiring step 2 ...'`` on Auto's, or ``'Loading image 2/5 ...'``
        on Replay's Load.  See :meth:`reset_sequence_progress`.

        Parameters
        ----------
        sequence_type : :obj:`str`
            ``'grid'``, ``'automated'``, or ``'archive'`` (see
            :meth:`get_focus_sequence_type`).
        step : :obj:`int`
            The step under way, from 1.
        total : :obj:`int`, optional
            The number of steps, if known.
        """
        button, verb = {
            'grid': (self.grid_acquire_button, 'Acquiring step'),
            'automated': (self.auto_acquire_button, 'Acquiring step'),
            'archive': (self.replay_load_button, 'Loading image'),
        }[sequence_type]
        count = f'{step}' if total is None else f'{step}/{total}'
        button.setText(f'{verb} {count} ...')

    def set_finding_chart_progress(self, retrieving):
        """
        Label the Slew tab's finding-chart button ``'Getting finding chart
        ...'`` while one is being retrieved, and ``'Get Finding Chart'``
        otherwise.  (Like every action button, it's disabled while anything
        runs; see :meth:`set_running`.)
        """
        self.slew_chart_button.setText(
            'Getting finding chart ...' if retrieving else self.FINDING_CHART_TEXT
        )

    def reset_sequence_progress(self):
        """Return the Grid, Auto, and Replay start buttons to "Acquire" and "Load"."""
        self.grid_acquire_button.setText('Acquire')
        self.auto_acquire_button.setText('Acquire')
        self.replay_load_button.setText('Load')

    def set_stopping(self):
        """
        Reflect an Interrupt request that hasn't taken effect yet (the running
        sequence only stops once the current step -- focus move, exposure,
        and measurement -- is complete): disable the Interrupt buttons until
        it does.
        """
        for button in self._interrupt_buttons:
            button.setEnabled(False)

    def set_current_position(self, ra_text, dec_text):
        """
        Update the Slew tab's live "current position" display: the
        telescope's actual position, in the same (catalog) frame as the
        target fields.

        Parameters
        ----------
        ra_text : :obj:`str`
            The telescope's current right ascension, already formatted for
            display (e.g.  ``'05:30:00'``) -- formatting an `Angle` is the
            Controller's job, not this passive view's.
        dec_text : :obj:`str`
            The telescope's current declination, formatted the same way.
        """
        self.slew_current_ra_label.setText(ra_text)
        self.slew_current_dec_label.setText(dec_text)

    def show_nearest_target(self, ra_text, dec_text, name):
        """
        Populate the Slew tab's target Name and RA/Dec fields with a found
        nearest target.

        Parameters
        ----------
        ra_text : :obj:`str`
            The nearest target's right ascension, already formatted for display.
        dec_text : :obj:`str`
            The nearest target's declination, already formatted for display.
        name : :obj:`str`
            The nearest target's name, from its catalog.
        """
        self.slew_target_name_edit.setText(name)
        self.slew_target_ra_edit.setText(ra_text)
        self.slew_target_dec_edit.setText(dec_text)

    def get_target_name(self):
        """
        The Slew tab's accepted target name (filled in by "Find nearest ...",
        possibly edited, and cleared when typed target coordinates are
        accepted), or None if it's empty.
        """
        name = self.slew_target_name_edit.committed_value().strip()
        return name or None

    def get_target_coordinates(self):
        """The Slew tab's target ``(ra_text, dec_text)``, as accepted (see :class:`_AcceptedEdit`)."""
        return (
            self.slew_target_ra_edit.committed_value(),
            self.slew_target_dec_edit.committed_value(),
        )

    def set_single_focus(self, focus_value):
        """
        Set the Single tab's focus value -- rounded, since it's a whole-unit
        telescope position (and clamped to the field's range).
        """
        self.single_focus_spin.setValue(round(focus_value))

    def set_current_focus(self, text):
        """
        Show the telescope's current focus beside the Single tab's "Use
        current focus" button, e.g. ``'Focus 345.2'``, or with ``text`` None,
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.NO_CURRENT_FOCUS`.

        Parameters
        ----------
        text : :obj:`str` or None
            The current focus, already formatted, or None if there is none.
        """
        self.single_current_focus_label.setText(self.NO_CURRENT_FOCUS if text is None else text)

    def set_single_fwhm(self, pixels, arcsec):
        """
        Show the displayed exposure's FWHM (the mean over its selected
        stars) below "Use current focus", e.g. ``'FWHM: 3.21 (pix); 1.07
        (arcsec)'``.  Either value may be None (not measured, or the binning
        is unknown), shown as ``—``; with both None (e.g. nothing displayed)
        the label reads ``'FWHM: — (pix); — (arcsec)'``.

        Parameters
        ----------
        pixels : :obj:`float` or None
            The FWHM in pixels.
        arcsec : :obj:`float` or None
            The FWHM in arcseconds.
        """
        def text(value):
            return '—' if value is None else f'{value:.2f}'

        self.single_fwhm_label.setText(f'FWHM: {text(pixels)} (pix); {text(arcsec)} (arcsec)')

    def show_best_focus(self, best_focus):
        """
        Set a completed live (Grid or Auto) sequence's fitted best focus as
        the Single tab's default focus value -- rounded, since a focus value
        is a whole-unit telescope position even though the fit itself can
        land on a fractional one.  A Replay's best focus, and refits after a
        single exposure or after adding or removing a star, don't call this,
        so a value typed for the next exposure is kept.

        Parameters
        ----------
        best_focus : :obj:`float`
            The fitted best focus.
        """
        self.single_focus_spin.setValue(round(best_focus))

    def append_log_line(self, text):
        """
        Append one log record, as the console's formatter wrote it, to the Log
        tab (see :meth:`LogView.append_text`).

        Parameters
        ----------
        text : :obj:`str`
            The formatted record (possibly several lines, e.g. a traceback).
        """
        self.log_widget.append_text(text)

    # -- internals ----------------------------------------------------------

    def _on_browse_clicked(self):
        """
        Slot for the
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.replay_browse_button`
        ``clicked`` signal: open the native OS directory picker and, unless the
        user cancels (signaled by an empty string, not ``None``), fill it into
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.replay_datadir_edit`.
        """
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            self, 'Select archive directory', self.replay_datadir_edit.text()
        )
        if directory != '':
            self.replay_datadir_edit.setText(directory)

    def _on_slew_browse_clicked(self):
        """
        Slot for the
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.slew_browse_button`
        ``clicked`` signal: open the native OS file picker and, unless the user
        cancels (signaled by an empty string, not ``None``), fill the selected
        path into
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.slew_file_edit`.
        """
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, 'Select starlist file', self.slew_file_edit.text()
        )
        if path != '':
            self.slew_file_edit.setText(path)
