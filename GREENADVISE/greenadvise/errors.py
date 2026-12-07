"""Error handling and logging for the whole app (R0 safety net).

- `setup_logging()`  : one log file per session in %APPDATA%\\GREENADVISE\\logs (the last 10 are kept), so the
                       evidence of a crash survives a restart. Under pythonw (no console) print() output and
                       tracebacks go there too.
- `install_excepthook()` : an exception that escapes a Qt slot no longer closes the app (PyQt5 >= 5.5 calls qFatal
                       when sys.excepthook is the default). The traceback is logged and the user sees a message box.
- `ShownError`       : raised by the `_notify()` helpers after they have shown their message box; the hook logs it
                       but does not show a second box.
- `already_shown()`  : used by the `_notify()` helpers so that an error which was already shown is not shown again
                       when an outer `except Exception` wraps it (that gave two boxes per error, APP-02).
"""
import datetime
import glob
import logging
import os
import sys
import threading

log = logging.getLogger("greenadvise")

_KEEP_LOGS = 10
_log_file = None
_reporter = None


class ShownError(ValueError):
    """An input/data error the user has already seen in a message box (subclass of ValueError, so existing
    `except ValueError` blocks keep working)."""


def already_shown():
    """True while an already-shown error is being handled (call it inside an `except` block)."""
    return isinstance(sys.exc_info()[1], ShownError)


def in_gui_thread():
    """True in the Qt GUI thread (message boxes may only be opened there)."""
    try:
        from PyQt5.QtCore import QThread
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        return app is None or QThread.currentThread() == app.thread()
    except Exception:
        return True


def log_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "GREENADVISE", "logs")


def log_path():
    return _log_file


def setup_logging():
    """Create this session's log file and route logging (and, without a console, stdout/stderr) to it."""
    global _log_file
    if _log_file:
        return _log_file
    try:
        folder = log_dir()
        os.makedirs(folder, exist_ok=True)
        old = sorted(glob.glob(os.path.join(folder, "greenadvise_*.log")))
        for f in old[: max(0, len(old) - (_KEEP_LOGS - 1))]:
            try:
                os.remove(f)
            except OSError:
                pass
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        _log_file = os.path.join(folder, f"greenadvise_{stamp}.log")
        stream = open(_log_file, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return None

    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    # No console (pythonw): the portable bundle's sitecustomize.py sends stdout/stderr to one file that is
    # overwritten at every start. Send them to this session's log instead, so print() output is kept.
    def _no_console(s):
        return s is None or os.path.basename(getattr(s, "name", "") or "") == "greenadvise_log.txt"
    if _no_console(sys.stdout):
        sys.stdout = stream
    if _no_console(sys.stderr):
        sys.stderr = stream
    log.info("GREENADVISE session start (Python %s)", sys.version.split()[0])
    return _log_file


def _message_for(exc_type, exc, where=""):
    text = f"{exc_type.__name__}: {exc}" if str(exc) else exc_type.__name__
    lines = ["Something went wrong" + (f" while {where}" if where else "") + ".", "", text, "",
             "Your inputs are still there; you can correct them and try again."]
    if _log_file:
        lines += ["", f"Details are in the log file:\n{_log_file}"]
    return "\n".join(lines)


def show_error(parent, title, exc, where=""):
    """Log an exception with its traceback and show it in a message box (GUI thread only)."""
    log.error("%s%s", title, f" ({where})" if where else "",
              exc_info=(type(exc), exc, exc.__traceback__))
    if isinstance(exc, ShownError):
        return
    from PyQt5.QtWidgets import QMessageBox
    QMessageBox.critical(parent, title, _message_for(type(exc), exc, where))


def _make_reporter():
    """A QObject living in the GUI thread: exceptions from worker threads are passed to it by a queued signal,
    because a message box may only be opened from the GUI thread."""
    from PyQt5.QtCore import QObject, pyqtSignal

    class _Reporter(QObject):
        report = pyqtSignal(str, str)

        def __init__(self):
            super().__init__()
            self.report.connect(self._show)

        def _show(self, title, text):
            from PyQt5.QtWidgets import QApplication, QMessageBox
            QMessageBox.critical(QApplication.activeWindow(), title, text)

    return _Reporter()


def _hook(exc_type, exc, tb):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    log.error("Unhandled exception", exc_info=(exc_type, exc, tb))   # without a log file: printed to stderr
    if issubclass(exc_type, ShownError) or _reporter is None:
        return
    try:
        _reporter.report.emit("Unexpected error", _message_for(exc_type, exc))
    except Exception:                                       # never let the hook itself raise
        pass


def install_excepthook():
    """Call once, after the QApplication exists."""
    global _reporter
    _reporter = _make_reporter()
    sys.excepthook = _hook
    threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback)
