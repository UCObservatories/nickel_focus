"""
The :class:`PySide6.QtCore.QThread` engine that retrieves a finding chart
(:func:`~nickel_focus.finding_chart.fetch_finding_chart`) off the GUI thread.

The chart is downloaded from SkyView, which takes a few seconds (or longer,
or fails, without a good connection), so it would freeze the interface if
run on the GUI's event-loop thread.
"""
from nickel_focus.finding_chart import fetch_finding_chart
from nickel_focus.gui.qt import QtCore


class FindingChartWorker(QtCore.QThread):
    """
    Retrieve one finding chart on a background thread.  Like
    :class:`~nickel_focus.gui.model.slew_worker.SlewWorker`, a new one is
    created for each chart.

    Parameters
    ----------
    target : :class:`~astropy.coordinates.SkyCoord`
        The position to center the chart on.
    name : :obj:`str`, optional
        The target's name, for display.

    Attributes
    ----------
    chartFinished : :class:`PySide6.QtCore.Signal`
        Emitted once, with the :class:`~nickel_focus.finding_chart.FindingChart`,
        when it has been retrieved.
    chartFailed : :class:`PySide6.QtCore.Signal`
        Emitted once, with ``(message, exc)``, if it can't be retrieved;
        ``message`` is human-readable and ``exc`` is the raised
        :obj:`Exception`, so its traceback can be logged.
    """
    chartFinished = QtCore.Signal(object)
    chartFailed = QtCore.Signal(str, object)

    def __init__(self, target, name=None, parent=None):
        super().__init__(parent)
        self.target = target
        self.name = name

    def run(self):
        """
        :class:`PySide6.QtCore.QThread`'s entry point: retrieves the chart on
        the background thread, reporting every failure through
        ``chartFailed``.
        """
        try:
            chart = fetch_finding_chart(self.target, name=self.name)
        except Exception as e:
            self.chartFailed.emit(f'Could not get the finding chart: {e}', e)
            return
        self.chartFinished.emit(chart)
