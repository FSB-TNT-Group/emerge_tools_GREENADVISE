import os
# QtWebEngine (the map) sometimes hangs at start-up with GPU rendering; software rendering avoids it (APP-25).
# Must be set before Qt starts. A value set by the user in the environment wins.
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from greenadvise import errors as errors
errors.setup_logging()          # one log per session in %APPDATA%\GREENADVISE\logs, kept after a restart (APP-13)

from PyQt5.QtCore import Qt, QCoreApplication, QTimer, QPoint, QSize, QLocale
QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)

import sys
from PyQt5.QtGui import QPixmap, QFont, QIcon
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel,
    QVBoxLayout, QHBoxLayout, QToolBar, QAction, QMessageBox, QPushButton, QFileDialog,
    QGridLayout, QSizePolicy, QSpacerItem, QWidgetAction, QSplitter,
    QDialog, QLineEdit, QDialogButtonBox, QFrame
)

from greenadvise.services.config import get_ninja_api_key, save_ninja_api_key


class ApiKeyDialog(QDialog):
    def __init__(self, current_key: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Renewables.ninja API Key")
        self.setFixedWidth(460)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setStyleSheet("QDialog { background-color: #ffffff; } QWidget { background-color: #ffffff; color: #101828; }")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 26, 30, 22)
        lay.setSpacing(12)

        title = QLabel("Renewables.ninja API Key")
        title.setFont(QFont("Segoe UI", 13, QFont.Bold))
        lay.addWidget(title)

        desc = QLabel(
            "GREENADVISE uses the Renewables.ninja API to fetch solar and wind "
            "generation data for your location.<br><br>"
            "Register for a free key at: <b>www.renewables.ninja</b>"
        )
        desc.setTextFormat(Qt.RichText)  # the \n line breaks made Qt show the <b> tags as text
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #555; font-size: 12px;")
        lay.addWidget(desc)

        self._key_edit = QLineEdit(current_key)
        self._key_edit.setPlaceholderText("Paste your API key here...")
        self._key_edit.setFixedHeight(38)
        self._key_edit.setEchoMode(QLineEdit.Password)
        self._key_edit.setStyleSheet("""
            QLineEdit {
                border: 2px solid #aaa; border-radius: 4px;
                padding: 0 10px; font-size: 13px; background: #f9f9f9;
            }
            QLineEdit:focus { border-color: #333; background: #fff; }
        """)
        lay.addWidget(self._key_edit)

        toggle = QPushButton("Show key")
        toggle.setCheckable(True)
        toggle.setFixedHeight(26)
        toggle.setStyleSheet("""
            QPushButton { background: transparent; color: #333; border: none; font-size: 11px; text-align: left; }
            QPushButton:hover { text-decoration: underline; }
        """)
        toggle.clicked.connect(lambda checked: (
            self._key_edit.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password),
            toggle.setText("Hide key" if checked else "Show key"),
        ))
        lay.addWidget(toggle)

        btn_style = """
            QPushButton {
                background-color: #101828; color: #fff;
                border: none; border-radius: 4px;
                padding: 0 24px; font-size: 13px; font-weight: bold;
            }
            QPushButton:hover { background-color: #333; }
        """
        skip_style = """
            QPushButton {
                background-color: #f0f0f0; color: #555;
                border: 1px solid #ccc; border-radius: 4px;
                padding: 0 18px; font-size: 13px;
            }
            QPushButton:hover { background-color: #e0e0e0; }
        """

        ok_btn = QPushButton("Continue")
        ok_btn.setFixedHeight(36)
        ok_btn.setDefault(True)
        ok_btn.setStyleSheet(btn_style)
        ok_btn.clicked.connect(self._on_ok)

        skip_btn = QPushButton("Skip")
        skip_btn.setFixedHeight(36)
        skip_btn.setStyleSheet(skip_style)
        skip_btn.clicked.connect(self.reject)

        hbtn = QHBoxLayout()
        hbtn.addWidget(skip_btn)
        hbtn.addStretch()
        hbtn.addWidget(ok_btn)
        lay.addLayout(hbtn)

    def _on_ok(self):
        key = self._key_edit.text().strip()
        if key:
            save_ninja_api_key(key)
        self.accept()

    def api_key(self) -> str:
        return self._key_edit.text().strip()



from greenadvise.ui.toolbar_buttons import (
    GenerationPopupHandler, StoragePopupHandler,
    ThermalDemandPopupHandler, ElectricityDemandPopupHandler, PricePopupHandler,
    Co2ExternalitiesPopupHandler, PreviousSystemPopupHandler
)

from greenadvise.ui.run_setup import PrepareData
from greenadvise.ui.input_workspace import WorkspaceManager
from greenadvise.ui.results_workspace import (OptimizationWorkspaceManager,
                                            FinancialWorkspaceManager,
                                            EmissionsWorkspaceManager,
                                            OptimizationTextAnalysisManager)
from greenadvise.ui.export import export_to_excel
from greenadvise.ui.map_widget import MapWidget
from greenadvise.paths import resource_path
from greenadvise import __version__
from greenadvise.ui import theme as theme
from greenadvise.ui import icons as icons

TOOLBAR_H = 64
PANEL_HEADER_H = 36


class _StepBtn(QWidget):
    """A toolbar step: icon above the label, plus a green ✓ badge once the input is configured."""

    _NORMAL = "background: transparent; border-radius: 6px;"
    _HOVER  = f"background: {theme.PRIMARY_SOFT}; border-radius: 6px;"

    def __init__(self, label: str, handler, icon_name: str, color: str, parent=None):
        super().__init__(parent)
        self.handler = handler
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(78)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(self._NORMAL)
        self._base_tip = f"Configure {label.lower()}"
        self.setToolTip(self._base_tip)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 3, 8, 4)
        lay.setSpacing(2)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(icons.pixmap(icon_name, color, 20))
        icon_lbl.setAlignment(Qt.AlignCenter)
        icon_lbl.setStyleSheet("background: transparent; border: none;")

        self._text = QLabel(label)
        self._text.setAlignment(Qt.AlignCenter)
        self._text.setStyleSheet(
            f"color: {theme.TEXT}; font-size: 11px; font-weight: 600;"
            " background: transparent; border: none;"
        )
        lay.addWidget(icon_lbl)
        lay.addWidget(self._text)

        # ✓ badge in the top-right corner, shown when this input is configured
        self._badge = QLabel(self)
        self._badge.setFixedSize(16, 16)
        self._badge.setPixmap(icons.pixmap("check", "#FFFFFF", 12))
        self._badge.setAlignment(Qt.AlignCenter)
        self._badge.setStyleSheet(f"background: {theme.PRIMARY}; border-radius: 8px; border: none;")
        self._badge.hide()

    def set_done(self, done: bool, detail: str = ""):
        self._badge.setVisible(done)
        self.setToolTip(f"Configured: {detail}" if done and detail else self._base_tip)

    def resizeEvent(self, e):
        self._badge.move(self.width() - self._badge.width() - 6, 3)
        super().resizeEvent(e)

    def enterEvent(self, e):
        self.setStyleSheet(self._HOVER)

    def leaveEvent(self, e):
        self.setStyleSheet(self._NORMAL)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.handler()


class _NavGroup(QWidget):
    """A labelled group of toolbar steps; the small title sits above its buttons."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setFixedHeight(TOOLBAR_H)
        theme.set_role(self, "navGroup")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 5, 8, 4)
        outer.setSpacing(1)

        lbl = QLabel(title)
        theme.set_role(lbl, "navGroupTitle")
        lbl.setContentsMargins(4, 0, 0, 0)

        self._btn_row = QWidget()
        self._btn_lay = QHBoxLayout(self._btn_row)
        self._btn_lay.setContentsMargins(0, 0, 0, 0)
        self._btn_lay.setSpacing(2)

        outer.addWidget(lbl)
        outer.addWidget(self._btn_row, 1)

    def add(self, label: str, handler, icon_name: str, color: str) -> _StepBtn:
        btn = _StepBtn(label, handler, icon_name, color, self._btn_row)
        self._btn_lay.addWidget(btn)
        return btn


def _panel_header(title: str, icon_name: str = None):
    """Header strip for a panel card: optional icon + title; returns (widget, layout)."""
    header = QWidget()
    header.setFixedHeight(PANEL_HEADER_H)
    theme.set_role(header, "panelHeader")
    lay = QHBoxLayout(header)
    lay.setContentsMargins(12, 0, 8, 0)
    lay.setSpacing(6)
    if icon_name:
        ic = QLabel()
        ic.setPixmap(icons.pixmap(icon_name, theme.TEXT_2, 16))
        ic.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(ic)
    lbl = QLabel(title.upper())
    theme.set_role(lbl, "panelTitle")
    lay.addWidget(lbl)
    lay.addStretch()
    return header, lay


def _ghost_button(text: str, icon_name: str = None):
    btn = QPushButton(text)
    theme.set_variant(btn, "ghost")
    btn.setCursor(Qt.PointingHandCursor)
    if icon_name:
        btn.setIcon(icons.icon(icon_name, theme.TEXT_2, 16))
    return btn


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        theme.apply_theme(QApplication.instance())
        self.setWindowTitle("GREENADVISE")
        self.setWindowIcon(QIcon(resource_path("images/Greenadvise_logo.png")))
        self.setMinimumSize(600, 400)
        self.optimization_popup = None
        self.runs = []                    # one RunResult per finished optimisation (= one tab in each result panel)

        self._init_toolbar()
        self._show_initial_selection()

        QTimer.singleShot(0, self._prompt_api_key)
        # Pre-warm QtWebEngine (Chromium) so the GPU process and shader cache are ready before the user clicks
        # START; otherwise the first QWebEngineView blocks the UI thread while shaders compile (3-10 s freeze).
        # Ported from the group repository (FSB-TNT-Group/emerge_tools_GREENADVISE, 3 Jun 2026).
        QTimer.singleShot(200, self._prewarm_webengine)

    def _prewarm_webengine(self):
        from PyQt5.QtWebEngineWidgets import QWebEngineView
        from PyQt5.QtCore import QUrl
        # A hidden 1x1 view is enough to start the GPU process and compile shaders.
        # Kept alive as self._warmup_view so it is not garbage-collected prematurely.
        self._warmup_view = QWebEngineView()
        self._warmup_view.setFixedSize(1, 1)
        self._warmup_view.setVisible(False)
        self._warmup_view.load(QUrl("about:blank"))

    def _prompt_api_key(self):
        dlg = ApiKeyDialog(current_key=get_ninja_api_key(), parent=self)
        dlg.adjustSize()
        screen = QApplication.primaryScreen().availableGeometry()
        dlg.move(
            screen.center().x() - dlg.width() // 2,
            screen.center().y() - dlg.height() // 2,
        )
        dlg.exec_()

    def _init_toolbar(self):
        self.toolbar = QToolBar("Main Toolbar")
        self.toolbar.setObjectName("MainToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setFixedHeight(TOOLBAR_H)
        self.addToolBar(self.toolbar)

        def _wa(widget):
            wa = QWidgetAction(self)
            wa.setDefaultWidget(widget)
            self.toolbar.addAction(wa)

        def _sep():
            # thin vertical divider between toolbar groups
            holder = QWidget()
            holder.setFixedSize(13, TOOLBAR_H)
            line = QWidget(holder)
            theme.set_role(line, "navSeparator")
            line.setGeometry(6, 12, 1, TOOLBAR_H - 24)
            return holder

        # \u2500\u2500 Home: the GREENADVISE logo takes you back to the start screen
        home = QPushButton()
        theme.set_variant(home, "ghost")
        home.setFixedSize(56, 52)
        home.setCursor(Qt.PointingHandCursor)
        home.setToolTip("Home \u2014 back to the start screen")
        home.setIcon(QIcon(QPixmap(resource_path("images/Greenadvise_logo.png"))))
        home.setIconSize(QSize(34, 34))
        home.clicked.connect(self._go_home)
        _wa(home)
        _wa(_sep())

        e = theme.ENERGY
        # \u2500\u2500 1 \u00b7 SYSTEM INPUTS group
        inputs = _NavGroup("1 \u00b7 SYSTEM INPUTS")
        self._gen_btn   = inputs.add("Generation",  self._generation,  "sun",     e["pv"])
        self._stor_btn  = inputs.add("Storage",     self._storage,     "battery", e["storage"])
        self._therm_btn = inputs.add("Thermal",     self._thermal,     "thermo",  e["heat"])
        self._elec_btn  = inputs.add("Electricity", self._electricity, "bolt",    e["electricity"])
        self._price_btn = inputs.add("Prices",      self._price,       "euro",    e["price"])
        _wa(inputs)
        _wa(_sep())

        # \u2500\u2500 2 \u00b7 EMISSIONS group
        emis = _NavGroup("2 \u00b7 EMISSIONS")
        self._emis_btn  = emis.add("CO\u2082 and Externalities", self._emissions, "cloud", e["co2"])
        _wa(emis)
        _wa(_sep())

        # \u2500\u2500 3 \u00b7 the old heating (decision 2026-12-05): its fuel cost gives the fuel saving in B
        opt = _NavGroup("3 \u00b7 BEFORE THE INVESTMENT")
        self._prev_btn = opt.add("Previous system", self._previous_system, "history", theme.TEXT_2)
        _wa(opt)
        _wa(_sep())

        # \u2500\u2500 3 \u00b7 Run (final action, green)
        run_holder = QWidget()
        run_holder.setObjectName("RunHolder")
        run_holder.setStyleSheet("#RunHolder { background: transparent; }")
        run_lay = QVBoxLayout(run_holder)
        run_lay.setContentsMargins(6, 10, 6, 10)
        run_btn = QPushButton("  Start optimization")
        theme.set_variant(run_btn, "cta")
        run_btn.setIcon(icons.icon("play", "#FFFFFF", 14))
        run_btn.setMinimumHeight(40)
        run_btn.setCursor(Qt.PointingHandCursor)
        run_btn.setToolTip("Needs prices and at least one demand (electricity or thermal)")
        run_btn.clicked.connect(lambda: self.run_optimization(None, None))
        run_lay.addWidget(run_btn)
        _wa(run_holder)

        # \u2500\u2500 Spacer + logos
        spacer = QWidget()
        spacer.setStyleSheet("background: transparent;")
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        _wa(spacer)

        logo_widget = QWidget()
        logo_widget.setStyleSheet("background: transparent;")
        logo_layout = QHBoxLayout(logo_widget)
        logo_layout.setContentsMargins(0, 0, 12, 0)
        logo_layout.setSpacing(8)

        emerge_label = QLabel()
        emerge_pixmap = QPixmap(resource_path("images/Emerge_logo.png")).scaledToHeight(30, Qt.SmoothTransformation)
        emerge_label.setPixmap(emerge_pixmap)
        logo_layout.addWidget(emerge_label)

        eu_label = QLabel()
        eu_pixmap = QPixmap(resource_path("images/EU_logo.png")).scaledToHeight(30, Qt.SmoothTransformation)
        eu_label.setPixmap(eu_pixmap)
        logo_layout.addWidget(eu_label)

        _wa(logo_widget)

        self.toolbar.hide()

    # Which configured workspace items mark each toolbar step as done
    _STEP_RULES = {
        "_gen_btn":   lambda n: n.startswith(("PV ", "Wind ", "Heat Pump", "Solar Collector")),
        "_stor_btn":  lambda n: n.startswith(("Battery", "Buffer Tank")),
        "_therm_btn": lambda n: ("Heating" in n or "Cooling" in n or n.startswith(("Yearly Thermal", "Monthly Thermal", "Thermal Upload", "Thermal+Electricity"))),
        "_elec_btn":  lambda n: "Electricity" in n and not n.startswith(("Thermal Emission", "Thermal External")),
        "_price_btn": lambda n: "Price" in n or "Tariff" in n,
        "_emis_btn":  lambda n: n.startswith(("Emission Inputs", "External Cost Inputs", "Thermal External Cost")),
        "_prev_btn":  lambda n: n.startswith("Previous Heating System"),
    }

    def _refresh_step_status(self):
        """Show a \u2713 on every toolbar step that has at least one configured input."""
        if not hasattr(self, "workspace_manager"):
            return
        names = []
        for key in self.workspace_manager.get_workspace_data():
            clean = key.lstrip("\u26a0\ufe0f ").strip()
            names.append(clean.partition(": ")[2])
        for attr, rule in self._STEP_RULES.items():
            matched = [n for n in names if rule(n)]
            getattr(self, attr).set_done(bool(matched), ", ".join(matched))

    def _go_home(self):
        """Home (logo) button: going back to the start screen clears all inputs and results, so ask first (APP-17)."""
        has_inputs = hasattr(self, "workspace_manager") and bool(self.workspace_manager.get_workspace_data())
        has_results = hasattr(self, "output_workspace") and self.output_workspace.tabs.count() > 0
        if has_inputs or has_results:
            answer = QMessageBox.question(
                self, "Back to the start screen?",
                "Going back to the start screen clears all configured inputs and optimization results.\n\n"
                "Export any results you want to keep first. Continue?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        self._show_initial_selection()

    def _show_initial_selection(self):
        """Start screen (UI Phase 4): what the tool does, one Start button, the three steps, the API-key state."""
        self.toolbar.hide()
        self.central_widget = QWidget()
        theme.set_role(self.central_widget, "panelBody")  # white start screen
        self.setCentralWidget(self.central_widget)
        self.main_layout = QVBoxLayout(self.central_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        self.main_layout.addStretch(3)

        column = QWidget()
        column.setMaximumWidth(760)
        col = QVBoxLayout(column)
        col.setContentsMargins(24, 0, 24, 0)
        col.setSpacing(0)

        title_label = QLabel('<span style="color:#1F2933;">GREEN</span><span style="color:#1A7F3C;">ADVISE</span>')
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setFont(QFont("Century Schoolbook", 28, QFont.Bold))
        col.addWidget(title_label)
        col.addSpacing(8)

        detail = QLabel("PV, wind, battery, heat pump, solar collector, buffer tank · one year, hour by hour · "
                        "benefit, ROI, CO₂ and externalities")
        detail.setAlignment(Qt.AlignCenter)
        detail.setWordWrap(True)
        detail.setStyleSheet(f"color: {theme.TEXT_2}; font-size: 12px;")
        col.addWidget(detail)
        col.addSpacing(26)

        start_btn = QPushButton("  Start a new project")
        theme.set_variant(start_btn, "cta")
        start_btn.setIcon(icons.icon("play", "#FFFFFF", 16))
        start_btn.setMinimumHeight(46)
        start_btn.setMinimumWidth(240)
        start_btn.setCursor(Qt.PointingHandCursor)
        start_btn.setStyleSheet("font-size: 15px;")
        start_btn.clicked.connect(self._profit_clicked)
        self.start_button = start_btn
        col.addWidget(start_btn, alignment=Qt.AlignCenter)
        col.addSpacing(30)

        steps = QHBoxLayout()
        steps.setSpacing(12)
        e = theme.ENERGY
        for n, icon_name, color, head, text in (
                (1, "sun", e["pv"], "Describe the system",
                 "Generation, storage, thermal and electricity demand, prices"),
                (2, "cloud", e["co2"], "Add emissions",
                 "CO₂ factors and external costs of the grid and the old heating"),
                (3, "chart", theme.PRIMARY, "Optimise and read",
                 "Annual benefit, ROI and payback, self-sufficiency, CO₂ saved")):
            card = QFrame()
            theme.set_role(card, "kpiCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(4)
            top = QHBoxLayout()
            top.setSpacing(8)
            ic = QLabel()
            ic.setPixmap(icons.pixmap(icon_name, color, 18))
            top.addWidget(ic)
            h = QLabel(f"{n} · {head}")
            h.setStyleSheet(f"color: {theme.TEXT}; font-weight: 700; background: transparent; border: none;")
            top.addWidget(h)
            top.addStretch(1)
            cl.addLayout(top)
            tx = QLabel(text)
            tx.setWordWrap(True)
            tx.setMinimumHeight(32)                 # two lines: a wrapped label in a row of cards gets one line
            theme.set_role(tx, "kpiNote")
            cl.addWidget(tx)
            steps.addWidget(card, 1)
        col.addLayout(steps)
        col.addSpacing(18)

        info = QHBoxLayout()
        info.setSpacing(6)
        has_key = bool(get_ninja_api_key())
        key_label = QLabel(("✓ Renewables.ninja API key is set" if has_key else
                            "! No Renewables.ninja API key: fetching PV, wind and temperature will not work"))
        key_label.setStyleSheet(f"color: {theme.PRIMARY if has_key else theme.WARNING}; font-size: 12px;")
        self.start_key_label = key_label
        info.addStretch(1)
        info.addWidget(key_label)
        change = QPushButton("Change…" if has_key else "Enter key…")
        theme.set_variant(change, "ghost")
        change.setCursor(Qt.PointingHandCursor)
        change.clicked.connect(self._change_api_key_from_start)
        info.addWidget(change)
        info.addStretch(1)
        col.addLayout(info)

        version = QLabel(f"Version {__version__} · FSB Zagreb · EMERGE")
        version.setAlignment(Qt.AlignCenter)
        version.setStyleSheet(f"color: {theme.MUTED}; font-size: 11px;")
        col.addSpacing(4)
        col.addWidget(version)

        self.selection_container = column
        self.main_layout.addWidget(column, alignment=Qt.AlignHCenter)
        self.main_layout.addStretch(4)

        bottom_logo_widget = QWidget()
        bottom_logo_layout = QHBoxLayout(bottom_logo_widget)
        bottom_logo_layout.setContentsMargins(0, 0, 20, 20)
        bottom_logo_layout.setSpacing(10)
        bottom_logo_layout.setAlignment(Qt.AlignRight | Qt.AlignBottom)
        for img in ("images/Emerge_logo.png", "images/EU_logo.png"):
            logo = QLabel()
            logo.setPixmap(QPixmap(resource_path(img)).scaledToHeight(50, Qt.SmoothTransformation))
            bottom_logo_layout.addWidget(logo)
        self.main_layout.addWidget(bottom_logo_widget, alignment=Qt.AlignRight | Qt.AlignBottom)

    def _change_api_key_from_start(self):
        self._prompt_api_key()
        self._show_initial_selection()             # refresh the key line

    def _profit_clicked(self):
        self._clear_main_layout()


        self.main_container = QWidget()
        self.main_container.setObjectName("AppBackground")
        self.setCentralWidget(self.main_container)


        outer_layout = QVBoxLayout(self.main_container)
        outer_layout.setContentsMargins(8, 8, 8, 8)
        outer_layout.setSpacing(0)

        self.workspace_manager = WorkspaceManager(self)
        self.workspace_manager.setup(self)
        self.workspace_manager.changed.connect(self._refresh_step_status)

        self.map_widget = MapWidget(self.workspace_manager)
        self.map_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.text_analysis_workspace = OptimizationTextAnalysisManager(self)
        self.text_analysis_workspace.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # Map card with show/hide in its header
        map_container = QWidget()
        theme.set_role(map_container, "card")
        _map_vlay = QVBoxLayout(map_container)
        _map_vlay.setContentsMargins(1, 1, 1, 1)
        _map_vlay.setSpacing(0)

        _map_header, _map_hlay = _panel_header("Location", "pin")

        # Restore button for inputs panel — hidden until inputs are collapsed
        self._show_inputs_btn = _ghost_button("Show inputs", "list")
        self._show_inputs_btn.setVisible(False)
        self._show_inputs_btn.clicked.connect(self._toggle_inputs)
        _map_hlay.insertWidget(0, self._show_inputs_btn)

        self._map_toggle_btn = _ghost_button("Hide map", "eye_off")
        self._map_toggle_btn.clicked.connect(self._toggle_map)
        _map_hlay.addWidget(self._map_toggle_btn)

        _map_vlay.addWidget(_map_header)
        _map_vlay.addWidget(self.map_widget)

        self._center_splitter = QSplitter(Qt.Vertical)
        self._center_splitter.setHandleWidth(8)
        self._center_splitter.setChildrenCollapsible(True)
        self._center_splitter.addWidget(map_container)
        self._center_splitter.addWidget(self.text_analysis_workspace)
        self._center_splitter.setSizes([420, 520])
        self.map_widget.setMinimumHeight(0)
        center_splitter = self._center_splitter

        self.emissions_workspace = EmissionsWorkspaceManager(self)
        self.emissions_workspace.setup_layout()
        self.emissions_workspace.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.financial_workspace = FinancialWorkspaceManager(self)
        self.financial_workspace.setup_layout()
        self.financial_workspace.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.output_workspace = OptimizationWorkspaceManager(self)
        self.output_workspace.setup_layout()
        self.output_workspace.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)


        right_container = QWidget()
        right_container.setMinimumWidth(420)

        # Results card: header with the export action, then the three result panels
        results_card = QWidget()
        theme.set_role(results_card, "card")
        results_layout = QVBoxLayout(results_card)
        results_layout.setContentsMargins(1, 1, 1, 1)
        results_layout.setSpacing(0)

        _res_header, _res_hlay = _panel_header("Results", "chart")
        export_button = QPushButton(" Export to Excel")
        export_button.setIcon(icons.icon("download", theme.TEXT, 16))
        export_button.setCursor(Qt.PointingHandCursor)
        export_button.setToolTip("Export the selected optimization tab to an Excel file")
        export_button.clicked.connect(self._export_results_to_excel)
        _res_hlay.addWidget(export_button)
        results_layout.addWidget(_res_header)

        frame_layout = QGridLayout()
        frame_layout.setContentsMargins(0, 0, 0, 0)
        frame_layout.setSpacing(0)

        left_results_container = QWidget()
        left_results_layout = QVBoxLayout(left_results_container)
        left_results_layout.setContentsMargins(0, 0, 0, 0)
        left_results_layout.setSpacing(0)
        left_results_layout.addWidget(self.financial_workspace, stretch=1)
        left_results_layout.addWidget(self.emissions_workspace, stretch=1)

        frame_layout.addWidget(left_results_container, 0, 0)
        frame_layout.addWidget(self.output_workspace, 0, 1)
        frame_layout.setRowStretch(0, 1)
        frame_layout.setColumnStretch(0, 1)
        frame_layout.setColumnStretch(1, 1)
        results_layout.addLayout(frame_layout, 1)

        container_layout = QVBoxLayout()
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.addWidget(results_card)
        right_container.setLayout(container_layout)


        # ── Inputs card with header + hide/show toggle ───────────────────
        self._inputs_container = QWidget()
        inputs_container = self._inputs_container
        theme.set_role(inputs_container, "card")
        _inputs_vlay = QVBoxLayout(inputs_container)
        _inputs_vlay.setContentsMargins(1, 1, 1, 1)
        _inputs_vlay.setSpacing(0)

        _inputs_header, _inputs_hlay = _panel_header("Configured inputs", "list")
        save_inputs_btn = _ghost_button("Save")
        save_inputs_btn.setToolTip("Save every configured input and the map location to a file")
        save_inputs_btn.clicked.connect(self._save_inputs)
        _inputs_hlay.addWidget(save_inputs_btn)
        open_inputs_btn = _ghost_button("Open")
        open_inputs_btn.setToolTip("Open inputs saved with Save (replaces the configured inputs)")
        open_inputs_btn.clicked.connect(self._open_inputs)
        _inputs_hlay.addWidget(open_inputs_btn)
        self._inputs_toggle_btn = _ghost_button("Hide")
        self._inputs_toggle_btn.setToolTip("Hide this panel to give the map and results more room")
        self._inputs_toggle_btn.clicked.connect(self._toggle_inputs)
        _inputs_hlay.addWidget(self._inputs_toggle_btn)

        _inputs_vlay.addWidget(_inputs_header)
        _inputs_vlay.addWidget(self.workspace_manager)
        self.workspace_manager.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self._main_splitter = QSplitter(Qt.Horizontal)
        self._main_splitter.setHandleWidth(8)
        self._main_splitter.setChildrenCollapsible(True)
        self._main_splitter.addWidget(inputs_container)
        self._main_splitter.addWidget(center_splitter)
        self._main_splitter.addWidget(right_container)
        self._main_splitter.setSizes([280, 900, 620])
        main_splitter = self._main_splitter


        outer_layout.addWidget(main_splitter)


        self.toolbar.show()
    def _toggle_map(self):
        if getattr(self, "_map_visible", True):
            self._saved_center_sizes = self._center_splitter.sizes()
            total = sum(self._saved_center_sizes)
            self._center_splitter.setSizes([PANEL_HEADER_H + 2, total - PANEL_HEADER_H - 2])
            self._map_toggle_btn.setText("Show map")
            self._map_toggle_btn.setIcon(icons.icon("map", theme.TEXT_2, 16))
            self._map_visible = False
        else:
            saved = getattr(self, "_saved_center_sizes", [420, 520])
            self._center_splitter.setSizes(saved)
            self._map_toggle_btn.setText("Hide map")
            self._map_toggle_btn.setIcon(icons.icon("eye_off", theme.TEXT_2, 16))
            self._map_visible = True

    def _toggle_inputs(self):
        if getattr(self, "_inputs_visible", True):
            # Save the current splitter proportions, then hide the panel
            self._saved_main_sizes = self._main_splitter.sizes()
            self._inputs_container.setVisible(False)
            self._inputs_toggle_btn.setVisible(False)
            self._show_inputs_btn.setVisible(True)
            self._inputs_visible = False
        else:
            # Restore the saved proportions and show the panel
            self._inputs_container.setVisible(True)
            self._inputs_toggle_btn.setVisible(True)
            self._show_inputs_btn.setVisible(False)
            saved = getattr(self, "_saved_main_sizes", [280, 900, 620])
            self._main_splitter.setSizes(saved)
            self._inputs_visible = True

    def _capacity_clicked(self):
        print("Capacity button clicked (placeholder)")

    def run_optimization(self, selected_inputs=None, input_metadata=None):
        self.selected_inputs = selected_inputs
        self.input_metadata = input_metadata

        try:
            preparator = PrepareData(self.workspace_manager)
            all_inputs = preparator.run_input_selection_flow(self)
        except Exception as e:
            errors.show_error(self, "Optimization", e, "collecting the inputs")
            return

        try:
            self.selected_inputs = all_inputs["selected_inputs"]
            self.input_metadata = all_inputs["input_metadata"]
            # log the input names only (printing the whole dict wrote 8,760-value arrays to the log; APP-13)
            errors.log.info("Start optimization with inputs: %s", ", ".join(map(str, self.selected_inputs)))
        except Exception:
            pass

        if not self.selected_inputs:
            print("⚠️ Optimization cancelled or no inputs selected.")
            return

        try:
            if self.input_metadata.get("model_type") == "battery_sweep":
                from greenadvise.optimization.sweep_runner import SweepPopup
                self.sweep_popup = SweepPopup(self, self.selected_inputs, self.input_metadata)
                self.sweep_popup.exec_()
                return

            if "stochastic" in self.selected_inputs:
                from greenadvise.optimization.stochastic import OptimizationInputPreparator, OptimizationPopup
            else:
                from greenadvise.optimization.deterministic import OptimizationInputPreparator, OptimizationPopup


            preparator = OptimizationInputPreparator(self.selected_inputs)
            self.optimization_popup = OptimizationPopup(self, preparator)
            self.optimization_popup.exec_()

        except Exception as e:
            # was print() only: under pythonw nothing appeared and Start seemed to do nothing (APP-04, MODEL_DET-11)
            errors.show_error(self, "Optimization failed", e, "preparing the optimization")

    def _export_results_to_excel(self):
        try:
            tab_index = self.output_workspace.tabs.currentIndex()
            if tab_index < 0:
                QMessageBox.warning(self, "No Tab Selected", "Please select an optimization tab to export.")
                return

            run = self.runs[tab_index]                      # one RunResult per tab (UI Phase 2)
            tab_name = run.name.replace(" ", "_").lower()

            export_to_excel(self, run.series, run.financial, run.emissions,
                            run.metadata, run.selected_inputs, tab_name)

        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export:\n{str(e)}")

    INPUTS_FILTER = "GREENADVISE inputs (*.json)"

    def _save_inputs(self):
        if not self.workspace_manager.get_workspace_data():
            QMessageBox.information(self, "Save inputs", "There are no configured inputs to save yet.")
            return
        lat, lon = self._get_coords()
        path, _ = QFileDialog.getSaveFileName(self, "Save inputs", "greenadvise_inputs.json", self.INPUTS_FILTER)
        if not path:
            return
        try:
            self.workspace_manager.save_to_file(path, lat, lon)
        except Exception as e:
            errors.show_error(self, "Save inputs", e, "saving the inputs")
            return
        QMessageBox.information(self, "Save inputs", f"Inputs saved to:\n{path}")

    def _open_inputs(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open inputs", "", self.INPUTS_FILTER)
        if not path:
            return
        if self.workspace_manager.get_workspace_data() and QMessageBox.question(
                self, "Open inputs", "Replace the current inputs with the inputs of this file?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            lat, lon = self.workspace_manager.load_from_file(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Open inputs", f"The inputs could not be opened:\n{e}")
            return
        self.map_widget.update_entries(lat, lon)
        self.map_widget.update_map()                      # moves the map and checks the items' locations

    def _get_coords(self):
        return self.map_widget.get_coordinates() if hasattr(self, "map_widget") else (None, None)

    def _btn_pos(self, btn):
        return btn.mapToGlobal(QPoint(0, btn.height()))

    def _generation(self):
        lat, lon = self._get_coords()
        GenerationPopupHandler(self, self.toolbar, lat, lon, self.workspace_manager).show_popup(self._btn_pos(self._gen_btn))

    def _storage(self):
        StoragePopupHandler(self, self.toolbar, self.workspace_manager).show_popup(self._btn_pos(self._stor_btn))

    def _thermal(self):
        lat, lon = self._get_coords()
        ThermalDemandPopupHandler(self, self.toolbar, lat, lon, self.workspace_manager).show_popup(self._btn_pos(self._therm_btn))

    def _electricity(self):
        ElectricityDemandPopupHandler(self, self.toolbar, self.workspace_manager).show_popup(self._btn_pos(self._elec_btn))

    def _price(self):
        PricePopupHandler(self, self.toolbar, self.workspace_manager).show_popup(self._btn_pos(self._price_btn))

    def _emissions(self):
        Co2ExternalitiesPopupHandler(self, self.toolbar, self.workspace_manager).show_popup(self._btn_pos(self._emis_btn))


    def _previous_system(self):
        PreviousSystemPopupHandler(self, self.toolbar, self.workspace_manager).show_popup(self._btn_pos(self._prev_btn))

    def _clear_main_layout(self):
        while self.main_layout.count():
            widget = self.main_layout.takeAt(0).widget()
            if widget: widget.setParent(None)


if __name__ == "__main__":
    # Number fields read "0.9" the same way on every Windows locale (on hr_HR the validators accepted "0,9",
    # which float() then rejected; APP-18). Typed decimal commas are also converted (numparse).
    _c = QLocale.c()
    _c.setNumberOptions(QLocale.OmitGroupSeparator | QLocale.RejectGroupSeparator)
    QLocale.setDefault(_c)
    app = QApplication(sys.argv)
    errors.install_excepthook()   # an error in a button handler shows a message instead of closing the app (APP-01)
    window = MainWindow()
    window.showMaximized()
    sys.exit(app.exec_())