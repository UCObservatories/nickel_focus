"""
Finding charts: a survey image of the sky around a target, to identify the
target in an exposure when the pointing is off.

The image comes from NASA Goddard's SkyView service (through
:class:`astroquery.skyview.SkyView`), so retrieving one needs an internet
connection.
"""
from dataclasses import dataclass

from astropy import units as u
from astropy.coordinates import SkyCoord
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales
from astroquery.skyview import SkyView
import numpy as np

from nickel_focus.focus import ARCSEC_PER_UNBINNED_PIXEL

FINDING_CHART_SIZE = 18 * u.arcmin
"""The width and height of a finding chart."""

FINDING_CHART_PIXELS = 600
"""
The number of pixels across a finding chart: 1.8 arcsec each, about the
Digital Sky Survey's own resolution (SkyView's default is 300).
"""

FINDING_CHART_SURVEY = 'DSS'
"""The SkyView survey a finding chart is taken from: the Digital Sky Survey."""

CCD_PIXELS = 2048
"""The number of (unbinned) pixels across the Nickel CCD's imaging area."""

CCD_FIELD = CCD_PIXELS * ARCSEC_PER_UNBINNED_PIXEL * u.arcsec
"""The width of the Nickel CCD's field of view (about 5.7 arcmin)."""


@dataclass(frozen=True)
class FindingChart:
    """
    A survey image around a target, oriented as exposures are displayed:
    North up and East to the left, with row 0 (North) at the top.

    Attributes
    ----------
    target : :class:`~astropy.coordinates.SkyCoord`
        The position the chart is centered on.
    name : :obj:`str` or None
        The target's name, if known.
    data : :class:`numpy.ndarray`
        The image, rows ordered North to South (the reverse of the survey's
        FITS image, whose first row is the southernmost).
    wcs : :class:`~astropy.wcs.WCS`
        The survey image's world coordinate system, for its own (South to
        North) row order; see :meth:`sky` and :meth:`pixel`.
    survey : :obj:`str`
        The survey the image came from.
    """
    target: SkyCoord
    name: str | None
    data: np.ndarray
    wcs: WCS
    survey: str

    @property
    def label(self):
        """
        The chart's name for display, e.g. ``'Finding chart: Pointing00'``, or
        with the target's coordinates if it has no name.
        """
        if self.name:
            return f'Finding chart: {self.name}'
        return f'Finding chart: {sky_text(self.target)}'

    def sky(self, x, y):
        """
        The sky position at pixel ``(x, y)`` of :attr:`data` (0-based, row 0
        North), in the ICRS frame.  (SkyView's images are in FK5, J2000;
        returning ICRS, as the targets are, lets positions be compared with
        them, e.g. by :meth:`offset_to_target`.)

        Returns
        -------
        :class:`~astropy.coordinates.SkyCoord`
        """
        return _plain_icrs(self.wcs.pixel_to_world(x, self.data.shape[0] - 1 - y))

    def pixel(self, coord):
        """
        The ``(x, y)`` pixel of :attr:`data` (0-based, row 0 North) at sky
        position ``coord``.
        """
        x, y = self.wcs.world_to_pixel(coord)
        return float(x), float(self.data.shape[0] - 1 - y)

    def offset_to_target(self, x, y):
        """
        The telescope offset, in arcseconds on the sky, that would move a
        pointing at the sky position at pixel ``(x, y)`` to the target, the
        chart's center: if the center of an exposure falls at ``(x, y)`` on
        the chart, this offset brings the target to the center of the CCD.

        Returns
        -------
        :obj:`tuple`
            ``(east, north)``: positive points the telescope further East
            and North (as for :class:`~nickel_focus.pointing.PointingOffset`).
        """
        east, north = self.sky(x, y).spherical_offsets_to(_plain_icrs(self.target))
        return float(east.to_value(u.arcsec)), float(north.to_value(u.arcsec))

    @property
    def pixel_scale(self):
        """The chart's pixel size, in arcseconds (the mean of its two axes)."""
        return float(np.mean(proj_plane_pixel_scales(self.wcs)) * 3600)

    def ccd_box(self):
        """
        The Nickel CCD's field of view centered on the target, in chart
        pixels: ``(x, y, size)``, the box's center and its width (and
        height).
        """
        x, y = self.pixel(self.target)
        return x, y, CCD_FIELD.to_value(u.arcsec) / self.pixel_scale


def _plain_icrs(coord):
    """
    ``coord`` in the ICRS frame, with no other frame attributes: a position
    converted from FK5 otherwise keeps FK5's equinox, which makes astropy
    treat it as a different frame (e.g. in ``spherical_offsets_to``).
    """
    return SkyCoord(coord.icrs.frame)


def sky_text(coord):
    """
    A sky position for display, as sexagesimal RA and Dec, e.g.
    ``'05:30:00.0 +20:15:00'``.
    """
    icrs = coord.icrs
    ra = icrs.ra.to_string(unit=u.hourangle, sep=':', precision=1, pad=True)
    dec = icrs.dec.to_string(unit=u.deg, sep=':', precision=0, pad=True, alwayssign=True)
    return f'{ra} {dec}'


def fetch_finding_chart(target, name=None, survey=FINDING_CHART_SURVEY,
                        size=FINDING_CHART_SIZE, pixels=FINDING_CHART_PIXELS):
    """
    Retrieve a finding chart from SkyView (this blocks, typically for a few
    seconds, and needs an internet connection).

    Parameters
    ----------
    target : :class:`~astropy.coordinates.SkyCoord`
        The position to center the chart on.
    name : :obj:`str`, optional
        The target's name, for display.
    survey : :obj:`str`, optional
        The SkyView survey.
    size : :class:`~astropy.units.Quantity`, optional
        The chart's width and height.
    pixels : :obj:`int`, optional
        The number of pixels across the chart.

    Returns
    -------
    :class:`FindingChart`

    Raises
    ------
    ValueError
        Raised if SkyView returns no image.
    Exception
        Whatever :meth:`astroquery.skyview.SkyView.get_images` raises, e.g. if
        SkyView can't be reached.
    """
    images = SkyView.get_images(
        position=target.icrs, coordinates='icrs', survey=survey, width=size, height=size,
        pixels=str(pixels), show_progress=False
    )
    if not images:
        raise ValueError(f'SkyView returned no {survey} image for {sky_text(target)}')
    hdu = images[0][0]
    return FindingChart(
        target=target, name=name, data=np.asarray(hdu.data, dtype=float)[::-1],
        wcs=WCS(hdu.header), survey=survey
    )
