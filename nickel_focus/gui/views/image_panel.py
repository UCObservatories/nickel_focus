"""
Interactive display of the exposures in a focus sequence, including selection
of the source to measure.
"""
import bisect

from matplotlib import patches
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from astropy.visualization import (
    ImageNormalize, ZScaleInterval, MinMaxInterval, LinearStretch, SqrtStretch, LogStretch,
    AsinhStretch,
)

from nickel_focus import pointing
from nickel_focus.focus import STAMP_SIZE_FWHM
from nickel_focus.gui.qt import QtCore, QtGui, QtWidgets


class ElidingComboBox(QtWidgets.QComboBox):
    """
    A combo box for entries that may be longer than it is wide.

    - The closed box shows its current entry shortened in the *middle* (with
      "…") to fit its width, so both ends -- e.g. a file name and a focus value
      -- stay visible.
    - The open list is widened to fit the longest entry, even past the box.
    - Hovering over the box shows its full current entry as a tooltip.
    """

    def paintEvent(self, event):
        painter = QtWidgets.QStylePainter(self)
        option = QtWidgets.QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QtWidgets.QStyle.ComplexControl.CC_ComboBox, option)
        field = self.style().subControlRect(
            QtWidgets.QStyle.ComplexControl.CC_ComboBox, option,
            QtWidgets.QStyle.SubControl.SC_ComboBoxEditField, self
        )
        option.currentText = self.fontMetrics().elidedText(
            option.currentText, QtCore.Qt.TextElideMode.ElideMiddle, field.width()
        )
        painter.drawControl(QtWidgets.QStyle.ControlElement.CE_ComboBoxLabel, option)

    def showPopup(self):
        view = self.view()
        scroll_bar = view.verticalScrollBar().sizeHint().width()
        view.setMinimumWidth(view.sizeHintForColumn(0) + 2 * view.frameWidth() + scroll_bar)
        super().showPopup()

    def event(self, event):
        if event.type() == QtCore.QEvent.Type.ToolTip:
            if self.currentText():
                QtWidgets.QToolTip.showText(event.globalPos(), self.currentText(), self)
            else:
                QtWidgets.QToolTip.hideText()
            return True
        return super().event(event)


CROSSHAIR_SIZE = 25
"""The red crosshair pointer's size, in (logical) pixels; odd, so it has a center pixel."""

CROSSHAIR_WIDTH = 2
"""The width of the red crosshair's lines, in (logical) pixels."""

CROSSHAIR_COLOR = '#ff0000'
"""The red crosshair pointer's color: pure red, drawn fully opaque."""

CROSSHAIR_GAP = 3
"""
The radius, in pixels, of the gap at the red crosshair's center, so the
pixel it points at isn't hidden.
"""


def crosshair_cursor(device_pixel_ratio=1.):
    """
    The image's pointer while every key works: a red crosshair,
    :data:`CROSSHAIR_SIZE` pixels across, with :data:`CROSSHAIR_WIDTH` lines
    and a small gap at its center (:data:`CROSSHAIR_GAP`), the center pixel
    being the pointer's hot spot.  Needs a running
    :class:`PySide6.QtWidgets.QApplication`.

    Parameters
    ----------
    device_pixel_ratio : :obj:`float`, optional
        The display's physical pixels per logical pixel (e.g. 2 on a Mac's
        high-resolution display).  The crosshair is drawn at that (rounded)
        resolution, so it's sharp there; at 1 it's drawn pixel for pixel.
        (A higher-resolution image on a display that doesn't scale cursors,
        e.g. X11, would appear larger, with its hot spot away from its
        visible center.)

    Returns
    -------
    :class:`PySide6.QtGui.QCursor`
    """
    scale = max(1, round(device_pixel_ratio))
    size = CROSSHAIR_SIZE * scale
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    # Every pixel drawn fully opaque: no antialiased (partly transparent) edges.
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
    pen = QtGui.QPen(QtGui.QColor(CROSSHAIR_COLOR))
    pen.setWidthF(CROSSHAIR_WIDTH * scale)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.FlatCap)
    painter.setPen(pen)
    # Centered so the lines cover whole pixels: those starting at the hot
    # spot (the center pixel), CROSSHAIR_WIDTH of them.
    hot = CROSSHAIR_SIZE // 2
    middle = (hot + CROSSHAIR_WIDTH / 2) * scale
    gap = (CROSSHAIR_GAP + 0.5) * scale
    for start, end in ((0, middle - gap), (middle + gap, size)):
        painter.drawLine(QtCore.QPointF(start, middle), QtCore.QPointF(end, middle))
        painter.drawLine(QtCore.QPointF(middle, start), QtCore.QPointF(middle, end))
    painter.end()
    if scale > 1:
        pixmap.setDevicePixelRatio(scale)
    return QtGui.QCursor(pixmap, hot, hot)


class ImagePanel(QtWidgets.QWidget):
    """
    Shows the exposures collected by a focus sequence, one at a time.

    Baseline interactions: pan via scroll bars, wheel zoom, the 'r' key
    (lowercase only) to return to a fit-to-view zoom, and a stretch selector
    (at the right of the top row, which the exposure drop-down otherwise
    fills).  Each selected star is boxed (4 x its FWHM; see
    :data:`~nickel_focus.focus.STAMP_SIZE_FWHM`) -- red normally,
    yellow (with an "Outlier centroid" label) if its position is an outlier.
    The stars come from
    :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.set_star_boxes`;
    an exposure it doesn't cover has its own measured source
    (:attr:`~nickel_focus.focus.StepResult.centroid`, with
    :attr:`~nickel_focus.focus.StepResult.is_outlier`) boxed.  An exposure
    that couldn't be measured is shown without a box.  A drop-down lists
    every exposure added so far, always kept sorted by focus value, and tracks
    the most recently *added* exposure until the user manually picks a different
    one, so browsing older exposures isn't interrupted by new ones arriving --
    note that "most recently
    added" is not the same as "highest focus value," since an adaptive
    (:class:`~nickel_focus.focus.AutomatedFocusSequence`) run doesn't acquire
    focus values in order.  An exposure added with ``show=True`` (e.g. a
    single exposure the user asked for) is displayed regardless.  Every
    change of the displayed exposure is announced with
    :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.displayedResultChanged`.

    Hovering over a displayed source and pressing 'm' emits
    :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.sourceSelected` with
    the data coordinates under the cursor, but only while
    :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.set_selection_enabled`
    has been called with ``True`` -- gating that on whether a sequence is
    currently running is the Controller's job, not this panel's.  A key press
    rather than a plain click is deliberate: on macOS, clicking an unfocused
    window both refocuses it *and* is delivered to whatever's under the cursor,
    so a stray click meant only to bring the window forward was enough to kick
    off a reanalysis.

    Pressing 'a' or 'd' the same way emits
    :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.starAdded` or
    :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.starRemoved`, to add
    the star under the cursor to the focus curve or remove it.

    Pressing 'p' the same way (also only while selection is enabled) emits
    :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.pointingStarSelected`,
    marking the star that should be at the center of the image.  A pending
    pointing offset (see
    :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.show_pointing_offset`)
    is drawn on every exposure the same size as the one it was measured on
    (e.g. all of a sequence's, since they share the field): a cyan line from
    the star (a circle) to the image center (a cross), labeled with the
    offset -- above the star, or below it if the star is south of (below)
    the center, so the label never crosses the line.

    Recentering ('r') always fits the whole frame; it doesn't center on the
    measured source.  Unlike 'm' and 'p', it works whether or not a sequence
    is running.

    The keys reach the image only while it has the keyboard.  It takes the
    keyboard when the pointer enters it (or it's clicked), unless an entry
    box with an edit that hasn't been accepted has it.  A thin frame around
    the image shows the state (see :meth:`key_state`): light blue while
    every key works, gray while only 'r' does (something is running), and
    none while the keys go elsewhere.  While every key works, the pointer
    over the image is a red crosshair (see :func:`crosshair_cursor`).

    While the mouse is over the image, a small readout just below and to the
    right of the pointer shows the pixel under it and that pixel's *raw* value
    (:attr:`~nickel_focus.focus.StepResult.raw`, before background
    subtraction), as ``x, y: value``.  Pixel coordinates are 0-based, like
    the measured centroids, 'm' selection, and Log messages (so one less
    than FITS and DS9 give).  Near the canvas's right or bottom edge the
    readout moves to the other side of the pointer so it stays fully visible.
    It hides when the pointer leaves the image, and whenever the view or the
    displayed exposure changes, until the mouse next moves.
    """

    #: Emitted with the ``(x, y)`` data coordinates under the cursor when 'm' is
    #: pressed, only while selection is enabled (see
    #: :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.set_selection_enabled`).
    sourceSelected = QtCore.Signal(float, float)

    #: Emitted with the ``(x, y)`` data coordinates under the cursor when 'p' is
    #: pressed, only while selection is enabled (see
    #: :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.set_selection_enabled`).
    pointingStarSelected = QtCore.Signal(float, float)

    #: Emitted with the ``(x, y)`` data coordinates under the cursor when 'a' is
    #: pressed, only while selection is enabled.
    starAdded = QtCore.Signal(float, float)

    #: Emitted with the ``(x, y)`` data coordinates under the cursor when 'd' is
    #: pressed, only while selection is enabled.
    starRemoved = QtCore.Signal(float, float)

    #: Emitted with the newly displayed :class:`~nickel_focus.focus.StepResult`
    #: whenever it changes (a new or picked exposure, or an updated
    #: measurement of it), or with None when the panel is cleared.
    displayedResultChanged = QtCore.Signal(object)

    POINTING_COLOR = 'cyan'

    CCD_BOX_COLOR = 'lime'
    """The color of the CCD's field of view drawn on the finding chart."""

    KEY_BORDER_WIDTH = 2
    """The width, in pixels, of the frame around the image (see :meth:`key_state`)."""

    KEY_BORDER_COLORS = {
        'active': '#8ab6e8',      # light blue: every key works
        'busy': '#b0b0b0',        # gray: only 'r' works while something runs
        'inactive': 'transparent',
    }
    """The frame's color for each :meth:`key_state`."""
    """The color of a pending pointing offset's line, markers, and label."""

    #: Available stretch options, by name, as callables returning an
    #: `astropy.visualization.ImageNormalize` for a given data array.
    #: The non-linear options (Sqrt/Log/Asinh) pair `ZScaleInterval`'s
    #: already-good limits with a different stretch curve, to bring out
    #: faint structure (Sqrt/Asinh) or compress a large dynamic range
    #: (Log), without needing a separate interval choice for each. Kept
    #: to short, single-word names -- a longer combo entry (e.g.
    #: "ZScale + Sqrt") widens the whole combo box, and with it the
    #: window's minimum width, enough to overflow a smaller screen.
    EXPOSURE_MIN_CHARACTERS = 3
    """
    The exposure drop-down's minimum width, in characters.  Its width doesn't
    depend on its entries; beyond this minimum it takes whatever room the row
    has.  Kept small so it never sets the window's minimum width.
    """

    READOUT_OFFSET = 18
    """
    Distance, in screen pixels, from the mouse pointer to the near corner of
    the pixel-value readout, horizontally and vertically.  Large enough to
    clear the arrow pointer, and to keep the corner off the crosshair's
    center (its arms reach :data:`CROSSHAIR_SIZE` // 2 pixels from it).
    """

    STRETCHES = {
        'ZScale': lambda data: ImageNormalize(
            data, interval=ZScaleInterval(), stretch=LinearStretch()
        ),
        'Min/Max': lambda data: ImageNormalize(
            data, interval=MinMaxInterval(), stretch=LinearStretch()
        ),
        'Sqrt': lambda data: ImageNormalize(
            data, interval=ZScaleInterval(), stretch=SqrtStretch()
        ),
        'Log': lambda data: ImageNormalize(
            data, interval=ZScaleInterval(), stretch=LogStretch()
        ),
        'Asinh': lambda data: ImageNormalize(
            data, interval=ZScaleInterval(), stretch=AsinhStretch()
        ),
    }

    def __init__(self, parent=None):
        super().__init__(parent)

        self._results = []          # StepResults, kept sorted by focus_value
        self._latest_result = None  # most recently *added* result (acquisition order)
        self._current = None        # currently displayed result
        self._chart = None          # the finding chart (see set_finding_chart), or None
        self._showing_chart = False  # whether the finding chart is displayed
        self._data_shape = None     # (ny, nx) of the currently displayed frame
        self._zoom = 1.0
        self._stretch_name = next(iter(self.STRETCHES))
        self._selection_enabled = False
        self._pointing_offset = None  # the pending pointing.PointingOffset, or None
        # The selected stars to box, by exposure path (see set_star_boxes);
        # an exposure not in it has its own measured source boxed.
        self._star_boxes = None
        self._crosshair = None  # the crosshair pointer, made when first needed

        self.figure = Figure(figsize=(5, 5))
        # No ticks/labels/title are ever drawn (the exposure/focus value
        # is already in the drop-down above), so the image can fill the
        # whole figure instead of leaving matplotlib's default margins.
        self.figure.subplots_adjust(left=0, right=1, bottom=0, top=1)
        self.canvas = FigureCanvasQTAgg(self.figure)
        # Needed to actually receive the 'm' key press below.
        self.canvas.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.ax = self.figure.add_subplot(111)
        self.ax.set_xticks([])
        self.ax.set_yticks([])
        # `imshow`'s equal aspect ratio shrinks the axes to fit the frame;
        # anchoring them to the top ('N') keeps the image directly under
        # the Exposure row above it, instead of centering it with a blank
        # band above (and below) whenever the frame's shape doesn't match
        # the canvas's. `ax.clear()` doesn't reset the anchor, so this only
        # needs to be set once.
        self.ax.set_anchor('N')

        self.exposure_combo = ElidingComboBox()
        # The combo box's width must not follow its entries (whose object
        # names can be long): size it from a fixed number of characters
        # instead, and let the layout's stretch give it the rest of the row.
        # A long entry is shortened in the middle (see ElidingComboBox).
        self.exposure_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.exposure_combo.setMinimumContentsLength(self.EXPOSURE_MIN_CHARACTERS)
        self.stretch_combo = QtWidgets.QComboBox()
        self.stretch_combo.addItems(list(self.STRETCHES))
        self.stretch_combo.setToolTip('Image stretch')

        # The pixel-value readout: a child of the canvas, so it floats over
        # the image and moving it never redraws the figure.  It ignores the
        # mouse, so it can't intercept the canvas's own mouse events.
        self.readout = QtWidgets.QLabel(self.canvas)
        self.readout.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # The same fixed-width font as the Log tab.
        readout_font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        readout_font.setStyleHint(QtGui.QFont.StyleHint.Monospace)
        readout_font.setFixedPitch(True)
        self.readout.setFont(readout_font)
        self.readout.setStyleSheet(
            'QLabel { background-color: rgba(0, 0, 0, 180); color: white;'
            ' border: 1px solid rgba(255, 255, 255, 120); padding: 1px 4px; }'
        )
        self.readout.hide()

        self.h_scroll = QtWidgets.QScrollBar(QtCore.Qt.Orientation.Horizontal)
        self.v_scroll = QtWidgets.QScrollBar(QtCore.Qt.Orientation.Vertical)

        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel('Exposure:'))
        # The trailing 1 is a *stretch factor*: when this row is given
        # more width than its widgets need, QHBoxLayout hands the extra
        # space to whichever widgets have a nonzero factor, in
        # proportion to it. Every other widget here defaults to 0 (no
        # extra space), so the combo box is the only one that grows.
        top.addWidget(self.exposure_combo, 1)
        top.addWidget(self.stretch_combo)

        # A thin frame around the image shows whether the keys work (see
        # key_state); the frame's own margin is the border's width.
        self.canvas_frame = QtWidgets.QFrame()
        self.canvas_frame.setObjectName('imageFrame')
        frame_layout = QtWidgets.QVBoxLayout(self.canvas_frame)
        frame_layout.setContentsMargins(*[self.KEY_BORDER_WIDTH] * 4)
        frame_layout.addWidget(self.canvas)
        self.canvas.installEventFilter(self)
        self._update_key_indicator()

        grid = QtWidgets.QGridLayout()
        grid.addWidget(self.canvas_frame, 0, 0)
        grid.addWidget(self.v_scroll, 0, 1)
        grid.addWidget(self.h_scroll, 1, 0)

        # Passing `self` to the constructor both creates this layout and
        # immediately calls `self.setLayout(...)` with it -- equivalent
        # to (and just a shorthand for) creating it plain and calling
        # `setLayout` afterward, as the panels built from bare `QWidget`s
        # elsewhere in this codebase do. `top`/`grid` above are added as
        # *nested* sub-layouts, not widgets -- layouts, like widgets,
        # can contain other layouts to build up more complex
        # arrangements than a single row/column/grid alone could.
        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(grid)

        # Ordinary Qt signal/slot connections (see gui/controller.py for
        # more on what that means).
        self.exposure_combo.currentIndexChanged.connect(self._on_combo_changed)
        self.stretch_combo.currentTextChanged.connect(self._on_stretch_changed)
        self.h_scroll.valueChanged.connect(self._on_scroll)
        self.v_scroll.valueChanged.connect(self._on_scroll)
        # `mpl_connect` is matplotlib's *own* callback registry, not a
        # Qt signal -- the embedded figure's mouse/keyboard events don't
        # become Qt signals, so matplotlib-specific events (like a plot
        # scroll or a key press while the canvas has focus) need
        # matplotlib's own connection mechanism instead of `.connect()`.
        self.canvas.mpl_connect('scroll_event', self._on_wheel_zoom)
        self.canvas.mpl_connect('key_press_event', self._on_key_press)
        self.canvas.mpl_connect('motion_notify_event', self._on_mouse_move)
        self.canvas.mpl_connect('axes_leave_event', self._hide_readout)
        self.canvas.mpl_connect('figure_leave_event', self._hide_readout)

    # -- public API used by the Controller -------------------------------

    @property
    def current_result(self):
        """The displayed :class:`~nickel_focus.focus.StepResult`, or None."""
        return self._current

    def show_pointing_offset(self, offset):
        """
        Draw a pending pointing offset (a
        :class:`~nickel_focus.pointing.PointingOffset`), replacing any earlier
        one.  It's drawn on whichever exposure is displayed, as long as that
        exposure is the same size as the one it was measured on (so the star
        and center positions apply to it).
        """
        self._pointing_offset = offset
        if self._displaying():
            self._render(reset_view=False)

    def set_star_boxes(self, boxes):
        """
        Set the selected stars to box on each exposure, replacing any earlier
        set, and redraw.

        Parameters
        ----------
        boxes : :obj:`dict`
            For each exposure's path, its selected stars: objects with
            ``centroid``, ``fwhm``, and ``is_outlier`` (e.g.
            :class:`~nickel_focus.selection.StarPoint`), possibly none.  An
            exposure missing from it has its own measured source boxed.
        """
        self._star_boxes = boxes
        if self._displaying():
            self._render(reset_view=False)

    def clear_pointing_offset(self):
        """Remove the pending pointing offset, if any, from the display."""
        if self._pointing_offset is None:
            return
        self._pointing_offset = None
        if self._displaying():
            self._render(reset_view=False)

    def set_selection_enabled(self, enabled):
        """
        Enable or disable source selection with the 'm' key, and pointing-star
        selection with the 'p' key. The Controller is
        responsible for calling this appropriately (enabled before a
        sequence/single exposure starts or after one finishes, disabled while
        one is running).
        """
        self._selection_enabled = bool(enabled)
        self._update_key_indicator()

    def key_state(self):
        """
        Whether the image's keys work: ``'active'`` -- the image has the
        keyboard and every key works; ``'busy'`` -- it has the keyboard, but
        only 'r' works, since selection is disabled (something is running);
        or ``'inactive'`` -- the keys go elsewhere.
        """
        if not self.canvas.hasFocus():
            return 'inactive'
        return 'active' if self._selection_enabled and not self._showing_chart else 'busy'

    def eventFilter(self, watched, event):
        """
        Watch the canvas: update the key indicator when it gains or loses the
        keyboard, and give it the keyboard when the pointer enters it (see
        :meth:`_take_focus_on_hover`).
        """
        # While the panel is being destroyed, Qt may still deliver events
        # (e.g. losing focus) after its Python attributes are gone.
        canvas = getattr(self, 'canvas', None)
        if canvas is not None and watched is canvas and hasattr(self, 'canvas_frame'):
            kind = event.type()
            if kind in (QtCore.QEvent.Type.FocusIn, QtCore.QEvent.Type.FocusOut):
                self._update_key_indicator()
            elif kind == QtCore.QEvent.Type.Enter:
                self._take_focus_on_hover()
        return super().eventFilter(watched, event)

    def _take_focus_on_hover(self):
        """
        Give the canvas the keyboard, so the keys work without a click --
        unless the widget that has it holds an edit that hasn't been
        accepted (an entry box shown light red, which has an ``is_pending``
        method), whose next keystrokes are surely meant for it.
        """
        widget = QtWidgets.QApplication.focusWidget()
        for candidate in (widget, None if widget is None else widget.parentWidget()):
            is_pending = getattr(candidate, 'is_pending', None)
            if callable(is_pending) and is_pending():
                return
        self.canvas.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)

    def _update_key_indicator(self):
        """
        Show :meth:`key_state`: the frame around the image in
        :attr:`KEY_BORDER_COLORS`, and a red crosshair pointer over the image
        (see :func:`crosshair_cursor`) while every key works (an arrow
        otherwise).
        """
        state = self.key_state()
        self.canvas_frame.setStyleSheet(
            f'QFrame#imageFrame {{ border: {self.KEY_BORDER_WIDTH}px solid '
            f'{self.KEY_BORDER_COLORS[state]}; }}'
        )
        if state == 'active':
            if self._crosshair is None:
                self._crosshair = crosshair_cursor(self.canvas.devicePixelRatioF())
            self.canvas.setCursor(self._crosshair)
        else:
            self.canvas.setCursor(QtCore.Qt.CursorShape.ArrowCursor)

    @staticmethod
    def exposure_label(result):
        """
        The exposure drop-down's entry for ``result``: the file name and the
        exposure's object name (e.g. ``'n3246.fits - Pointing12: focus=345.0'``),
        or, if the file records none, its focus value instead.
        """
        detail = result.object_name or f'focus={result.focus_value:.1f}'
        return f'{result.exposure.name} - {detail}'

    def add_result(self, result, show=False):
        """
        Add a newly-collected :class:`~nickel_focus.focus.StepResult` to the
        exposure drop-down, inserted to keep it sorted by focus value, and
        display it if ``show`` is True or this panel is currently tracking the
        most recently added exposure (see the class docstring).
        """
        # Looking at the finding chart counts as browsing.
        tracking_latest = show or (
            not self._showing_chart
            and (self._current is None or self._current is self._latest_result)
        )

        focus_values = [r.focus_value for r in self._results]
        insert_at = bisect.bisect_right(focus_values, result.focus_value)
        self._results.insert(insert_at, result)
        self._latest_result = result

        self.exposure_combo.blockSignals(True)
        self.exposure_combo.insertItem(insert_at + self._chart_entries(), self.exposure_label(result))
        if tracking_latest:
            self.exposure_combo.setCurrentIndex(insert_at + self._chart_entries())
        self.exposure_combo.blockSignals(False)

        if tracking_latest:
            self.show_result(result)

    def update_result(self, result):
        """
        Replace an existing entry -- matched by ``result.exposure`` -- with an
        updated measurement, without changing its position in the drop-down (its
        focus value, and thus sort position, doesn't change during a
        reanalysis). Falls back to
        :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.add_result` if no
        entry for that exposure exists yet.  Used when
        :meth:`~nickel_focus.focus.FocusSequence.reanalyze` re-measures
        exposures already on display (e.g., after a new source is selected).
        """
        existing_index = next(
            (i for i, r in enumerate(self._results) if r.exposure == result.exposure), None
        )
        if existing_index is None:
            self.add_result(result)
            return

        was_current = self._current is self._results[existing_index]
        was_latest = self._latest_result is self._results[existing_index]

        self._results[existing_index] = result
        if was_latest:
            self._latest_result = result

        self.exposure_combo.blockSignals(True)
        self.exposure_combo.setItemText(
            existing_index + self._chart_entries(), self.exposure_label(result)
        )
        self.exposure_combo.blockSignals(False)

        if was_current:
            self.show_result(result)

    def show_result(self, result):
        """Display ``result``, resetting to a fit-to-view zoom."""
        self._current = result
        self._showing_chart = False
        self._update_key_indicator()
        self._zoom = 1.0
        self._render(reset_view=True)
        self.displayedResultChanged.emit(result)

    def _show_result_preserving_view(self, result):
        """
        Display ``result`` keeping the current zoom and view center fixed --
        used when the user picks a different exposure from the drop-down, so
        browsing between already-collected frames doesn't keep resetting back to
        a fit-to-view zoom.
        """
        if self._current is None or self._data_shape is None:
            self.show_result(result)
            return

        old_view_w, old_view_h = self._view_extent()
        center_x = self.h_scroll.value() + old_view_w / 2
        center_y = self.v_scroll.value() + old_view_h / 2

        self._current = result
        self._data_shape = result.frame.shape
        self._update_scrollbar_ranges()

        new_view_w, new_view_h = self._view_extent()
        new_x0 = round(center_x - new_view_w / 2)
        new_y0 = round(center_y - new_view_h / 2)
        self._set_scroll_position(new_x0, new_y0)
        self._render(reset_view=False)
        self.displayedResultChanged.emit(result)

    def reset(self):
        """
        Clear the panel of exposures: none listed, and none displayed.  The
        finding chart, if any, is kept (see :meth:`set_finding_chart`), and
        stays displayed if it was.
        """
        self._results = []
        self._latest_result = None
        self._current = None
        self._pointing_offset = None
        self._star_boxes = None
        self.exposure_combo.blockSignals(True)
        self.exposure_combo.clear()
        if self._chart is not None:
            self.exposure_combo.addItem(self._chart.label)
        self.exposure_combo.blockSignals(False)
        self._hide_readout()
        if self._showing_chart:
            self._render(reset_view=False)
        else:
            self._data_shape = None
            self.ax.clear()
            self.canvas.draw_idle()
        self.displayedResultChanged.emit(None)

    @property
    def finding_chart(self):
        """The finding chart (see :meth:`set_finding_chart`), or None."""
        return self._chart

    @property
    def showing_finding_chart(self):
        """Whether the finding chart is displayed."""
        return self._showing_chart

    def set_finding_chart(self, chart):
        """
        Add (or replace) the finding chart, the first entry in the exposure
        drop-down (labeled with :attr:`~nickel_focus.finding_chart.FindingChart.label`),
        and display it.  It stays until replaced or removed (see
        :meth:`clear_finding_chart`), whatever else is cleared (see
        :meth:`reset`).

        Parameters
        ----------
        chart : :class:`~nickel_focus.finding_chart.FindingChart`
            The chart.
        """
        self.exposure_combo.blockSignals(True)
        if self._chart is None:
            self.exposure_combo.insertItem(0, chart.label)
        else:
            self.exposure_combo.setItemText(0, chart.label)
        self.exposure_combo.setCurrentIndex(0)
        self.exposure_combo.blockSignals(False)
        self._chart = chart
        self.show_finding_chart()

    def clear_finding_chart(self):
        """
        Remove the finding chart, if any, from the exposure drop-down.  If it
        was displayed, display the most recently added exposure instead (or
        nothing, if there are none).
        """
        if self._chart is None:
            return
        was_showing = self._showing_chart
        self.exposure_combo.blockSignals(True)
        self.exposure_combo.removeItem(0)
        self._chart = None
        self._showing_chart = False
        latest = self._latest_result
        if was_showing and latest is not None:
            self.exposure_combo.setCurrentIndex(self._results.index(latest))
        self.exposure_combo.blockSignals(False)
        if not was_showing:
            return
        if latest is not None:
            self.show_result(latest)
            return
        self._current = None
        self._data_shape = None
        self._update_key_indicator()
        self._hide_readout()
        self.ax.clear()
        self.canvas.draw_idle()
        self.displayedResultChanged.emit(None)

    def show_finding_chart(self):
        """
        Display the finding chart (North up, East left, with the CCD's field
        boxed at its center), resetting to a fit-to-view zoom.  The keys that
        act on stars ('m', 'a', 'd', 'p') are ignored while it's displayed,
        since it isn't one of the exposures.
        """
        if self._chart is None:
            return
        self._current = None
        self._showing_chart = True
        self._update_key_indicator()
        self._zoom = 1.0
        self._render(reset_view=True)
        self.displayedResultChanged.emit(None)

    def _displaying(self):
        """Whether anything (an exposure or the finding chart) is displayed."""
        return self._current is not None or self._showing_chart

    def _chart_entries(self):
        """The number of finding-chart entries (0 or 1) before the exposures in the drop-down."""
        return 0 if self._chart is None else 1

    def recenter(self):
        """Reset to a fit-to-view zoom (the 'r' key)."""
        self.set_zoom(1.0)

    def set_zoom(self, zoom):
        """Set the display magnification (``1.0`` fits the whole frame)."""
        self._zoom = max(1.0, float(zoom))
        if self._displaying():
            self._update_scrollbar_ranges()
            self._apply_view_limits()
            self.canvas.draw_idle()

    # -- internals --------------------------------------------------------

    def _on_combo_changed(self, index):
        """
        Slot for the
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.exposure_combo`
        ``currentIndexChanged`` signal: display the newly picked entry.
        """
        if self._chart is not None and index == 0:
            self.show_finding_chart()
            return
        index -= self._chart_entries()
        if 0 <= index < len(self._results):
            self._show_result_preserving_view(self._results[index])

    def _on_stretch_changed(self, name):
        """
        Slot for the
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.stretch_combo`
        ``currentTextChanged`` signal: re-render with the new stretch.
        """
        self._stretch_name = name
        if self._displaying():
            self._render(reset_view=False)

    def _on_scroll(self, _value):
        """
        Slot for both scrollbars' ``valueChanged``. The new value itself
        (``_value``) isn't needed --
        :meth:`~nickel_focus.gui.views.image_panel.ImagePanel._apply_view_limits`
        reads both bars' current positions directly -- but a slot connected to a
        signal that carries an argument must still accept it positionally; the
        leading underscore is just this codebase's way of flagging
        "intentionally unused."
        """
        self._hide_readout()
        if self._displaying():
            self._apply_view_limits()
            self.canvas.draw_idle()

    def _on_wheel_zoom(self, event):
        """
        matplotlib ``scroll_event`` callback (mouse wheel or trackpad scroll
        over the canvas): zoom in/out, anchored on the cursor (see
        :meth:`~nickel_focus.gui.views.image_panel.ImagePanel._zoom_at`).
        """
        if event.inaxes != self.ax or not self._displaying():
            return
        if event.button == 'up':
            factor = 1.2
        elif event.button == 'down':
            factor = 1 / 1.2
        else:
            return
        self._zoom_at(event.xdata, event.ydata, self._zoom * factor)

    def _zoom_at(self, xdata, ydata, new_zoom):
        """
        Like :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.set_zoom`,
        but keeps the data point ``(xdata, ydata)`` fixed under the cursor
        rather than anchored at the view's top-left corner -- otherwise every
        scroll/trackpad zoom event visibly drifts the image out from under the
        cursor.
        """
        new_zoom = max(1.0, float(new_zoom))
        if new_zoom == self._zoom:
            return
        old_view_w, old_view_h = self._view_extent()
        frac_x = (xdata - self.h_scroll.value()) / old_view_w
        frac_y = (ydata - self.v_scroll.value()) / old_view_h

        self._zoom = new_zoom
        self._update_scrollbar_ranges()
        new_view_w, new_view_h = self._view_extent()
        new_x0 = round(xdata - frac_x * new_view_w)
        new_y0 = round(ydata - frac_y * new_view_h)
        self._set_scroll_position(new_x0, new_y0)
        self._apply_view_limits()
        self.canvas.draw_idle()

    def _on_key_press(self, event):
        """
        matplotlib ``key_press_event`` callback.

        - 'r' (lowercase only) recenters (see
          :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.recenter`),
          at any time.
        - 'm' over the image, while selection is enabled, emits
          :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.sourceSelected`
          with the data coordinates under the cursor (see the class docstring
          for why a key press rather than a click).
        - 'a', 'd', and 'p', likewise, emit
          :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.starAdded`,
          :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.starRemoved`,
          and
          :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.pointingStarSelected`.
        """
        if event.key == 'r':
            self.recenter()
            return
        signals = {
            'm': self.sourceSelected, 'a': self.starAdded, 'd': self.starRemoved,
            'p': self.pointingStarSelected,
        }
        if (
            event.key not in signals or not self._selection_enabled or self._showing_chart
            or event.inaxes != self.ax
        ):
            return
        if event.xdata is None or event.ydata is None:
            return
        signals[event.key].emit(float(event.xdata), float(event.ydata))

    def readout_text(self, xdata, ydata):
        """
        The pixel-value readout's text for data coordinates ``(xdata,
        ydata)``: ``'x, y: value'``, with the 0-based pixel containing that
        point and its raw value, or just ``'x, y'`` if the displayed exposure
        has no raw data.  On the finding chart, instead, the telescope offset
        (to the nearest arcsecond) that would bring the target to the CCD's
        center if the center of an exposure falls under the pointer, e.g.
        ``'Offset by 245″ W, 120″ N'`` (see
        :meth:`~nickel_focus.finding_chart.FindingChart.offset_to_target`).
        None if nothing is displayed or the point is off the image.
        """
        if not self._displaying() or xdata is None or ydata is None:
            return None
        # imshow centers pixel (i, j) on the integer coordinates (i, j).
        col, row = round(xdata), round(ydata)
        data = self._chart.data if self._showing_chart else self._current.frame
        ny, nx = data.shape
        if not (0 <= col < nx and 0 <= row < ny):
            return None
        if self._showing_chart:
            east, north = self._chart.offset_to_target(xdata, ydata)
            return f'Offset by {pointing.offset_text(east, north, decimals=0)}'
        if self._current.raw is None:
            return f'{col}, {row}'
        return f'{col}, {row}: {self._current.raw[row, col]:.7g}'

    def _on_mouse_move(self, event):
        """
        matplotlib ``motion_notify_event`` callback: show the pixel-value
        readout next to the pointer, or hide it if the pointer isn't over the
        image.
        """
        text = self.readout_text(event.xdata, event.ydata) \
            if event.inaxes == self.ax else None
        if text is None:
            self._hide_readout()
            return
        self.readout.setText(text)
        self.readout.adjustSize()
        # matplotlib reports event.x/y in physical pixels from the canvas's
        # bottom-left; Qt positions widgets in logical pixels from its top-left.
        ratio = self.canvas.device_pixel_ratio
        x = event.x / ratio
        y = self.canvas.height() - event.y / ratio
        self.readout.move(*self._readout_position(x, y))
        self.readout.show()
        self.readout.raise_()

    def _readout_position(self, x, y):
        """
        Top-left corner, in canvas widget coordinates, for the readout given
        the pointer at ``(x, y)``: below and to the right of the pointer,
        flipped to the left and/or above it where it would otherwise extend
        past the canvas's right or bottom edge.
        """
        offset = self.READOUT_OFFSET
        width, height = self.readout.width(), self.readout.height()
        left = x + offset
        if left + width > self.canvas.width():
            left = x - offset - width
        top = y + offset
        if top + height > self.canvas.height():
            top = y - offset - height
        return max(0, round(left)), max(0, round(top))

    def _hide_readout(self, _event=None):
        """
        Hide the pixel-value readout.  Also the matplotlib
        ``axes_leave_event``/``figure_leave_event`` callback, whose event isn't
        needed.
        """
        self.readout.hide()

    def _render(self, reset_view):
        """
        Redraw the currently displayed result from scratch: image, stretch, and
        the measured-source box (or nothing, if
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel._current` is
        ``None``). ``reset_view`` controls whether the zoom/scroll state is
        recomputed for a new frame shape (a genuinely new image) or left alone
        (e.g.  just changing the stretch on the same image).
        """
        result = self._current
        self._hide_readout()
        self.ax.clear()
        self.ax.set_xticks([])
        self.ax.set_yticks([])

        if not self._displaying():
            self.canvas.draw_idle()
            return

        data = self._chart.data if self._showing_chart else result.frame
        normalize = self.STRETCHES[self._stretch_name](data)
        # Row 0 at the top (with the y-axis inverted in _apply_view_limits),
        # which puts North up and East to the left on the sky.
        self.ax.imshow(data, cmap='gray', origin='upper', norm=normalize)

        if self._showing_chart:
            self._draw_ccd_box()
        else:
            self._draw_result_overlays(result, data)

        if reset_view:
            self._data_shape = data.shape
            self._update_scrollbar_ranges()
        self._apply_view_limits()
        self.canvas.draw_idle()

    def _draw_result_overlays(self, result, data):
        """
        Draw an exposure's selected-star boxes and, if it applies to this
        exposure, the pending pointing offset.
        """
        stars = None if self._star_boxes is None else self._star_boxes.get(result.exposure)
        if stars is None:
            # Its own measured source; an exposure that couldn't be measured
            # has none.
            stars = [result] if result.measured else []
        for star in stars:
            self._draw_star_box(star.centroid, star.fwhm, star.is_outlier)

        offset = self._pointing_offset
        if offset is not None and pointing.image_center(data.shape) == offset.center:
            self._draw_pointing_offset(offset)

    def _draw_ccd_box(self):
        """
        Draw the CCD's field of view centered on the finding chart's target
        (see :meth:`~nickel_focus.finding_chart.FindingChart.ccd_box`), with a
        small cross at the target.
        """
        x, y, size = self._chart.ccd_box()
        color = self.CCD_BOX_COLOR
        self.ax.add_patch(patches.Rectangle(
            (x - size / 2, y - size / 2), size, size, linewidth=1.5, edgecolor=color,
            facecolor='none'
        ))
        self.ax.plot(
            [x], [y], marker='+', markersize=14, markeredgecolor=color, markeredgewidth=1.5,
            linestyle='none'
        )
        # Above the box's top-left corner: y increases downward on screen.
        self.ax.annotate(
            'CCD field', (x - size / 2, y - size / 2), xytext=(0, 3),
            textcoords='offset points', color=color, fontsize=10, ha='left', va='bottom'
        )

    def _draw_star_box(self, centroid, fwhm, is_outlier):
        """
        Box a star, STAMP_SIZE_FWHM x its FWHM across: red, or yellow with an "Outlier
        centroid" label above it if its position is an outlier.
        """
        stamp_size = int(fwhm * STAMP_SIZE_FWHM)
        half = stamp_size / 2
        color = 'yellow' if is_outlier else 'red'
        rect = patches.Rectangle(
            (centroid[0] - half, centroid[1] - half), stamp_size, stamp_size,
            linewidth=2, edgecolor=color, facecolor='none'
        )
        self.ax.add_patch(rect)
        if is_outlier:
            # Above the box: y increases downward on screen.
            self.ax.text(
                centroid[0], centroid[1] - half - 5, 'Outlier centroid',
                color='yellow', fontsize=10, ha='center', va='bottom'
            )

    def _draw_pointing_offset(self, offset):
        """
        Draw ``offset``: a line from the star (a circle) to the image center
        (a cross), labeled with the offset beside the star, on the side away
        from the line.
        """
        (x_star, y_star), (x0, y0) = offset.star, offset.center
        color = self.POINTING_COLOR
        self.ax.plot([x_star, x0], [y_star, y0], color=color, linewidth=1.5)
        self.ax.plot(
            [x_star], [y_star], marker='o', markersize=12, markerfacecolor='none',
            markeredgecolor=color, markeredgewidth=1.5, linestyle='none'
        )
        self.ax.plot(
            [x0], [y0], marker='+', markersize=14, markeredgecolor=color,
            markeredgewidth=1.5, linestyle='none'
        )
        # y increases downward on screen, so a star south of the center
        # (larger y) has the line running up from it: put the label below
        # the star there, and above it otherwise.  Offset in points, so the
        # label clears the circle whatever the zoom.
        below = y_star > y0
        self.ax.annotate(
            offset.text(), (x_star, y_star), xytext=(0, -10 if below else 10),
            textcoords='offset points', color=color, fontsize=10, ha='center',
            va='top' if below else 'bottom'
        )

    def _view_extent(self):
        """Return ``(view_w, view_h)`` in data pixels at the current zoom."""
        ny, nx = self._data_shape
        return nx / self._zoom, ny / self._zoom

    def _set_scroll_position(self, x0, y0):
        """
        Set both scrollbars' values at once, clamped to their valid range,
        without triggering
        :meth:`~nickel_focus.gui.views.image_panel.ImagePanel._on_scroll` for
        either -- used whenever this panel repositions the view itself (zooming
        around the cursor, or keeping the view fixed while switching exposures)
        rather than in response to the user actually dragging a scrollbar.  Signals are
        blocked because
        :meth:`~nickel_focus.gui.views.image_panel.ImagePanel._on_scroll` would
        otherwise fire once per bar and redraw twice for what's really one
        logical view change; the caller is expected to refresh the display
        itself afterward.
        """
        for bar, value in ((self.h_scroll, x0), (self.v_scroll, y0)):
            bar.blockSignals(True)
            bar.setValue(max(0, min(value, bar.maximum())))
            bar.blockSignals(False)

    def _update_scrollbar_ranges(self):
        """
        Recompute each scrollbar's valid range/page size for the current frame
        shape and zoom level (e.g.  after loading a new frame or changing zoom)
        -- signals are blocked for the same reason as
        :meth:`~nickel_focus.gui.views.image_panel.ImagePanel._set_scroll_position`.
        """
        ny, nx = self._data_shape
        view_w, view_h = self._view_extent()
        for bar, extent, full in ((self.h_scroll, view_w, nx), (self.v_scroll, view_h, ny)):
            bar.blockSignals(True)
            bar.setRange(0, max(0, round(full - extent)))
            bar.setPageStep(max(1, round(extent)))
            bar.setValue(min(bar.value(), bar.maximum()))
            bar.blockSignals(False)

    def _apply_view_limits(self):
        """
        Set the matplotlib axes' visible data range from the current scrollbar
        positions and zoom level.  The y-axis is inverted -- row 0 at the top
        -- so the image shows North up (and the vertical scrollbar's top shows
        the top of the image).  Doesn't redraw the canvas itself -- callers
        are responsible for that
        (:meth:`matplotlib.backend_bases.FigureCanvasBase.draw_idle`), since
        this is often one of several changes made before a single redraw.
        """
        view_w, view_h = self._view_extent()
        x0 = self.h_scroll.value()
        y0 = self.v_scroll.value()
        self.ax.set_xlim(x0, x0 + view_w)
        self.ax.set_ylim(y0 + view_h, y0)
