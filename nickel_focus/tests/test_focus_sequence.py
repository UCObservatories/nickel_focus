"""
Tests for the ktl-free parts of :mod:`focus`: the
:func:`focus.FocusSequence.step`/:func:`focus.FocusSequence.execute`
sequence-stepping engine, exercised via :class:`focus.ArchiveFocusSequence`
so no :class:`focus.Focus`/:class:`exposure.Exposure` hardware objects are
ever constructed.
"""
import logging
from pathlib import Path

from astropy.io import fits
import numpy as np
import pytest

from nickel_focus import focus
from nickel_focus.photometry import image_quality


def _make_sequence(focus_sweep):
    return focus.ArchiveFocusSequence(focus_sweep['focus_values'], focus_sweep['files'])


def test_archive_sequence_has_no_hardware(focus_sweep):
    seq = _make_sequence(focus_sweep)
    assert seq._focus is None, 'ArchiveFocusSequence should not construct a Focus object'
    assert seq._exposure is None, 'ArchiveFocusSequence should not construct an Exposure object'


def test_step_yields_one_result_per_exposure(focus_sweep):
    seq = _make_sequence(focus_sweep)

    results = list(seq.step(method='brightest'))

    assert len(results) == len(focus_sweep['files']), 'wrong number of steps yielded'
    for i, result in enumerate(results):
        assert result.index == i, 'StepResult.index should count up from 0'
        assert result.focus_value == focus_sweep['focus_values'][i], 'wrong focus value'
        assert isinstance(result.exposure, Path), 'StepResult.exposure should be a Path'
        assert result.exposure == focus_sweep['files'][i], 'wrong exposure file'
        assert result.fwhm > 0, 'measured FWHM should be positive'
        assert result.frame.shape == (101, 101), 'frame should match the written FITS shape'
        assert result.stamp().size > 0, 'stamp cutout should not be empty'
        assert isinstance(result.is_outlier, (bool, np.bool_)), 'is_outlier should be boolean'

    # The sequence's own bookkeeping should match what step() yielded.
    assert seq.observed_focus == focus_sweep['focus_values'], 'observed_focus out of sync'
    assert seq.img_quality == [r.fwhm for r in results], 'img_quality out of sync with results'
    assert seq.step_iter == len(focus_sweep['files']), 'step_iter should equal steps taken'


def test_step_can_be_driven_one_at_a_time(focus_sweep):
    # Mirrors how a future GUI worker thread would drive the sequence:
    # advancing it one step at a time (so it can check a stop flag between
    # steps) rather than consuming it in one `for` loop.
    seq = _make_sequence(focus_sweep)
    stepper = seq.step(method='brightest')

    first = next(stepper)
    assert first.index == 0, 'first yielded result should have index 0'
    assert seq.step_iter == 1, 'step_iter should advance after one next()'

    second = next(stepper)
    assert second.index == 1, 'second yielded result should have index 1'
    assert seq.step_iter == 2, 'step_iter should advance after a second next()'


def test_execute_recovers_known_best_focus(focus_sweep):
    seq = _make_sequence(focus_sweep)

    best_focus, best_fwhm = seq.execute(goto=False, plot=False, method='brightest')

    assert seq.plot is None, 'plot=False should skip FocusPlot entirely'
    assert best_focus == pytest.approx(focus_sweep['best_focus'], abs=5.), \
        'fitted best focus should match the synthetic sweep vertex'

    # The moment-based FWHM in photometry.py is measured over a
    # thresholded source mask, which is expected to be systematically
    # biased relative to the Gaussian profile's analytic FWHM (truncating
    # the wings before computing the second moment underestimates it) --
    # so check self-consistency against a direct measurement of the frame
    # taken nearest the true best focus, rather than against the analytic
    # input value.
    middle = focus_sweep['focus_values'].index(focus_sweep['best_focus'])
    _, _, _, direct_fwhm, _ = image_quality(focus_sweep['files'][middle],
                                                method='brightest')
    assert best_fwhm == pytest.approx(direct_fwhm, rel=0.3), \
        'fitted best FWHM should match a direct measurement at the true best focus'


def test_execute_with_plot_does_not_require_a_display(focus_sweep):
    # `plot=True` must still work under the non-interactive Agg backend
    # conftest.py selects, so this exercises FocusPlot without needing a
    # real display.
    seq = _make_sequence(focus_sweep)

    seq.execute(goto=False, plot=True, method='brightest')

    assert seq.plot is not None, 'plot=True should construct a FocusPlot'


def test_execute_with_goto_requires_hardware(focus_sweep):
    seq = _make_sequence(focus_sweep)
    with pytest.raises(ValueError, match='No telescope focus/exposure control'):
        seq.execute(goto=True, plot=False)


def test_fit_best_focus_requires_at_least_three_points():
    with pytest.raises(ValueError):
        focus.FocusSequence.fit_best_focus([340., 345.], [4., 3.])


def test_reanalyze_updates_measurements_in_place(focus_sweep):
    seq = _make_sequence(focus_sweep)
    seq.execute(goto=False, plot=False, method='brightest')

    original_focus = list(seq.observed_focus)
    original_exposures = list(seq.exposures)
    original_step_iter = seq.step_iter

    results = list(seq.reanalyze(method='brightest'))

    # reanalyze() must not touch which exposures exist or when they were
    # taken -- only the measurements derived from them.
    assert seq.observed_focus == original_focus, 'reanalyze() must not change observed_focus'
    assert seq.exposures == original_exposures, 'reanalyze() must not change exposures'
    assert seq.step_iter == original_step_iter, 'reanalyze() must not change step_iter'

    assert len(results) == len(original_exposures), 'wrong number of results yielded'
    for i, result in enumerate(results):
        assert result.index == i, 'StepResult.index should count up from 0'
        assert result.focus_value == original_focus[i], 'wrong focus value'
        assert result.exposure == original_exposures[i], 'wrong exposure file'
        assert result.fwhm > 0, 'measured FWHM should be positive'

    # Re-running the same method against the same files should be
    # deterministic, and the sequence's own bookkeeping should match.
    assert seq.img_quality == [r.fwhm for r in results], 'img_quality out of sync with results'


def test_reanalyze_with_no_exposures_yields_nothing(focus_sweep):
    seq = _make_sequence(focus_sweep)
    assert list(seq.reanalyze(method='brightest')) == [], \
        'reanalyze() should yield nothing when no exposures have been collected'


def test_reanalyze_tracks_current_method(focus_sweep):
    seq = _make_sequence(focus_sweep)
    seq.execute(goto=False, plot=False, method='brightest')
    assert seq.method == 'brightest', 'execute() should record the method it used'

    list(seq.reanalyze(method='weighted'))
    assert seq.method == 'weighted', 'reanalyze() should update the recorded method'


def test_reanalyze_with_coordinate_method(focus_sweep):
    seq = _make_sequence(focus_sweep)
    seq.execute(goto=False, plot=False, method='brightest')
    brightest_fwhm = list(seq.img_quality)

    # Each synthetic frame has a single source near the center of the
    # 101x101 frame; selecting it by coordinate should recover the same
    # measurement as "brightest".
    coord_results = list(seq.reanalyze(method=(50., 50.)))
    assert [r.fwhm for r in coord_results] == pytest.approx(brightest_fwhm), \
        'coordinate-based selection of the only source should match "brightest"'


def test_exposure_object_name_reads_the_header(tmp_path):
    named = tmp_path / 'named.fits'
    header = fits.Header()
    header['OBJECT'] = 'Pointing12: focus=345.0'
    fits.writeto(named, np.zeros((4, 4)), header=header)
    unnamed = tmp_path / 'unnamed.fits'
    fits.writeto(unnamed, np.zeros((4, 4)))

    assert focus.exposure_object_name(named) == 'Pointing12: focus=345.0', \
        "the OBJECT header value should be returned"
    assert focus.exposure_object_name(unnamed) is None, 'a header without OBJECT gives None'
    assert focus.exposure_object_name(tmp_path / 'missing.fits') is None, \
        'an unreadable file gives None'


def _fits_with(tmp_path, name, **cards):
    header = fits.Header()
    for key, value in cards.items():
        header[key] = value
    path = tmp_path / name
    fits.writeto(path, np.zeros((4, 4)), header=header)
    return path


@pytest.mark.parametrize('binning', [1, 2, 4])
def test_exposure_binning_reads_the_ccd_pixel_wcs(tmp_path, binning):
    path = _fits_with(tmp_path, 'binned.fits', CD1_1C=float(binning), CD2_2C=float(binning))
    assert focus.exposure_binning(path) == binning, \
        'the binning should come from CD1_1C/CD2_2C'


def test_exposure_binning_is_none_without_the_wcs(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger='nickel_focus'):
        assert focus.exposure_binning(_fits_with(tmp_path, 'plain.fits')) is None, \
            'without CD1_1C/CD2_2C, the binning is unknown'
        assert focus.exposure_binning(tmp_path / 'missing.fits') is None, \
            'an unreadable file gives an unknown binning'
    messages = [r.getMessage() for r in caplog.records]
    assert any('plain.fits' in m and 'no CD1_1C/CD2_2C' in m for m in messages), \
        'a header without the binning should be logged as a warning'
    assert any('missing.fits' in m and 'Could not read the binning' in m for m in messages), \
        'an unreadable file should be logged as a warning'


@pytest.mark.parametrize('cards', [{'CD1_1C': 2., 'CD2_2C': 4.}, {'CD1_1C': 3., 'CD2_2C': 3.}])
def test_unexpected_binning_is_unknown_and_logged(tmp_path, caplog, cards):
    path = _fits_with(tmp_path, 'odd.fits', **cards)

    with caplog.at_level(logging.WARNING, logger='nickel_focus'):
        assert focus.exposure_binning(path) is None, \
            'unequal values, or values other than 1, 2, or 4, should give an unknown binning'
    assert any('Unexpected binning' in r.getMessage() for r in caplog.records), \
        'an unexpected binning should be logged as a warning'


@pytest.mark.parametrize('fwhm, binning, expected', [
    (3.21, None, '3.21 pix'),
    (3., 2, '3.00 pix (1.00 arcsec)'),
    (6., 1, '6.00 pix (1.00 arcsec)'),
    (1.5, 4, '1.50 pix (1.00 arcsec)'),
])
def test_fwhm_text(fwhm, binning, expected):
    assert focus.fwhm_text(fwhm, binning) == expected, \
        f'FWHM {fwhm} at binning {binning} should read {expected!r}'


@pytest.mark.parametrize('binnings, expected', [
    ([2, 2, 2], 2), ([2, 4], None), ([2, None], None), ([], None),
])
def test_common_binning(binnings, expected):
    assert focus.common_binning(binnings) == expected, \
        f'{binnings} should have common binning {expected}'


# -- exposures that can't be measured -------------------------------------------

def _write_blank(path):
    """A frame with noise but no star, which can't be measured."""
    data = np.random.default_rng(1).normal(1000., 10., (101, 101)).astype(np.uint16)
    fits.writeto(path, data, overwrite=True)
    return data


def test_measure_exposure_keeps_the_image_when_photometry_fails(tmp_path, caplog):
    path = tmp_path / 'blank.fits'
    data = _write_blank(path)

    with caplog.at_level(logging.WARNING, logger='nickel_focus'):
        measurement = focus.measure_exposure(path)

    assert measurement['fwhm'] is None, 'an unmeasurable exposure should have no FWHM'
    assert measurement['centroid'] is None and measurement['source_index'] is None, \
        'an unmeasurable exposure should have no source'
    assert measurement['sources'] is None, 'there should be no detected sources'
    assert (measurement['raw'] == data).all(), 'the raw image should still be returned'
    assert measurement['frame'] == pytest.approx(data.astype(float) - np.median(data)), \
        'the frame shown should be the image less its median'
    assert 'No sources were detected' in measurement['photometry_error'], \
        'the reason should be recorded'
    assert any('Could not measure the image quality of blank.fits' in r.getMessage()
               for r in caplog.records), 'the failure should be logged as a warning'


def test_measure_exposure_still_fails_for_an_unreadable_file(tmp_path):
    path = tmp_path / 'missing.fits'
    with pytest.raises(OSError):
        focus.measure_exposure(path)


def test_step_yields_an_unmeasured_exposure_then_stops(focus_sweep):
    files = list(focus_sweep['files'][:3])
    _write_blank(files[1])
    seq = focus.ArchiveFocusSequence(focus_sweep['focus_values'][:3], files)

    results = []
    with pytest.raises(ValueError, match='Could not measure n2001.fits'):
        for result in seq.step():
            results.append(result)

    assert len(results) == 2, 'the unmeasured exposure should still be yielded, then stop'
    assert results[0].measured and not results[1].measured, \
        'only the blank exposure should be unmeasured'
    assert results[1].raw is not None, 'the unmeasured exposure should still carry its image'


def test_reanalyze_yields_an_unmeasured_exposure_then_stops(focus_sweep):
    seq = focus.ArchiveFocusSequence(focus_sweep['focus_values'][:3], focus_sweep['files'][:3])
    list(seq.step())
    _write_blank(focus_sweep['files'][0])

    results = []
    with pytest.raises(ValueError, match='stopping the reanalysis'):
        for result in seq.reanalyze():
            results.append(result)
    assert len(results) == 1 and not results[0].measured, \
        'the unmeasured exposure should be yielded before the reanalysis stops'


def test_fit_best_focus_ignores_unmeasured_exposures():
    focus_values = [340., 345., 350., 355., 360.]
    quality = [4., 3.25, 3., 3.25, 4.]
    best, _ = focus.FocusSequence.fit_best_focus(focus_values + [365.], quality + [None])
    assert best == pytest.approx(350.), 'an unmeasured exposure should be left out of the fit'
    with pytest.raises(ValueError, match='Insufficient'):
        focus.FocusSequence.fit_best_focus([340., 345., 350.], [4., None, 3.])


def test_fwhm_helpers_handle_no_measurement():
    assert focus.fwhm_text(None, 2) == 'not measured', 'no FWHM should read as not measured'
    assert focus.fwhm_arcsec(None, 2) is None, 'no FWHM should have no arcsec value'
    assert focus.fwhm_arcsec(3., None) is None, 'an unknown binning should have no arcsec value'
    assert focus.fwhm_arcsec(3., 2) == pytest.approx(3. * 0.1665 * 2), \
        'the arcsec value should use the binned plate scale'


# -- adding exposures measured elsewhere ------------------------------------------

def test_add_result_appends_to_the_sequence_data(focus_sweep):
    source = _make_sequence(focus_sweep)
    results = list(source.step(method='brightest'))
    seq = focus.ManualFocusSequence()

    added = [seq.add_result(focus.StepResult(**{**vars(r), 'index': 0})) for r in results]

    assert [r.index for r in added] == list(range(len(results))), \
        'each added result should be indexed by its position in the sequence'
    assert seq.observed_focus == [r.focus_value for r in results], \
        'the focus values should be appended'
    assert seq.exposures == [r.exposure for r in results], 'the exposures should be appended'
    assert seq.img_quality == [r.fwhm for r in results], 'the image quality should be appended'
    assert seq.binnings == [r.binning for r in results], 'the binnings should be appended'
    assert seq.centroids == [r.centroid for r in results], 'the centroids should be appended'
    assert seq.step_iter == len(results), 'step_iter should count the added exposures'


def test_add_result_recomputes_the_outlier_flag(focus_sweep):
    result = next(_make_sequence(focus_sweep).step(method='brightest'))
    seq = focus.ManualFocusSequence()
    for _ in range(4):
        seq.add_result(focus.StepResult(**{**vars(result), 'is_outlier': True}))
    far = focus.StepResult(**{**vars(result), 'centroid': (result.centroid[0] + 40.,
                                                           result.centroid[1])})

    assert not seq.add_result(focus.StepResult(**{**vars(result), 'is_outlier': True})) \
        .is_outlier, 'a centroid matching the others should not be an outlier'
    assert seq.add_result(far).is_outlier, 'a centroid far from the others should be an outlier'


def test_add_result_keeps_an_unmeasured_exposure(focus_sweep):
    result = next(_make_sequence(focus_sweep).step(method='brightest'))
    unmeasured = focus.StepResult(**{**vars(result), 'fwhm': None, 'centroid': None})
    seq = focus.ManualFocusSequence()
    seq.add_result(result)

    added = seq.add_result(unmeasured)
    later = seq.add_result(result)

    assert not added.is_outlier, 'an unmeasured exposure should never be an outlier'
    assert seq.img_quality == [result.fwhm, None, result.fwhm], \
        'the unmeasured exposure should be kept, with no image quality'
    assert later.index == 2, 'exposures added after an unmeasured one should still be indexed'


def test_manual_sequence_never_steps():
    seq = focus.ManualFocusSequence()

    assert seq._focus is None and seq._exposure is None, \
        'a manual sequence should have no hardware'
    assert seq.expected_steps is None, 'a manual sequence has no planned number of steps'
    assert list(seq.step()) == [], 'a manual sequence should never take a step'


def test_reanalyze_covers_added_results(focus_sweep):
    results = list(_make_sequence(focus_sweep).step(method='brightest'))
    seq = focus.ManualFocusSequence()
    for result in results:
        seq.add_result(result)

    remeasured = list(seq.reanalyze(method='brightest'))

    assert [r.exposure for r in remeasured] == [r.exposure for r in results], \
        'reanalysis should remeasure every added exposure'
    assert seq.img_quality == pytest.approx([r.fwhm for r in results]), \
        'remeasuring with the same method should give the same image quality'


# -- focus values recorded in OBJECT ------------------------------------------------

@pytest.mark.parametrize('object_name, expected', [
    ('Focusing03: focus=345.0', 345.),
    ('Pointing12: focus=352', 352.),
    ('A long name shortened...: focus=-3.5', -3.5),
    ('unknown: focus=340.0  ', 340.),
    ('Focusing03', None),
    ('focus=abc', None),
    ('', None),
    (None, None),
])
def test_object_focus(object_name, expected):
    assert focus.object_focus(object_name) == expected, \
        f'the focus recorded in {object_name!r} should be {expected!r}'


def test_object_focus_matches_what_exposures_record():
    seq = focus.FocusSequence()
    seq._focus = type('FakeFocus', (), {'current': 347.26})()
    seq.object_name = 'Focusing03'

    assert focus.object_focus(seq.exposure_object()) == pytest.approx(347.3), \
        'the focus written to OBJECT should read back, to one decimal place'


def test_exposure_focus_reads_the_header(tmp_path):
    named = _fits_with(tmp_path, 'named.fits', OBJECT='Pointing12: focus=345.0')
    plain = _fits_with(tmp_path, 'plain.fits', OBJECT='Pointing12')

    assert focus.exposure_focus(named) == 345., 'the focus should be read from OBJECT'
    assert focus.exposure_focus(plain) is None, 'an OBJECT without a focus should give None'
    assert focus.exposure_focus(tmp_path / 'missing.fits') is None, \
        'an unreadable file should give None'
