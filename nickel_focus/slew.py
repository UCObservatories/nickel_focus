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
from nickel_focus.pointing import MAX_MARK_OFFSET, MAX_POINTING_OFFSET, offset_text
from nickel_focus.services.base import require

# Timing for NickelTelescopePointing.slew_to and apply_offset.  Each is a few
# times the longest time measured at the telescope.

SLEW_START_TIMEOUT = 2.
"""
Seconds, after the target is written, for ``POCOCMD`` to report that a move
has started.  Moves start 0.1--0.3 s after the write.  Also how long a slew
to the current target (which starts no move) takes to return.
"""

SLEW_TIMEOUT = 300.
"""Seconds for a slew to finish (``POCOCMD`` to leave ``1``).  The longest seen took 95 s."""

SLEW_ON_TARGET_TIMEOUT = 10.
"""
Seconds, after a slew finishes, for ``POCOT`` to read ``0``.  It does so
within 0.25 s of ``POCOCMD``.
"""

TARGET_MATCH = 1 * u.arcsec
"""How close poco's target (``POCRAT``/``POCDECT``) must be to the requested one."""

OFFSET_START_TIMEOUT = 2.
"""
Seconds, after a relative move is written, for ``POCOCMD`` to report that
the move has started.  Moves start within 0.4 s.
"""

OFFSET_TIMEOUT = 60.
"""
Seconds for a pointing offset's relative moves to finish (``POCOCMD`` to
leave ``1``) and reach the requested totals.  The time grows with the size:
5--10 arcsec took 5.5--7.7 s, and 320 arcsec took 19.9 s, about what the
largest offset the GUI measures
(:data:`~nickel_focus.pointing.MAX_POINTING_OFFSET`) would take.
"""

OFFSET_SETTLE = 3.
"""
Seconds, once a pointing offset's move has finished with the relative-offset
totals short of the requested ones, to wait for poco to start a separate move
for the second axis before giving up.  Moves start within 0.4 s.
"""

OFFSET_MATCH = 0.05
"""
The smallest tolerance (arcsec) on each relative-offset total after a
pointing offset; see :data:`OFFSET_MATCH_FRACTION`.
"""

OFFSET_MATCH_FRACTION = 0.01
"""
The tolerance on each relative-offset total after a pointing offset, as a
fraction of the larger of that axis's move and its expected total (but at
least :data:`OFFSET_MATCH`).  Poco's totals don't exactly reproduce large
offsets: after -246.67 arcsec E with +262.74 arcsec N (2026-12-07), the RA
total read -246.73 arcsec, 0.02% off.  A fraction this size still catches an
axis that wasn't applied at all.
"""

MARK_TIMEOUT = 5.
"""
Seconds, after ``POCGDOT`` is written, for the relative offsets to return to
zero.  They do so within 0.1 s.
"""

MARK_ON_TARGET_TIMEOUT = 30.
"""Seconds, after the mark, for ``POCOT`` to read ``0``.  It takes 5.0--5.4 s."""

OFFSET_ZERO = 0.01
"""A relative offset (arcsec) at most this large counts as zero (none applied, or cleared by a mark)."""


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
        The telescope's current pointing, in the same catalog frame as the
        targets (see
        :meth:`~nickel_focus.services.nickelpoco.NickelPoco.pointing`): the
        position to compare with a target, or to search a catalog from.

        Returns
        -------
        astropy.coordinates.SkyCoord
            The current RA/Dec.
        """
        return self.poco.pointing()

    def slew_to(self, ra, dec, name=None):
        """
        Slew the telescope to a new target, and wait for it to arrive.

        The steps:

        - Check that movement is allowed, tracking is on, and the telescope
          isn't moving (``POCOCMD != 1``); warn if its last move failed
          (``-1``).  ``POCOT`` isn't checked: it reads ``1`` whenever a
          relative offset is applied, which doesn't prevent a new target.
        - If ``name`` is given, set it as poco's object name (``POCOBJNA``,
          which the observer GUI shows), and warn if poco doesn't then report
          it.
        - Start watching ``POCOCMD`` broadcasts, write the target to
          ``POCRAD`` and then ``POCDECD`` (binary radians; see
          :meth:`~nickel_focus.services.nickelpoco.NickelPoco.set_pointing_demand`),
          and wait up to :data:`SLEW_START_TIMEOUT` for ``POCOCMD`` to
          broadcast ``1``.  Watching from before the writes means a move that
          starts before they return is still seen.  Poco makes the two writes
          one move: it starts after the ``POCDECD`` write.
        - If no move starts: return if poco's target (``POCRAT``/``POCDECT``)
          is the requested one and the telescope is on it (``POCOT == 0``),
          as when the telescope is already there; raise otherwise.
        - Wait up to :data:`SLEW_TIMEOUT` for ``POCOCMD`` to leave ``1``, and
          raise if it reads ``-1``.
        - Raise if poco's target isn't within :data:`TARGET_MATCH` of the
          requested one; warn if the telescope doesn't then report being on
          target (``POCOT == 0``) within :data:`SLEW_ON_TARGET_TIMEOUT`.

        A new target clears any relative offset, so ``POCOT`` returns to
        ``0``.  Poco precesses the coordinates (to the date, from epoch
        2000) and applies the pointing zero point (``POCGDX``/``POCGDY``)
        itself.

        Parameters
        ----------
        ra
            Right ascension of the target, J2000.  May be a bare number
            (assumed to be hours) or a sexagesimal string, or any
            :class:`astropy.units.Quantity`/:class:`astropy.coordinates.Angle`
            (in which case its own unit is used instead).
        dec
            Declination of the target, J2000, interpreted the same way as
            ``ra`` except a bare number is assumed to be degrees.
        name : :obj:`str`, optional
            The target's name, for ``POCOBJNA``; it may contain spaces.  If
            None or empty, the object name isn't changed.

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
        self._require_free_to_move()
        if self.poco.move_state() == -1:
            log.warning('The previous telescope move failed (nickelpoco.POCOCMD = -1).')

        # TODO: Need to add checks that the request is within the pointing
        # limits.
        target_coo = SkyCoord(ra=ra, dec=dec, unit=('hourangle', 'deg'))
        named = f' ({name})' if name else ''
        log.info(f'Moving to RA={_ra_text(target_coo)}, Dec={_dec_text(target_coo)}{named}')
        if name:
            self.poco.set_object_name(name)
            if self.poco.object_name() != name.strip():
                log.warning(f'Set the object name (nickelpoco.POCOBJNA) to {name!r}, but poco '
                            f'reports {self.poco.object_name()!r}.')
        started = self.poco.watch_move_start()
        self.poco.set_pointing_demand(target_coo.ra, target_coo.dec)
        if not started.wait(SLEW_START_TIMEOUT):
            if self._is_target(target_coo) and self.poco.on_target(timeout=0.5):
                log.info('The telescope is already on the target; it did not move.')
                return
            raise ValueError(
                f'The telescope did not start moving within {SLEW_START_TIMEOUT:g} s of '
                f'nickelpoco.POCRAD/POCDECD being written.  {self._target_report(target_coo)}'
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

    def _require_free_to_move(self):
        """
        Raise unless movement is allowed, tracking is on, and the telescope
        isn't moving (``POCOCMD != 1``); each is given 0.5 s to reply.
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
        Offset the telescope's pointing with relative moves, as the observer
        GUI's offset buttons do.  The offset adds to the relative offset
        totals (``POCRARCT``/``POCDERET``); it doesn't change the pointing
        zero point (``POCGDX``/``POCGDY``) until the target is marked
        centered (see :meth:`mark_centered`), and a new target clears it.

        The steps:

        - Check that movement is allowed, tracking is on (relative moves have
          no effect without it), and the telescope isn't moving
          (``POCOCMD != 1``).
        - Read the relative offset already applied; if there is one, log it.
        - Start watching ``POCOCMD`` broadcasts, write both relative moves,
          back to back (``POCRARC``, in plate coordinates, then ``POCDERE``;
          an axis with no offset isn't written), and wait up to
          :data:`OFFSET_START_TIMEOUT` for ``POCOCMD`` to broadcast ``1``.
          Poco merges the second move into the first.
        - Wait for ``POCOCMD`` to leave ``1`` (raise if it reads ``-1``), then
          check that the totals have reached the starting ones plus the
          offset, each within :data:`OFFSET_MATCH_FRACTION` of the larger of
          the axis's move and its expected total, but at least
          :data:`OFFSET_MATCH`.  A match outside :data:`OFFSET_MATCH` alone
          is logged.  If the totals fall short, wait up to
          :data:`OFFSET_SETTLE` for poco to start a separate move for the
          second axis, and wait for that one as well; if none starts, read
          the totals once more and raise if they still don't match.  The
          whole wait is limited to :data:`OFFSET_TIMEOUT`.

        With no offset on either axis, nothing is written.

        Parameters
        ----------
        east, north : :obj:`float`
            The offset, in arcseconds on the sky: positive points the
            telescope further East and North.

        Raises
        ------
        ValueError
            Raised if telescope movement is disabled, tracking is disabled,
            the telescope is still moving, or the move doesn't start, fails,
            doesn't finish within :data:`OFFSET_TIMEOUT`, or finishes without
            reaching the requested offset.
        ~nickel_focus.services.base.KTLTimeoutError
            Raised if the telescope service doesn't reply.
        """
        self._require_free_to_move()
        applied = self.poco.relative_offset()
        if np.hypot(*applied) > OFFSET_ZERO:
            log.info(f'A relative offset of {offset_text(*applied)} is already applied; this '
                     'offset adds to it.')
        if east == 0 and north == 0:
            log.info('No pointing offset to apply.')
            return
        log.info(f'Applying pointing offset: {offset_text(east, north)}')
        self._relative_move(east, north, (applied[0] + east, applied[1] + north))
        log.info('Pointing offset applied; not yet marked centered.')

    def mark_centered(self):
        """
        Mark the telescope's current position as centered on the target, as
        the observer GUI's "Mark target as centered" does: poco folds the
        relative offset totals (``POCRARCT``/``POCDERET``) into the pointing
        zero point (``POCGDX``/``POCGDY``), so later targets include them,
        and zeroes them.

        Whatever relative offset is applied is folded in -- this program's
        offsets, the observer GUI's, or the drift poco records while tracking
        is off -- so it is refused if there is none, or if it is larger than
        :data:`~nickel_focus.pointing.MAX_MARK_OFFSET` (15 arcmin, enough for
        a coarse offset from POCO plus the fine ones), which usually means
        something other than a pointing correction (re-acquire the target to
        clear it).

        The steps:

        - Check that movement is allowed, tracking is on, and the telescope
          isn't moving (``POCOCMD != 1``).
        - Read the totals; raise if they are zero or too large.
        - Write ``POCGDOT`` and wait up to :data:`MARK_TIMEOUT` for the totals
          to return to zero; raise if they don't.  Log the change in the zero
          point, on the sky.  Then wait up to :data:`MARK_ON_TARGET_TIMEOUT`
          for the telescope to report being on target (``POCOT == 0``), and
          warn if it doesn't.

        Raises
        ------
        ValueError
            Raised if telescope movement is disabled, tracking is disabled,
            the telescope is moving, no relative offset is applied, or the
            one applied is larger than
            :data:`~nickel_focus.pointing.MAX_MARK_OFFSET`, or the mark
            doesn't clear it.
        ~nickel_focus.services.base.KTLTimeoutError
            Raised if the telescope service doesn't reply.
        """
        self._require_free_to_move()
        applied = self.poco.relative_offset()
        size = np.hypot(*applied)
        if size <= OFFSET_ZERO:
            raise ValueError('No relative offset is applied, so there is nothing to mark.')
        if size > MAX_MARK_OFFSET:
            raise ValueError(
                f'The relative offset applied, {offset_text(*applied)}, is more than '
                f'{MAX_MARK_OFFSET:.0f}" (e.g. drift from a spell with tracking off); marking '
                'the target centered would add it to the pointing zero point.  Re-acquire the '
                'target to clear it.'
            )
        log.info(f'Marking the target centered: {offset_text(*applied)} goes into the pointing '
                 'zero point.')
        self._mark(self.poco.guider_correction())

    def _relative_move(self, east, north, totals):
        """
        Write the relative moves for ``east`` and ``north`` (arcsec, on the
        sky), and wait until the telescope has settled with the relative
        offset totals at ``totals`` (see :meth:`apply_offset`).
        """
        started = self.poco.watch_move_start()
        if east != 0:
            self.poco.offset_ra(east)
        if north != 0:
            self.poco.offset_dec(north)
        if not started.wait(OFFSET_START_TIMEOUT):
            raise ValueError(
                f'The telescope did not start moving within {OFFSET_START_TIMEOUT:g} s of the '
                'relative offset (nickelpoco.POCRARC/POCDERE) being written.'
            )
        tolerance = tuple(
            max(OFFSET_MATCH, OFFSET_MATCH_FRACTION * max(abs(move), abs(total)))
            for move, total in zip((east, north), totals)
        )
        end = time.monotonic() + OFFSET_TIMEOUT
        while True:
            require(
                self.poco.not_moving(timeout=max(end - time.monotonic(), 0.)),
                f'The offset did not finish within {OFFSET_TIMEOUT:g} s.',
                'No reply from nickelpoco.POCOCMD; cannot tell whether the offset finished.'
            )
            # Watch before reading, so a second move that starts from here on is seen.
            started = self.poco.watch_move_start()
            state = self.poco.move_state()
            if state == -1:
                raise ValueError('The offset failed (nickelpoco.POCOCMD = -1).')
            if state == 1:
                continue  # a second move started before the watch began
            if self._offset_reached(totals, tolerance):
                return
            # Short: poco may run the second axis as its own move.
            settle = min(OFFSET_SETTLE, max(end - time.monotonic(), 0.))
            if started.wait(settle):
                continue
            reached = self.poco.relative_offset()
            if self._offset_reached(totals, tolerance, reached):
                return
            raise ValueError(
                f'The offset finished, but the relative offset (nickelpoco.POCRARCT, '
                f'POCDERET) is {reached[0]:+.2f}" E, {reached[1]:+.2f}" N, not the expected '
                f'{totals[0]:+.2f}" E, {totals[1]:+.2f}" N (within {tolerance[0]:.2f}", '
                f'{tolerance[1]:.2f}"), and no further move started within {settle:g} s.'
            )

    def _offset_reached(self, totals, tolerance, reached=None):
        """
        Whether the relative offset totals (read now, unless ``reached`` is
        given) are each within ``tolerance`` of ``totals``; a match outside
        :data:`OFFSET_MATCH` alone is logged (see :meth:`apply_offset`).
        """
        if reached is None:
            reached = self.poco.relative_offset()
        difference = tuple(r - t for r, t in zip(reached, totals))
        if any(abs(d) > tol for d, tol in zip(difference, tolerance)):
            return False
        if any(abs(d) > OFFSET_MATCH for d in difference):
            log.info(
                f'The relative offset (nickelpoco.POCRARCT, POCDERET) is {reached[0]:+.2f}" E, '
                f'{reached[1]:+.2f}" N, {difference[0]:+.2f}" E, {difference[1]:+.2f}" N from '
                f'the expected {totals[0]:+.2f}" E, {totals[1]:+.2f}" N; within the '
                f'{OFFSET_MATCH_FRACTION:.0%} allowed for poco\'s bookkeeping.'
            )
        return True

    def _mark(self, correction):
        """
        Mark the telescope on target (``POCGDOT``) and wait for the relative
        offsets to clear and ``POCOT`` to read ``0``; log the change in the
        pointing zero point since ``correction`` (see :meth:`mark_centered`).
        """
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
        # POCGDX is an angle of RA, so it is scaled by cos(Dec) to give arcsec on the sky.
        cos_dec = np.cos(self.poco.pointing().dec.radian)
        log.info(f'Pointing zero point (nickelpoco.POCGDX, POCGDY) moved by '
                 f'{(new_correction[0] - correction[0]) * cos_dec:+.2f}" E, '
                 f'{new_correction[1] - correction[1]:+.2f}" N on the sky.')

        on_target = self.poco.on_target(timeout=MARK_ON_TARGET_TIMEOUT)
        if on_target:
            log.info('Marked centered; the telescope is on target.')
        elif on_target is None:
            log.warning(
                'Marked centered, but nickelpoco.POCOT did not reply, so whether the telescope '
                'is on target is unknown.'
            )
        else:
            log.warning(
                'Marked centered, but the telescope did not report being on target '
                '(nickelpoco.POCOT) afterward.'
            )


def find_nearest_target(telescope_coo, obj_search_str=None, file=None):
    """
    Find the starlist target nearest the telescope's position.

    Parameters
    ----------
    telescope_coo
        The position to measure separations from, typically
        :attr:`~nickel_focus.slew.NickelTelescopePointing.current` (in the
        same catalog frame as the starlist).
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