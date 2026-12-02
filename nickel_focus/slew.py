"""
Pointing the Nickel telescope (:class:`NickelTelescopePointing`), plus a helper
to locate the nearest known target in a starlist.
"""

from pathlib import Path
import time

from astropy.coordinates import Angle, SkyCoord
import astropy.units as u
import numpy as np

from nickel_focus import log
from nickel_focus import starlist
from nickel_focus.services.base import require

# Timing for NickelTelescopePointing.slew_to_refactor_a/_b.  Unverified.

SLEW_START_TIMEOUT = 5.
"""
Seconds, after the move is commanded, for ``POCOCMD`` to report that it has
started.  Unverified.
"""

SLEW_TIMEOUT = 300.
"""Seconds for a slew to finish (``POCOCMD`` to leave ``1``).  Unverified."""

SLEW_ON_TARGET_TIMEOUT = 10.
"""Seconds, after a slew finishes, for ``POCOT`` to read ``0``.  Unverified."""

TARGET_MATCH = 1 * u.arcsec
"""How close poco's target (``POCRAT``/``POCDECT``) must be to the requested one."""

# Timing for NickelTelescopePointing.apply_offset_refactor.  Unverified.

OFFSET_START_TIMEOUT = 2.
"""
Seconds, after a relative move is written, for ``POCOCMD`` to report that
the move has started.  Unverified.
"""

OFFSET_TIMEOUT = 30.
"""Seconds for a relative move to finish (``POCOCMD`` to leave ``1``).  Unverified."""

MARK_TIMEOUT = 5.
"""
Seconds, after ``POCGDOT`` is written, for the relative offsets to return to
zero.  Unverified.
"""

MARK_ON_TARGET_TIMEOUT = 30.
"""Seconds, after the mark, for ``POCOT`` to read ``0``.  Unverified."""

OFFSET_ZERO = 0.01
"""A relative offset (arcsec) at most this large counts as zero after a mark."""


def _ra_text(coo):
    """``coo``'s RA, sexagesimal hours."""
    return coo.ra.to_string(unit='hourangle', sep=':', pad=True, precision=2)


def _dec_text(coo):
    """``coo``'s Dec, signed sexagesimal degrees."""
    return coo.dec.to_string(unit='deg', sep=':', pad=True, alwayssign=True, precision=2)


class NickelTelescopePointing:
    """
    Read and command the telescope's pointing.

    Parameters
    ----------
    poco : :class:`~nickel_focus.services.nickelpoco.NickelPoco`
        The telescope service.
    """
    def __init__(self, poco):
        self.poco = poco

    @property
    def current(self):
        """
        The telescope's current pointing (see
        :meth:`~nickel_focus.services.nickelpoco.NickelPoco.pointing`).

        Returns
        -------
        astropy.coordinates.SkyCoord
            The current RA/Dec.
        """
        return self.poco.pointing()

    def slew_to(self, ra, dec):
        """
        Command the telescope to slew to a new position, after checking that it
        is in a state that allows a new target to be commanded.

        Parameters
        ----------
        ra
            Right ascension of the target.  May be a bare number (assumed to be
            hours) or a sexagesimal string, or any
            :class:`astropy.units.Quantity`/:class:`astropy.coordinates.Angle`
            (in which case its own unit is used instead).
        dec
            Declination of the target, interpreted the same way as ``ra`` except
            a bare number is assumed to be degrees.

        Raises
        ------
        ValueError
            Raised if telescope movement is disabled, tracking is disabled, the
            telescope is not ready to move to a new target, or the telescope
            fails to reach the target within 5 minutes.
        ~nickel_focus.services.base.KTLTimeoutError
            Raised if the telescope service doesn't reply to one of these
            checks.
        """
        require(
            self.poco.movement_allowed(timeout=0.5), 'Telescope movement is disabled!',
            'No reply from nickelpoco.POCSTOP; cannot tell whether telescope movement is allowed.'
        )
        require(
            self.poco.tracking(timeout=0.5), 'Tracking is disabled!',
            'No reply from nickelpoco.POCTRCK; cannot tell whether the telescope is tracking.'
        )
        require(
            self.poco.on_target(timeout=0.5), 'Telescope is not ready to move to a new target!',
            'No reply from nickelpoco.POCOT; cannot tell whether the telescope is ready to move.'
        )

        # TODO: Need to add checks that the request is within the pointing
        # limits.
        target_coo = SkyCoord(ra=ra, dec=dec, unit=('hourangle', 'deg'))
        log.info(f'Moving to RA={_ra_text(target_coo)}, Dec={_dec_text(target_coo)}')
        # POCRAD/POCDECD, in binary radians (see NickelPoco.set_pointing_demand).
        self.poco.set_pointing_demand(target_coo.ra, target_coo.dec)

        # TODO: Need a better way to determine if the move fails!  Timeout
        # currently set at 5 min.
        # TODO: Is there a way to appropriately handle a failed move?
        require(
            self.poco.on_target(timeout=300),
            'Telescope failed to make it to target within 5 min.',
            'No reply from nickelpoco.POCOT; cannot tell whether the telescope reached the target.'
        )

    def slew_to_refactor_a(self, ra, dec):
        """
        Slew to a new target by writing the desired position (``POCRAD``,
        then ``POCDECD``), waiting on ``POCOCMD`` for the move to start and
        end.

        Option (a) of the slew algorithm: the same keywords as
        :meth:`slew_to`, with the gates, completion, and confirmation of
        :meth:`slew_to_refactor_b` (see :meth:`_slew`).  ``POCEPOCH`` isn't
        written: the coordinates are passed as given.

        The RA and Dec are separate writes.  If the ``POCRAD`` write starts
        a move of its own, the first ``POCOCMD = 1`` is that move's, and the
        wait for the end may finish with the RA move instead of the Dec one;
        the final check of poco's target would then raise.

        Parameters
        ----------
        ra, dec
            The target's right ascension and declination, as for
            :meth:`slew_to`.

        Raises
        ------
        ValueError
            Raised if telescope movement is disabled, tracking is disabled,
            the telescope is still moving, the move doesn't start, doesn't
            finish within :data:`SLEW_TIMEOUT`, or fails, or poco's target
            (``POCRAT``/``POCDECT``) isn't the requested one.
        ~nickel_focus.services.base.KTLTimeoutError
            Raised if the telescope service doesn't reply.
        """
        target_coo = SkyCoord(ra=ra, dec=dec, unit=('hourangle', 'deg'))
        self._slew(
            target_coo, f'Moving to RA={_ra_text(target_coo)}, Dec={_dec_text(target_coo)}',
            lambda: self.poco.set_pointing_demand(target_coo.ra, target_coo.dec),
            'nickelpoco.POCRAD/POCDECD'
        )

    def slew_to_refactor_b(self, ra, dec, epoch=2000., name=None):
        """
        Slew to a new target by setting it as poco's next target and then
        moving to it (``POCTOTA``), waiting on ``POCOCMD`` for the move to
        start and end.

        Option (b) of the slew algorithm: writes the next target
        (``POCNXRA``, ``POCNXDEC``, ``POCNXEPO``, ``POCNXEPT``, and
        ``POCNXNME`` if ``name`` is given), and then ``POCTOTA`` starts the
        move.  The gates, completion, and confirmation are those of
        :meth:`_slew`.

        Parameters
        ----------
        ra, dec
            The target's right ascension and declination, as for
            :meth:`slew_to`.
        epoch : :obj:`float`, optional
            The epoch of the coordinates, in Julian years.
        name : :obj:`str`, optional
            The target's name, written to ``POCNXNME``.

        Raises
        ------
        ValueError
            Raised if telescope movement is disabled, tracking is disabled,
            the telescope is still moving, the move doesn't start, doesn't
            finish within :data:`SLEW_TIMEOUT`, or fails, or poco's target
            (``POCRAT``/``POCDECT``) isn't the requested one (the next target
            wasn't taken as the target).
        ~nickel_focus.services.base.KTLTimeoutError
            Raised if the telescope service doesn't reply.
        """
        target_coo = SkyCoord(ra=ra, dec=dec, unit=('hourangle', 'deg'))
        self._slew(
            target_coo,
            f'Moving to RA={_ra_text(target_coo)}, Dec={_dec_text(target_coo)} (epoch {epoch:g})',
            lambda: self.poco.set_next_target(target_coo.ra, target_coo.dec, epoch=epoch, name=name),
            'nickelpoco.POCTOTA', move=self.poco.move_to_target
        )

    def _slew(self, target_coo, message, command, commanded_by, move=None):
        """
        Slew to ``target_coo``, with ``command`` (and then ``move``, if
        given) starting the move.

        The steps:

        - Check that movement is allowed, tracking is on, and the telescope
          isn't still moving (``POCOCMD != 1``); warn if its last move failed
          (``-1``).  ``POCOT`` isn't checked: it reads ``1`` whenever a
          relative offset is applied, which doesn't prevent a new target.
        - Log ``message``, start watching ``POCOCMD`` broadcasts, call
          ``command`` and ``move``, and wait up to
          :data:`SLEW_START_TIMEOUT` for ``POCOCMD`` to broadcast ``1``.
          Watching from before the writes means a move that starts, or even
          finishes, before they return is still seen.
        - If no move starts: return if poco's target (``POCRAT``/``POCDECT``)
          is the requested one and the telescope is on it (``POCOT == 0``);
          raise otherwise.
        - Wait up to :data:`SLEW_TIMEOUT` for ``POCOCMD`` to leave ``1``, and
          raise if it reads ``-1``.
        - Raise if poco's target isn't the requested one; warn if the
          telescope doesn't then report being on target (``POCOT == 0``).

        Parameters
        ----------
        target_coo : :class:`~astropy.coordinates.SkyCoord`
            The target.
        message : :obj:`str`
            Logged before the move is commanded.
        command : callable
            Called with no arguments to write the target.
        commanded_by : :obj:`str`
            The keyword(s) whose write starts the move, for error messages.
        move : callable, optional
            Called with no arguments after ``command``, to start the move.

        Raises
        ------
        ValueError, ~nickel_focus.services.base.KTLTimeoutError
            As for :meth:`slew_to_refactor_a` and :meth:`slew_to_refactor_b`.
        """
        require(
            self.poco.movement_allowed(timeout=0.5), 'Telescope movement is disabled!',
            'No reply from nickelpoco.POCSTOP; cannot tell whether telescope movement is allowed.'
        )
        require(
            self.poco.tracking(timeout=0.5), 'Tracking is disabled!',
            'No reply from nickelpoco.POCTRCK; cannot tell whether the telescope is tracking.'
        )
        require(
            self.poco.not_moving(timeout=0.5), 'The telescope is still moving!',
            'No reply from nickelpoco.POCOCMD; cannot tell whether the telescope is moving.'
        )
        if self.poco.move_state() == -1:
            log.warning('The previous telescope move failed (nickelpoco.POCOCMD = -1).')

        log.info(message)
        started = self.poco.watch_move_start()
        command()
        if move is not None:
            move()
        if not started.wait(SLEW_START_TIMEOUT):
            if self._is_target(target_coo) and self.poco.on_target(timeout=0.5):
                log.info('The telescope is already on the target; it did not move.')
                return
            raise ValueError(
                f'The telescope did not start moving within {SLEW_START_TIMEOUT:g} s of '
                f'{commanded_by} being written.  {self._target_report(target_coo)}'
            )
        require(
            self.poco.not_moving(timeout=SLEW_TIMEOUT),
            f'The telescope did not finish its move within {SLEW_TIMEOUT:g} s.',
            'No reply from nickelpoco.POCOCMD; cannot tell whether the telescope finished moving.'
        )
        if self.poco.move_state() == -1:
            raise ValueError('The telescope failed to reach the target (nickelpoco.POCOCMD = -1).')
        if not self._is_target(target_coo):
            raise ValueError(
                f'The telescope moved, but not to the requested target.  '
                f'{self._target_report(target_coo)}'
            )
        if not self.poco.on_target(timeout=SLEW_ON_TARGET_TIMEOUT):
            log.warning('The move finished, but the telescope does not report being on target '
                        '(nickelpoco.POCOT).')

    def _is_target(self, coo):
        """Whether poco's target (``POCRAT``/``POCDECT``) is within :data:`TARGET_MATCH` of ``coo``."""
        return self.poco.target().separation(coo) <= TARGET_MATCH

    def _target_report(self, coo):
        """Text comparing poco's target with ``coo``, for an error message."""
        target = self.poco.target()
        return (f'poco\'s target is RA={_ra_text(target)}, Dec={_dec_text(target)}; '
                f'requested RA={_ra_text(coo)}, Dec={_dec_text(coo)}.')

    def apply_offset(self, east, north):
        """
        Offset the telescope's pointing, then mark the new position as on
        target, after checking that the telescope may move.

        The offset goes through the guider offsets (see
        :meth:`~nickel_focus.services.nickelpoco.NickelPoco.apply_guider_offset`),
        and then ``POCGDOT`` marks the telescope on target (see
        :meth:`~nickel_focus.services.nickelpoco.NickelPoco.mark_guider_on_target`).
        If the telescope doesn't then report being on target, a warning is
        logged, but the offset itself succeeded, so nothing is raised.

        Parameters
        ----------
        east, north : :obj:`float`
            The offset, in arcseconds on the sky: positive points the
            telescope further East and North.

        Raises
        ------
        ValueError
            Raised if telescope movement is disabled, tracking is disabled, or
            the offset doesn't finish or fails.
        ~nickel_focus.services.base.KTLTimeoutError
            Raised if the telescope service doesn't reply.
        """
        # Imported here, not at the top, so that pointing (and the plotting
        # it imports through focus) isn't loaded just to slew.
        from nickel_focus.pointing import offset_text

        require(
            self.poco.movement_allowed(timeout=0.5), 'Telescope movement is disabled!',
            'No reply from nickelpoco.POCSTOP; cannot tell whether telescope movement is allowed.'
        )
        require(
            self.poco.tracking(timeout=0.5), 'Tracking is disabled!',
            'No reply from nickelpoco.POCTRCK; cannot tell whether the telescope is tracking.'
        )
        log.info(f'Applying pointing offset: {offset_text(east, north)}')
        self.poco.apply_guider_offset(east, north)
        on_target = self.poco.mark_guider_on_target()
        if on_target:
            log.info('Pointing offset applied; marked on target.')
        elif on_target is None:
            log.warning(
                'Pointing offset applied, but nickelpoco.POCOT did not reply, so whether the '
                'telescope is marked on target is unknown.'
            )
        else:
            log.warning(
                'Pointing offset applied, but the telescope did not report being on target '
                '(nickelpoco.POCOT) after it was marked on target.'
            )


    def apply_offset_refactor(self, east, north):
        """
        Offset the telescope's pointing with relative moves, then mark the
        new position as on target, as the observer GUI's offset and "Mark
        target as centered" do.

        The steps:

        - Check that movement is allowed, tracking is on (relative moves have
          no effect without it), and the telescope isn't still moving
          (``POCOCMD != 1``).
        - For each non-zero axis in turn, East then North: write the relative
          move (``POCRARC``, in plate coordinates, or ``POCDERE``), wait up to
          :data:`OFFSET_START_TIMEOUT` for ``POCOCMD`` to broadcast ``1``,
          then up to :data:`OFFSET_TIMEOUT` for it to leave ``1``, and raise
          if it reads ``-1``.
        - Write ``POCGDOT``, folding the relative offsets into the guider
          correction (``POCGDX``/``POCGDY``), and wait up to
          :data:`MARK_TIMEOUT` for the relative offsets (``POCRARCT``,
          ``POCDERET``) to return to zero; raise if they don't.  Then wait up
          to :data:`MARK_ON_TARGET_TIMEOUT` for the telescope to report being
          on target (``POCOT == 0``), and warn if it doesn't.

        Any relative offset already applied (from the observer GUI, say) is
        folded into the guider correction along with this one.  The change in
        ``POCGDX``/``POCGDY`` is logged.

        Parameters
        ----------
        east, north : :obj:`float`
            The offset, in arcseconds on the sky: positive points the
            telescope further East and North.

        Raises
        ------
        ValueError
            Raised if telescope movement is disabled, tracking is disabled,
            the telescope is still moving, an offset doesn't start, doesn't
            finish within :data:`OFFSET_TIMEOUT`, or fails, or the mark
            doesn't clear the relative offsets.
        ~nickel_focus.services.base.KTLTimeoutError
            Raised if the telescope service doesn't reply.
        """
        from nickel_focus.pointing import offset_text

        require(
            self.poco.movement_allowed(timeout=0.5), 'Telescope movement is disabled!',
            'No reply from nickelpoco.POCSTOP; cannot tell whether telescope movement is allowed.'
        )
        require(
            self.poco.tracking(timeout=0.5), 'Tracking is disabled!',
            'No reply from nickelpoco.POCTRCK; cannot tell whether the telescope is tracking.'
        )
        require(
            self.poco.not_moving(timeout=0.5), 'The telescope is still moving!',
            'No reply from nickelpoco.POCOCMD; cannot tell whether the telescope is moving.'
        )

        log.info(f'Applying pointing offset: {offset_text(east, north)}')
        correction = self.poco.guider_correction()
        if east != 0:
            self._offset_axis(self.poco.offset_ra, east, 'nickelpoco.POCRARC')
        if north != 0:
            self._offset_axis(self.poco.offset_dec, north, 'nickelpoco.POCDERE')

        self.poco.mark_on_target()
        end = time.monotonic() + MARK_TIMEOUT
        while True:
            remaining = self.poco.relative_offset()
            if all(abs(value) <= OFFSET_ZERO for value in remaining):
                break
            if time.monotonic() >= end:
                raise ValueError(
                    f'Marking the target centered (nickelpoco.POCGDOT) did not clear the relative '
                    f'offsets within {MARK_TIMEOUT:g} s: {remaining[0]:+.2f}" E, '
                    f'{remaining[1]:+.2f}" N remain.'
                )
            time.sleep(0.1)
        new_correction = self.poco.guider_correction()
        log.info(f'Guider correction (POCGDX, POCGDY) changed by '
                 f'{new_correction[0] - correction[0]:+.2f}", '
                 f'{new_correction[1] - correction[1]:+.2f}".')

        on_target = self.poco.on_target(timeout=MARK_ON_TARGET_TIMEOUT)
        if on_target:
            log.info('Pointing offset applied; marked on target.')
        elif on_target is None:
            log.warning(
                'Pointing offset applied, but nickelpoco.POCOT did not reply, so whether the '
                'telescope is marked on target is unknown.'
            )
        else:
            log.warning(
                'Pointing offset applied, but the telescope did not report being on target '
                '(nickelpoco.POCOT) after it was marked on target.'
            )

    def _offset_axis(self, write, arcsec, keyword):
        """
        Apply one relative move with ``write(arcsec)`` (the keyword it writes
        is ``keyword``), and wait for ``POCOCMD`` to report that it started
        and finished.
        """
        started = self.poco.watch_move_start()
        write(arcsec)
        if not started.wait(OFFSET_START_TIMEOUT):
            raise ValueError(
                f'The telescope did not start moving within {OFFSET_START_TIMEOUT:g} s of '
                f'{keyword} being written.'
            )
        require(
            self.poco.not_moving(timeout=OFFSET_TIMEOUT),
            f'The offset ({keyword}) did not finish within {OFFSET_TIMEOUT:g} s.',
            'No reply from nickelpoco.POCOCMD; cannot tell whether the offset finished.'
        )
        if self.poco.move_state() == -1:
            raise ValueError(f'The offset ({keyword}) failed (nickelpoco.POCOCMD = -1).')


def find_nearest_target(telescope_coo, obj_search_str=None, file=None):
    """
    Find the starlist target nearest the telescope's current pointing.

    Parameters
    ----------
    telescope_coo
        The position to measure separations from, typically
        :attr:`~nickel_focus.slew.NickelTelescopePointing.current`.
    obj_search_str
        If given, only targets whose name contains this substring are
        considered; if ``None``, every target in the file is considered.
    file
        Path to a starlist file to search (see
        :func:`~nickel_focus.starlist.parse_starlist` for the supported format).
        If ``None``, the packaged default catalog of pointing/focus stars
        (``nickel_focus/data/point_focus.txt``) is used.

    Returns
    -------
    name : str
        The nearest target's name.
    ra : astropy.coordinates.Angle
        The nearest target's right ascension.
    dec : astropy.coordinates.Angle
        The nearest target's declination.

    Raises
    ------
    ValueError
        Raised if ``obj_search_str`` is given but no target name in ``file``
        contains it.
    """
    _file = (
        Path(__file__).resolve().parent / 'data' / 'point_focus.txt'
        if file is None else Path(file).absolute()
    )
    tbl = starlist.parse_starlist(_file)

    if obj_search_str is not None:
        selected = [obj_search_str in obj_name for obj_name in tbl['name']]
        if np.sum(selected) == 0:
            raise ValueError(f'{_file} has no object names containing {obj_search_str}')
        tbl = tbl[selected]

    obj_coo = SkyCoord(ra=tbl['ra'], dec=tbl['dec'], unit=('hourangle', 'deg'))
    offsets = telescope_coo.separation(obj_coo)
    nearest_obj = tbl[np.argmin(offsets)]
    return (
        nearest_obj['name'],
        Angle(nearest_obj['ra'], unit='deg'),
        Angle(nearest_obj['dec'], unit='deg'),
    )