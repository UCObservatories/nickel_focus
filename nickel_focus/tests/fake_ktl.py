"""
A keyword-level stand-in for the :mod:`ktl` package, with a simulated
telescope and camera behind it.

Tests install a :class:`FakeKTL` in place of :mod:`ktl` in
:mod:`nickel_focus.services.base` (see the ``fake_hardware``/``fake_telescope``
fixtures in ``conftest.py``), so the real service classes
(:class:`~nickel_focus.services.nickelpoco.NickelPoco`,
:class:`~nickel_focus.services.nscicam.NSciCam`) and the device logic built on
them (:class:`~nickel_focus.focus.Focus`,
:class:`~nickel_focus.slew.NickelTelescopePointing`,
:class:`~nickel_focus.exposure.Exposure`) run unchanged.

:class:`FakeKeyword` implements just the named methods :mod:`nickel_focus` uses
(``read``, ``write``, ``monitor``, ``waitFor``), as does :class:`FakeService`
(``heartbeat``), and they record how they were called so tests can check,
e.g., that every read had a timeout or that a read-only service never
wrote.  :class:`Simulator` defines the keywords of the
``nickelpoco`` and ``nscicam`` services and makes writes behave like the
hardware: commanding the focus moves the secondary and re-locks it, commanding
a slew moves the telescope, relative moves offset it and ``POCGDOT`` puts
it on target, and starting an exposure steps ``EXPSTATE`` through
an exposure and writes a synthesized frame.

This validates the *software logic* built on the keyword protocol -- it cannot
validate the real services' behavior, which can only be checked at the
telescope (see the ``ktl_live`` tests).
"""
import inspect
import operator
import shlex
import threading
import weakref

from astropy.coordinates import Angle
from astropy.io import fits
import numpy as np


class TimeoutException(Exception):
    """Stand-in for ``ktl.TimeoutException``."""


class ktlError(Exception):  # noqa: N801 (named like ktl's own class)
    """Stand-in for ``ktl.ktlError``."""


_OPERATORS = {'==': operator.eq, '!=': operator.ne}


def _evaluate(value, expression):
    """
    Evaluate a ``waitFor`` expression against ``value``, for the forms
    :mod:`nickel_focus` uses: ``'== allowed'``, a quoted operand
    (``'!= "/data/n1.fits"'``), and alternatives on the same keyword joined
    by ``or`` (``'== Ready or $nscicam.EXPSTATE == Error'``).  Like :mod:`ktl`,
    the expression is split with :mod:`shlex`, and values are compared
    numerically if both sides are numbers, otherwise as case-insensitive
    strings.
    """
    tokens = shlex.split(expression)
    alternatives, current = [], []
    for token in tokens:
        if token == 'or':
            alternatives.append(current)
            current = []
        elif not token.startswith('$'):  # the keyword itself, in later alternatives
            current.append(token)
    alternatives.append(current)
    return any(_compare(value, op, operand) for op, operand in alternatives)


def _compare(value, op, operand):
    compare = _OPERATORS[op]
    try:
        return compare(float(value), float(operand))
    except ValueError:
        return compare(str(value).strip().lower(), operand.strip().lower())


class _Update:
    """What a fake callback receives: a frozen copy whose read() returns its value."""

    def __init__(self, value):
        self._value = value

    def read(self, binary=False, both=False, wait=True, timeout=None):
        return self._value if binary else str(self._value)


class FakeKeyword:
    """
    One fake keyword.

    Attributes
    ----------
    value
        The current value.  ``read()`` returns it as a string (the ascii
        value) unless ``binary=True``.  Setting it, while the keyword is
        monitored, "broadcasts" it: every callback is called.
    pending : :obj:`list`
        Values the keyword will take later, in order: each ``waitFor`` steps
        through them (as if time were passing) until its expression holds or
        none are left.  This is how a simulated move or exposure "takes time".
    responsive : :obj:`bool`
        If False, the service doesn't answer: ``read`` raises
        :class:`TimeoutException` and ``waitFor`` returns False.
    reads, writes : :obj:`list`
        The ``timeout`` of each read, and the value of each write.
    binary_writes : :obj:`list`
        For each write, whether it was binary (``binary=True``).
    monitored : :obj:`bool`
        Whether ``monitor()`` has been called.
    supports_reads, supports_writes, supports_broadcasts : :obj:`bool`
        What the keyword supports.  As in :mod:`ktl`, ``read`` and ``write``
        raise :class:`NotImplementedError` for an unsupported operation, and
        so does ``monitor`` for a keyword that neither broadcasts nor can be
        read.  A write-only keyword (``supports_reads=False``) still
        broadcasts, and can still be monitored.

    Like :mod:`ktl`'s, callbacks are held only weakly, are called (with a
    frozen copy of the keyword) after every broadcast and every completed
    read, and any exception they raise is swallowed.  Unlike :mod:`ktl`'s,
    they're called on the thread that changed or read the value, not a
    dedicated callback thread.
    """

    def __init__(self, fake_ktl, service, name, value, on_write=None):
        self._ktl = fake_ktl
        self.service = service
        self.name = name
        self._value = value
        self.pending = []
        self.responsive = True
        self.on_write = on_write
        self.reads = []
        self.writes = []
        self.binary_writes = []
        self.monitored = False
        self.supports_reads = True
        self.supports_writes = True
        self.supports_broadcasts = True
        self._callbacks = []
        self.callback_errors = []

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, value):
        with self._ktl.lock:
            self._value = value
            if self.monitored:
                self._propagate()

    def _propagate(self):
        update = _Update(self._value)
        for reference in list(self._callbacks):
            function = reference()
            if function is None:
                self._callbacks.remove(reference)
                continue
            try:
                function(update)
            except Exception as e:  # ktl logs these; it never raises them
                self.callback_errors.append(e)

    def read(self, binary=False, both=False, wait=True, timeout=None):
        with self._ktl.lock:
            if not self.supports_reads:
                raise NotImplementedError(
                    f"Keyword '{self.service}.{self.name}' does not support reads"
                )
            self.reads.append(timeout)
            if not self.responsive:
                if timeout is None:
                    raise AssertionError(
                        f'{self.service}.{self.name}: a read without a timeout would block '
                        'forever on an unresponsive service'
                    )
                raise TimeoutException(f'{self.service}.{self.name}: no reply within {timeout} s')
            self._propagate()
            return self._value if binary else str(self._value)

    def write(self, value, wait=True, binary=False, timeout=None):
        with self._ktl.lock:
            if not self.supports_writes:
                raise NotImplementedError(
                    f"Keyword '{self.service}.{self.name}' does not support writes"
                )
            self.writes.append(value)
            self.binary_writes.append(binary)
            self._ktl.writes.append((self.service, self.name, value))
            self.pending = []
            self.value = value
            if self.on_write is not None:
                self.on_write(value)

    def monitor(self, start=True, prime=True, wait=True):
        with self._ktl.lock:
            if not self.supports_broadcasts and not self.supports_reads:
                raise NotImplementedError(
                    f"Keyword '{self.service}.{self.name}' does not support broadcasts or reads"
                )
            self.monitored = start

    def callback(self, function, remove=False, preferred=False):
        with self._ktl.lock:
            if remove:
                self._callbacks = [r for r in self._callbacks if r() is not function]
                return
            make_ref = weakref.WeakMethod if inspect.ismethod(function) else weakref.ref
            self._callbacks.append(make_ref(function))

    def waitFor(self, expression, timeout=None, case=False):  # noqa: N802 (ktl's name)
        with self._ktl.lock:
            self.monitored = True
            if not self.responsive:
                return False
            while not _evaluate(self._value, expression):
                if not self.pending:
                    return False
                self.value = self.pending.pop(0)
            return True


class FakeService:
    """
    Stand-in for a ``ktl.Service``: just ``heartbeat``.

    Attributes
    ----------
    heartbeats : :obj:`dict`
        The period registered for each heartbeat keyword.
    """

    def __init__(self, fake_ktl, name):
        self._ktl = fake_ktl
        self.name = name
        self.heartbeats = {}

    def heartbeat(self, keyword, period=5):
        self._ktl.cache(self.name, keyword)  # KeyError if there's no such keyword
        self.heartbeats[keyword] = period


class FakeKTL:
    """
    Stand-in for the :mod:`ktl` module: :meth:`cache`, :meth:`logger`,
    :meth:`loglevel`, the log-level constants, and the two exception classes,
    over a set of :class:`FakeKeyword` objects.

    Attributes
    ----------
    writes : :obj:`list`
        Every write, as ``(service, keyword, value)``, in order.
    log_destinations, log_levels : :obj:`list`
        Every destination given to :meth:`logger`, and every level given to
        :meth:`loglevel`, in order.
    """
    TimeoutException = TimeoutException
    ktlError = ktlError
    LOG_NONE, LOG_ERROR, LOG_WARN, LOG_NOTICE, LOG_INFO, LOG_DEBUG = range(6)

    def __init__(self):
        self.lock = threading.RLock()
        self.keywords = {}
        self.services = {}
        self.writes = []
        self.log_destinations = []
        self.log_levels = []

    def logger(self, destination='not specified'):
        """Like ``ktl.logger``: record the new destination."""
        if destination != 'not specified':
            self.log_destinations.append(destination)
        return destination

    def loglevel(self, level=None):
        """Like ``ktl.loglevel``: record the new level."""
        if level is not None:
            self.log_levels.append(level)
        return level

    def define(self, service, name, value, on_write=None):
        """Add a keyword with an initial value and an optional write hook."""
        self.keywords[service, name] = FakeKeyword(self, service, name, value, on_write)

    def cache(self, service, name=None):
        """
        Like ``ktl.cache``: the (single, shared) :class:`FakeService` if no
        keyword is named, otherwise the keyword object, or KeyError.
        """
        if name is None:
            return self.services.setdefault(service, FakeService(self, service))
        try:
            return self.keywords[service, name]
        except KeyError:
            raise KeyError(f'{service} has no keyword {name}') from None

    def keyword(self, service, name):
        """The keyword object, for a test to inspect or change."""
        return self.keywords[service, name]


def _sexagesimal(angle, unit, precision):
    return Angle(angle, unit=unit).to_string(unit=unit, sep=':', pad=True, precision=precision)


class Simulator:
    """
    The ``nickelpoco`` and ``nscicam`` keywords on a :class:`FakeKTL`, with
    writes that act like the hardware.

    Parameters
    ----------
    make_frame : callable, optional
        ``make_frame(focus_value) -> numpy.ndarray``: the image an exposure
        produces at the current focus.  Required only to take exposures.
    directory : :class:`pathlib.Path`, optional
        Where exposures are written.  Required only to take exposures.
    focus : :obj:`float`, optional
        The starting focus (secondary position).

    Attributes
    ----------
    ktl : :class:`FakeKTL`
        The fake module, to install in place of :mod:`ktl`.
    slew_calls : :obj:`list`
        Each commanded slew, as ``(ra, dec)`` in hours and degrees, converted
        from the binary radians written to ``POCRAD``/``POCDECD``.  A target
        written any other way (e.g. as ascii) is an error.
    reaches_target : :obj:`bool`
        Whether a commanded slew arrives (``POCOT`` and ``POCOCMD`` go to
        ``0``) or fails (``-1``).
    loads_desired_target : :obj:`bool`
        Whether writing ``POCDECD`` makes the desired position
        (``POCRAD``/``POCDECD``) the target (``POCRAT``/``POCDECT``) before
        moving; if not, it moves to the old target.
    moves_to_same_target : :obj:`bool`
        Whether a commanded slew starts a move (``POCOCMD`` to ``1``) when
        the telescope is already on the target.
    exposure_error : :obj:`str` or None
        If set, exposures fail: ``EXPSTATE`` ends at ``Error``, ``EXPRESULT``
        holds the file name followed by this message, and ``FITSFILE`` doesn't
        change.
    reports_file : :obj:`bool`
        Whether a successful exposure updates ``FITSFILE``.
    on_target_marks : :obj:`int`
        How many times ``POCGDOT`` has been written.
    marks_on_target : :obj:`bool`
        Whether writing ``POCGDOT`` brings ``POCOT`` to ``0``; if not, it stays
        ``1``.
    relative_moves : :obj:`list`
        Each relative move written, as ``(keyword, radians)`` (``POCRARC`` or
        ``POCDERE``).  A move written any way but as binary radians is an
        error.
    relative_move_starts : :obj:`bool`
        Whether a relative move starts (``POCOCMD`` to ``1``); if not, nothing
        changes.
    ignored_relative_moves : :obj:`set`
        Relative-move keywords (``POCRARC``, ``POCDERE``) whose writes are
        recorded but otherwise ignored.
    relative_move_succeeds : :obj:`bool`
        Whether a relative move that starts finishes (``POCOCMD`` to ``0``) or
        fails (``-1``).
    relative_ra_scale : :obj:`float`
        The factor by which an RA relative move (``POCRARC``) grows its total
        (``POCRARCT``), to mimic poco's totals not exactly reproducing a large
        offset; ``1`` by default.
    mark_folds_offsets : :obj:`bool`
        Whether writing ``POCGDOT`` moves the relative offsets
        (``POCRARCT``/``POCDERET``) into the guider correction
        (``POCGDX``/``POCGDY``) and zeroes them.
    """

    def __init__(self, make_frame=None, directory=None, focus=340.):
        self.make_frame = make_frame
        self.directory = directory
        self.exposure_count = 0
        self.slew_calls = []
        self.reaches_target = True
        self.loads_desired_target = True
        self._target = None  # the target (hours, degrees), unrounded, once one is loaded
        self.moves_to_same_target = True
        self.exposure_error = None
        self.reports_file = True
        self.on_target_marks = 0
        self.marks_on_target = True
        self.relative_moves = []
        self.relative_move_starts = True
        self.ignored_relative_moves = set()
        self.relative_move_succeeds = True
        self.relative_ra_scale = 1.
        self.mark_folds_offsets = True
        self.ktl = FakeKTL()

        poco = 'nickelpoco'
        define = self.ktl.define
        define(poco, 'POCSTOP', 'allowed')
        define(poco, 'POCTRCK', 'on')
        define(poco, 'POCOT', 0)
        define(poco, 'POCORAA', '00:00:00.00')
        define(poco, 'POCODECA', '+00:00:00.0')
        define(poco, 'POCRAA', '00:00:00.00')
        define(poco, 'POCDECA', '+00:00:00.0')
        define(poco, 'POCRAD', '00:00:00.00')
        define(poco, 'POCDECD', '+00:00:00.0', on_write=self._on_slew)
        define(poco, 'POCRAT', '00:00:00.00')
        define(poco, 'POCDECT', '+00:00:00.0')
        define(poco, 'POCOBJNA', '')
        define(poco, 'POCRAC', '00:00:00.00')
        define(poco, 'POCDECC', '+00:00:00.0')
        define(poco, 'POCOCMD', 0)
        define(poco, 'POCSECPA', focus)
        define(poco, 'POCSECPD', focus, on_write=self._on_focus)
        define(poco, 'POCSECLK', 'on')
        define(poco, 'POCHEART', 0)
        define(poco, 'POCGDOT', 0, on_write=self._on_guider_on_target)
        define(poco, 'POCGDX', 0.)
        define(poco, 'POCGDY', 0.)
        define(poco, 'POCRARC', 0., on_write=lambda value: self._on_relative_move('POCRARC'))
        define(poco, 'POCDERE', 0., on_write=lambda value: self._on_relative_move('POCDERE'))
        define(poco, 'POCRARCT', 0.)
        define(poco, 'POCDERET', 0.)
        # Write-only in poco: reading them raises, as in ktl.
        for name in ('POCGDOT', 'POCRARC', 'POCDERE'):
            self.ktl.keyword(poco, name).supports_reads = False

        cam = 'nscicam'
        define(cam, 'EXPSTATE', 'Ready')
        define(cam, 'EXPOSE', 'None', on_write=self._on_expose)
        define(cam, 'EXPRESULT', '')
        define(cam, 'FITSFILE', '')
        define(cam, 'OBJECT', '')
        define(cam, 'EXPOSURE', 5.0)
        define(cam, 'AMPCONF', '0.05MHz')
        define(cam, 'AMPCONFLIST', '5.0MHz,3.0MHz,1.0MHz,0.05MHz')  # as at the telescope
        define(cam, 'BINNING', '2,2')
        define(cam, 'RECORD', 'Yes')
        define(cam, 'OBSNUM', 1)
        define(cam, 'RECORDDIR', str(directory or '.'))
        define(cam, 'SCRATCHDIR', str(directory or '.'))
        define(cam, 'FITSPREFIX', 'fake')
        define(cam, 'FITSSUFFIX', '.fits')
        define(cam, 'DISP0CLK', 1000)

    def keyword(self, service, name):
        """The :class:`FakeKeyword` for ``service.name``."""
        return self.ktl.keyword(service, name)

    def _set(self, service, name, value, pending=()):
        keyword = self.keyword(service, name)
        keyword.value = value
        keyword.pending = list(pending)

    # -- telescope state, as plain values -----------------------------------------

    @property
    def focus(self):
        """The actual secondary position (``POCSECPA``)."""
        return float(self.keyword('nickelpoco', 'POCSECPA').value)

    @property
    def ra(self):
        """The telescope's actual RA in hours (``POCRAA``)."""
        return Angle(self.keyword('nickelpoco', 'POCRAA').value, unit='hourangle').hour

    @ra.setter
    def ra(self, hours):
        # The simulation has a single frame: the actual position is the same
        # in the catalog (POCRAA) and observed (POCORAA) keywords.
        self._set('nickelpoco', 'POCORAA', _sexagesimal(hours, 'hourangle', 2))
        self._set('nickelpoco', 'POCRAA', _sexagesimal(hours, 'hourangle', 2))
        self._update_commanded()

    @property
    def dec(self):
        """The telescope's actual Dec in degrees (``POCDECA``)."""
        return Angle(self.keyword('nickelpoco', 'POCDECA').value, unit='deg').deg

    @dec.setter
    def dec(self, degrees):
        self._set('nickelpoco', 'POCODECA', _sexagesimal(degrees, 'deg', 1))
        self._set('nickelpoco', 'POCDECA', _sexagesimal(degrees, 'deg', 1))
        self._update_commanded()

    def _update_commanded(self):
        """
        Set the commanded position (``POCRAC``/``POCDECC``) to the actual one
        plus the relative offset totals.  Unlike poco, the simulation has a
        single frame, and the actual position doesn't follow relative moves,
        so the commanded position is where the telescope would be.
        """
        poco = 'nickelpoco'
        east = float(self.keyword(poco, 'POCRARCT').value)  # radians, plate (on sky)
        north = float(self.keyword(poco, 'POCDERET').value)
        dec = self.dec + np.degrees(north)
        ra = self.ra + Angle(east / np.cos(np.radians(self.dec)), unit='rad').hour
        self._set(poco, 'POCRAC', _sexagesimal(ra % 24, 'hourangle', 2))
        self._set(poco, 'POCDECC', _sexagesimal(dec, 'deg', 1))

    @property
    def movement_allowed(self):
        return self.keyword('nickelpoco', 'POCSTOP').value == 'allowed'

    @movement_allowed.setter
    def movement_allowed(self, allowed):
        self._set('nickelpoco', 'POCSTOP', 'allowed' if allowed else 'disabled')

    @property
    def tracking_on(self):
        return self.keyword('nickelpoco', 'POCTRCK').value == 'on'

    @tracking_on.setter
    def tracking_on(self, on):
        self._set('nickelpoco', 'POCTRCK', 'on' if on else 'off')

    @property
    def ready(self):
        """Whether the telescope is on target, ready for a new one (``POCOT == 0``)."""
        return self.keyword('nickelpoco', 'POCOT').value == 0

    @ready.setter
    def ready(self, ready):
        self._set('nickelpoco', 'POCOT', 0 if ready else 1)

    # -- write hooks ------------------------------------------------------------

    def _on_focus(self, value):
        """``POCSECPD`` written: the secondary moves there, then locks."""
        self._set('nickelpoco', 'POCSECPA', float(value))
        self._set('nickelpoco', 'POCSECLK', 'off', pending=['on'])

    def _on_slew(self, dec):
        """
        ``POCDECD`` written (after ``POCRAD``): the desired position becomes
        the target (if :attr:`loads_desired_target`), and the telescope
        moves there (see :meth:`_move`).
        """
        if self.loads_desired_target:
            self._load_target('POCRAD', 'POCDECD')
        self._move()

    def _load_target(self, ra_name, dec_name):
        """Set ``POCRAT``/``POCDECT`` from the binary radians written to two keywords."""
        poco = 'nickelpoco'
        ra_key, dec_key = self.keyword(poco, ra_name), self.keyword(poco, dec_name)
        if not (ra_key.binary_writes[-1:] == [True] and dec_key.binary_writes[-1:] == [True]):
            raise AssertionError(f'{ra_name}/{dec_name} must be written as binary radians.')
        # Kept unrounded for the move; POCRAT/POCDECT show it as rounded text.
        self._target = (Angle(float(ra_key.value), unit='rad').hour,
                        Angle(float(dec_key.value), unit='rad').deg)
        self._set(poco, 'POCRAT', _sexagesimal(self._target[0], 'hourangle', 2))
        self._set(poco, 'POCDECT', _sexagesimal(self._target[1], 'deg', 1))

    def _move(self):
        """
        Move to the target (``POCRAT``/``POCDECT``), clearing the relative
        offsets: ``POCOCMD`` and ``POCOT`` read ``1``, then ``0`` (or ``-1``)
        once waited for.  If the telescope
        is already on the target and not :attr:`moves_to_same_target`,
        nothing changes.
        """
        poco = 'nickelpoco'
        if self._target is None:
            ra = Angle(self.keyword(poco, 'POCRAT').value, unit='hourangle').hour
            dec = Angle(self.keyword(poco, 'POCDECT').value, unit='deg').deg
        else:
            ra, dec = self._target
        there = abs(ra - self.ra) < 1e-6 and abs(dec - self.dec) < 1e-6
        if there and not self.moves_to_same_target:
            return
        self.slew_calls.append((ra, dec))
        result = 0 if self.reaches_target else -1
        # A new target clears the relative offsets, as in poco.
        self._set(poco, 'POCRARCT', 0.)
        self._set(poco, 'POCDERET', 0.)
        if self.reaches_target:
            self.ra, self.dec = ra, dec
        else:
            self._update_commanded()
        self._set(poco, 'POCOCMD', 1, pending=[result])
        self._set(poco, 'POCOT', 1, pending=[result])

    def _on_guider_on_target(self, value):
        """
        ``POCGDOT`` written: the relative offsets move into the guider
        correction (if :attr:`mark_folds_offsets`; the RA offset divided by
        cos(Dec), as poco keeps ``POCGDX`` in true RA), and ``POCOT`` goes to
        ``0`` (if :attr:`marks_on_target`).
        """
        poco = 'nickelpoco'
        self.on_target_marks += 1
        if self.mark_folds_offsets:
            # POCGDX is an angle of RA: poco folds in the RA offset in true RA
            # (POCRARET), i.e. the on-sky (plate) total over cos(Dec).
            cos_dec = np.cos(np.radians(self.dec))
            for total, correction, scale in (('POCRARCT', 'POCGDX', 1 / cos_dec),
                                             ('POCDERET', 'POCGDY', 1.)):
                offset = float(self.keyword(poco, total).value) * scale
                self._set(poco, correction, float(self.keyword(poco, correction).value) + offset)
                self._set(poco, total, 0.)
            self._update_commanded()
        self._set(poco, 'POCOT', 1, pending=[0] if self.marks_on_target else [])

    def _on_relative_move(self, name):
        """
        ``POCRARC``/``POCDERE`` written (if :attr:`relative_move_starts`, and
        ``name`` isn't in :attr:`ignored_relative_moves`): the total
        (``POCRARCT``/``POCDERET``) grows by the value (times
        :attr:`relative_ra_scale` for RA), ``POCOCMD`` reads
        ``1``, then ``0`` (or ``-1``) once waited for, and ``POCOT`` reads
        ``1``, as with any offset applied.  A move written while one is
        under way (``POCOCMD`` still ``1``) merges into it: one ``POCOCMD``
        cycle for both, as poco does.
        """
        poco = 'nickelpoco'
        keyword = self.keyword(poco, name)
        if keyword.binary_writes[-1:] != [True]:
            raise AssertionError(f'{name} must be written as binary radians.')
        self.relative_moves.append((name, float(keyword.value)))
        if not self.relative_move_starts or name in self.ignored_relative_moves:
            return
        total = self.keyword(poco, 'POCRARCT' if name == 'POCRARC' else 'POCDERET')
        scale = self.relative_ra_scale if name == 'POCRARC' else 1.
        self._set(poco, total.name, float(total.value) + scale * float(keyword.value))
        self._update_commanded()
        ocmd = self.keyword(poco, 'POCOCMD')
        if ocmd.value != 1:
            self._set(poco, 'POCOCMD', 1, pending=[0 if self.relative_move_succeeds else -1])
        self._set(poco, 'POCOT', 1)

    def add_relative_offset(self, east, north):
        """
        Add to the relative offset totals (``POCRARCT``/``POCDERET``) without
        a move, as an offset from the observer GUI or a spell with tracking
        off (whose drift poco records there) leaves them; ``POCOT`` reads
        ``1``.

        Parameters
        ----------
        east, north : :obj:`float`
            Arcseconds on the sky.
        """
        poco = 'nickelpoco'
        for name, arcsec in (('POCRARCT', east), ('POCDERET', north)):
            total = self.keyword(poco, name)
            self._set(poco, name, float(total.value) + Angle(arcsec, unit='arcsec').radian)
        self._update_commanded()
        self._set(poco, 'POCOT', 1)

    def _on_expose(self, value):
        """
        ``EXPOSE = Go``: write a frame for the current focus (with ``OBJECT``
        and the binning, as ``CD1_1C``/``CD2_2C``, in its header), step
        ``EXPSTATE`` through the exposure, and report the finished file in
        ``FITSFILE`` (as a pending value, so it appears only once waited for).
        """
        if value != 'Go':
            return
        if self.make_frame is None or self.directory is None:
            raise AssertionError('This Simulator was not set up to take exposures.')
        self.exposure_count += 1
        path = self.directory / f'fake{self.exposure_count:04d}.fits'
        if self.exposure_error is not None:
            self._set('nscicam', 'EXPRESULT', f'{path} {self.exposure_error}')
            self._set('nscicam', 'EXPSTATE', 'Start', pending=['Exposing', 'Error'])
            return
        header = fits.Header()
        object_name = self.keyword('nscicam', 'OBJECT').value
        if object_name:
            header['OBJECT'] = object_name  # as the camera records it
        # The camera records binning as the scale of a "CCD pixel" WCS.
        binning = int(str(self.keyword('nscicam', 'BINNING').value).split(',')[0])
        header['CD1_1C'] = binning
        header['CD2_2C'] = binning
        fits.writeto(path, self.make_frame(self.focus), header=header, overwrite=True)
        self._set('nscicam', 'EXPRESULT', str(path))
        self._set('nscicam', 'EXPSTATE', 'Start', pending=['Exposing', 'Readout', 'Ready'])
        if self.reports_file:
            fitsfile = self.keyword('nscicam', 'FITSFILE')
            fitsfile.pending = [str(path)]
        obsnum = self.keyword('nscicam', 'OBSNUM')
        obsnum.value = int(obsnum.value) + 1
