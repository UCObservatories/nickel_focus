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

    def test_current_is_in_the_catalog_frame(self, fake_telescope):
        fake_telescope.keyword('nickelpoco', 'POCRAA').value = '00:30:48.78'
        fake_telescope.keyword('nickelpoco', 'POCDECA').value = '-28:06:42.4'
        fake_telescope.keyword('nickelpoco', 'POCORAA').value = '00:32:34.26'  # observed frame
        fake_telescope.keyword('nickelpoco', 'POCODECA').value = '-28:20:42.9'

        current = slew.NickelTelescopePointing(NickelPoco()).current

        assert current.ra.hour == pytest.approx(0.51355, abs=1e-5), \
            'the current RA should be read from POCRAA, in hours'
        assert current.dec.deg == pytest.approx(-28.11178, abs=1e-5), \
            'the current Dec should be read from POCDECA, keeping its sign'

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

    def test_slew_sets_the_object_name_first(self, fake_telescope, caplog):
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with caplog.at_level(logging.INFO, logger='nickel_focus'):
            telescope.slew_to(5.5, 20.25, name='Focusing 00')

        poco_writes = [name for service, name, _ in fake_telescope.ktl.writes
                       if service == 'nickelpoco']
        assert poco_writes == ['POCOBJNA', 'POCRAD', 'POCDECD'], \
            'the object name should be written before the target'
        assert fake_telescope.keyword('nickelpoco', 'POCOBJNA').value == 'Focusing 00', \
            'the name should be written as given, space included'
        assert any(r.getMessage().endswith('(Focusing 00)') for r in caplog.records), \
            'the name should be logged with the target'
        assert not any(r.levelno == logging.WARNING for r in caplog.records), \
            'a name poco reports back should not warn'

    @pytest.mark.parametrize('name', [None, ''])
    def test_slew_without_a_name_leaves_the_object_name(self, fake_telescope, name):
        fake_telescope.keyword('nickelpoco', 'POCOBJNA').value = 'Earlier'

        slew.NickelTelescopePointing(NickelPoco()).slew_to(5.5, 20.25, name=name)

        assert fake_telescope.keyword('nickelpoco', 'POCOBJNA').writes == [], \
            'without a name, POCOBJNA should not be written'

    def test_slew_warns_if_poco_reports_another_name(self, fake_telescope, caplog):
        fake_telescope.keyword('nickelpoco', 'POCOBJNA').on_write = (
            lambda value: setattr(fake_telescope.keyword('nickelpoco', 'POCOBJNA'), 'value',
                                  'Truncated')
        )
        with caplog.at_level(logging.INFO, logger='nickel_focus'):
            slew.NickelTelescopePointing(NickelPoco()).slew_to(5.5, 20.25, name='Focusing 00')

        assert any('reports \'Truncated\'' in r.getMessage() for r in caplog.records
                   if r.levelno == logging.WARNING), \
            'a name poco does not report back should be warned about'
        assert len(fake_telescope.slew_calls) == 1, 'the slew should still go ahead'

    def test_slew_waits_for_the_move_and_checks_the_target(self, fake_telescope):
        telescope = slew.NickelTelescopePointing(NickelPoco())

        telescope.slew_to(5.5, 20.25)

        assert fake_telescope.keyword('nickelpoco', 'POCOCMD').value == 0, \
            'slew_to should return only once POCOCMD has left 1'
        assert telescope.poco.target().separation(
            SkyCoord(ra=5.5, dec=20.25, unit=('hourangle', 'deg'))
        ).arcsec < 1, "poco's target should be the requested one"

    def test_an_applied_offset_does_not_block_a_new_target(self, fake_telescope):
        fake_telescope.add_relative_offset(10., 0.)  # POCOT = 1, as with an offset applied
        telescope = slew.NickelTelescopePointing(NickelPoco())

        telescope.slew_to(5.5, 20.25)

        assert len(fake_telescope.slew_calls) == 1, \
            'POCOT = 1 alone (an applied offset) should not prevent a new target'

    @pytest.mark.parametrize('flag,message', [
        ('movement_allowed', 'Telescope movement is disabled!'),
        ('tracking_on', 'Tracking is disabled!'),
    ])
    def test_gates(self, fake_telescope, flag, message):
        setattr(fake_telescope, flag, False)
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match=message):
            telescope.slew_to(5.5, 20.25)
        assert fake_telescope.slew_calls == [], 'a failed check must not command a move'
        assert fake_telescope.keyword('nickelpoco', 'POCRAD').writes == [], \
            'a failed check must not write the target'

    def test_refuses_while_moving(self, fake_telescope):
        fake_telescope.keyword('nickelpoco', 'POCOCMD').value = 1
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='still moving'):
            telescope.slew_to(5.5, 20.25)
        assert fake_telescope.slew_calls == [], \
            'no move should be commanded while the telescope is moving'

    def test_slew_reports_a_service_that_does_not_reply(self, fake_telescope):
        telescope = slew.NickelTelescopePointing(NickelPoco())
        fake_telescope.keyword('nickelpoco', 'POCTRCK').responsive = False

        with pytest.raises(KTLTimeoutError, match='No reply from nickelpoco.POCTRCK'):
            telescope.slew_to(5.5, 20.25)
        assert fake_telescope.slew_calls == [], 'no slew should be commanded without a reply'

    def test_failed_move_raises(self, fake_telescope):
        fake_telescope.reaches_target = False
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='failed to reach the target'):
            telescope.slew_to(5.5, 20.25)

    def test_warns_after_a_failed_move(self, fake_telescope, caplog):
        fake_telescope.keyword('nickelpoco', 'POCOCMD').value = -1
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with caplog.at_level(logging.INFO, logger='nickel_focus'):
            telescope.slew_to(5.5, 20.25)

        assert any('previous telescope move failed' in r.getMessage() for r in caplog.records), \
            'a previous failed move should be warned about, not block the slew'
        assert len(fake_telescope.slew_calls) == 1, 'the slew should still be commanded'

    def test_desired_position_not_taken_raises(self, fake_telescope):
        fake_telescope.loads_desired_target = False
        fake_telescope.ra, fake_telescope.dec = 1., 10.  # away from poco's old target
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='not to the requested target'):
            telescope.slew_to(5.5, 20.25)

    def test_no_move_needed(self, fake_telescope, caplog, monkeypatch):
        monkeypatch.setattr(slew, 'SLEW_START_TIMEOUT', 0.1)
        fake_telescope.moves_to_same_target = False
        telescope = slew.NickelTelescopePointing(NickelPoco())
        telescope.slew_to(5.5, 20.25)

        with caplog.at_level(logging.INFO, logger='nickel_focus'):
            telescope.slew_to(5.5, 20.25)

        assert any('already on the target' in r.getMessage() for r in caplog.records), \
            'a repeat of the current target that starts no move should return, not raise'
        assert len(fake_telescope.slew_calls) == 1, 'only the first call should move'

    def test_no_move_to_a_new_target_raises(self, fake_telescope, monkeypatch):
        monkeypatch.setattr(slew, 'SLEW_START_TIMEOUT', 0.1)
        fake_telescope.loads_desired_target = False
        fake_telescope.moves_to_same_target = False
        telescope = slew.NickelTelescopePointing(NickelPoco())

        with pytest.raises(ValueError, match='did not start moving'):
            telescope.slew_to(5.5, 20.25)
