"""
Tests for pointing offsets: the offset calculation (:mod:`nickel_focus.pointing`),
applying an offset with relative moves
(:meth:`~nickel_focus.slew.NickelTelescopePointing.apply_offset`), and marking
the target centered
(:meth:`~nickel_focus.slew.NickelTelescopePointing.mark_centered`), over the
simulated telescope.
"""
import logging
import threading
import time

from astropy.coordinates import Angle
import numpy as np
import pytest

from nickel_focus import pointing
from nickel_focus import slew
from nickel_focus.focus import ARCSEC_PER_UNBINNED_PIXEL
from nickel_focus.services import KTLReadOnlyError, KTLTimeoutError, NickelPoco


def _radians(arcsec):
    return Angle(arcsec, unit='arcsec').radian


# -- the offset calculation ---------------------------------------------------

def test_image_center_is_the_geometric_center():
    assert pointing.image_center((2048, 2088)) == (1043.5, 1023.5), \
        'an even size should put the center on the edge between the middle pixels'
    assert pointing.image_center((5, 7)) == (3.0, 2.0), \
        'an odd size should put the center on the middle pixel'


def test_star_up_and_left_needs_an_east_and_north_offset():
    # Low column is East, low row is North: a star there means the telescope
    # must point further East and North.
    offset = pointing.pointing_offset((40., 30.), (101, 101), binning=1)
    assert offset.east == pytest.approx(10 * ARCSEC_PER_UNBINNED_PIXEL), \
        'a star 10 columns left of center should need an East offset'
    assert offset.north == pytest.approx(20 * ARCSEC_PER_UNBINNED_PIXEL), \
        'a star 20 rows above center should need a North offset'
    assert offset.center == (50., 50.), 'the offset should record the image center'
    assert offset.star == (40., 30.), 'the offset should record the star'


def test_star_down_and_right_needs_a_west_and_south_offset():
    offset = pointing.pointing_offset((60., 70.), (101, 101), binning=1)
    assert offset.east < 0 and offset.north < 0, \
        'a star right of and below center should need a West and South offset'


def test_offset_scales_with_binning():
    unbinned = pointing.pointing_offset((40., 30.), (101, 101), binning=1)
    binned = pointing.pointing_offset((40., 30.), (101, 101), binning=2)
    assert binned.east == pytest.approx(2 * unbinned.east), \
        'each binned pixel should cover twice the sky'
    assert binned.north == pytest.approx(2 * unbinned.north), \
        'each binned pixel should cover twice the sky'


def test_unknown_binning_is_refused():
    with pytest.raises(ValueError, match='binning is unknown'):
        pointing.pointing_offset((40., 30.), (101, 101), binning=None)


def test_too_large_an_offset_is_refused():
    # 1043.5 pixels binned 2x2 is about 347 arcsec, beyond the 300 arcsec limit.
    with pytest.raises(ValueError, match='larger than the 300″ limit'):
        pointing.pointing_offset((0., 1000.), (2048, 2088), binning=2)
    offset = pointing.pointing_offset((0., 1000.), (2048, 2088), binning=2, max_offset=400.)
    assert offset.size > 300., 'a larger limit should allow the same offset'


def test_offset_text():
    assert pointing.offset_text(12.34, 4.5) == '12.3″ E, 4.5″ N', \
        'positive offsets should read East and North'
    assert pointing.offset_text(245.4, -119.6, decimals=0) == '245″ E, 120″ S', \
        'decimals=0 should round to whole arcseconds'
    assert pointing.offset_text(-0.004, -1e-9) == '0.0″ E, 0.0″ N', \
        'an offset that rounds to zero should not be shown as West or South'
    assert pointing.offset_text(-3., -0.24) == '3.0″ W, 0.2″ S', \
        'negative offsets should read West and South, as positive numbers'


def test_nearest_source_within_the_radius():
    sources = np.array([[10., 10.], [50., 52.], [90., 90.]])
    assert pointing.nearest_source(sources, 48., 50.) == (50., 52.), \
        'the nearest detected source should be chosen'


def test_no_source_near_enough():
    sources = np.array([[10., 10.], [90., 90.]])
    assert pointing.nearest_source(sources, 50., 50.) is None, \
        'a source beyond the radius should not be chosen'
    assert pointing.nearest_source(np.empty((0, 2)), 50., 50.) is None, \
        'with no sources there should be no star'
    assert pointing.nearest_source(None, 50., 50.) is None, \
        'without a source list there should be no star'


# -- applying an offset ---------------------------------------------------------

def _poco_writes(sim):
    return [(name, value) for service, name, value in sim.ktl.writes if service == 'nickelpoco']


def _correction(sim):
    """POCGDX/POCGDY, in arcsec (POCGDX as an angle of RA)."""
    return tuple(Angle(sim.keyword('nickelpoco', name).value, unit='rad').arcsec
                 for name in ('POCGDX', 'POCGDY'))


def test_apply_offset_moves_both_axes_without_marking(fake_telescope, caplog):
    telescope = slew.NickelTelescopePointing(NickelPoco())
    ocmd = []
    telescope.poco.subscribe(['POCOCMD'], lambda *args: ocmd.append(args[2]))
    ocmd.clear()
    with caplog.at_level(logging.INFO, logger='nickel_focus'):
        telescope.apply_offset(12.34, -4.5)

    assert [name for name, _ in _poco_writes(fake_telescope)] == ['POCRARC', 'POCDERE'], \
        'East and North should be written back to back, and nothing else (no mark)'
    assert fake_telescope.relative_moves == [
        ('POCRARC', pytest.approx(_radians(12.34))), ('POCDERE', pytest.approx(_radians(-4.5)))
    ], 'the on-sky offsets should be written in radians, with no sign or cos(Dec) change'
    assert ocmd.count('1') == 1 and ocmd[-1] == '0', \
        'the two moves should merge into one POCOCMD cycle'
    assert telescope.poco.relative_offset() == (pytest.approx(12.34), pytest.approx(-4.5)), \
        'the offset should stay in the relative offset totals'
    assert _correction(fake_telescope) == (0., 0.), 'the zero point should not change'
    messages = [r.getMessage() for r in caplog.records]
    assert 'Applying pointing offset: 12.3″ E, 4.5″ S' in messages, 'the offset should be logged'
    assert 'Pointing offset applied; not yet marked centered.' in messages, \
        'success, without a mark, should be logged'


def test_apply_offset_waits_for_a_separate_second_move(fake_telescope):
    # Poco may run the second axis as its own move, after the first has
    # finished: POCOCMD 1 -> 0 -> 1 -> 0.
    fake_telescope.keyword('nickelpoco', 'POCDERE').on_write = None
    telescope = slew.NickelTelescopePointing(NickelPoco())
    original_watch = telescope.poco.watch_move_start
    watches = []

    def start_second_move():
        fake_telescope.keyword('nickelpoco', 'POCDERET').value = _radians(5.)
        ocmd = fake_telescope.keyword('nickelpoco', 'POCOCMD')
        ocmd.pending = [0]
        ocmd.value = 1

    def watch_move_start():
        event = original_watch()
        watches.append(event)
        if len(watches) == 2:  # the first move has ended, North still short
            threading.Timer(0.2, start_second_move).start()
        return event

    telescope.poco.watch_move_start = watch_move_start
    start = time.monotonic()
    telescope.apply_offset(10., 5.)

    assert len(watches) == 3, 'apply_offset should wait for the second move, then check again'
    assert telescope.poco.relative_offset() == (pytest.approx(10.), pytest.approx(5.)), \
        'apply_offset should return once the second move brings the totals to the request'
    assert time.monotonic() - start < slew.OFFSET_SETTLE, \
        'the second move should be seen as it starts, not after the settle time'


def test_apply_offset_rereads_totals_that_arrive_late(fake_telescope, monkeypatch):
    # The North total arrives only after the move has ended, with no second
    # POCOCMD cycle.
    monkeypatch.setattr(slew, 'OFFSET_SETTLE', 0.1)
    fake_telescope.keyword('nickelpoco', 'POCDERE').on_write = None
    telescope = slew.NickelTelescopePointing(NickelPoco())
    original_offset_dec = telescope.poco.offset_dec

    def offset_dec_late(north):
        original_offset_dec(north)
        derete = fake_telescope.keyword('nickelpoco', 'POCDERET')
        derete.pending = [Angle(north, unit='arcsec').radian]

    telescope.poco.offset_dec = offset_dec_late
    reads = []
    original_relative_offset = telescope.poco.relative_offset

    def relative_offset():
        result = original_relative_offset()
        reads.append(result)
        # Let the delayed North total arrive once it has been read short.
        derete = fake_telescope.keyword('nickelpoco', 'POCDERET')
        if derete.pending:
            derete.value = derete.pending.pop(0)
        return result

    telescope.poco.relative_offset = relative_offset
    telescope.apply_offset(10., 5.)

    assert any(abs(north) < 0.05 for _, north in reads[1:]), \
        'the test should have shown apply_offset a short North total first'
    assert reads[-1] == (pytest.approx(10.), pytest.approx(5.)), \
        'apply_offset should read the totals again after the settle time, and accept them'


def test_apply_offset_accepts_poco_bookkeeping_on_a_large_offset(fake_telescope, caplog):
    # 2026-12-07: -246.67" E, +262.74" N left POCRARCT at -246.73".
    fake_telescope.relative_ra_scale = 246.73 / 246.67
    telescope = slew.NickelTelescopePointing(NickelPoco())
    with caplog.at_level(logging.INFO, logger='nickel_focus'):
        telescope.apply_offset(-246.67, 262.74)

    assert telescope.poco.relative_offset()[0] == pytest.approx(-246.73), \
        'the test should have left the RA total 0.06" from the request'
    messages = [r.getMessage() for r in caplog.records]
    assert any("within the 1% allowed for poco's bookkeeping" in m for m in messages), \
        'a match outside the fixed 0.05" tolerance should be logged'
    assert 'Pointing offset applied; not yet marked centered.' in messages, \
        'the offset should succeed'


def test_apply_offset_keeps_the_fixed_tolerance_for_a_small_offset(fake_telescope, monkeypatch):
    # 2% of 5" is 0.1", beyond both 1% (0.05") and the 0.05" floor.
    monkeypatch.setattr(slew, 'OFFSET_SETTLE', 0.1)
    fake_telescope.relative_ra_scale = 1.02
    telescope = slew.NickelTelescopePointing(NickelPoco())
    with pytest.raises(ValueError, match='not the expected'):
        telescope.apply_offset(5., 0.)


def test_apply_offset_skips_an_axis_with_no_offset(fake_telescope):
    slew.NickelTelescopePointing(NickelPoco()).apply_offset(0., 3.)

    assert [name for name, _ in _poco_writes(fake_telescope)] == ['POCDERE'], \
        'an axis with no offset should not be written'


def test_apply_offset_with_no_offset_writes_nothing(fake_telescope):
    slew.NickelTelescopePointing(NickelPoco()).apply_offset(0., 0.)

    assert _poco_writes(fake_telescope) == [], 'with no offset, nothing should be written'


def test_apply_offset_adds_to_an_offset_already_applied(fake_telescope, caplog):
    fake_telescope.add_relative_offset(400., 0.)  # e.g. tracking-off drift
    telescope = slew.NickelTelescopePointing(NickelPoco())
    with caplog.at_level(logging.INFO, logger='nickel_focus'):
        telescope.apply_offset(10., 0.)

    assert any('already applied; this offset adds to it' in r.getMessage()
               for r in caplog.records), 'an offset already applied should be logged'
    assert telescope.poco.relative_offset()[0] == pytest.approx(410.), \
        'the offset should add to the totals, however large they already are'


@pytest.mark.parametrize('flag,message', [
    ('movement_allowed', 'Telescope movement is disabled!'),
    ('tracking_on', 'Tracking is disabled!'),
])
def test_apply_offset_checks_the_telescope_first(fake_telescope, flag, message):
    setattr(fake_telescope, flag, False)
    telescope = slew.NickelTelescopePointing(NickelPoco())
    with pytest.raises(ValueError, match=message):
        telescope.apply_offset(12., 4.)
    assert _poco_writes(fake_telescope) == [], 'a failed check must not write anything'


def test_apply_offset_refuses_while_moving(fake_telescope):
    fake_telescope.keyword('nickelpoco', 'POCOCMD').value = 1
    telescope = slew.NickelTelescopePointing(NickelPoco())
    with pytest.raises(ValueError, match='still moving'):
        telescope.apply_offset(12., 4.)
    assert _poco_writes(fake_telescope) == [], 'nothing should be written while moving'


def test_apply_offset_stops_if_the_move_fails(fake_telescope):
    fake_telescope.relative_move_succeeds = False
    telescope = slew.NickelTelescopePointing(NickelPoco())
    with pytest.raises(ValueError, match='offset failed'):
        telescope.apply_offset(12., 4.)
    assert fake_telescope.on_target_marks == 0, 'a failed offset must not be marked on target'


def test_apply_offset_stops_if_the_move_does_not_start(fake_telescope, monkeypatch):
    monkeypatch.setattr(slew, 'OFFSET_START_TIMEOUT', 0.1)
    fake_telescope.relative_move_starts = False
    telescope = slew.NickelTelescopePointing(NickelPoco())
    with pytest.raises(ValueError, match='did not start moving'):
        telescope.apply_offset(12., 4.)
    assert fake_telescope.on_target_marks == 0, 'an offset that never started must not be marked'


def test_apply_offset_raises_if_an_axis_is_not_applied(fake_telescope, monkeypatch):
    monkeypatch.setattr(slew, 'OFFSET_SETTLE', 0.1)
    fake_telescope.ignored_relative_moves = {'POCDERE'}
    telescope = slew.NickelTelescopePointing(NickelPoco())
    start = time.monotonic()
    with pytest.raises(ValueError, match='not the expected'):
        telescope.apply_offset(12., 4.)
    assert time.monotonic() - start < slew.OFFSET_TIMEOUT / 10, \
        'a stopped telescope should be given only the settle time, not the whole timeout'
    assert fake_telescope.on_target_marks == 0, 'an incomplete offset must not be marked'


def test_a_read_only_service_never_offsets(fake_telescope):
    with pytest.raises(KTLReadOnlyError):
        slew.NickelTelescopePointing(NickelPoco(read_only=True)).apply_offset(10., 5.)
    assert fake_telescope.ktl.writes == [], 'a read-only service should never write'


def test_no_reply_about_the_relative_offset_raises(fake_telescope):
    fake_telescope.keyword('nickelpoco', 'POCRARCT').responsive = False
    with pytest.raises(KTLTimeoutError, match='nickelpoco.POCRARCT did not answer'):
        slew.NickelTelescopePointing(NickelPoco()).apply_offset(10., 5.)
    assert _poco_writes(fake_telescope) == [], 'nothing should be written without a reply'


# -- marking the target centered ----------------------------------------------------

def test_mark_centered_folds_the_offset_into_the_zero_point(fake_telescope, caplog):
    fake_telescope.dec = 60.
    telescope = slew.NickelTelescopePointing(NickelPoco())
    telescope.apply_offset(12.34, -4.5)
    with caplog.at_level(logging.INFO, logger='nickel_focus'):
        telescope.mark_centered()

    assert [name for name, _ in _poco_writes(fake_telescope)] == [
        'POCRARC', 'POCDERE', 'POCGDOT'
    ], 'the mark should write POCGDOT once'
    assert _correction(fake_telescope) == (pytest.approx(12.34 / 0.5), pytest.approx(-4.5)), \
        'the mark should fold the offset into the zero point (POCGDX in true RA)'
    assert telescope.poco.relative_offset() == (0., 0.), 'the totals should be cleared'
    messages = [r.getMessage() for r in caplog.records]
    assert ('Pointing zero point (nickelpoco.POCGDX, POCGDY) moved by +12.34" E, -4.50" N on '
            'the sky.') in messages, 'the zero point change should be logged on the sky'
    assert 'Marked centered; the telescope is on target.' in messages, \
        'success should be logged'


def test_mark_centered_includes_any_offset_applied(fake_telescope):
    fake_telescope.add_relative_offset(3., 0.)  # e.g. from the observer GUI
    telescope = slew.NickelTelescopePointing(NickelPoco())
    telescope.apply_offset(10., 0.)
    telescope.mark_centered()

    assert _correction(fake_telescope)[0] == pytest.approx(13.), \
        'the mark should fold in both the earlier offset and this one'


def test_mark_centered_refuses_with_no_offset(fake_telescope):
    with pytest.raises(ValueError, match='nothing to mark'):
        slew.NickelTelescopePointing(NickelPoco()).mark_centered()
    assert fake_telescope.on_target_marks == 0, 'nothing should be marked'


def test_mark_centered_accepts_a_coarse_offset_from_poco(fake_telescope):
    # 2026-12-07: a star outside the field took 360" in all to center.
    fake_telescope.add_relative_offset(-246.67, 262.74)
    telescope = slew.NickelTelescopePointing(NickelPoco())

    telescope.mark_centered()

    assert fake_telescope.on_target_marks == 1, \
        'an offset beyond a single pointing offset, but within 15 arcmin, should be marked'
    assert pointing.MAX_MARK_OFFSET == 900. > pointing.MAX_POINTING_OFFSET, \
        'the mark should allow 15 arcmin, more than a single pointing offset'


def test_mark_centered_refuses_a_large_offset(fake_telescope):
    fake_telescope.add_relative_offset(pointing.MAX_MARK_OFFSET, 10.)
    telescope = slew.NickelTelescopePointing(NickelPoco())

    with pytest.raises(ValueError, match='Re-acquire the target'):
        telescope.mark_centered()
    assert fake_telescope.on_target_marks == 0, \
        'a large offset (e.g. tracking-off drift) must not be marked'


@pytest.mark.parametrize('flag,message', [
    ('movement_allowed', 'Telescope movement is disabled!'),
    ('tracking_on', 'Tracking is disabled!'),
])
def test_mark_centered_checks_the_telescope_first(fake_telescope, flag, message):
    fake_telescope.add_relative_offset(10., 0.)
    setattr(fake_telescope, flag, False)
    with pytest.raises(ValueError, match=message):
        slew.NickelTelescopePointing(NickelPoco()).mark_centered()
    assert fake_telescope.on_target_marks == 0, 'a failed check must not mark'


def test_mark_centered_raises_if_the_mark_leaves_the_offsets(fake_telescope, monkeypatch):
    monkeypatch.setattr(slew, 'MARK_TIMEOUT', 0.2)
    fake_telescope.mark_folds_offsets = False
    fake_telescope.add_relative_offset(10., 0.)
    with pytest.raises(ValueError, match='did not clear the relative offsets'):
        slew.NickelTelescopePointing(NickelPoco()).mark_centered()


def test_mark_centered_warns_if_not_on_target(fake_telescope, caplog):
    fake_telescope.marks_on_target = False
    fake_telescope.add_relative_offset(10., 0.)
    with caplog.at_level(logging.INFO, logger='nickel_focus'):
        slew.NickelTelescopePointing(NickelPoco()).mark_centered()

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and 'did not report being on target' in warnings[0].getMessage(), \
        'not reaching on target should be a warning, not a failure'
