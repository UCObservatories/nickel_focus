"""
Tests for :mod:`slew`: :class:`slew.NickelTelescopePointing`, run on the real
service class over the fake ``ktl`` (see ``fake_ktl.py``), and
:func:`slew.find_nearest_target`.
"""
import logging

from astropy.coordinates import Angle, SkyCoord
import pytest

from nickel_focus import slew
from nickel_focus import starlist
from nickel_focus.services import KTLTimeoutError, NickelPoco


def _write_starlist(tmp_path, lines):
    """
    Write a small starlist file for a test to read via ``file=``.

    Parameters
    ----------
    tmp_path
        Directory to write the file into (typically pytest's ``tmp_path``
        fixture).
    lines
        The starlist's data lines (standard format; see
        `nickel_focus.starlist`), without trailing newlines.

    Returns
    -------
    pathlib.Path
        Path to the written file.
    """
    path = tmp_path / 'stars.txt'
    path.write_text('\n'.join(lines) + '\n')
    return path


class TestFindNearestTarget:
    """`slew.find_nearest_target`: target selection, independent of ktl."""

    def test_finds_closest_target(self, tmp_path):
        path = _write_starlist(tmp_path, [
            'StarA 01:00:00 +10:00:00 2000.0',
            'StarB 13:00:00 -20:00:00 2000.0',
        ])
        telescope_coo = SkyCoord(ra='01:00:01', dec='+10:00:01', unit=('hourangle', 'deg'))

        name, ra, dec = slew.find_nearest_target(telescope_coo, file=path)

        assert name == 'StarA', 'the closer of the two candidate targets should be selected'
        assert isinstance(ra, Angle), 'ra should be returned as an Angle, not a bare number'
        assert isinstance(dec, Angle), 'dec should be returned as an Angle, not a bare number'

    def test_returned_position_matches_the_selected_target(self, tmp_path):
        # Regression test: find_nearest_target once returned RA in degrees
        # (via the starlist Table) while NickelTelescopePointing.slew_to
        # treats a bare number as hours -- silently sending the telescope
        # to the wrong RA. Returning an Angle sidesteps that, since its
        # own unit is used regardless of what unit= a caller passes.
        path = _write_starlist(tmp_path, ['StarA 05:30:00 +20:15:00 2000.0'])
        telescope_coo = SkyCoord(ra='05:30:00', dec='+20:15:00', unit=('hourangle', 'deg'))
        expected_table = starlist.parse_starlist(path)

        _, ra, dec = slew.find_nearest_target(telescope_coo, file=path)

        assert ra.deg == pytest.approx(expected_table['ra'][0], abs=1e-10), (
            'the returned ra should carry the same degrees value as the source table, not '
            'degrees mislabeled as hours (or vice versa)'
        )
        assert dec.deg == pytest.approx(expected_table['dec'][0], abs=1e-10), (
            'the returned dec should carry the same degrees value as the source table'
        )

    def test_search_string_restricts_candidates(self, tmp_path):
        path = _write_starlist(tmp_path, [
            'Pointing01 05:00:00 +30:00:00 2000.0',
            'Focusing01 05:00:00 +30:00:00 2000.0',
        ])
        telescope_coo = SkyCoord(ra='05:00:00', dec='+30:00:00', unit=('hourangle', 'deg'))

        name, _, _ = slew.find_nearest_target(telescope_coo, obj_search_str='Focusing', file=path)

        assert name == 'Focusing01', (
            'obj_search_str should restrict the candidates to matching names, even though '
            'Pointing01 is an equally close non-match'
        )

    def test_search_string_matching_nothing_raises(self, tmp_path):
        path = _write_starlist(tmp_path, ['StarA 01:00:00 +10:00:00 2000.0'])
        telescope_coo = SkyCoord(ra='01:00:00', dec='+10:00:00', unit=('hourangle', 'deg'))

        with pytest.raises(ValueError, match='no object names containing'):
            slew.find_nearest_target(telescope_coo, obj_search_str='Nonexistent', file=path)

    def test_default_file_is_the_packaged_catalog(self):
        telescope_coo = SkyCoord(ra=10.0, dec=29.0, unit=('hourangle', 'deg'))

        name, ra, dec = slew.find_nearest_target(telescope_coo)

        assert name.startswith(('Pointing', 'Focusing')), (
            'with no file= given, the default packaged pointing/focus catalog should be searched'
        )
        assert isinstance(ra, Angle), 'ra should be an Angle for the default catalog too'


class TestNickelTelescopePointing:
    """`slew.NickelTelescopePointing`, over the simulated telescope."""

    def test_current(self, fake_telescope):
        fake_telescope.ra, fake_telescope.dec = 5.5, 30.25

        current = slew.NickelTelescopePointing(NickelPoco()).current

        assert current.ra.hour == pytest.approx(5.5), 'the current RA should be read in hours'
        assert current.dec.deg == pytest.approx(30.25), 'the current Dec should be read in degrees'

    def test_slew_writes_binary_radians(self, fake_telescope):
        telescope = slew.NickelTelescopePointing(NickelPoco())

        telescope.slew_to(Angle('05:30:00', unit='hourangle'), Angle('-20:15:00', unit='deg'))

        rad = fake_telescope.keyword('nickelpoco', 'POCRAD')
        decd = fake_telescope.keyword('nickelpoco', 'POCDECD')
        assert rad.writes == [pytest.approx(Angle(5.5, unit='hourangle').radian)], \
            'the target RA should be written in radians'
        assert decd.writes == [pytest.approx(Angle(-20.25, unit='deg').radian)], \
            'the target Dec should be written in radians, keeping its sign'
        assert rad.binary_writes == [True] and decd.binary_writes == [True], \
            'the target should be written as binary values, not ascii'
        assert fake_telescope.slew_calls == [(pytest.approx(5.5), pytest.approx(-20.25))], \
            'the simulated telescope should receive the requested target'

    def test_slew_logs_the_target_in_sexagesimal(self, fake_telescope, caplog):
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with caplog.at_level(logging.INFO, logger='nickel_focus'):
            telescope.slew_to(5.5, -0.5)

        assert any('Moving to RA=05:30:00.00, Dec=-00:30:00.00' in r.getMessage()
                   for r in caplog.records), \
            'the target should be logged in sexagesimal, with the sign of a small negative Dec'
        assert fake_telescope.ra == pytest.approx(5.5), 'the simulated telescope should arrive'

    @pytest.mark.parametrize('flag,message', [
        ('movement_allowed', 'Telescope movement is disabled!'),
        ('tracking_on', 'Tracking is disabled!'),
        ('ready', 'Telescope is not ready to move to a new target!'),
        ('reaches_target', 'Telescope failed to make it to target within 5 min.'),
    ])
    def test_slew_failures(self, fake_telescope, flag, message):
        setattr(fake_telescope, flag, False)
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match=message):
            telescope.slew_to(5.5, 20.25)
        if flag != 'reaches_target':
            assert fake_telescope.slew_calls == [], 'a failed check must not command a slew'

    def test_slew_reports_a_service_that_does_not_reply(self, fake_telescope):
        telescope = slew.NickelTelescopePointing(NickelPoco())
        fake_telescope.keyword('nickelpoco', 'POCTRCK').responsive = False

        with pytest.raises(KTLTimeoutError, match='No reply from nickelpoco.POCTRCK'):
            telescope.slew_to(5.5, 20.25)
        assert fake_telescope.slew_calls == [], 'no slew should be commanded without a reply'


class TestSlewToRefactorB:
    """`slew.NickelTelescopePointing.slew_to_refactor_b`: next target, then POCTOTA."""

    def test_writes_the_next_target_and_moves(self, fake_telescope):
        telescope = slew.NickelTelescopePointing(NickelPoco())

        telescope.slew_to_refactor_b(Angle('05:30:00', unit='hourangle'),
                                     Angle('-20:15:00', unit='deg'), name='Star1')

        nxra = fake_telescope.keyword('nickelpoco', 'POCNXRA')
        nxdec = fake_telescope.keyword('nickelpoco', 'POCNXDEC')
        assert nxra.writes == [pytest.approx(Angle(5.5, unit='hourangle').radian)], \
            'the next-target RA should be written in radians'
        assert nxdec.writes == [pytest.approx(Angle(-20.25, unit='deg').radian)], \
            'the next-target Dec should be written in radians, keeping its sign'
        assert nxra.binary_writes == [True] and nxdec.binary_writes == [True], \
            'the next target should be written as binary values, not ascii'
        assert fake_telescope.keyword('nickelpoco', 'POCNXEPO').writes == [2000.], \
            'the epoch should default to 2000'
        assert fake_telescope.keyword('nickelpoco', 'POCNXEPT').writes == [0], \
            'the epoch type should be Julian (FK5)'
        assert fake_telescope.keyword('nickelpoco', 'POCNXNME').writes == ['Star1'], \
            'the name should be written when given'
        assert len(fake_telescope.keyword('nickelpoco', 'POCTOTA').writes) == 1, \
            'POCTOTA should be written once, to start the move'
        assert fake_telescope.slew_calls == [(pytest.approx(5.5), pytest.approx(-20.25))], \
            'the simulated telescope should move to the requested target'
        assert fake_telescope.keyword('nickelpoco', 'POCRAD').writes == [], \
            'POCRAD/POCDECD should not be written by slew_to_refactor_b'

    def test_name_is_optional(self, fake_telescope):
        slew.NickelTelescopePointing(NickelPoco()).slew_to_refactor_b(5.5, 20.25)

        assert fake_telescope.keyword('nickelpoco', 'POCNXNME').writes == [], \
            'no name should be written when none is given'

    def test_next_target_not_taken_raises(self, fake_telescope):
        fake_telescope.loads_next_target = False
        fake_telescope.ra, fake_telescope.dec = 1., 10.  # away from poco's old target
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='not to the requested target'):
            telescope.slew_to_refactor_b(5.5, 20.25)


class TestSlewToRefactorA:
    """`slew.NickelTelescopePointing.slew_to_refactor_a`: POCRAD/POCDECD."""

    def test_writes_the_desired_position_and_moves(self, fake_telescope):
        telescope = slew.NickelTelescopePointing(NickelPoco())

        telescope.slew_to_refactor_a(Angle('05:30:00', unit='hourangle'),
                                     Angle('-20:15:00', unit='deg'))

        rad = fake_telescope.keyword('nickelpoco', 'POCRAD')
        decd = fake_telescope.keyword('nickelpoco', 'POCDECD')
        assert rad.writes == [pytest.approx(Angle(5.5, unit='hourangle').radian)], \
            'the target RA should be written to POCRAD in radians'
        assert decd.writes == [pytest.approx(Angle(-20.25, unit='deg').radian)], \
            'the target Dec should be written to POCDECD in radians, keeping its sign'
        assert rad.binary_writes == [True] and decd.binary_writes == [True], \
            'the target should be written as binary values, not ascii'
        assert fake_telescope.keyword('nickelpoco', 'POCTOTA').writes == [], \
            'POCTOTA should not be written by slew_to_refactor_a'
        assert fake_telescope.keyword('nickelpoco', 'POCNXRA').writes == [], \
            'the next target should not be written by slew_to_refactor_a'
        assert fake_telescope.slew_calls == [(pytest.approx(5.5), pytest.approx(-20.25))], \
            'the simulated telescope should move to the requested target'

    def test_desired_position_not_taken_raises(self, fake_telescope):
        fake_telescope.loads_desired_target = False
        fake_telescope.ra, fake_telescope.dec = 1., 10.  # away from poco's old target
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='not to the requested target'):
            telescope.slew_to_refactor_a(5.5, 20.25)


@pytest.mark.parametrize('method', ['slew_to_refactor_a', 'slew_to_refactor_b'])
class TestSlewToRefactorCommon:
    """The gates, completion, and confirmation that both refactored slews share."""

    def test_an_applied_offset_does_not_block_a_new_target(self, fake_telescope, method):
        fake_telescope.ready = False  # POCOT = 1, as with a relative offset applied
        telescope = slew.NickelTelescopePointing(NickelPoco())

        getattr(telescope, method)(5.5, 20.25)

        assert len(fake_telescope.slew_calls) == 1, \
            'POCOT = 1 alone (an applied offset) should not prevent a new target'

    @pytest.mark.parametrize('flag,message', [
        ('movement_allowed', 'Telescope movement is disabled!'),
        ('tracking_on', 'Tracking is disabled!'),
    ])
    def test_gates(self, fake_telescope, method, flag, message):
        setattr(fake_telescope, flag, False)
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match=message):
            getattr(telescope, method)(5.5, 20.25)
        assert fake_telescope.slew_calls == [], 'a failed check must not command a move'

    def test_refuses_while_moving(self, fake_telescope, method):
        fake_telescope.keyword('nickelpoco', 'POCOCMD').value = 1
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='still moving'):
            getattr(telescope, method)(5.5, 20.25)
        assert fake_telescope.slew_calls == [], \
            'no move should be commanded while the telescope is moving'

    def test_failed_move_raises(self, fake_telescope, method):
        fake_telescope.reaches_target = False
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='failed to reach the target'):
            getattr(telescope, method)(5.5, 20.25)

    def test_no_move_needed(self, fake_telescope, caplog, method):
        fake_telescope.moves_to_same_target = False
        telescope = slew.NickelTelescopePointing(NickelPoco())
        getattr(telescope, method)(5.5, 20.25)

        with caplog.at_level(logging.INFO, logger='nickel_focus'):
            getattr(telescope, method)(5.5, 20.25)

        assert any('already on the target' in r.getMessage() for r in caplog.records), \
            'a repeat of the current target that starts no move should return, not raise'
        assert len(fake_telescope.slew_calls) == 1, 'only the first call should move'

    def test_no_move_to_a_new_target_raises(self, fake_telescope, method):
        fake_telescope.loads_desired_target = False
        fake_telescope.loads_next_target = False
        fake_telescope.moves_to_same_target = False
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='did not start moving'):
            getattr(telescope, method)(5.5, 20.25)
