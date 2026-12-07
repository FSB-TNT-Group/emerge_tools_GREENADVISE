"""Where the application's data files are: the folder of main_app.py (images, map.html, Co2, ENTOSE-price_data,
app_bin, caches), or the PyInstaller bundle (sys._MEIPASS)."""
from pathlib import Path
import sys

APP_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))


def resource_path(rel_path: str) -> str:
    """Absolute path of a data file given relative to the application folder (source run or PyInstaller build)."""
    return str((APP_ROOT / rel_path).resolve())
