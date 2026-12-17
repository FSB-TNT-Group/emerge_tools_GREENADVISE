"""Battery size sweep: worker thread and progress window (the logic is in core/sweep.py)."""
import time

from PyQt5.QtCore import QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout

from greenadvise.core import sweep


def settings_from(metadata):
    return sweep.SweepSettings(**metadata["Battery Sweep"])


class SweepRunner(QThread):
    progress = pyqtSignal(int, int, object)
    finished = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, selected_inputs, metadata):
        super().__init__()
        self.selected_inputs, self.metadata = selected_inputs, metadata
        self._stop_requested = False

    def request_stop(self):
        self._stop_requested = True

    def run(self):
        try:
            points = sweep.run_sweep(self.selected_inputs, self.metadata, settings_from(self.metadata),
                                     on_progress=self.progress.emit, should_stop=lambda: self._stop_requested)
            self.finished.emit(points)
        except Exception as e:
            self.failed.emit(str(e))


def _mmss(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


class SweepPopup(QDialog):
    """Progress of the sweep: run k of n, elapsed and time left, Stop (keeps the sizes solved so far)."""

    def __init__(self, parent, selected_inputs, metadata):
        super().__init__(parent)
        self.selected_inputs, self.metadata = selected_inputs, metadata
        self.settings = settings_from(metadata)
        self.runs = sweep.grid(self.settings)
        self.setWindowTitle("Battery size sweep")
        self.setModal(True)
        self.setFixedSize(380, 150)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(8)
        self.status_label = QLabel(self._run_text(0))
        self.status_label.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.status_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, len(self.runs))
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(10)
        layout.addWidget(self.progress_bar)
        self.time_label = QLabel("Elapsed 0:00")
        self.time_label.setStyleSheet("color: #52606D;")
        layout.addWidget(self.time_label)
        layout.addStretch()
        row = QHBoxLayout()
        row.addStretch()
        self.stop_button = QPushButton("Stop")
        self.stop_button.setFixedWidth(90)
        self.stop_button.clicked.connect(self.stop)
        row.addWidget(self.stop_button)
        layout.addLayout(row)

        self._start, self._done = time.monotonic(), 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)

        self.runner = SweepRunner(selected_inputs, metadata)
        self.runner.progress.connect(self.on_progress)
        self.runner.finished.connect(self.on_finished)
        self.runner.failed.connect(self.on_failed)
        self.runner.start()

    def _tick(self):
        elapsed = time.monotonic() - self._start
        text = f"Elapsed {_mmss(elapsed)}"
        if self._done:
            left = elapsed / self._done * (len(self.runs) - self._done)
            text += f" · about {max(1, round(left / 60))} min left"
        self.time_label.setText(text)

    def on_progress(self, k, n, point):
        self._done = k
        self.progress_bar.setValue(k)
        if k < n:
            self.status_label.setText(self._run_text(k))

    def _run_text(self, k):
        E, P = self.runs[k]
        what = f"{E} kWh · {P:g} kW" if E else "no battery"
        return f"Run {k + 1} of {len(self.runs)} · {what}"

    def stop(self):
        self.runner.request_stop()
        self.status_label.setText("Stopping after the current run…")
        self.stop_button.setDisabled(True)

    def on_finished(self, points):
        self._timer.stop()
        self.accept()
        if not points:
            QMessageBox.information(self.parent(), "Battery size sweep", "The sweep was stopped before any run was solved.")
            return
        from greenadvise.ui.sweep_results import SweepResultsDialog
        dlg = SweepResultsDialog(self.parent(), points, self.selected_inputs, self.metadata)
        parent = self.parent()
        parent.sweep_windows = getattr(parent, "sweep_windows", []) + [dlg]      # keep it alive (non-modal)
        dlg.show()

    def on_failed(self, message):
        self._timer.stop()
        self.reject()
        QMessageBox.critical(self.parent(), "Battery size sweep failed", message)
