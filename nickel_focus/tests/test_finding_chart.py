"""
Tests for :mod:`nickel_focus.finding_chart`, with SkyView replaced by a
synthetic image.  Skipped without astroquery, which only the ``gui`` extra
installs.
"""
from astropy import units as u
from astropy.coordinates import SkyCoord
import pytest

pytest.importorskip('astroquery')

from nickel_focus import finding_chart  # noqa: E402 (needs astroquery)
from nickel_focus.tests.conftest import survey_hdu

TARGET = SkyCoord('22:29:10.103', '+26:45:47.78', unit=('hourangle', 'deg'))


@pytest.fixture
def skyview(monkeypatch):
    """Replace SkyView.get_images with one returning a synthetic image, recording its calls."""
    calls = []

    def get_images(**kwargs):
        calls.append(kwargs)
        return [[survey_hdu(kwargs['position'])]]

    monkeypatch.setattr(finding_chart.SkyView, 'get_images', get_images)
    return calls


def test_fetch_asks_skyview_for_an_18_arcmin_dss_image(skyview):
    finding_chart.fetch_finding_chart(TARGET, name='Pointing22')

    call = skyview[0]
    assert call['survey'] == 'DSS', 'the chart should come from the Digital Sky Survey'
    assert call['width'] == call['height'] == 18 * u.arcmin, 'the chart should be 18 arcmin across'
    assert call['pixels'] == '600', 'the chart should be 600 pixels across'
    assert call['position'].separation(TARGET) < 0.01 * u.arcsec, \
        'the chart should be centered on the target'
    assert call['show_progress'] is False, 'no progress bar should be printed'


def test_the_chart_is_north_up_and_east_left(skyview):
    chart = finding_chart.fetch_finding_chart(TARGET)
    ny, nx = chart.data.shape

    assert chart.data[0, 0] == ny - 1 and chart.data[-1, 0] == 0, \
        "the survey's last (northernmost) row should be the chart's first"
    top, bottom = chart.sky(nx / 2, 0), chart.sky(nx / 2, ny - 1)
    left, right = chart.sky(0, ny / 2), chart.sky(nx - 1, ny / 2)
    assert top.dec > TARGET.dec > bottom.dec, 'North should be at the top'
    assert left.ra > TARGET.ra > right.ra, 'East should be on the left'
    x, y = chart.pixel(TARGET)
    assert (x, y) == (pytest.approx((nx - 1) / 2), pytest.approx((ny - 1) / 2)), \
        'the target should be at the center'
    assert chart.pixel(chart.sky(100., 200.)) == (pytest.approx(100.), pytest.approx(200.)), \
        'sky() and pixel() should be inverses'


def test_the_ccd_box_is_the_ccd_field_at_the_target(skyview):
    chart = finding_chart.fetch_finding_chart(TARGET)

    x, y, size = chart.ccd_box()

    assert chart.pixel_scale == pytest.approx(1.8), 'the pixel scale should come from the WCS'
    assert finding_chart.CCD_FIELD.to_value(u.arcmin) == pytest.approx(5.68, abs=0.01), \
        'the CCD field should be 2048 unbinned pixels across'
    assert size == pytest.approx(finding_chart.CCD_FIELD.to_value(u.arcsec) / 1.8), \
        'the box should be the CCD field, in chart pixels'
    assert (x, y) == chart.pixel(TARGET), 'the box should be centered on the target'


def test_no_image_is_an_error(monkeypatch):
    monkeypatch.setattr(finding_chart.SkyView, 'get_images', lambda **kwargs: [])

    with pytest.raises(ValueError, match='SkyView returned no DSS image'):
        finding_chart.fetch_finding_chart(TARGET)


def test_labels(skyview):
    named = finding_chart.fetch_finding_chart(TARGET, name='Pointing22')
    unnamed = finding_chart.fetch_finding_chart(TARGET)

    assert named.label == 'Finding chart: Pointing22', 'a named chart should be labeled by name'
    assert unnamed.label == 'Finding chart: 22:29:10.1 +26:45:48', \
        'an unnamed chart should be labeled by its coordinates'


def test_offset_to_target(skyview):
    chart = finding_chart.fetch_finding_chart(TARGET)
    x0, y0 = chart.pixel(TARGET)

    assert chart.offset_to_target(x0, y0) == (pytest.approx(0., abs=1e-6),
                                              pytest.approx(0., abs=1e-6)), \
        'with the exposure centered on the target, no offset should be needed'
    # 50 pixels (90 arcsec) left of the target is East of it: the telescope
    # must move West; 30 pixels (54 arcsec) below is South: it must move North.
    east, north = chart.offset_to_target(x0 - 50, y0 + 30)
    assert east == pytest.approx(-90., abs=0.5), \
        'a pointing East of the target should need an offset West'
    assert north == pytest.approx(54., abs=0.5), \
        'a pointing South of the target should need an offset North'
    target = chart.sky(x0 - 50, y0 + 30).spherical_offsets_by(east * u.arcsec, north * u.arcsec)
    assert target.separation(TARGET) < 0.01 * u.arcsec, \
        'applying the offset should land exactly on the target'


def test_positions_are_icrs_like_the_targets(skyview):
    chart = finding_chart.fetch_finding_chart(TARGET)

    assert chart.wcs.wcs.radesys == 'FK5', "setup: the image's coordinates should be FK5, as SkyView's"
    assert chart.sky(10., 20.).frame.name == 'icrs', \
        'positions on the chart should be in the targets\' ICRS frame'
    chart.offset_to_target(10., 20.)  # FK5 against ICRS raised ValueError
