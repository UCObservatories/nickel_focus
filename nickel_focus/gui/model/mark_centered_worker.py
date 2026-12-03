"""
The :class:`PySide6.QtCore.QThread` engine that drives a
:meth:`~nickel_focus.slew.NickelTelescopePointing.mark_centered` call off the
GUI thread.

See :mod:`~nickel_focus.gui.model.slew_worker`: marking the target centered
waits for the telescope to report being on target (about 5 s), which would
freeze the interface if run on the GUI's event-loop thread.
"""
from nickel_focus.gui.qt import QtCore


class MarkCenteredWorker(QtCore.QThread):
    """
    Drive one :meth:`~nickel_focus.slew.NickelTelescopePointing.mark_centered`
    call on a background thread.  Like
    :class:`~nickel_focus.gui.model.slew_worker.SlewWorker`, a new one is
    created for each mark.

    Parameters
    ----------
    telescope : :class:`~nickel_focus.slew.NickelTelescopePointing`
        The telescope to mark.

    Attributes
    ----------
    markFinished : :class:`PySide6.QtCore.Signal`
        Emitted once the target has been marked centered.
    markFailed : :class:`PySide6.QtCore.Signal`
        Emitted once, with ``(message, exc)``, if
        :meth:`~nickel_focus.slew.NickelTelescopePointing.mark_centered`
        raises; ``message`` is human-readable and ``exc`` is the raised
        :obj:`Exception`, so its traceback can be logged.
    """
    markFinished = QtCore.Signal()
    markFailed = QtCore.Signal(str, object)

    def __init__(self, telescope, parent=None):
        super().__init__(parent)
        self.telescope = telescope

    def run(self):
        """
        :class:`PySide6.QtCore.QThread`'s entry point: runs
        ``telescope.mark_centered()`` on the background thread, reporting
        every failure through ``markFailed``.
        """
        try:
            self.telescope.mark_centered()
        except Exception as e:
            self.markFailed.emit(f'Could not mark the target centered: {e}', e)
            return
        self.markFinished.emit()
