"""
GREENADVISE visual theme — the single place for colours, fonts and widget styles.

Widgets pick up these styles through roles instead of their own setStyleSheet():
    widget.setProperty("role", "card")          # white card with a light border
    button.setProperty("variant", "primary")    # green call-to-action button
See APP_QSS below for every role / variant that exists.
"""
from PyQt5.QtGui import QColor, QFont, QPalette
from PyQt5.QtWidgets import QStyleFactory

# ── Colour tokens ────────────────────────────────────────────────────────────
PRIMARY        = "#1A7F3C"   # GREENADVISE green (brand, call to action)
PRIMARY_HOVER  = "#156A32"
PRIMARY_SOFT   = "#E8F4EC"   # hover / selection tint
TEXT           = "#1F2933"
TEXT_2         = "#52606D"   # secondary text, panel titles
MUTED          = "#8A96A3"   # placeholders, hints
BORDER         = "#DDE3E8"
BORDER_STRONG  = "#C3CBD3"   # input fields, secondary buttons
SURFACE        = "#FFFFFF"   # cards, panels
SURFACE_2      = "#F7F9FA"   # headers inside cards, toolbar groups
APP_BG         = "#EEF1F4"   # window background behind the cards
WARNING        = "#B54708"
DANGER         = "#C62828"

# One colour per energy flow / component, shared by icons (and later charts)
ENERGY = {
    "pv":          "#E0A100",
    "wind":        "#2F80C3",
    "heat":        "#E4572E",
    "storage":     "#7E57C2",
    "electricity": "#1F3A5F",
    "price":       "#2E7D32",
    "co2":         "#5C6B7A",
    "grid":        "#7B8794",
}

FONT_FAMILY = "Segoe UI"
FONT_SIZE_PX = 12   # pixels, like the font sizes used throughout the existing screens


APP_QSS = f"""
/* ── Base ─────────────────────────────────────────────────────────────── */
/* (font family comes from app.setFont in apply_theme, so explicit setFont() calls still win) */
QWidget {{ color: {TEXT}; }}
/* Windows re-applies point-size fonts to these classes at runtime; pin them to the theme size */
QAbstractItemView, QMenu, QMessageBox QLabel {{ font-size: {FONT_SIZE_PX}px; }}
QMainWindow, QWidget#AppBackground {{ background: {APP_BG}; }}
QToolTip {{ background: {TEXT}; color: #FFFFFF; border: none; padding: 5px 8px; }}

/* ── Buttons ──────────────────────────────────────────────────────────── */
QPushButton {{
    background: {SURFACE}; color: {TEXT};
    border: 1px solid {BORDER_STRONG}; border-radius: 6px;
    padding: 5px 14px; font-weight: 600;
}}
QPushButton:hover    {{ background: {SURFACE_2}; border-color: #A9B4BF; }}
QPushButton:pressed  {{ background: {BORDER}; }}
QPushButton:disabled {{ color: {MUTED}; background: {SURFACE_2}; border-color: {BORDER}; }}
QPushButton:checked  {{ background: {PRIMARY_SOFT}; color: {PRIMARY}; border-color: {PRIMARY}; }}

QPushButton[variant="primary"] {{
    background: {PRIMARY}; color: #FFFFFF; border: 1px solid {PRIMARY};
}}
QPushButton[variant="primary"]:hover {{ background: {PRIMARY_HOVER}; border-color: {PRIMARY_HOVER}; }}

/* the main call to action (Start optimization) */
QPushButton[variant="cta"] {{
    background: {PRIMARY}; color: #FFFFFF; border: 1px solid {PRIMARY};
    border-radius: 6px; padding: 0 18px; font-size: 13px; font-weight: 700;
}}
QPushButton[variant="cta"]:hover {{ background: {PRIMARY_HOVER}; border-color: {PRIMARY_HOVER}; }}

QPushButton[variant="ghost"] {{
    background: transparent; border: 1px solid transparent; color: {TEXT_2};
    padding: 3px 8px; font-weight: 600;
}}
QPushButton[variant="ghost"]:hover {{ background: {PRIMARY_SOFT}; color: {PRIMARY}; }}

/* ── Inputs ───────────────────────────────────────────────────────────── */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 5px;
    padding: 4px 8px; selection-background-color: {PRIMARY};
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {PRIMARY}; }}
QLineEdit:disabled, QComboBox:disabled {{ background: {SURFACE_2}; color: {TEXT_2}; }}
QLineEdit[invalid="true"] {{ border: 1px solid {DANGER}; background: #FDECEC; }}

/* ── Input dialogs (UI Phase 3): the form area and the selection lists ─── */
QFrame[role="formCard"] {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
QFrame[role="formCard"] QLabel {{ color: {TEXT_2}; background: transparent; border: none; font-weight: 600; }}
QFrame[role="formCard"] QCheckBox {{ background: transparent; font-weight: 600; }}
QListWidget[role="formList"] {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 6px; padding: 4px; outline: none;
}}
QListWidget[role="formList"]::item {{ padding: 6px 8px; border-radius: 5px; }}
QListWidget[role="formList"]::item:hover {{ background: {SURFACE_2}; }}
QListWidget[role="formList"]::item:selected {{ background: {PRIMARY_SOFT}; color: {TEXT}; }}

/* ── Cards & panels ───────────────────────────────────────────────────── */
QWidget[role="card"] {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
}}
QWidget[role="panelHeader"] {{
    background: {SURFACE}; border: none; border-bottom: 1px solid {BORDER};
    border-top-left-radius: 8px; border-top-right-radius: 8px;
}}
QLabel[role="panelTitle"] {{
    color: {TEXT_2}; background: transparent; border: none;
    font-size: 11px; font-weight: 700; letter-spacing: 0.8px;
}}
QWidget[role="panelBody"] {{ background: {SURFACE}; border: none; }}
/* sub-panels inside the results card, separated by thin dividers */
QWidget[role="subPanel"]         {{ background: {SURFACE}; border: none; }}
QWidget[role="subPanelRight"]    {{ background: {SURFACE}; border: none; border-right: 1px solid {BORDER}; }}
QWidget[role="subPanelRightTop"] {{ background: {SURFACE}; border: none; border-right: 1px solid {BORDER};
                                    border-top: 1px solid {BORDER}; }}
QWidget[role="subHeader"] {{ background: {SURFACE_2}; border: none; border-bottom: 1px solid {BORDER}; }}
QLabel[role="placeholder"] {{
    color: {MUTED}; background: transparent; border: none;
    font-size: 12px; padding: 14px;
}}
QLabel[role="hint"] {{ color: {MUTED}; background: transparent; border: none; font-size: 11px; }}

/* ── Result tables (financial / CO₂ panels) and headline cards ────────── */
QWidget[role="resultGroupRow"] {{ background: transparent; border: none; border-bottom: 1px solid {BORDER}; }}
QLabel[role="resultGroup"] {{
    color: {TEXT_2}; background: transparent; border: none;
    font-size: 10px; font-weight: 700; letter-spacing: 0.8px;
}}
QLabel[role="resultLegend"] {{ color: {MUTED}; background: transparent; border: none; font-size: 10px; }}
QLabel[role="resultLabel"], QLabel[role="resultValue"] {{ color: {TEXT}; background: transparent; border: none; }}
QLabel[role="resultValue"], QLabel[role="resultTotalValue"], QLabel[role="resultMutedValue"] {{
    font-family: "Segoe UI"; padding-left: 8px;
}}
QLabel[role="resultTotal"], QLabel[role="resultTotalValue"] {{
    color: {TEXT}; background: transparent; border: none; border-top: 1px solid {BORDER_STRONG};
    font-weight: 700; padding-top: 3px;
}}
QLabel[role="resultMuted"], QLabel[role="resultMutedValue"] {{ color: {TEXT_2}; background: transparent; border: none; }}
QLabel[role="resultWarning"] {{
    color: {WARNING}; background: #FFF7ED; border: none; border-left: 3px solid {WARNING};
    padding: 4px 8px; margin: 2px 0;
}}
QFrame[role="kpiCard"] {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px; }}
QLabel[role="kpiTitle"] {{ color: {TEXT_2}; background: transparent; border: none; font-size: 11px; font-weight: 600; }}
QLabel[role="kpiValue"] {{ color: {TEXT}; background: transparent; border: none; font-size: 18px; font-weight: 700; }}
QLabel[role="kpiNote"]  {{ color: {TEXT_2}; background: transparent; border: none; font-size: 11px; }}

/* ── Tabs (result panels) ─────────────────────────────────────────────── */
QTabWidget::pane {{ border: none; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_2};
    border: none; border-bottom: 2px solid transparent;
    padding: 6px 12px; margin-right: 2px; font-weight: 600; min-width: 90px;
}}
QTabBar::tab:selected {{ color: {PRIMARY}; border-bottom: 2px solid {PRIMARY}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; background: {SURFACE_2}; }}

/* ── Lists ────────────────────────────────────────────────────────────── */
QListWidget, QTreeWidget {{ background: {SURFACE}; border: none; outline: none; }}
QListWidget::item {{ padding: 5px 10px; margin: 1px 4px; border-radius: 5px; }}
QListWidget::item:hover {{ background: {SURFACE_2}; }}
QListWidget::item:selected {{ background: {PRIMARY_SOFT}; color: {TEXT}; }}

/* ── Scrollbars & splitters ───────────────────────────────────────────── */
QScrollBar:vertical   {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle    {{ background: #C9D1D9; border-radius: 3px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: #A9B4BF; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: {APP_BG}; }}

/* ── Toolbar ──────────────────────────────────────────────────────────── */
QToolBar#MainToolbar {{
    background: {SURFACE}; border: none; border-bottom: 1px solid {BORDER};
    padding: 0; spacing: 0;
}}
QWidget[role="navGroup"] {{ background: transparent; }}
QLabel[role="navGroupTitle"] {{
    color: {MUTED}; background: transparent; border: none;
    font-size: 10px; font-weight: 700; letter-spacing: 0.8px;
}}
QWidget[role="navSeparator"] {{ background: {BORDER}; }}

/* ── Drop-down menus under the toolbar ────────────────────────────────── */
QFrame#DropMenu {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
}}
QFrame#DropMenu QPushButton {{
    background: transparent; color: {TEXT}; border: none; border-radius: 6px;
    padding: 8px 12px; margin: 1px 6px; text-align: left; font-weight: 600;
}}
QFrame#DropMenu QPushButton:hover {{ background: {PRIMARY_SOFT}; color: {PRIMARY}; }}
QFrame#DropMenu QLabel {{
    color: {MUTED}; background: transparent; border: none;
    font-size: 10px; font-weight: 700; letter-spacing: 0.8px;
    padding: 8px 18px 2px 18px;
}}
"""


# Style for the drop-down menus that open under the toolbar buttons
# (set directly on each popup QFrame: section titles are QLabels, entries are QPushButtons)
MENU_QSS = f"""
QFrame {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; }}
QPushButton {{
    background: transparent; color: {TEXT}; border: none; border-radius: 6px;
    padding: 8px 12px; margin: 1px 6px; text-align: left; font-weight: 600;
}}
QPushButton:hover {{ background: {PRIMARY_SOFT}; color: {PRIMARY}; }}
QLabel {{
    color: {MUTED}; background: transparent; border: none;
    font-size: 10px; font-weight: 700; letter-spacing: 0.8px;
    padding: 8px 12px 2px 18px;
}}
"""


def apply_theme(app):
    """Apply the GREENADVISE look to the whole application (call once at start-up)."""
    if app.property("greenadvise_theme"):
        return
    app.setProperty("greenadvise_theme", True)
    app.setStyle(QStyleFactory.create("Fusion"))
    font = QFont(FONT_FAMILY)
    font.setPixelSize(FONT_SIZE_PX)
    app.setFont(font)
    # Windows assigns its own point-size fonts to these widget classes; override them too
    for cls in ("QAbstractItemView", "QMenu", "QMessageBox", "QHeaderView", "QTipLabel"):
        app.setFont(font, cls)

    pal = QPalette()
    # dialogs and group boxes stay white; only the main window gets APP_BG (via APP_QSS)
    pal.setColor(QPalette.Window, QColor(SURFACE))
    pal.setColor(QPalette.WindowText, QColor(TEXT))
    pal.setColor(QPalette.Base, QColor(SURFACE))
    pal.setColor(QPalette.AlternateBase, QColor(SURFACE_2))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor(SURFACE))
    pal.setColor(QPalette.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.Highlight, QColor(PRIMARY))
    pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ToolTipBase, QColor(TEXT))
    pal.setColor(QPalette.ToolTipText, QColor("#FFFFFF"))
    pal.setColor(QPalette.Link, QColor(PRIMARY))
    app.setPalette(pal)
    app.setStyleSheet(APP_QSS + _checkbox_qss())


def _checkbox_qss():
    """Check boxes: a white box, green with a white tick when checked (the tick is a small SVG file, because a style
    sheet can only draw an image from a file). Dialogs with their own indicator style keep it."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "greenadvise_check.svg")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" '
                    'stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5 10 17 19 7"/>'
                    '</svg>')
        image = f'image: url("{path.replace(os.sep, "/")}");'
    except OSError:
        image = ""
    return f"""
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border: 1px solid {BORDER_STRONG}; border-radius: 3px; background: {SURFACE};
}}
QCheckBox::indicator:hover {{ border-color: {PRIMARY}; }}
QCheckBox::indicator:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; {image} }}
QCheckBox::indicator:disabled {{ background: {SURFACE_2}; border-color: {BORDER}; }}
"""


def set_role(widget, role):
    """Give a widget a theme role (see APP_QSS) and make sure it paints its background."""
    from PyQt5.QtCore import Qt
    widget.setProperty("role", role)
    widget.setAttribute(Qt.WA_StyledBackground, True)
    return widget


def set_variant(button, variant):
    button.setProperty("variant", variant)
    return button
