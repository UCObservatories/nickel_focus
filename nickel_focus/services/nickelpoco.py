"""
The Nickel telescope's pointing and control service, ``nickelpoco``: pointing,
tracking, and the secondary mirror (focus).
"""
import threading

from astropy.coordinates import Angle, SkyCoord
from nickel_focus.services.base import KTLService


class NickelPoco(KTLService):
    """
    The ``nickelpoco`` KTL service.

    Keywords used:

    - ``POCSTOP``: whether mechanisms may move (``allowed``/``disabled``).
      **Only ever read.**  Writing any non-zero value stops all motion, and
      a negative value turns off motor power, so nothing in
      :mod:`nickel_focus` writes it.
    - ``POCTRCK``: tracking (``on``/``off``).
    - ``POCOT``: on target (``0``), not there yet (``1``), or failed to get
      there (``-1``).  It reads ``1`` whenever a relative offset is
      applied, until a mark or a new target.
    - ``POCRAA``/``POCDECA``: the actual RA (hours) and Dec (degrees), from
      the encoders, in the mean (catalog) frame of the targets; sexagesimal
      in ascii.
    - ``POCORAA``/``POCODECA``: the actual position in poco's observed
      (apparent) frame: precessed to the date, with the pointing zero point
      and refraction, 10-20 arcmin from the catalog frame.
    - ``POCRAD``/``POCDECD``: the desired RA and Dec.  Always written as
      binary values, in radians -- the keywords' native unit -- so that how
      the service would parse an ascii value never matters.  (Not
      ``POCORAD``/``POCODECD``: poco refuses every client write to those.)
      Writing ``POCRAD`` and then ``POCDECD`` makes them the target and
      starts one move.
    - ``POCRAT``/``POCDECT``: the target RA (hours) and Dec (degrees),
      sexagesimal in ascii.
    - ``POCOBJNA``: the name of the object poco is pointing at, as other
      programs (e.g. the observer GUI) show it.  Any string, spaces
      included; writing it changes nothing else.
    - ``POCOCMD``: at the commanded position and stable (``0``), not there
      yet (``1``), or failed to get there (``-1``).  Unlike ``POCOT``, it is
      ``0`` with a relative offset applied, once the telescope has settled.
    - ``POCSECPA``/``POCSECPD``: the actual and desired secondary-mirror
      (focus) position.
    - ``POCSECLK``: the secondary-mirror lock (``on``/``off``).
    - ``POCGDOT``: tells poco that the current position matches the
      desired position, setting the guide offsets accordingly (marking the
      telescope on target).  This folds any relative offset into the guider
      correction (``POCGDX``/``POCGDY``).
    - ``POCGDX``/``POCGDY``: the guider correction in X (RA) and Y (Dec),
      radians: the pointing zero point, which persists from one target to
      the next.  ``POCGDX`` is an angle of RA (a mark after an offset of
      ``e`` arcsec East changes it by ``e / cos(Dec)``), not an angle on
      the sky.
    - ``POCRARC``/``POCDERE``: relative moves.  Writing one adds its value
      to the total relative offset in RA (in plate coordinates: an on-sky
      offset, which poco corrects for cos(Dec)) or Dec, and moves the
      telescope.  A second move written while the first is under way
      merges into it.  No effect with tracking off.  Always written as
      binary radians.
    - ``POCRARCT``/``POCDERET``: the total relative offset in RA (plate
      coordinates) and Dec; reset by a new target or a mark.  With tracking
      off, poco adds the sky's drift to them, and they stay after tracking
      resumes.
    - ``POCHEART``: the service's heartbeat.

    The status keywords and the actual position and focus are monitored from
    construction on, and ``POCHEART`` is registered as the heartbeat.

    See :class:`~nickel_focus.services.base.KTLService` for the parameters
    and exceptions.
    """

    service = 'nickelpoco'
    monitored = (
        'POCSTOP', 'POCTRCK', 'POCOT', 'POCSECLK', 'POCSECPA', 'POCRAA', 'POCDECA',
    )
    heartbeat = 'POCHEART'
    # Provisional: generous until POCHEART's broadcast interval is measured
    # at the telescope.
    heartbeat_period = 30

    # -- conditions ------------------------------------------------------------
    #
    # Each waits up to `timeout` seconds for the condition and returns True,
    # False, or None if the service didn't reply; see KTLService.check.

    def movement_allowed(self, timeout):
        """Whether telescope movement is enabled (``POCSTOP == allowed``)."""
        return self.check('POCSTOP', '== allowed', timeout)

    def tracking(self, timeout):
        """Whether the telescope is tracking (``POCTRCK == on``)."""
        return self.check('POCTRCK', '== on', timeout)

    def on_target(self, timeout):
        """Whether the telescope is on target and stable (``POCOT == 0``)."""
        return self.check('POCOT', '== 0', timeout)

    def secondary_locked(self, timeout):
        """Whether the secondary mirror is locked (``POCSECLK == on``)."""
        return self.check('POCSECLK', '== on', timeout)

    def not_moving(self, timeout):
        """
        Whether the telescope isn't moving to a commanded position
        (``POCOCMD != 1``): it is settled (``0``) or its last move failed
        (``-1``).
        """
        return self.check('POCOCMD', '!= 1', timeout)

    # -- values ----------------------------------------------------------------

    def pointing(self):
        """
        The telescope's current pointing, from ``POCRAA``/``POCDECA``: its
        actual position, from the encoders, in the same mean (catalog) frame
        as the targets, so it can be compared with them directly.

        Returns
        -------
        :class:`~astropy.coordinates.SkyCoord`
            The current RA/Dec.
        """
        return SkyCoord(
            ra=self.read('POCRAA'), dec=self.read('POCDECA'), unit=('hourangle', 'deg')
        )

    def observed_pointing(self):
        """
        The telescope's current pointing in poco's observed (apparent) frame,
        from ``POCORAA``/``POCODECA``: precessed to the date, with the
        pointing zero point (``POCGDX``/``POCGDY``) and refraction, 10-20
        arcmin from :meth:`pointing`.

        Returns
        -------
        :class:`~astropy.coordinates.SkyCoord`
            The observed RA/Dec.
        """
        return SkyCoord(
            ra=self.read('POCORAA'), dec=self.read('POCODECA'), unit=('hourangle', 'deg')
        )

    def target(self):
        """
        The target poco is pointing at, from ``POCRAT``/``POCDECT``.

        Returns
        -------
        :class:`~astropy.coordinates.SkyCoord`
            The target RA/Dec.
        """
        return SkyCoord(
            ra=self.read('POCRAT'), dec=self.read('POCDECT'), unit=('hourangle', 'deg')
        )

    def object_name(self):
        """The name of the object poco is pointing at, ``POCOBJNA``."""
        return self.read('POCOBJNA').strip()

    def move_state(self):
        """``POCOCMD`` as an :obj:`int`: ``0`` settled, ``1`` moving, ``-1`` failed."""
        return int(float(self.read('POCOCMD')))

    def secondary_position(self):
        """The actual secondary-mirror (focus) position, ``POCSECPA``, as a float."""
        return float(self.read('POCSECPA'))

    def secondary_demand(self):
        """The desired secondary-mirror (focus) position, ``POCSECPD``, as a float."""
        return float(self.read('POCSECPD'))

    # -- commands --------------------------------------------------------------

    def set_secondary_lock(self, locked):
        """Lock (``POCSECLK = on``) or unlock (``off``) the secondary mirror."""
        self.write('POCSECLK', 'on' if locked else 'off')

    def set_secondary_demand(self, position):
        """Set the desired secondary-mirror (focus) position, ``POCSECPD``."""
        self.write('POCSECPD', position)

    def set_object_name(self, name):
        """
        Set the name of the object poco is pointing at, ``POCOBJNA``, waiting
        for poco to accept it.

        Parameters
        ----------
        name : :obj:`str`
            The object's name; it may contain spaces.
        """
        self.write('POCOBJNA', name)

    def set_pointing_demand(self, ra, dec):
        """
        Set the desired RA (``POCRAD``) and then Dec (``POCDECD``), written as
        binary values in radians.

        Parameters
        ----------
        ra, dec : :class:`~astropy.coordinates.Angle` or :class:`~astropy.units.Quantity`
            The target's right ascension and declination, in any angular unit
            (e.g. ``SkyCoord.ra``/``.dec``).
        """
        self.write('POCRAD', Angle(ra).radian, binary=True)
        self.write('POCDECD', Angle(dec).radian, binary=True)

    def watch_move_start(self):
        """
        Watch for the next move to start: subscribe to ``POCOCMD`` (once per
        object), and return an event, cleared now, that is set when
        ``POCOCMD`` next broadcasts ``1``.

        Call it before commanding the move, so a move that starts (or even
        finishes) before the command's write returns is still seen.

        Returns
        -------
        :class:`threading.Event`
            Set when ``POCOCMD`` broadcasts ``1``.
        """
        if getattr(self, '_move_started', None) is None:
            self._move_started = threading.Event()
            self.subscribe(['POCOCMD'], self._on_move_state)
        self._move_started.clear()
        return self._move_started

    def _on_move_state(self, service, keyword, value):
        """``POCOCMD`` callback: set the move-started event on ``1``."""
        try:
            moving = int(float(value)) == 1
        except ValueError:
            return
        if moving:
            self._move_started.set()

    def mark_on_target(self):
        """
        Write ``POCGDOT``, marking the telescope's current position as on
        target: poco folds the relative offsets into ``POCGDX``/``POCGDY``
        and zeroes them, and ``POCOT`` reads ``0`` about 5 s later.  Doesn't
        wait for anything.
        """
        self.write('POCGDOT', 1)

    def offset_ra(self, east):
        """
        Start a relative move in RA: write ``POCRARC`` (plate coordinates)
        with an on-sky offset, as binary radians.

        Parameters
        ----------
        east : :obj:`float`
            The offset, in arcseconds on the sky; positive points the
            telescope further East.
        """
        self.write('POCRARC', Angle(east, unit='arcsec').radian, binary=True)

    def offset_dec(self, north):
        """
        Start a relative move in Dec: write ``POCDERE`` as binary radians.

        Parameters
        ----------
        north : :obj:`float`
            The offset, in arcseconds; positive points the telescope further
            North.
        """
        self.write('POCDERE', Angle(north, unit='arcsec').radian, binary=True)

    def relative_offset(self):
        """
        The total relative offset, from ``POCRARCT`` (plate coordinates) and
        ``POCDERET``.

        Returns
        -------
        :obj:`tuple`
            ``(east, north)``, in arcseconds on the sky.
        """
        return tuple(Angle(float(self.read(name, binary=True)), unit='rad').arcsec
                     for name in ('POCRARCT', 'POCDERET'))

    def guider_correction(self):
        """
        The guider correction (the pointing zero point), from
        ``POCGDX``/``POCGDY``.

        Returns
        -------
        :obj:`tuple`
            ``(x, y)``, in arcseconds: ``x`` is an angle of RA (multiply by
            cos(Dec) for arcseconds on the sky), ``y`` of Dec.
        """
        return tuple(Angle(float(self.read(name, binary=True)), unit='rad').arcsec
                     for name in ('POCGDX', 'POCGDY'))
