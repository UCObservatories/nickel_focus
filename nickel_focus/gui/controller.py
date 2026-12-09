"""
Wires the View (:class:`~nickel_focus.gui.views.main_window.MainWindow` and its
panels) to the Model (:class:`~nickel_focus.focus.FocusSequence` subclasses, via
:class:`~nickel_focus.gui.model.focus_worker.FocusWorker`; and
:class:`~nickel_focus.slew.NickelTelescopePointing`, via
:class:`~nickel_focus.gui.model.slew_worker.SlewWorker`).

Every hardware operation (an exposure, a focus move, a slew) blocks, so each
runs on its own worker thread rather than the GUI thread, and only one may run
at a time.
"""
import logging

from astropy.coordinates import Angle, SkyCoord

from nickel_focus import focus
from nickel_focus import log
from nickel_focus import pointing
from nickel_focus.selection import StarSelection
from nickel_focus import slew
from nickel_focus.services import NickelPoco, NSciCam, ktl_available
from nickel_focus.services.nscicam import ExposureConfig
from nickel_focus.gui.ktl_bridge import KTLBridge
from nickel_focus.gui.log_handler import QtLogHandler
from nickel_focus.finding_chart import CCD_FIELD, FINDING_CHART_SIZE, sky_text
from nickel_focus.gui.model.finding_chart_worker import FindingChartWorker
from nickel_focus.gui.model.focus_worker import FocusWorker
from nickel_focus.gui.model.mark_centered_worker import MarkCenteredWorker
from nickel_focus.gui.model.pointing_offset_worker import PointingOffsetWorker
from nickel_focus.gui.model.slew_worker import SlewWorker
from nickel_focus.gui.qt import QtCore


class Controller(QtCore.QObject):
    """
    Owns the currently active :class:`~nickel_focus.focus.FocusSequence` (if
    any) and the :class:`~nickel_focus.gui.model.focus_worker.FocusWorker`
    driving it, and mediates between it and a
    :class:`~nickel_focus.gui.views.main_window.MainWindow`.

    Implements "hardware exclusivity": only one operation can be active at a
    time, and interactive source selection
    (:attr:`~nickel_focus.gui.views.image_panel.ImagePanel.sourceSelected`) is
    only enabled while nothing is running.  All three sequence types (Grid,
    Automated, Archive/Replay), reanalysis, and the Single tab (which also
    serves as "move to best focus" -- see
    :class:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel`) are
    wired up.

    Also owns the two KTL service objects shared by everything that talks to
    the hardware -- :attr:`~nickel_focus.gui.controller.Controller.poco`
    (:class:`~nickel_focus.services.nickelpoco.NickelPoco`, the telescope) and
    :attr:`~nickel_focus.gui.controller.Controller.cam`
    (:class:`~nickel_focus.services.nscicam.NSciCam`, the camera) -- which it
    passes to each sequence it builds, and the
    :class:`~nickel_focus.slew.NickelTelescopePointing` handle used by the
    Slew tab:
    :meth:`~nickel_focus.gui.controller.Controller.move_to_target` (a slew, via
    :class:`~nickel_focus.gui.model.slew_worker.SlewWorker`) participates in the
    same hardware-exclusivity state as a focus sequence -- the telescope
    shouldn't move while it's mid-exposure, or vice versa -- while
    :meth:`~nickel_focus.gui.controller.Controller.find_nearest_object`/
    :meth:`~nickel_focus.gui.controller.Controller.find_nearest_pointing`/
    :meth:`~nickel_focus.gui.controller.Controller.find_nearest_focus` (a single
    fast ktl read plus a starlist search, not a move) do not.  Applying a
    pointing offset
    (:meth:`~nickel_focus.gui.controller.Controller.apply_pointing_offset`, via
    :class:`~nickel_focus.gui.model.pointing_offset_worker.PointingOffsetWorker`)
    moves the telescope too, so it takes part in the same way, as does marking
    the target centered
    (:meth:`~nickel_focus.gui.controller.Controller.mark_centered`, via
    :class:`~nickel_focus.gui.model.mark_centered_worker.MarkCenteredWorker`).

    The exposures on display are one dataset,
    :attr:`~nickel_focus.gui.controller.Controller.focus_sequence`, with one
    :class:`~nickel_focus.selection.StarSelection` plotted and fit on the
    focus curve.  A sequence (Grid, Auto, or Replay) starts a new one.  A
    single exposure joins it, or with nothing loaded starts one of its own
    (:class:`~nickel_focus.focus.ManualFocusSequence`), so repeated single
    exposures make a focus sequence; it starts a new one instead after a
    Replay, if the binnings differ, or once a move to a target or a pointing
    offset has queued a clear (see
    :meth:`~nickel_focus.gui.controller.Controller._queue_clear`).  The
    "Clear" buttons clear it at once (see
    :meth:`~nickel_focus.gui.controller.Controller.clear_data`).  The Single
    tab's FWHM readout describes the displayed exposure.

    A pointing offset is measured by pressing 'p' over a star on the image
    panel (see
    :meth:`~nickel_focus.gui.controller.Controller._on_pointing_star_selected`):
    the star should be at the image center.  It stays pending -- drawn on the
    image and shown on the Slew tab's offset button -- until it's applied, or
    replaced by a new one, or until a slew, new sequence, or clear discards
    it.  An
    applied offset isn't marked centered automatically: the Single tab's "Mark
    centered" button does that, and it is enabled only after an offset has
    been applied here and while the relative offset totals
    (``POCRARCT``/``POCDERET``, followed by subscription) are non-zero.  A
    slew, or the totals returning to zero (e.g. a new target from another
    GUI), disables it again.

    The :class:`~nickel_focus.gui.views.status_bar.StatusBar` indicators and
    the Slew tab's live position display follow the telescope's and camera's
    keyword broadcasts, whatever else is running and whoever changed them
    (e.g. another GUI): the Controller subscribes to those keywords (see
    :meth:`~nickel_focus.services.base.KTLService.subscribe`), and a
    :class:`~nickel_focus.gui.ktl_bridge.KTLBridge` hands each new value to the
    GUI thread (see
    :meth:`~nickel_focus.gui.controller.Controller._on_keyword_changed`).
    Position updates are redrawn at most every
    :attr:`~nickel_focus.gui.controller.Controller.POSITION_REDRAW_MS`
    milliseconds.  The status bar's Quit button closes the window; like the
    action buttons, it's disabled while anything is running.

    The Single/Grid/Auto tabs' exposure fields follow the camera the same way
    (``EXPOSURE``, ``AMPCONF``, ``BINNING``; see
    :meth:`~nickel_focus.gui.controller.Controller._on_exposure_keyword`), and
    a setting the user commits there is written to the camera at once (see
    :meth:`~nickel_focus.gui.controller.Controller._on_exposure_setting_edited`).

    Without a live ``ktl`` connection, the Slew/Single/Grid/Auto tabs can't do
    anything but fail -- see
    :attr:`~nickel_focus.gui.controller.Controller.ktl_available` and
    :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.set_hardware_tabs_enabled`.

    Parameters
    ----------
    window : :class:`~nickel_focus.gui.views.main_window.MainWindow`
        The window to wire up.
    parent : :class:`PySide6.QtCore.QObject`, optional
        Passed through to the base :class:`PySide6.QtCore.QObject` constructor.
    force_enable_hardware_tabs : :obj:`bool`, optional
        Leave the Slew/Single/Grid/Auto tabs enabled even with no live ``ktl``
        connection, so a developer can still see and click through them while
        working on the GUI. Every action on those tabs still fails exactly as it
        would otherwise (each checks
        :attr:`~nickel_focus.gui.controller.Controller.poco`/
        :attr:`~nickel_focus.gui.controller.Controller.cam` itself) -- this only
        skips graying them out.  Wired to the GUI script's suppressed ``--test`` flag; never set
        outside of that.
    """

    MAX_TARGET_OFFSET_ARCMIN = 2.
    """
    How far, in arcminutes, the telescope may be from the Slew tab's target for
    its name to be recorded as the exposures' object (see
    :meth:`~nickel_focus.gui.controller.Controller._name_object`).
    """

    POSITION_REDRAW_MS = 200
    """
    The shortest interval, in milliseconds, between redraws of the Slew tab's
    current position, however often ``POCRAA``/``POCDECA`` broadcast.
    """

    def __init__(self, window, parent=None, force_enable_hardware_tabs=False):
        super().__init__(parent)
        self.window = window

        # `log` is a module-level singleton, not per-Controller, so a new
        # Controller must remove any handler a previous one added before
        # adding its own -- otherwise a stale handler pointing at a
        # since-destroyed log_widget accumulates each time a Controller is
        # (re)constructed.
        log.remove_handlers_of_type(QtLogHandler)
        self._log_handler = QtLogHandler(self)
        # The Log tab repeats the console: the same level (e.g. per the GUI
        # script's --verbosity) and the same formatter, whose ANSI colors the
        # Log tab renders.
        self._log_handler.setFormatter(type(log.sh.formatter)())
        self._log_handler.setLevel(log.sh.level)
        self._log_handler.record_logged.connect(window.control_panel.append_log_line)
        log.addHandler(self._log_handler)

        # The current dataset: the focus.FocusSequence whose exposures are
        # on display -- a sequence run here, a Replay, or single exposures
        # (focus.ManualFocusSequence) -- with single exposures added to it,
        # or None.
        self.focus_sequence = None
        self.focus_worker = None    # the FocusWorker currently running, or None
        self.method = 'brightest'   # the photometry method currently in effect
        self.slew_worker = None     # the SlewWorker currently running, or None
        self.offset_worker = None   # the PointingOffsetWorker currently running, or None
        self.mark_worker = None     # the MarkCenteredWorker currently running, or None
        self.chart_worker = None    # the FindingChartWorker currently running, or None
        # Whether a pointing offset has been applied since the last slew,
        # mark, or return of the relative offset totals to zero (see
        # _update_mark_centered).
        self._offset_applied = False
        self.pointing_offset = None  # the pending pointing.PointingOffset, or None
        # The pointing offset being applied, and the last one applied since
        # the last slew (for the residual logged by the next 'p'), or None.
        self._offset_in_progress = None
        self._last_applied_offset = None

        # The throwaway `focus.FocusSequence` that takes a Single-tab
        # exposure: only its hardware handles matter (see
        # `take_single_exposure`); the result joins `focus_sequence`.
        self._single_sequence = None
        # The type of the last sequence started (see
        # FocusControlPanel.get_focus_sequence_type), for its progress.
        self._sequence_type = None

        # The dataset's selected stars (see _on_star_added/_on_star_removed),
        # plotted and fit on the focus curve; None with no dataset.
        self._selection = None

        # Why the dataset is to be cleared when the next image arrives (after
        # a move to a target or a pointing offset; see _queue_clear), or
        # None if it isn't.
        self._clear_pending = None

        # The telescope and camera services, shared by the status
        # indicators, the Slew tab, and every sequence or single exposure.
        # Each is `None` if it can't be used (no ktl, or the service didn't
        # answer) -- every method below that needs one checks for `None`
        # first and reports a clear failure instead.
        self.poco = self._connect_service(NickelPoco)
        self.cam = self._connect_service(NSciCam)

        # The telescope-pointing handle backing the Slew tab; `None`
        # without the telescope service.
        self.telescope = (
            None if self.poco is None else slew.NickelTelescopePointing(self.poco)
        )

        # Whether ktl itself is available; `force_enable_hardware_tabs`
        # overrides only the View-level graying-out below, not this flag.
        self.ktl_available = ktl_available()
        window.control_panel.set_hardware_tabs_enabled(
            self.ktl_available or force_enable_hardware_tabs)

        # This is Qt's signal/slot mechanism, the backbone of how every
        # View talks to this Controller: each `connect()` call below
        # says "whenever this Signal is emitted (e.g.
        # `window.control_panel.startRequested.emit()`, from a button's
        # `clicked` handler), call this plain Python method (the
        # 'slot')." The View never calls `self.start_focus_sequence()`
        # directly -- it only knows how to `.emit()` its own signals, so
        # it stays usable even if what eventually happens in response
        # (or whether anything does) changes.
        window.control_panel.startRequested.connect(self.start_focus_sequence)
        window.control_panel.stopRequested.connect(self.stop)
        window.control_panel.takeSingleExposureRequested.connect(self.take_single_exposure)
        window.control_panel.moveToTargetRequested.connect(self.move_to_target)
        window.control_panel.findingChartRequested.connect(self.get_finding_chart)
        window.control_panel.findNearestObjectRequested.connect(self.find_nearest_object)
        window.control_panel.findNearestPointingRequested.connect(self.find_nearest_pointing)
        window.control_panel.findNearestFocusRequested.connect(self.find_nearest_focus)
        window.image_panel.sourceSelected.connect(self._on_source_selected)
        window.image_panel.starAdded.connect(self._on_star_added)
        window.image_panel.starRemoved.connect(self._on_star_removed)
        window.image_panel.pointingStarSelected.connect(self._on_pointing_star_selected)
        window.control_panel.applyPointingOffsetRequested.connect(self.apply_pointing_offset)
        window.control_panel.markCenteredRequested.connect(self.mark_centered)
        window.status_bar.quitRequested.connect(self.quit)
        window.control_panel.exposureSettingEdited.connect(self._on_exposure_setting_edited)
        window.control_panel.useCurrentFocusRequested.connect(self.use_current_focus)
        window.control_panel.clearRequested.connect(self.clear)
        window.control_panel.inputNotAccepted.connect(log.warning)
        window.image_panel.displayedResultChanged.connect(self._update_single_fwhm)

        # The status indicators and current position follow the keywords'
        # broadcasts. ktl delivers each new value on its own callback
        # thread; the bridge re-emits it as a Qt signal, and the queued
        # connection runs `_on_keyword_changed` on the GUI thread.
        self._latest = {}  # (service, keyword) -> the latest value received
        # The exposure settings as the camera last reported them, and as the
        # exposure fields show them (key -> value, in ExposureConfig's form).
        self._camera_exposure = {}
        # Whether the Single tab's focus value has been set from the first
        # current focus received (see _initialize_single_focus).
        self._single_focus_initialized = False
        self._shown_exposure = {}
        self._bad_position_logged = False
        # Position broadcasts may be frequent: redraw at most once per
        # POSITION_REDRAW_MS (a QTimer interval is in ms, not seconds).
        self._position_timer = QtCore.QTimer(self)
        self._position_timer.setSingleShot(True)
        self._position_timer.setInterval(self.POSITION_REDRAW_MS)
        self._position_timer.timeout.connect(self._show_current_position)
        self._ktl_bridge = KTLBridge(self)
        self._ktl_bridge.keywordChanged.connect(
            self._on_keyword_changed, QtCore.Qt.ConnectionType.QueuedConnection
        )
        for key in _INDICATORS:
            self._show_indicator(key)
        self._show_current_position()
        self._subscribe(self.poco, _POCO_DISPLAY_KEYWORDS)
        self._subscribe(self.cam, _CAM_DISPLAY_KEYWORDS)

        self._set_running(False)

    # -- actions the View can request ---------------------------------------

    def start_focus_sequence(self):
        """
        Build a sequence from the control panel's configuration and run it.
        """
        if self._busy():
            return  # hardware exclusivity: something is already running

        focus_sequence_type = self.window.control_panel.get_focus_sequence_type()
        config = self.window.control_panel.get_focus_sequence_config()

        try:
            if focus_sequence_type == 'archive':
                focus_sequence = self._build_archive_focus_sequence(config)
            elif focus_sequence_type == 'grid':
                focus_sequence = focus.GridFocusSequence(
                    config['start'], config['step'], nstep=config['nstep'], poco=self.poco,
                    cam=self.cam
                )
            else:
                focus_sequence = focus.AutomatedFocusSequence(
                    config['start'], config['step'], maxsteps=config['maxsteps'],
                    poco=self.poco, cam=self.cam
                )
        except Exception as e:
            self._fail(f'Could not start sequence: {e}', e)
            return

        if (
            focus_sequence_type != 'archive'
            and (focus_sequence._focus is None or focus_sequence._exposure is None)
        ):
            self._fail(
                'Could not start sequence: no ktl connection is available for a live sequence.'
            )
            return

        self._name_object(focus_sequence)
        self.clear_data('a new sequence')
        self.focus_sequence = focus_sequence
        self._selection = StarSelection()
        self._sequence_type = focus_sequence_type
        self.window.control_panel.show_sequence_progress(
            focus_sequence_type, 1, self._progress_total()
        )

        exp_kwargs = (
            None if focus_sequence_type == 'archive'
            else self.window.control_panel.get_exposure_config()
        )
        self._start_focus_worker(self.focus_sequence, mode='step', exp_kwargs=exp_kwargs)

    def _progress_total(self):
        """
        The number of steps to show in the running sequence's progress: a
        Grid's or Replay's, or None for an Auto sequence, whose length isn't
        known in advance.
        """
        if self._sequence_type == 'automated':
            return None
        return self.focus_sequence.expected_steps

    def _build_archive_focus_sequence(self, config):
        """
        Build a :class:`~nickel_focus.focus.ArchiveFocusSequence` from the
        Replay tab's ``config``, or raise.

        The exposures are ``{prefix}{obsnum}{suffix}`` in ``datadir``.  With
        ``focus_source`` ``'object'``, they are ``obsnum`` to ``obsnum_end``,
        and each one's focus value is read from its ``OBJECT`` (see
        :func:`~nickel_focus.focus.exposure_focus`); with ``'entry'``, there
        are ``nstep``, from ``obsnum``, at the focus grid ``start``, ``step``.

        Raises
        ------
        ValueError
            Raised if ``obsnum_end`` is before ``obsnum``, or an exposure's
            ``OBJECT`` records no focus value.
        FileNotFoundError
            Raised if any exposure is missing.
        """
        if config['focus_source'] == 'object':
            if config['obsnum_end'] < config['obsnum']:
                raise ValueError(
                    f"the ending Obsnum ({config['obsnum_end']}) is before the starting one "
                    f"({config['obsnum']})"
                )
            obsnums = range(config['obsnum'], config['obsnum_end'] + 1)
        else:
            # GridFocusSequence is only used here for its focus-value
            # arithmetic (matches focus.py's own CLI archive-mode path), so
            # it's built without the services, keeping it from touching
            # hardware.
            grid = focus.GridFocusSequence(
                config['start'], config['step'], nstep=config['nstep']
            )
            obsnums = range(config['obsnum'], config['obsnum'] + grid.nstep)
        expected_files = [
            config['datadir'] / f"{config['prefix']}{obsnum}{config['suffix']}"
            for obsnum in obsnums
        ]
        missing = [f for f in expected_files if not f.is_file()]
        if len(missing) > 0:
            raise FileNotFoundError(
                'Expected to find the following files, but they are not available: '
                + ', '.join(str(f) for f in missing)
            )
        if config['focus_source'] == 'entry':
            return focus.ArchiveFocusSequence(list(grid.target_focus), expected_files)
        focus_values = [focus.exposure_focus(f) for f in expected_files]
        unknown = [f.name for f, value in zip(expected_files, focus_values) if value is None]
        if unknown:
            raise ValueError(
                'no focus value (ending ": focus=<value>") in the OBJECT of '
                + ', '.join(unknown)
                + '; choose "Entry" under "Get focus from" and enter the focus values instead'
            )
        return focus.ArchiveFocusSequence(focus_values, expected_files)

    def reanalyze(self):
        """
        Re-run photometry on every exposure of the dataset
        (:attr:`~nickel_focus.gui.controller.Controller.focus_sequence`),
        single exposures included.
        """
        target = self.focus_sequence
        if self._busy() or target is None or not target.exposures:
            return
        # Start again from the first star (the marked one), rebuilt as each
        # remeasured result arrives; any added or removed stars are dropped.
        # The curve is cleared at once rather than showing a mix of old and
        # new measurements while the reanalysis runs.
        self._selection = StarSelection()
        self.window.curve_panel.reset()
        self._start_focus_worker(target, mode='reanalyze')

    def take_single_exposure(self, focus_value):
        """
        Take one exposure at ``focus_value`` -- the Single tab's action, which
        doubles as "move to best focus" when ``focus_value`` is left at its
        default (the most recent sequence's fitted best focus; see
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.show_best_focus`).
        Uses a throwaway :class:`~nickel_focus.focus.FocusSequence` (built on
        the shared services) for its hardware handles; the exposure then joins
        the dataset (see
        :meth:`~nickel_focus.gui.controller.Controller._on_single_exposure_finished`).
        """
        if self._busy():
            return  # hardware exclusivity: something is already running
        single = focus.FocusSequence(poco=self.poco, cam=self.cam)
        if single._focus is None or single._exposure is None:
            self._fail('Could not take single exposure: no ktl connection is available.')
            return
        self._name_object(single)
        self._single_sequence = single
        exp_kwargs = self.window.control_panel.get_exposure_config()
        self._start_focus_worker(
            single, mode='single', exp_kwargs=exp_kwargs, focus_value=focus_value
        )

    def clear(self):
        """
        Clear the images and measurements -- the Single/Grid/Auto/Replay tabs'
        "Clear" button; see
        :meth:`~nickel_focus.gui.controller.Controller.clear_data`.  Does
        nothing while anything is running.
        """
        if self._busy():
            return
        self.clear_data('Clear pressed')

    def clear_data(self, reason):
        """
        Drop the dataset: its images (the image panel), measurements and fit
        (the focus curve), the pending pointing offset, and the Single tab's
        FWHM readout; and forget any queued clear.  The marked source (see
        :meth:`~nickel_focus.gui.controller.Controller.set_method`) and the
        Single tab's focus value are kept.

        Parameters
        ----------
        reason : :obj:`str`
            Why, for the Log (e.g. ``'Clear pressed'``).
        """
        had_data = self.focus_sequence is not None and bool(self.focus_sequence.exposures)
        self.focus_sequence = None
        self._selection = None
        self._clear_pending = None
        self._clear_pointing_offset()
        self.window.image_panel.reset()
        self.window.curve_panel.reset()
        self.window.control_panel.set_single_fwhm(None, None)
        if had_data:
            log.info(f'Cleared the images and measurements ({reason}).')

    def _queue_clear(self, reason):
        """
        Have the dataset cleared when the next image arrives (see
        :meth:`~nickel_focus.gui.controller.Controller.clear_data`): the
        telescope is moving, so the images shown no longer describe where it
        points, but they stay until then.
        """
        if self.focus_sequence is not None and self.focus_sequence.exposures \
                and not self._clear_pending:
            log.info(f'The images and measurements will be cleared when the next image is '
                     f'taken ({reason}).')
        self._clear_pending = f'the telescope has moved ({reason})'

    def stop(self):
        """
        Request that the running sequence stop once the current step (focus
        move, exposure, and measurement) is complete; see
        :meth:`~nickel_focus.gui.model.focus_worker.FocusWorker.request_stop`.
        """
        if self.focus_worker is None:
            return
        self.focus_worker.request_stop()
        log.info('Stopping -- waiting for the current step (focus move and exposure) to finish...')
        self.window.control_panel.set_stopping()

    def set_method(self, method):
        """
        Update the photometry method used for future steps/reanalysis.
        ``method`` is ``'brightest'`` (the default) or an ``(x, y)`` coordinate
        tuple (from
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.sourceSelected`).
        The coordinates actually measured are logged for each exposure.  A
        marked source stays in effect, for every later sequence, single
        exposure, and reanalysis, until a slew is started (see
        :meth:`~nickel_focus.gui.controller.Controller.move_to_target`).
        """
        self.method = method

    def _clear_marked_source(self):
        """
        Return to measuring the brightest source, logging it if a source had
        been marked.
        """
        if self.method != 'brightest':
            log.info('Cleared the marked star; measuring the brightest star.')
        self.set_method('brightest')

    def move_to_target(self, ra_text, dec_text):
        """
        Slew the telescope to the Slew tab's target RA/Dec -- on a background
        thread (:class:`~nickel_focus.gui.model.slew_worker.SlewWorker`), since
        :meth:`~nickel_focus.slew.NickelTelescopePointing.slew_to` can block for
        up to five minutes waiting for the telescope to arrive.

        Parameters
        ----------
        ra_text : :obj:`str`
            Target right ascension, as entered in the Slew tab's target RA field
            (a bare sexagesimal string, e.g.  ``'05:30:00'``).
        dec_text : :obj:`str`
            Target declination, entered the same way (e.g.  ``'+20:15:00'``).

        The Slew tab's target name, if any, becomes poco's object name
        (``POCOBJNA``), as the observer GUI shows it.

        Starting a slew clears any marked source (see
        :meth:`~nickel_focus.gui.controller.Controller.set_method`): the new
        field's stars are unrelated to the old pixel position.  It also queues
        the images and measurements to be cleared when the next image arrives
        (see :meth:`~nickel_focus.gui.controller.Controller._queue_clear`),
        whether or not the move succeeds.  A finding chart of a different
        target (see
        :meth:`~nickel_focus.gui.controller.Controller._remove_finding_chart_for_another_target`)
        is removed at once.
        """
        if self._busy():
            return  # hardware exclusivity: something is already running
        if self.telescope is None:
            self._fail('Could not move to target: no ktl connection is available.')
            return
        try:
            target = SkyCoord(ra=ra_text, dec=dec_text, unit=('hourangle', 'deg'))
        except ValueError as e:
            self._fail(f'Could not parse target coordinates: {e}', e)
            return

        self._clear_marked_source()
        self._clear_pointing_offset()
        self._queue_clear('Move to Target')
        self._remove_finding_chart_for_another_target(target)
        # Offsets applied to the last target say nothing about the next one.
        self._last_applied_offset = None
        # A new target clears any relative offset, so there's nothing to mark.
        self._offset_applied = False
        self._update_mark_centered()
        self.slew_worker = SlewWorker(
            self.telescope, target.ra, target.dec,
            name=self.window.control_panel.get_target_name()
        )
        self.slew_worker.slewFinished.connect(self._on_slew_finished)
        self.slew_worker.slewFailed.connect(self._fail)
        self.slew_worker.finished.connect(self._on_slew_worker_finished)
        self._set_running(True)
        self.slew_worker.start()

    def get_finding_chart(self, ra_text, dec_text):
        """
        Retrieve a finding chart centered on the Slew tab's target -- its
        "Get Finding Chart" button -- on a background thread
        (:class:`~nickel_focus.gui.model.finding_chart_worker.FindingChartWorker`,
        since the download takes a few seconds), and show it in the image
        panel (see
        :meth:`~nickel_focus.gui.views.image_panel.ImagePanel.set_finding_chart`).
        The target's name, if any, labels it.  Like every other action, it
        doesn't start while anything else runs, and nothing else starts until
        it's done.

        Parameters
        ----------
        ra_text, dec_text : :obj:`str`
            The target's RA and Dec, as accepted on the Slew tab.
        """
        if self._busy():
            return
        if ra_text.strip() == '' or dec_text.strip() == '':
            self._fail('Could not get the finding chart: enter the target RA and Dec first.')
            return
        try:
            target = SkyCoord(ra=ra_text, dec=dec_text, unit=('hourangle', 'deg'))
        except ValueError as e:
            self._fail(f'Could not parse target coordinates: {e}', e)
            return
        name = self.window.control_panel.get_target_name()
        log.info(f'Getting a finding chart for {name or "the target"} ({ra_text}, {dec_text}) '
                 'from SkyView ...')
        self.chart_worker = FindingChartWorker(target, name=name)
        self.chart_worker.chartFinished.connect(self._on_chart_finished)
        self.chart_worker.chartFailed.connect(self._fail)
        self.chart_worker.finished.connect(self._on_chart_worker_finished)
        self._set_running(True)
        self.window.control_panel.set_finding_chart_progress(True)
        self.chart_worker.start()

    def _remove_finding_chart_for_another_target(self, target):
        """
        Remove the image panel's finding chart if it's of a different target:
        one more than :attr:`MAX_TARGET_OFFSET_ARCMIN` from ``target`` (a
        :class:`~astropy.coordinates.SkyCoord`, the new target).  A chart of
        the same target (e.g. when it's acquired again) is kept.
        """
        chart = self.window.image_panel.finding_chart
        if chart is None:
            return
        distance = chart.target.separation(target).to_value('arcmin')
        if distance <= self.MAX_TARGET_OFFSET_ARCMIN:
            return
        self.window.image_panel.clear_finding_chart()
        log.info(f'Removed the finding chart for {chart.name or sky_text(chart.target)}: the new '
                 f'target is {distance:.1f}′ away.')

    def _on_chart_finished(self, chart):
        """
        Handle
        :attr:`~nickel_focus.gui.model.finding_chart_worker.FindingChartWorker.chartFinished`:
        show the chart and say what it shows.
        """
        self.window.image_panel.set_finding_chart(chart)
        log.info(
            f'{chart.label} ({chart.survey}, {FINDING_CHART_SIZE.to_value("arcmin"):.0f}′ '
            f'across, North up and East left); the box marks the CCD field '
            f'({CCD_FIELD.to_value("arcmin"):.1f}′) centered on the target.'
        )

    def _on_chart_worker_finished(self):
        """
        Handle the chart worker's ``finished`` signal: release the worker,
        restore its button's label, and restore hardware exclusivity.  See
        :meth:`~nickel_focus.gui.controller.Controller._on_focus_worker_finished`.
        """
        if self.chart_worker is not None:
            self.chart_worker.wait()
        self.chart_worker = None
        self.window.control_panel.set_finding_chart_progress(False)
        self._set_running(False)

    def apply_pointing_offset(self):
        """
        Apply the pending pointing offset -- the Slew tab's "Offset by ..."
        button -- on a background thread
        (:class:`~nickel_focus.gui.model.pointing_offset_worker.PointingOffsetWorker`),
        then clear it, whether or not it succeeded (see
        :meth:`~nickel_focus.slew.NickelTelescopePointing.apply_offset`).
        The images and measurements are queued to be cleared when the next
        image arrives (see
        :meth:`~nickel_focus.gui.controller.Controller._queue_clear`), also
        whether or not it succeeded.
        """
        if self._busy() or self.pointing_offset is None:
            return
        if self.telescope is None:
            self._fail('Could not apply the pointing offset: no ktl connection is available.')
            return
        offset = self.pointing_offset
        self._offset_in_progress = offset
        self._queue_clear('pointing offset')
        self.offset_worker = PointingOffsetWorker(self.telescope, offset.east, offset.north)
        self.offset_worker.offsetFinished.connect(self._on_offset_finished)
        self.offset_worker.offsetFailed.connect(self._fail)
        self.offset_worker.finished.connect(self._on_offset_worker_finished)
        self._set_running(True)
        self.offset_worker.start()

    def mark_centered(self):
        """
        Mark the telescope centered on its target -- the Single tab's "Mark
        centered" button -- on a background thread
        (:class:`~nickel_focus.gui.model.mark_centered_worker.MarkCenteredWorker`):
        the relative offset applied becomes part of the pointing zero point
        (see :meth:`~nickel_focus.slew.NickelTelescopePointing.mark_centered`).
        Does nothing unless an offset has been applied and is still in place
        (see :meth:`_update_mark_centered`).
        """
        if self._busy() or not self._mark_centered_available():
            return
        if self.telescope is None:
            self._fail('Could not mark the target centered: no ktl connection is available.')
            return
        self.mark_worker = MarkCenteredWorker(self.telescope)
        self.mark_worker.markFinished.connect(self._on_mark_finished)
        self.mark_worker.markFailed.connect(self._fail)
        self.mark_worker.finished.connect(self._on_mark_worker_finished)
        self._set_running(True)
        self.mark_worker.start()

    def find_nearest_object(self, file_text, search_text):
        """
        Handle the Slew tab's "Find nearest object" button: search ``file_text``
        for the target nearest the telescope's current position, restricted to
        names containing ``search_text`` (unrestricted if empty).

        Parameters
        ----------
        file_text : :obj:`str`
            Path to a starlist file entered in the Slew tab's file field.
            Unlike
            :meth:`~nickel_focus.gui.controller.Controller.find_nearest_pointing`/
            :meth:`~nickel_focus.gui.controller.Controller.find_nearest_focus`,
            there is no default here -- use one of those two for the packaged
            catalog.
        search_text : :obj:`str`
            Object-name search string entered in the Slew tab's search field, or
            an empty string to consider every target in the file.
        """
        if file_text == '':
            self._fail('A starlist file must be provided to find the nearest object.')
            return
        search = None if search_text == '' else search_text
        self._find_nearest(search, file=file_text)

    def find_nearest_pointing(self):
        """
        Handle the Slew tab's "Find nearest pointing star" button: search the
        packaged default catalog for the nearest target whose name contains
        ``'Pointing'``, ignoring whatever is currently in the Slew tab's
        file/search fields (matching ``slew_to_nearest.py -s Pointing`` with no
        ``-f``).
        """
        self._find_nearest('Pointing')

    def find_nearest_focus(self):
        """
        Handle the Slew tab's "Find nearest focus star" button: like
        :meth:`~nickel_focus.gui.controller.Controller.find_nearest_pointing`,
        but for names containing ``'Focusing'`` (matching ``slew_to_nearest.py
        -s Focusing`` with no ``-f``).
        """
        self._find_nearest('Focusing')

    def use_current_focus(self):
        """
        Handle the Single tab's "Use current focus" button: set its focus value
        to the telescope's current focus (the latest ``POCSECPA`` broadcast,
        rounded to a whole unit), so Acquire exposes there.  Acquire still
        asks to move the focus, which
        :meth:`~nickel_focus.focus.Focus.set_to` skips if the commanded focus
        is already that value.  Without a current focus value (e.g. no
        telescope connection), a warning is logged and the field is left
        unchanged.
        """
        value = self._latest.get(('nickelpoco', 'POCSECPA'))
        try:
            focus_value = float(value)
        except (TypeError, ValueError):
            log.warning('No current focus value is available; the Single tab is unchanged.')
            return
        self.window.control_panel.set_single_focus(focus_value)
        log.info(f'Single tab focus set to the current focus ({focus_value:.1f}).')

    def quit(self):
        """
        Handle the status bar's Quit button: close the window, exactly as its
        own close button would (the application exits once its last window
        closes).
        """
        self.window.close()

    # -- internals ------------------------------------------------------------

    def _fail(self, message, exc=None):
        """
        Log ``message`` as an error (which the Log tab shows, like the
        console).  If ``exc`` (the :obj:`Exception` that caused the failure) is
        provided, its full traceback is logged along with ``message``.
        """
        log.error(message, exc_info=exc)

    def _name_object(self, focus_sequence):
        """
        Set ``focus_sequence``'s
        :attr:`~nickel_focus.focus.FocusSequence.object_name` -- recorded with
        each exposure, with the focus, as the camera's ``OBJECT`` -- to the
        Slew tab's target name, if the telescope is pointed at that target.

        The name is used only if the Slew tab's target coordinates are within
        :attr:`MAX_TARGET_OFFSET_ARCMIN` of the telescope's current position
        (its latest ``POCRAA``/``POCDECA`` broadcast: the actual position, in
        the same catalog frame as the target).  Otherwise -- or if
        the two can't be compared -- the object stays ``'unknown'`` and a
        warning is logged; the Slew tab's name is left as it is.  With no
        target name, the object is ``'unknown'``.
        """
        name = self.window.control_panel.get_target_name()
        if name is None:
            return
        offset = self._target_offset()
        if offset is None:
            log.warning(
                f"Could not compare the Slew tab's target ({name}) with the telescope's "
                "current position; recording the object as 'unknown'."
            )
            return
        if offset > self.MAX_TARGET_OFFSET_ARCMIN:
            log.warning(
                f"The telescope is {offset:.1f} arcmin from the Slew tab's target ({name}), more "
                f"than {self.MAX_TARGET_OFFSET_ARCMIN:g} arcmin; recording the object as "
                "'unknown'."
            )
            return
        focus_sequence.object_name = name

    def _target_offset(self):
        """
        The separation, in arcminutes, between the Slew tab's target
        coordinates and the telescope's current position, or None if either
        is missing or can't be parsed.
        """
        ra_text, dec_text = self.window.control_panel.get_target_coordinates()
        current = self._current_pointing()
        if current is None:
            return None
        try:
            target = SkyCoord(ra=ra_text, dec=dec_text, unit=('hourangle', 'deg'))
        except ValueError:
            return None
        return target.separation(current).arcmin

    def _current_pointing(self):
        """
        The telescope's current position from the latest ``POCRAA``/
        ``POCDECA`` broadcasts, or None if there are none or they can't be
        parsed (see :meth:`_show_current_position` for why these keywords).
        """
        ra = self._latest.get(('nickelpoco', 'POCRAA'))
        dec = self._latest.get(('nickelpoco', 'POCDECA'))
        if ra is None or dec is None:
            return None
        try:
            return SkyCoord(ra=ra, dec=dec, unit=('hourangle', 'deg'))
        except ValueError:
            return None

    def _find_nearest(self, obj_search_str, file=None):
        """
        Shared implementation for
        :meth:`~nickel_focus.gui.controller.Controller.find_nearest_object`/
        :meth:`~nickel_focus.gui.controller.Controller.find_nearest_pointing`/
        :meth:`~nickel_focus.gui.controller.Controller.find_nearest_focus`:
        locate the nearest target and populate/report it on the Slew tab, or
        report a clear failure.

        Parameters
        ----------
        obj_search_str
            Forwarded to :func:`~nickel_focus.slew.find_nearest_target`.
        file
            Forwarded to :func:`~nickel_focus.slew.find_nearest_target`;
            ``None`` (the default) searches the packaged default catalog.
        """
        if self.telescope is None:
            self._fail('Could not find nearest target: no ktl connection is available.')
            return
        try:
            # The current position (POCRAA/POCDECA) is in the starlist's
            # catalog frame.
            name, ra, dec = slew.find_nearest_target(
                self.telescope.current, obj_search_str=obj_search_str, file=file
            )
        except Exception as e:
            # Not just bad starlists (ValueError/FileNotFoundError): reading
            # the telescope's position can also fail.
            self._fail(f'Could not find nearest target: {e}', e)
            return
        ra_text = ra.to_string(unit='hourangle', sep=':', pad=True, precision=2)
        dec_text = dec.to_string(unit='deg', sep=':', pad=True, alwayssign=True, precision=2)
        text = f'Nearest target: {name} (RA={ra_text}, Dec={dec_text})'
        log.info(text)
        self.window.control_panel.show_nearest_target(ra_text, dec_text, name)

    def _start_focus_worker(self, focus_sequence, mode, exp_kwargs=None, focus_value=None):
        """
        Create a :class:`~nickel_focus.gui.model.focus_worker.FocusWorker` for
        ``focus_sequence``, connect its signals to this Controller's ``_on_*``
        handlers, and start it running on its own background thread (see
        :meth:`~nickel_focus.gui.model.focus_worker.FocusWorker.run`).
        """
        self.focus_worker = FocusWorker(
            focus_sequence, method=self.method, mode=mode, exp_kwargs=exp_kwargs,
            focus_value=focus_value
        )
        self.focus_worker.stepComplete.connect(self._on_step_complete)
        self.focus_worker.focusSequenceFinished.connect(self._on_focus_sequence_finished)
        self.focus_worker.focusSequenceFailed.connect(self._fail)
        self.focus_worker.singleExposureFinished.connect(self._on_single_exposure_finished)
        self.focus_worker.finished.connect(self._on_focus_worker_finished)
        self._set_running(True)
        self.focus_worker.start()

    def _on_step_complete(self, result):
        """
        Handle one :class:`~nickel_focus.focus.StepResult` from the worker's
        :attr:`~nickel_focus.gui.model.focus_worker.FocusWorker.stepComplete`
        signal: add it to the selection (as the first star), update the
        image/curve panels, and log the step.  While a sequence runs (not a
        reanalysis), its tab's start button shows the next step as under way
        (see
        :meth:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.show_sequence_progress`);
        the buttons are restored when the worker finishes.
        """
        is_reanalyze = self.focus_worker is not None and self.focus_worker.mode == 'reanalyze'
        stepping = self.focus_worker is not None and self.focus_worker.mode == 'step'
        if stepping and self.focus_sequence is not None:
            # The next step is under way, unless that was the last.
            total = self._progress_total()
            if total is None or result.index + 2 <= total:
                self.window.control_panel.show_sequence_progress(
                    self._sequence_type, result.index + 2, total
                )
        if self._selection is None:
            self._selection = StarSelection()
        self._selection.append(result)
        # The boxes first, so that showing the exposure draws them.
        self._show_selection()
        if is_reanalyze:
            self.window.image_panel.update_result(result)
        else:
            self.window.image_panel.add_result(result)

        seq = self.focus_sequence
        if seq is None:
            total = None
        elif is_reanalyze:
            # Every exposure, single exposures added to the sequence included.
            total = len(seq.exposures)
        else:
            total = seq.expected_steps
        step_text = f'Step {result.index + 1}'
        if total:
            step_text += f'/{total}'
        step_text += (
            f' — Focus {result.focus_value:.0f}, '
            f'FWHM {focus.fwhm_text(result.fwhm, result.binning)}'
        )
        if result.measured:
            step_text += f', Source ({result.centroid[0]:.1f}, {result.centroid[1]:.1f})'
        if result.is_outlier:
            step_text += '  [outlier]'
        log.info(step_text)

    def _on_focus_sequence_finished(self, best_focus, best_fwhm):
        """
        Handle
        :attr:`~nickel_focus.gui.model.focus_worker.FocusWorker.focusSequenceFinished`:
        report the fitted result, and, for a live (Grid or Auto) sequence,
        make the best focus the Single tab's focus value.  This is the only
        fit that sets it (see
        :meth:`~nickel_focus.gui.controller.Controller._refit`).  A Replay's
        exposures may be from another night or target, whose best focus may
        not suit the telescope now, so it leaves the value alone.
        """
        binning = None if self.focus_sequence is None else self.focus_sequence.binning
        text = (
            f'Sequence finished: best focus {best_focus:.1f}, expected FWHM '
            f'{focus.fwhm_text(best_fwhm, binning)}'
        )
        if self._sequence_type == 'archive':
            log.info(f"{text}.  (A replay doesn't change the Single tab's focus value.)")
            return
        log.info(text)
        self.window.control_panel.show_best_focus(best_focus)

    def _on_single_exposure_finished(self, result):
        """
        Handle
        :attr:`~nickel_focus.gui.model.focus_worker.FocusWorker.singleExposureFinished`:
        add the exposure to the dataset -- or, if it can't join it (see
        :meth:`~nickel_focus.gui.controller.Controller._new_dataset_reason`),
        clear the dataset and start a new one
        (:class:`~nickel_focus.focus.ManualFocusSequence`) with it.  Then show
        it, whatever exposure was on display, plot it, refit, and report it.
        Repeated single exposures thus make a focus sequence of their own.  An
        exposure that couldn't be measured is still added and displayed (the
        reason has already been logged as a warning), but has no point to
        plot.
        """
        reason = self._new_dataset_reason(result)
        if reason is not None:
            self.clear_data(reason)
            self.focus_sequence = focus.ManualFocusSequence()
            self._selection = StarSelection()
        result = self.focus_sequence.add_result(result)
        self._selection.append(result)
        # The boxes first, so that showing the exposure draws them.
        self._show_selection()
        self.window.image_panel.add_result(result, show=True)
        if result.measured:
            text = (
                f'Took exposure at focus {result.focus_value:.0f}: measured FWHM '
                f'{focus.fwhm_text(result.fwhm, result.binning)}, '
                f'source ({result.centroid[0]:.1f}, {result.centroid[1]:.1f})'
            )
        else:
            text = (
                f'Took exposure at focus {result.focus_value:.0f}; its FWHM could not be '
                'measured.'
            )
        log.info(text)
        self._refit(quiet=True)
        # Limits fixed earlier (e.g. when a sequence ended) might leave out the
        # new point.
        limits = self._selection.plot_limits()
        if limits is not None:
            self.window.curve_panel.fix_limits(*limits)

    def _new_dataset_reason(self, result):
        """
        Why a single exposure's ``result`` can't join the dataset, so a new one
        must be started, or None if it can.  It can't if there's no dataset,
        a clear is queued (see
        :meth:`~nickel_focus.gui.controller.Controller._queue_clear`), the
        dataset is a Replay (archived and live exposures never mix), or the
        binnings differ or either is unknown (FWHMs are fit in pixels).
        """
        seq = self.focus_sequence
        if seq is None or not seq.exposures:
            return 'a new set of single exposures'
        if self._clear_pending:
            return self._clear_pending
        if isinstance(seq, focus.ArchiveFocusSequence):
            return 'a single exposure does not join replayed exposures'
        if result.binning is None or seq.binning != result.binning:
            return (
                f'this exposure\'s binning ({_binning_text(result.binning)}) differs from the '
                f'earlier exposures\' ({_binning_text(seq.binning)})'
            )
        return None

    def _show_selection(self):
        """
        Show the selected stars: their boxes on the image panel, their pooled
        points on the focus curve, and the displayed exposure's mean FWHM on
        the Single tab.
        """
        sel = self._selection
        boxes = {}
        if sel is not None:
            boxes = {result.exposure: sel.stars_in(i) for i, result in enumerate(sel.results)}
        self.window.image_panel.set_star_boxes(boxes)
        if sel is not None:
            points = sel.points()
            self.window.curve_panel.set_points(
                points, [sel.results[p.exposure].binning for p in points]
            )
        self._update_single_fwhm()

    def _update_single_fwhm(self, *_):
        """
        Show the displayed exposure's FWHM on the Single tab: the mean over the
        selected stars, in pixels and arcseconds, or dashes if nothing is
        displayed or it has no measurement.  Also the slot for
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.displayedResultChanged`.
        """
        sel, index = self._displayed_selection()
        if sel is None:
            self.window.control_panel.set_single_fwhm(None, None)
            return
        fwhm = sel.mean_fwhm(index)
        self.window.control_panel.set_single_fwhm(
            fwhm, focus.fwhm_arcsec(fwhm, sel.results[index].binning)
        )

    def _displayed_selection(self):
        """
        The selection covering the displayed exposure, and the exposure's
        position in it, or ``(None, None)``.
        """
        current = self.window.image_panel.current_result
        sel = self._selection
        if current is None or sel is None:
            return None, None
        for i, result in enumerate(sel.results):
            if result.exposure == current.exposure:
                return sel, i
        return None, None

    def _on_star_added(self, x, y):
        """
        Handle
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.starAdded`: add
        the star nearest ``(x, y)`` on the displayed exposure to the plotted
        data (or match it again, if already there), then refit.
        """
        sel, index = self._displayed_selection()
        if self._busy() or sel is None:
            return
        try:
            action, (sx, sy), matched = sel.add(index, x, y)
        except ValueError as e:
            log.warning(f'{e}  The plotted data is unchanged.')
            return
        verb = 'Added' if action == 'added' else 'Re-matched'
        log.info(
            f'{verb} the star at ({sx:.1f}, {sy:.1f}): matched in {matched} of '
            f'{len(sel.results)} exposures.'
        )
        self._show_selection()
        self._refit()

    def _on_star_removed(self, x, y):
        """
        Handle
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.starRemoved`:
        remove the selected star nearest ``(x, y)`` on the displayed exposure
        from the plotted data, then refit.
        """
        sel, index = self._displayed_selection()
        if self._busy() or sel is None:
            return
        try:
            sx, sy = sel.remove(index, x, y)
        except ValueError as e:
            log.warning(f'{e}  The plotted data is unchanged.')
            return
        log.info(f'Removed the star at ({sx:.1f}, {sy:.1f}).')
        self._show_selection()
        self._refit()

    def _refit(self, quiet=False):
        """
        Fit the selected stars' pooled data and log the best focus; or report
        that there's too little to fit -- a warning, or with ``quiet`` (after
        a single exposure, when too few points is expected) just a note.  The
        Single tab's focus value is left alone, so a value typed for the next
        exposure is never overwritten; only a finished sequence sets it (see
        :meth:`~nickel_focus.gui.controller.Controller._on_focus_sequence_finished`).
        """
        points = self._selection.points()
        try:
            *_, best_focus, best_fwhm = self._selection.fit()
        except ValueError as e:
            if quiet:
                log.info(f'{len(points)} point(s) on the focus curve; a fit needs at least 3.')
            elif not points:
                log.warning("No data to fit; press 'a' on a star to add one.")
            else:
                log.warning(f'{e}.')
            return
        binning = focus.common_binning(self._selection.results[p.exposure].binning for p in points)
        log.info(
            f'Refit {len(points)} points from {len(self._selection.stars)} star(s): best focus {best_focus:.1f}, '
            f'expected FWHM {focus.fwhm_text(best_fwhm, binning)}'
        )

    def _on_focus_worker_finished(self):
        """
        Handle :attr:`~nickel_focus.gui.model.focus_worker.FocusWorker.finished`
        (a signal every :class:`PySide6.QtCore.QThread` provides automatically,
        emitted once
        :meth:`~nickel_focus.gui.model.focus_worker.FocusWorker.run` returns):
        release the worker and restore hardware exclusivity.  When a sequence
        has been run or remeasured (however it ended), fix the focus curve's
        limits (see :meth:`~nickel_focus.selection.StarSelection.plot_limits`),
        so that adding and removing stars doesn't move them.
        """
        worker = self.focus_worker
        if (
            worker is not None and worker.mode in ('step', 'reanalyze')
            and worker.focus_sequence is self.focus_sequence and self._selection is not None
        ):
            limits = self._selection.plot_limits()
            if limits is not None:
                self.window.curve_panel.fix_limits(*limits)
        if self.focus_worker is not None:
            # QThread.wait() blocks (briefly) until the OS thread has
            # actually terminated. `finished` already means `run()` has
            # returned, so this is just tidying up bookkeeping, not
            # waiting for real work -- but it's the documented, correct
            # way to confirm a QThread is truly done before discarding
            # it.
            self.focus_worker.wait()
        self.focus_worker = None
        self._single_sequence = None
        self.window.control_panel.reset_sequence_progress()
        self._set_running(False)

    def _on_source_selected(self, x, y):
        """
        Handle
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.sourceSelected`:
        mark that source, then reanalyze against it.
        """
        self.set_method((x, y))
        self.reanalyze()

    def _on_pointing_star_selected(self, x, y):
        """
        Handle
        :attr:`~nickel_focus.gui.views.image_panel.ImagePanel.pointingStarSelected`:
        find the detected star nearest ``(x, y)`` on the displayed exposure,
        and make the offset that would move it to the image center the
        pending one.  If there's no star close enough, or the offset can't be
        determined or is too large, a warning is logged and any earlier
        pending offset is kept.

        The calculation is logged in full (see ``_pointing_offset_details``),
        so it can be checked by hand.  After an offset has been applied (and
        until the next slew), an offset measured on a later exposure is also
        logged as a fraction of the one applied: what remains of it.
        """
        result = self.window.image_panel.current_result
        if result is None:
            return
        star = pointing.nearest_source(result.source_positions, x, y)
        if star is None:
            log.warning(
                f'No star found within {pointing.SNAP_RADIUS:.0f} pixels of ({x:.1f}, {y:.1f}); '
                'the pointing offset is unchanged.'
            )
            return
        try:
            offset = pointing.pointing_offset(
                star, result.frame.shape, result.binning, exposure=result.exposure
            )
        except ValueError as e:
            log.warning(f'No pointing offset: {e}.')
            return
        self.pointing_offset = offset
        self.window.image_panel.show_pointing_offset(offset)
        self.window.control_panel.show_pointing_offset(offset.text())
        log.info(_pointing_offset_details(offset, result.binning))
        last = self._last_applied_offset
        if last is not None and last.exposure != offset.exposure and last.size > 0:
            log.info(
                f'Since the last offset applied ({last.text()}, measured on '
                f'{_exposure_name(last.exposure)}), the star is {offset.text()} from the '
                f'center: {100 * offset.size / last.size:.0f}% of that offset, if this is the '
                'same star.'
            )
        log.info(
            f'Pointing offset to center the star at ({star[0]:.1f}, {star[1]:.1f}): '
            f'{offset.text()}.  Press "Offset by ..." on the Slew tab to apply it.'
        )

    def _clear_pointing_offset(self):
        """Discard the pending pointing offset, if any, and its display."""
        self.pointing_offset = None
        self.window.image_panel.clear_pointing_offset()
        self.window.control_panel.show_pointing_offset(None)

    def _on_offset_finished(self):
        """
        Handle
        :attr:`~nickel_focus.gui.model.pointing_offset_worker.PointingOffsetWorker.offsetFinished`:
        remind the observer to check the result, and make "Mark centered"
        available.
        """
        self._offset_applied = True
        self._last_applied_offset = self._offset_in_progress
        self._update_mark_centered()
        log.info('Take a Single exposure to check the pointing.  Once the star is centered, '
                 'press "Mark centered" on the Single tab to keep the offset for later targets.')

    def _on_mark_finished(self):
        """
        Handle
        :attr:`~nickel_focus.gui.model.mark_centered_worker.MarkCenteredWorker.markFinished`:
        the offset is now part of the pointing zero point, so there's nothing
        left to mark.
        """
        self._offset_applied = False
        self._update_mark_centered()

    def _on_mark_worker_finished(self):
        """
        Handle the mark worker's ``finished`` signal: release the worker and
        restore hardware exclusivity.  See
        :meth:`~nickel_focus.gui.controller.Controller._on_focus_worker_finished`.
        """
        if self.mark_worker is not None:
            self.mark_worker.wait()
        self.mark_worker = None
        self._set_running(False)

    def _mark_centered_available(self):
        """
        Whether the target can be marked centered: a pointing offset has been
        applied from this GUI, and the latest relative offset totals
        (``POCRARCT``/``POCDERET``) aren't both zero.
        """
        return self._offset_applied and _relative_offset_applied(
            self._latest.get(('nickelpoco', 'POCRARCT')),
            self._latest.get(('nickelpoco', 'POCDERET')),
        )

    def _update_mark_centered(self, totals_broadcast=False):
        """
        Enable or disable the Single tab's "Mark centered" button (see
        :meth:`_mark_centered_available`).

        Parameters
        ----------
        totals_broadcast : :obj:`bool`, optional
            Whether this follows a broadcast of the totals.  If they are then
            zero (marked, or a new target from any GUI), the applied offset
            is gone, so it is forgotten.  Only a broadcast does this, so a
            broadcast still on its way when an offset finishes can't make
            the offset be forgotten.
        """
        available = self._mark_centered_available()
        if totals_broadcast and self._offset_applied and not available:
            self._offset_applied = False
        self.window.control_panel.set_mark_centered_available(available)

    def _on_offset_worker_finished(self):
        """
        Handle the offset worker's ``finished`` signal: release the worker,
        clear the (now applied, or failed) pending offset, and restore
        hardware exclusivity.  See
        :meth:`~nickel_focus.gui.controller.Controller._on_focus_worker_finished`.
        """
        if self.offset_worker is not None:
            self.offset_worker.wait()
        self.offset_worker = None
        self._clear_pointing_offset()
        self._set_running(False)

    def _busy(self):
        """Whether a sequence, exposure, slew, offset, mark, or finding chart is running."""
        return (
            self.focus_worker is not None or self.slew_worker is not None
            or self.offset_worker is not None or self.mark_worker is not None
            or self.chart_worker is not None
        )

    def _on_slew_finished(self):
        """
        Handle
        :attr:`~nickel_focus.gui.model.slew_worker.SlewWorker.slewFinished`:
        report that the telescope reached its target.
        """
        text = 'Move to target complete.'
        log.info(text)

    def _on_slew_worker_finished(self):
        """
        Handle :attr:`~nickel_focus.gui.model.slew_worker.SlewWorker.finished`
        (a signal every :class:`PySide6.QtCore.QThread` provides automatically,
        emitted once :meth:`~nickel_focus.gui.model.slew_worker.SlewWorker.run`
        returns): release the worker and restore hardware exclusivity.  See
        :meth:`~nickel_focus.gui.controller.Controller._on_focus_worker_finished`
        for why :meth:`PySide6.QtCore.QThread.wait` is called here.
        """
        if self.slew_worker is not None:
            self.slew_worker.wait()
        self.slew_worker = None
        self._set_running(False)

    def _connect_service(self, service_class):
        """
        Construct one of the shared KTL services
        (:attr:`~nickel_focus.gui.controller.Controller.poco`/
        :attr:`~nickel_focus.gui.controller.Controller.cam`), or return
        ``None`` if that's not possible.

        Without ``ktl``, this returns ``None`` silently.  Any other failure
        (e.g., ``ktl`` is available but the service doesn't answer) is logged
        as a warning rather than preventing the GUI from starting; the
        hardware tabs then report the missing connection when used.

        Parameters
        ----------
        service_class : :obj:`type`
            :class:`~nickel_focus.services.nickelpoco.NickelPoco` or
            :class:`~nickel_focus.services.nscicam.NSciCam`.
        """
        if not ktl_available():
            return None
        try:
            return service_class()
        except Exception as e:
            log.warning(
                f'Could not connect to the {service_class.service} service: {e}', exc_info=e
            )
            return None

    def _on_exposure_keyword(self, key, value):
        """
        Show a camera exposure setting (from its keyword's broadcast, or the
        value delivered when subscribing) on the Single/Grid/Auto tabs.

        Only a value that differs from what the fields already show is
        applied and logged -- as the camera's initial setting the first time,
        and as a change made elsewhere (e.g. another GUI, or the camera
        adjusting a requested exposure time) after that.  The broadcast that
        confirms the user's own edit therefore isn't logged.

        Parameters
        ----------
        key : :obj:`str`
            ``'exptime'``, ``'speed'``, or ``'binning'``.
        value : :obj:`str`
            The keyword's ascii value.
        """
        try:
            setting = ExposureConfig.setting_value(key, value)
        except ValueError as e:
            log.warning(f'Could not read the camera exposure {key} ({value!r}): {e}', exc_info=e)
            return
        self._camera_exposure[key] = setting
        previous = self._shown_exposure.get(key)
        if setting == previous:
            return
        self._show_exposure_settings({key: setting})
        if previous is None:
            log.info(f'Exposure {key} from the camera: {setting}')
        else:
            log.info(f'Exposure {key} changed on the camera: {previous} -> {setting}')

    def _on_exposure_setting_edited(self, key, value):
        """
        Slot for
        :attr:`~nickel_focus.gui.views.focus_control_panel.FocusControlPanel.exposureSettingEdited`:
        show the edited setting on all three exposure tabs, then write it to
        the camera (see
        :meth:`~nickel_focus.services.nscicam.ExposureConfig.configure`).

        The write runs on the GUI thread and waits for the camera to finish
        it, so a slow camera holds up the GUI meanwhile.  The camera's
        broadcast of the new value then confirms it.  A rejected write is
        reported as a failure, and the fields go back to the camera's
        setting.  Without the camera service, the edit only syncs the tabs.
        """
        self._show_exposure_settings({key: value})
        if self.cam is None:
            return
        try:
            self.cam.cfg.configure(**{key: value})
        except Exception as e:
            self._fail(f'Could not set the exposure {key} to {value}: {e}', e)
            if key in self._camera_exposure:
                self._show_exposure_settings({key: self._camera_exposure[key]})
            return
        log.info(f'Exposure {key} set to {value}')

    def _show_exposure_settings(self, config):
        """
        Show ``config`` (exposure ``key`` -> value) on the Single/Grid/Auto
        tabs and remember it as shown.  A speed or binning that isn't one of
        the options is added as a new button, with a warning.
        """
        added = self.window.control_panel.set_exposure_config(config)
        self._shown_exposure.update(config)
        for key in added:
            log.warning(
                f'Exposure {key} {config[key]!r} is not one of the GUI options; added it as a '
                f'{key} option.'
            )

    def _subscribe(self, service, names):
        """
        Subscribe :attr:`_ktl_bridge` to ``names`` in ``service`` (see
        :meth:`~nickel_focus.services.base.KTLService.subscribe`), unless
        ``service`` is ``None``.  A failure is logged as a warning; the
        affected indicators then stay red.
        """
        if service is None:
            return
        try:
            service.subscribe(names, self._ktl_bridge.relay)
        except Exception as e:
            log.warning(
                f'Could not subscribe to the {service.service} status keywords: {e}', exc_info=e
            )

    def _on_keyword_changed(self, service, keyword, value):
        """
        Slot for :attr:`~nickel_focus.gui.ktl_bridge.KTLBridge.keywordChanged`
        (on the GUI thread): record ``value`` and update whatever shows it --
        a status indicator, (rate-limited) the Slew tab's current position, or
        the exposure fields.
        """
        self._latest[service, keyword] = value
        if (service, keyword) == ('nickelpoco', 'POCSECPA'):
            self._initialize_single_focus(value)
        if (service, keyword) in _EXPOSURE_KEYWORDS:
            self._on_exposure_keyword(_EXPOSURE_KEYWORDS[service, keyword], value)
            return
        if (service, keyword) in _POSITION_KEYWORDS:
            if not self._position_timer.isActive():
                self._position_timer.start()
            return
        if (service, keyword) in _OFFSET_KEYWORDS:
            self._update_mark_centered(totals_broadcast=True)
            return
        for key in _INDICATOR_KEYWORDS.get((service, keyword), ()):
            self._show_indicator(key)

    def _initialize_single_focus(self, value):
        """
        Set the Single tab's focus value to the first current focus
        (``POCSECPA``) received, rounded; later values leave it alone, so a
        value the user enters, or a sequence's best focus, is kept.
        """
        if self._single_focus_initialized:
            return
        try:
            focus_value = float(value)
        except (TypeError, ValueError):
            return
        self._single_focus_initialized = True
        self.window.control_panel.set_single_focus(focus_value)

    def _show_indicator(self, key):
        """
        Set one :class:`~nickel_focus.gui.views.status_bar.StatusBar` indicator
        from the latest value of its keyword (see ``_INDICATORS`` for each
        keyword and its mapping to a color):

        - **Slew** -- ``nickelpoco.POCSTOP`` (telescope movement allowed).
        - **Track** -- ``nickelpoco.POCTRCK``.
        - **On Target** -- ``nickelpoco.POCOT``.
        - **Focus** -- ``nickelpoco.POCSECLK`` (the secondary's lock) sets the
          color; the text gives the current focus value,
          ``nickelpoco.POCSECPA``, e.g. ``Focus 345.2`` (``Focus —`` until there is
          a value, as without a connection).  The same text labels the Single
          tab's "Use current focus" button.
        - **Exp** -- ``nscicam.EXPSTATE``.

        An indicator with no value yet (including when its service isn't
        connected) is red with its default text.
        """
        service, keyword, state_function = _INDICATORS[key]
        value = self._latest.get((service, keyword))
        state = 'error' if value is None else state_function(value)
        text = None
        if key == 'focus':
            text = _focus_text(self._latest.get(('nickelpoco', 'POCSECPA')))
            self.window.control_panel.set_current_focus(text)
        self.window.status_bar.set_indicator(key, state, text)

    def _show_current_position(self):
        """
        Show the latest ``POCRAA``/``POCDECA`` values on the Slew tab's live
        "current position" display, or "—" if there are none yet (e.g. no
        telescope connection) or they can't be parsed.  A value that can't be
        parsed is logged as a warning, once per run of bad values.

        ``POCRAA``/``POCDECA`` are the telescope's actual position, from the
        encoders, in the mean (catalog) frame of the targets: the display
        follows the telescope as it moves, and matches the target the
        observer entered once it arrives.  (``POCORAA``/``POCODECA`` are the
        same position in poco's observed frame, which differs by precession,
        the pointing zero point, and refraction -- some 10-20 arcminutes.)
        """
        ra = self._latest.get(('nickelpoco', 'POCRAA'))
        dec = self._latest.get(('nickelpoco', 'POCDECA'))
        if ra is None or dec is None:
            self.window.control_panel.set_current_position('—', '—')
            return
        try:
            ra_text = Angle(ra, unit='hourangle').to_string(
                unit='hourangle', sep=':', pad=True, precision=2
            )
            dec_text = Angle(dec, unit='deg').to_string(
                unit='deg', sep=':', pad=True, alwayssign=True, precision=2
            )
        except ValueError as e:
            if not self._bad_position_logged:
                log.warning(
                    f'Could not read the current telescope position (RA={ra!r}, Dec={dec!r}): '
                    f'{e}', exc_info=e
                )
            self._bad_position_logged = True
            self.window.control_panel.set_current_position('—', '—')
            return
        self._bad_position_logged = False
        self.window.control_panel.set_current_position(ra_text, dec_text)

    def _set_running(self, running):
        """Propagate the hardware-exclusivity state to the View."""
        self.window.control_panel.set_running(running)
        self.window.status_bar.set_running(running)
        self.window.image_panel.set_selection_enabled(not running)


# -- status-indicator state mappings ------------------------------------------
#
# Each function maps one KTL keyword's (ascii) value to a StatusBar indicator
# state: 'ok' (green), 'warn' (yellow), or 'error' (red).
# String values are compared case-insensitively, ignoring surrounding
# whitespace.

def _normalize(value):
    """Return ``value`` as a lowercase string with surrounding whitespace removed."""
    return str(value).strip().lower()


def _movement_state(value):
    """``POCSTOP``: green if movement is ``allowed``, red otherwise."""
    return 'ok' if _normalize(value) == 'allowed' else 'error'


def _track_state(value):
    """``POCTRCK``: green if tracking is ``on``, yellow otherwise."""
    return 'ok' if _normalize(value) == 'on' else 'warn'


def _target_state(value):
    """
    ``POCOT``: green if on target (``0``), yellow if off target (``1``), red for
    an error (``-1``) or any value that isn't one of those three.
    """
    try:
        code = int(_normalize(value))
    except ValueError:
        return 'error'
    return {0: 'ok', 1: 'warn'}.get(code, 'error')


def _seclk_state(value):
    """``POCSECLK``: green if the secondary is locked (``on``), yellow otherwise."""
    return 'ok' if _normalize(value) == 'on' else 'warn'


def _expstate_state(value):
    """``EXPSTATE``: green if the camera is ``Ready``, yellow otherwise."""
    return 'ok' if _normalize(value) == 'ready' else 'warn'


def _exposure_name(path):
    """An exposure's file name for the Log, or ``'an unknown exposure'``."""
    return 'an unknown exposure' if path is None else path.name


def _pointing_offset_details(offset, binning):
    """
    The calculation behind a pointing offset, for the Log, so it can be
    checked by hand (e.g. against DS9, whose pixel coordinates are 1-based):
    the exposure, its binning and pixel scale, the star and image center
    (0-based, as everywhere in this program), the star's displacement from
    the center in pixels, and the offset in arcseconds.
    """
    scale = focus.ARCSEC_PER_UNBINNED_PIXEL * binning
    (sx, sy), (cx, cy) = offset.star, offset.center
    dx, dy = sx - cx, sy - cy
    return (
        f'Pointing offset measured on {_exposure_name(offset.exposure)} '
        f'({_binning_text(binning)} binning, {scale:.4f}″/pixel): star at ({sx:.2f}, {sy:.2f}), '
        f'image center ({cx:.2f}, {cy:.2f}) (0-based pixels; DS9 shows each 1 more); the star is '
        f'{dx:+.2f}, {dy:+.2f} pixels from the center in x, y (East is -x, North is -y), so the '
        f'telescope moves {-dx * scale:+.2f}″ E, {-dy * scale:+.2f}″ N.'
    )


def _binning_text(binning):
    """A binning for the Log, e.g. ``'2x2'``, or ``'unknown'``."""
    return 'unknown' if binning is None else f'{binning}x{binning}'


def _focus_text(value):
    """``POCSECPA``: the Focus indicator's text, e.g. ``'Focus 345.2'``, or None if unknown."""
    try:
        return f'Focus {float(value):.1f}'
    except (TypeError, ValueError):
        return None


def _relative_offset_applied(ra_total, dec_total):
    """
    Whether either relative offset total is non-zero, from the ascii values
    of ``POCRARCT`` (hours) and ``POCDERET`` (degrees).  A missing or
    unparsable value counts as zero, so "Mark centered" stays disabled when
    the totals are unknown.
    """
    for value, unit in ((ra_total, 'hourangle'), (dec_total, 'deg')):
        if value is None:
            continue
        try:
            arcsec = Angle(str(value).strip(), unit=unit).arcsec
        except (ValueError, TypeError):
            continue
        if abs(arcsec) > slew.OFFSET_ZERO:
            return True
    return False


# Each status-bar indicator: (service, keyword, mapping of its value to a state).
_INDICATORS = {
    'movement': ('nickelpoco', 'POCSTOP', _movement_state),
    'track': ('nickelpoco', 'POCTRCK', _track_state),
    'target': ('nickelpoco', 'POCOT', _target_state),
    'focus': ('nickelpoco', 'POCSECLK', _seclk_state),
    'exp': ('nscicam', 'EXPSTATE', _expstate_state),
}

# The indicators each keyword affects; POCSECPA is the Focus indicator's text.
_INDICATOR_KEYWORDS = {
    (service, keyword): (key,) for key, (service, keyword, _) in _INDICATORS.items()
}
_INDICATOR_KEYWORDS['nickelpoco', 'POCSECPA'] = ('focus',)

# The Slew tab's current position.
_POSITION_KEYWORDS = {('nickelpoco', 'POCRAA'), ('nickelpoco', 'POCDECA')}

# The relative offset totals, which enable "Mark centered".
_OFFSET_KEYWORDS = {('nickelpoco', 'POCRARCT'), ('nickelpoco', 'POCDERET')}

# The exposure fields: keyword -> ExposureConfig setting key.
_EXPOSURE_KEYWORDS = {
    ('nscicam', keyword): key for key, keyword in ExposureConfig.keywords.items()
}

# Every keyword the Controller subscribes to (all of the above), by service.
_POCO_DISPLAY_KEYWORDS = (
    'POCSTOP', 'POCTRCK', 'POCOT', 'POCSECLK', 'POCSECPA', 'POCRAA', 'POCDECA',
    'POCRARCT', 'POCDERET',
)
_CAM_DISPLAY_KEYWORDS = ('EXPSTATE', 'EXPOSURE', 'AMPCONF', 'BINNING')
