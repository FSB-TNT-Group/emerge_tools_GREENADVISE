import os
from PyQt5.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QLabel, QLineEdit,
                             QPushButton, QVBoxLayout, QHBoxLayout, QFormLayout, QFrame,
                             QListWidget, QScrollArea, QWidget, QCheckBox, QGridLayout,
                             QStyleFactory, QGroupBox, QMessageBox, QListWidgetItem, QButtonGroup, QTabWidget)
from PyQt5.QtCore import Qt, QPoint, QThread, pyqtSignal
from PyQt5.QtGui import QIcon, QIntValidator, QFont, QDoubleValidator

from greenadvise.services.ninja_scraper import NinjaScraper
from greenadvise.inputs.upload import (DataUpload, CO2DataLoader, ExternalCostDataLoader)
from greenadvise.inputs.electricity import ElectricityDemandSimulator
from greenadvise.inputs.thermal import ThermalDemandSimulator
from greenadvise.inputs.prices import PriceGenerator
from greenadvise.inputs.technology import Technology
from greenadvise.inputs.technology_simulator import TechnologySimulator
from greenadvise.services.config import get_ninja_api_key, _config_path
from greenadvise.paths import resource_path
from greenadvise.core.numparse import parse_number
from greenadvise.ui import theme as theme
from greenadvise.ui import forms
import os

class _FetchWorker(QThread):
    """Runs a blocking API fetch on a background thread."""
    done = pyqtSignal(object, str)  # (result_or_None, error_message)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            result = self._fn()
            self.done.emit(result, "")
        except Exception as e:
            self.done.emit(None, str(e))


def _fetch_reason(err, scraper=None):
    """The reason a background fetch failed (status 429, timeout, ...), as an extra paragraph for the message."""
    reason = err or (getattr(scraper, "last_error", "") if scraper is not None else "")
    return f"\n\nReason: {reason}" if reason else ""


_key_warning_shown = False


def _warn_missing_key_once(parent):
    global _key_warning_shown
    if _key_warning_shown:
        return
    _key_warning_shown = True
    QMessageBox.warning(
        parent, "Missing API key",
        "No Renewables.ninja API key is set, so fetching data from Renewables.ninja may not work.\n\n"
        "Uploading CSV files and simulating inputs work without a key. "
        f"To add a key, restart GREENADVISE or edit:\n\n{_config_path()}")


def _buyback_ok(text, dialog):
    """Buy-back factor must be a number from 0 to 1 (0 = no payment for exported energy). Shows a message and
    returns False otherwise, so the dialog stays open (MODEL_DET-10, RESULTS-08)."""
    try:
        b = parse_number(text)
    except ValueError:
        b = None
    if b is None or not 0.0 <= b <= 1.0:
        QMessageBox.warning(dialog, "Buy-back factor",
                            f"The buy-back factor must be a number from 0 to 1 (you entered '{text}').\n\n"
                            "It is the share of the grid price paid for exported energy: 0.6 = 60 %, "
                            "0 = no payment.")
        return False
    return True


def lock_combobox(cb: QComboBox):
    cb.setEnabled(False)
    cb.setFocusPolicy(Qt.NoFocus)
    cb.setStyleSheet("""
        QComboBox {
            background-color: #f5f5f5;
            color: #444;
            padding: 4px 8px;
            border: 1px solid #aaa;
            border-radius: 3px;
        }
        QComboBox::drop-down { border: 0px; width: 0px; }
    """)
    return cb




def remove_qt_help_button(d: QDialog):
    d.setWindowFlags(d.windowFlags() & ~Qt.WindowContextHelpButtonHint)

class GenerationPopupHandler:

    last_pv_simulate_inputs = {
        "dataset": "MERRA-2 (global)",
        "year": "2023",
        "Pmax": "1",
        "tilt": "30",
        "azimuth": "180",
        "NOCT": "47",
        "γ": "-0.4",
        "capex": '1000', "opex": "200"
        }

    last_pv_fetch_inputs = {
        "dataset": "MERRA-2 (global)", "year": "2023",
        "capacity": "1", "loss": "0.1",
        "tracking": "None", "tilt": "30", "azimuth": "180",
        "capex": '1000', "opex": "200"
    }

    last_pv_upload_inputs = {
        "capex": "1000",
        "opex": "200"
        }

    last_wind_simulate_inputs = {
        "rated_power": "1",
        "dataset": "MERRA-2 (global)",
        "year": "2023",
        "rotor_radius":"0.8",        # 1 kW at 13 m/s with Cp 0.4 (was 15 m: 1.4 kW already at cut-in; DATA-20)
        "hub_height": "80",
        "cut_in_wind_speed": "2",
        "rated_wind_speed": "13",
        "cut_off_wind_speed": "25",
        "capex": '1000', "opex": "200"
        }

    last_wind_fetch_inputs = {
        "dataset": "MERRA-2 (global)",
        "year": "2023",
        "capacity": "1",
        "hub_height": "80",
        "turbine_model": "Vestas V90 2000",
        "capex": '1000', "opex": "200"
        }

    last_wind_upload_inputs = {
        "capex": "1000",
        "opex": "200"
        }

    last_heatpump_inputs = {
        "heating_capacity": "1",
        "cooling_capacity": "1",
        "cop": "3",
        "eer": "3",
        "capex": '1000', "opex": "200"
    }

    last_solar_collector_inputs = {
        "dataset": "MERRA-2 (global)",
        "year": "2023",
        "area": "1",
        "loss": "0.1",
        "tracking": "None",
        "tilt": "30",
        "azimuth": "180",
        "water_temp": "45",
        "capex": '1000', "opex": "200"
        }




    def __init__(self, parent, toolbar, lat, lon, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.lat = lat
        self.lon = lon
        self.workspace_manager = workspace_manager

        api_key = get_ninja_api_key()
        if not api_key:
            # Warn once per session and carry on: returning here left the handler half-built, and its dialogs then
            # crashed on Save (DATA-03). Upload, simulate and the technology dialogs work without a key.
            _warn_missing_key_once(self.parent)


        self.scraper = NinjaScraper(
            api_key=api_key,
            lat=lat,
            lon=lon,
            # copies: the PV-simulate and collector dialogs update the scraper's inputs, and with the class dicts
            # themselves that overwrote the remembered PV-fetch values (capacity 1, collector tilt; APP-07)
            pv_inputs=dict(self.last_pv_fetch_inputs),
            wind_inputs=dict(self.last_wind_fetch_inputs),
            parent=self.parent
        )
        self.validate = Technology(self.parent)
        self.pv_fetch_data = None
        self.wind_fetch_data = None

        self.uploader = DataUpload(self.parent)
        self.pv_uploaded_data = None
        self.wind_uploaded_data = None

        self.simulator = TechnologySimulator(self.parent)

    _menu_style = theme.MENU_QSS

    def show_popup(self, pos=None):
        self._popup_pos = pos
        popup = QFrame(self.parent)
        popup.setWindowFlags(Qt.Popup)
        popup.setFixedWidth(230)
        popup.setStyleSheet(GenerationPopupHandler._menu_style)
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(QLabel("ELECTRICITY GENERATION"))
        pv_btn   = QPushButton("PV")
        wind_btn = QPushButton("Wind Turbine")
        layout.addWidget(pv_btn)
        layout.addWidget(wind_btn)

        layout.addWidget(QLabel("THERMAL GENERATION"))
        hp_btn = QPushButton("Heat Pump")
        sc_btn = QPushButton("Solar Collector")
        layout.addWidget(hp_btn)
        layout.addWidget(sc_btn)

        popup.adjustSize()
        if pos:
            popup.move(pos)

        popup.show()

        pv_btn.clicked.connect(lambda: (popup.close(), self._show_pv_method_popup()))
        wind_btn.clicked.connect(lambda: (popup.close(), self._show_wind_method_popup()))
        hp_btn.clicked.connect(lambda: (popup.close(), self.show_heatpump_popup()))
        sc_btn.clicked.connect(lambda: (popup.close(), self._show_solar_collector_popup()))

    def _show_pv_method_popup(self):
        popup = QFrame(self.parent)
        popup.setWindowFlags(Qt.Popup)
        popup.setFixedWidth(230)
        popup.setStyleSheet(GenerationPopupHandler._menu_style)
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        from PyQt5.QtWidgets import QLabel as _L
        layout.addWidget(_L("PV  —  DATA SOURCE"))
        simulate_btn = QPushButton("Simulate")
        upload_btn   = QPushButton("Upload CSV")
        fetch_btn    = QPushButton("Fetch from Renewables.ninja")
        for b in [simulate_btn, upload_btn, fetch_btn]:
            layout.addWidget(b)

        simulate_btn.clicked.connect(lambda: (popup.close(), self._show_pv_simulate_popup()))
        upload_btn.clicked.connect(lambda: (popup.close(), self._show_pv_upload_popup()))
        fetch_btn.clicked.connect(lambda: (popup.close(), self._show_pv_fetch_popup()))

        popup.adjustSize()
        if self._popup_pos:
            popup.move(self._popup_pos)
        popup.show()

    def _show_wind_method_popup(self):
        popup = QFrame(self.parent)
        popup.setWindowFlags(Qt.Popup)
        popup.setFixedWidth(230)
        popup.setStyleSheet(GenerationPopupHandler._menu_style)
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        from PyQt5.QtWidgets import QLabel as _L
        layout.addWidget(_L("WIND TURBINE  —  DATA SOURCE"))
        simulate_btn = QPushButton("Simulate")
        upload_btn   = QPushButton("Upload CSV")
        fetch_btn    = QPushButton("Fetch from Renewables.ninja")
        for b in [simulate_btn, upload_btn, fetch_btn]:
            layout.addWidget(b)

        simulate_btn.clicked.connect(lambda: (popup.close(), self._show_wind_simulate_popup()))
        upload_btn.clicked.connect(lambda: (popup.close(), self._show_wind_upload_popup()))
        fetch_btn.clicked.connect(lambda: (popup.close(), self._show_wind_fetch_popup()))

        popup.adjustSize()
        if self._popup_pos:
            popup.move(self._popup_pos)
        popup.show()

    def _show_pv_simulate_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Simulate PV Input")
        dialog.setFixedSize(400, 440)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_pv_simulate_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")

        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        dataset = lock_combobox(QComboBox())
        dataset.addItem(self.last_pv_fetch_inputs["dataset"])
        
        year = lock_combobox(QComboBox())
        year.addItem(self.last_pv_fetch_inputs["year"])

        Pmax = QLineEdit(self.last_pv_simulate_inputs["Pmax"])
        tilt = QLineEdit(self.last_pv_simulate_inputs["tilt"])
        azimuth = QLineEdit(self.last_pv_simulate_inputs["azimuth"])
        NOCT = QLineEdit(self.last_pv_simulate_inputs["NOCT"])
        gama = QLineEdit(self.last_pv_simulate_inputs["γ"])

        form_layout.addRow("Dataset", dataset)
        form_layout.addRow("Year", year)
        form_layout.addRow("Pmax (kW)", Pmax)
        form_layout.addRow("Tilt (°)", tilt)
        form_layout.addRow("Azimuth (°)", azimuth)
        form_layout.addRow("NOCT (°C)", NOCT)
        form_layout.addRow("γ (%/°C)", gama)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        capex = QLineEdit(self.last_pv_simulate_inputs["capex"])
        opex = QLineEdit(self.last_pv_simulate_inputs["opex"])

        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.setFixedWidth(80)
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_pv_simulate_inputs(
                            dialog, dataset, year,
                            Pmax, tilt, azimuth,
                            NOCT, gama, capex, opex))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def _save_pv_simulate_inputs(self, dialog, dataset, year, Pmax, tilt, azimuth, NOCT, gama, capex, opex):
        self.last_pv_simulate_inputs.update({
            "dataset": dataset.currentText(),
            "year": year.currentText(),
            "Pmax": Pmax.text(),
            "tilt": tilt.text(),
            "azimuth": azimuth.text(),
            "NOCT": NOCT.text(),
            "γ": gama.text(),
            "capex": capex.text(),
            "opex": opex.text()
        })

        fetch_inputs = {
            "dataset": dataset.currentText(),
            "year": year.currentText(),
            "capacity": "1",
            "loss": "0.1",
            "tracking": "None",
            "tilt": tilt.text(),
            "azimuth": azimuth.text(),
        }

        last_pv_simulate_inputs = self.last_pv_simulate_inputs.copy()
        last_pv_simulate_inputs.update({
            "latitude": str(self.lat),
            "longitude": str(self.lon),
            "capex": capex.text(),
            "opex": opex.text()
        })

        self.scraper.pv_inputs.update(fetch_inputs)
        dialog.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)

        saved_parent = self.scraper.parent
        self.scraper.parent = None

        def do_fetch():
            return self.scraper.fetch_radiance()

        def on_done(data, err):
            self.scraper.parent = saved_parent
            QApplication.restoreOverrideCursor()
            dialog.setEnabled(True)
            if data is None:
                QMessageBox.critical(dialog, "Fetch Error",
                    "Failed to fetch solar irradiance data from Renewables.ninja.\n"
                    "Check your API key and internet connection." + _fetch_reason(err, getattr(self, "scraper", None)))
                return
            self.solar_radiance_data = data
            self.simualte_pv_data = self.simulator.pv_simulator(last_pv_simulate_inputs, data)
            self.workspace_manager.update("Input", "PV Simulate Inputs", last_pv_simulate_inputs)
            self.workspace_manager.update("Data", "PV Simulate Data", self.simualte_pv_data)
            self.workspace_manager.show_success("PV Simulate inputs and data saved successfully!")
            dialog.accept()

        self._worker = _FetchWorker(do_fetch)
        self._worker.done.connect(on_done)
        self._worker.start()

    def show_pv_simulate_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Simulate PV - Input Help")
        dlg.setFixedSize(350, 300)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Simulate PV - Input Help</b><br><br>
            <b>Dataset:</b> Source of solar irradiance data.<br>
            <b>Year:</b> Simulation year matching dataset.<br>
            <b>Pmax (kW):</b> Rated power of the whole PV system at standard test conditions, in kW: the sum of
            all modules (e.g. 12 modules of 400 W = 4.8 kW), not the watt value of one module.<br>
            <b>Tilt / Azimuth:</b> Orientation angles of the PV system.<br>
            <b>NOCT:</b> Temperature reached by open circuited cells in a module (read technical data sheet).<br>
            <b>γ:</b> Power reduction factor depending on temperature (read technical data sheet)<br>
            <b>CapEx / OpEx:</b> Purchase of long-term assets / ongoing, day-to-day operational costs<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

        dlg.exec()

    def _show_wind_simulate_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Simulate Wind Input")
        dialog.setFixedSize(400, 470)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_wind_simulate_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")

        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        dataset = lock_combobox(QComboBox())
        dataset.addItem("MERRA-2 (global)")
        
        year = lock_combobox(QComboBox())
        year.addItem("2023")

        rotor_radius = QLineEdit(self.last_wind_simulate_inputs["rotor_radius"])

        hub_height = QLineEdit(self.last_wind_simulate_inputs["hub_height"])
        hub_height.setValidator(QIntValidator(10, 150))
        hub_height.setToolTip("Enter a hub height between 10 and 150 meters.")

        rated_power = QLineEdit(self.last_wind_simulate_inputs["rated_power"])
        cut_in_wind_speed = QLineEdit(self.last_wind_simulate_inputs["cut_in_wind_speed"])
        rated_wind_speed = QLineEdit(self.last_wind_simulate_inputs["rated_wind_speed"])
        cut_off_wind_speed = QLineEdit(self.last_wind_simulate_inputs["cut_off_wind_speed"])

        form_layout.addRow("Dataset", dataset)
        form_layout.addRow("Year", year)
        form_layout.addRow("Rated power (kW)", rated_power)
        form_layout.addRow("Rotor radius (m)", rotor_radius)
        form_layout.addRow("Hub height (m)", hub_height)
        form_layout.addRow("Cut-in speed (m/s)", cut_in_wind_speed)
        form_layout.addRow("Rated wind speed (m/s)", rated_wind_speed)
        form_layout.addRow("Cut-off wind speed (m/s)", cut_off_wind_speed)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        capex = QLineEdit(self.last_wind_simulate_inputs.get("capex", ""))
        opex = QLineEdit(self.last_wind_simulate_inputs.get("opex", ""))
        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.setFixedWidth(80)
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_wind_simulate_inputs(
                            dialog, dataset, year,
                            rated_power, rotor_radius, hub_height,
                            cut_in_wind_speed,rated_wind_speed,cut_off_wind_speed,
                            capex, opex))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def _save_wind_simulate_inputs(self, dialog, dataset, year, rated_power, rotor_radius, hub_height, cut_in_wind_speed,rated_wind_speed,cut_off_wind_speed, capex, opex):
        if not hub_height.hasAcceptableInput():
            QMessageBox.warning(
                dialog,
                "Invalid hub height",
                "Hub height must be between 10 and 150 meters."
            )
            return
        
        # DATA-20: the rotor must reach about the rated power at the rated wind speed, otherwise the simple
        # power curve is wrong (the old default 15 m rotor gave 1.4 kW already at the 2 m/s cut-in)
        try:
            p_rated = parse_number(rated_power.text())
            r = parse_number(rotor_radius.text())
            v = parse_number(rated_wind_speed.text())
            p_at_rated = 0.5 * 1.225 * 3.141592653589793 * r ** 2 * v ** 3 * 0.4 / 1000
        except Exception:
            p_rated = p_at_rated = None
        if p_rated and p_at_rated and not (0.75 <= p_at_rated / p_rated <= 1.5):
            r_ok = (p_rated * 1000 / (0.5 * 1.225 * 3.141592653589793
                                      * parse_number(rated_wind_speed.text()) ** 3 * 0.4)) ** 0.5
            if QMessageBox.question(
                    dialog, "Rotor and rated power do not match",
                    f"With a {rotor_radius.text()} m rotor the turbine gives {p_at_rated:.2f} kW at the rated wind "
                    f"speed, but the rated power is {p_rated:g} kW. A rotor radius of about {r_ok:.2f} m fits.\n\n"
                    "Save anyway?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return

        self.last_wind_simulate_inputs.update({
            "rated_power": rated_power.text(),
            "dataset": dataset.currentText(),
            "year": year.currentText(),
            "rotor_radius":rotor_radius.text(),
            "hub_height": hub_height.text(),
            "cut_in_wind_speed": cut_in_wind_speed.text() ,
            "rated_wind_speed": rated_wind_speed.text() ,
            "cut_off_wind_speed": cut_off_wind_speed.text() ,
            "capex": capex.text(), "opex": opex.text()
            })

        fetch_inputs = {
            "dataset": dataset.currentText(),
            "year": year.currentText(),
            "capacity": "1",
            "hub_height": hub_height.text(),
            "turbine_model": "Vestas V90 2000",
            }

        last_wind_simulate_inputs = self.last_wind_simulate_inputs.copy()
        last_wind_simulate_inputs.update({
            "latitude": str(self.lat),
            "longitude": str(self.lon),
            "capex": capex.text(),
            "opex": opex.text()
        })

        self.scraper.wind_inputs.update(fetch_inputs)
        dialog.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)

        saved_parent = self.scraper.parent
        self.scraper.parent = None

        def do_fetch():
            return self.scraper.fetch_speed()

        def on_done(data, err):
            self.scraper.parent = saved_parent
            QApplication.restoreOverrideCursor()
            dialog.setEnabled(True)
            if data is None:
                QMessageBox.critical(dialog, "Fetch Error",
                    "Failed to fetch wind speed data from Renewables.ninja.\n"
                    "Check your API key and internet connection." + _fetch_reason(err, getattr(self, "scraper", None)))
                return
            self.wind_speed_data = data
            self.simulate_wind_data = self.simulator.wind_simulator(last_wind_simulate_inputs, data)
            self.workspace_manager.update("Input", "Wind Simulate Inputs", last_wind_simulate_inputs)
            self.workspace_manager.update("Data", "Wind Simulate Data", self.simulate_wind_data)
            self.workspace_manager.show_success("Wind Simulate inputs and data saved successfully!")
            dialog.accept()

        self._worker = _FetchWorker(do_fetch)
        self._worker.done.connect(on_done)
        self._worker.start()

    def show_wind_simulate_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Simulate Wind - Input Help")
        dlg.setFixedSize(350, 300)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Simulate Wind - Input Help</b><br><br>
            <b>Dataset:</b> Select the meteorological dataset used for wind speeds.<br>
            <b>Year:</b> Choose the year corresponding to available weather data.<br>
            <b>Rated power:</b> Standard wind turbine output power.<br>
            <b>Rotor radius:</b> Radius of the rotor blades. Power = 0.5 · 1.225 · π · r² · v³ · 0.4, capped at the
            rated power; choose r so that this reaches the rated power near the rated wind speed
            (1 kW at 13 m/s: r ≈ 0.8 m).<br>
            <b>Hub height:</b> Height above ground at which the rotor is mounted. Enter values between 10-150 meters.<br>
            <b>Cut-in wind speed:</b> Speed on which wind turbines turn on.<br>
            <b>Rated wind speed:</b> Speed on which wind turbines give rated power.<br>
            <b>Cut-off wind speed:</b> Speed on which wind turbines turn off.<br>
            <b>CapEx / OpEx:</b> Purchase of long-term assets / ongoing, day-to-day operational costs<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

        dlg.exec()


    def _show_pv_upload_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Upload PV Generation - CSV")
        dialog.setFixedSize(360, 360)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        frame = QFrame()
        theme.set_role(frame, "formCard")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(12, 12, 12, 12)
        frame_layout.setSpacing(10)

        label = QLabel("""
            <b>CSV Format:</b><br>
            - A header row, then 8760 rows representing hourly PV output (one non-leap year). Columns separated by ; , or tab; other columns (e.g. time) are ignored.<br>
            - <u>Deterministic:</u> Single column named <i>pv_generation</i> in kWh (decimal “123.45”, or “123,45” when the separator is not a comma).<br>
            - <u>Stochastic:</u> 5 columns placed side-by-side named <i>pv_generation1</i>, <i>pv_generation2</i>, <i>pv_generation3</i>, <i>pv_generation4</i>, <i>pv_generation5</i> (each 8760 values).<br>
        """)
        label.setWordWrap(True)
        frame_layout.addWidget(label)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        frame_layout.addWidget(line)

        mode_layout = QHBoxLayout()
        deterministic_cb = QCheckBox("Deterministic")
        stochastic_cb = QCheckBox("Stochastic")
        deterministic_cb.setChecked(True if self.last_pv_upload_inputs.get("mode", "deterministic") == "deterministic" else False)
        stochastic_cb.setChecked(True if self.last_pv_upload_inputs.get("mode", "deterministic") == "stochastic" else False)


        mode_group = QButtonGroup(dialog)
        mode_group.setExclusive(True)
        mode_group.addButton(deterministic_cb)
        mode_group.addButton(stochastic_cb)

        mode_layout.addWidget(deterministic_cb)
        mode_layout.addWidget(stochastic_cb)
        frame_layout.addLayout(mode_layout)

        form_layout = QFormLayout()
        capex = QLineEdit(self.last_pv_upload_inputs.get("capex", ""))
        opex = QLineEdit(self.last_pv_upload_inputs.get("opex", ""))
        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)
        frame_layout.addLayout(form_layout)

        main_layout.addWidget(frame)

        upload_btn = QPushButton("Select CSV File")
        main_layout.addWidget(upload_btn, alignment=Qt.AlignRight)

        def pv_file_upload():
            selected_mode = "stochastic" if stochastic_cb.isChecked() else "deterministic"

            file_path, _ = QFileDialog.getOpenFileName(dialog, "Select PV CSV File", "", "CSV Files (*.csv)")
            if file_path:
                if selected_mode == "deterministic":
                    self.pv_uploaded_data = self.uploader.upload_pv_data(file_path)
                else:  
                    self.pv_uploaded_data = self.uploader.upload_pv_data_stochastic(file_path)

                self.last_pv_upload_inputs.update({
                    "capex": capex.text(),
                    "opex": opex.text(),
                    "mode": selected_mode
                })

                if selected_mode == "deterministic":
                    self.workspace_manager.update("Data", "PV Uploaded Data", self.pv_uploaded_data)
                    self.workspace_manager.update("Input", "PV Upload Inputs", self.last_pv_upload_inputs, coordinates=False)
                else:
                    self.workspace_manager.update("Data", "PV Uploaded Data (stochastic)", self.pv_uploaded_data)
                    self.workspace_manager.update("Input", "PV Upload Inputs (stochastic)", self.last_pv_upload_inputs, coordinates=False)

                self.workspace_manager.show_success("Uploaded PV data and economic inputs saved successfully!")
                dialog.accept()

        upload_btn.clicked.connect(pv_file_upload)

        dialog.exec()


    def _show_wind_upload_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Upload Wind Generation - CSV")
        dialog.setFixedSize(360, 360)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        frame = QFrame()
        theme.set_role(frame, "formCard")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(12, 12, 12, 12)
        frame_layout.setSpacing(10)

        label = QLabel("""
            <b>CSV Format:</b><br>
            - A header row, then 8760 rows representing hourly wind turbine output (one non-leap year). Columns separated by ; , or tab; other columns (e.g. time) are ignored.<br>
            - <u>Deterministic:</u> Single column named <i>wind_generation</i> in kWh (decimal “123.45”, or “123,45” when the separator is not a comma).<br>
            - <u>Stochastic:</u> 5 columns side-by-side named <i>wind_generation1</i>, <i>wind_generation2</i>, <i>wind_generation3</i>, <i>wind_generation4</i>, <i>wind_generation5</i>.<br>
        """)
        label.setWordWrap(True)
        frame_layout.addWidget(label)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        frame_layout.addWidget(line)

        mode_layout = QHBoxLayout()
        deterministic_cb = QCheckBox("Deterministic")
        stochastic_cb = QCheckBox("Stochastic")
    
        deterministic_cb.setChecked(self.last_wind_upload_inputs.get("mode", "deterministic") == "deterministic")
        stochastic_cb.setChecked(self.last_wind_upload_inputs.get("mode", "deterministic") == "stochastic")
    

        mode_group = QButtonGroup(dialog)
        mode_group.setExclusive(True)
        mode_group.addButton(deterministic_cb)
        mode_group.addButton(stochastic_cb)

        mode_layout.addWidget(deterministic_cb)
        mode_layout.addWidget(stochastic_cb)
        frame_layout.addLayout(mode_layout)

        form_layout = QFormLayout()
        capex = QLineEdit(self.last_wind_upload_inputs.get("capex", ""))
        opex = QLineEdit(self.last_wind_upload_inputs.get("opex", ""))
        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)
        frame_layout.addLayout(form_layout)

        main_layout.addWidget(frame)

        upload_btn = QPushButton("Select CSV File")
        main_layout.addWidget(upload_btn, alignment=Qt.AlignRight)

        def wind_file_upload():
            selected_mode = "stochastic" if stochastic_cb.isChecked() else "deterministic"

            file_path, _ = QFileDialog.getOpenFileName(dialog, "Select Wind CSV File", "", "CSV Files (*.csv)")
            if file_path:
                if selected_mode == "deterministic":
                    self.wind_uploaded_data = self.uploader.upload_wind_data(file_path)
                else:
                    self.wind_uploaded_data = self.uploader.upload_wind_data_stochastic(file_path)

                self.last_wind_upload_inputs.update({
                    "capex": capex.text(),
                    "opex": opex.text(),
                    "mode": selected_mode
                })

                if selected_mode == "deterministic":
                    self.workspace_manager.update("Data", "Wind Upload Data", self.wind_uploaded_data)
                    self.workspace_manager.update("Input", "Wind Upload Inputs", self.last_wind_upload_inputs, coordinates=False)
                else:
                    self.workspace_manager.update("Data", "Wind Upload Data (stochastic)", self.wind_uploaded_data)
                    self.workspace_manager.update("Input", "Wind Upload Inputs (stochastic)", self.last_wind_upload_inputs, coordinates=False)
                
                self.workspace_manager.show_success("Uploaded Wind data and economic inputs saved successfully!")
                dialog.accept()

        upload_btn.clicked.connect(wind_file_upload)
        dialog.exec()


    def _show_pv_fetch_popup(self):
            dialog = QDialog(self.parent)
            remove_qt_help_button(dialog)
            dialog.setWindowTitle("Fetch PV Input")
            dialog.setFixedSize(400, 420)
            dialog.setModal(True)
    
            main_layout = QVBoxLayout(dialog)
    
            # Help button row
            top_row = QHBoxLayout()
            top_row.setContentsMargins(0, 0, 0, 0)
            top_row.addStretch()
            help_btn = QPushButton("?")
            help_btn.setFixedSize(35, 35)
            help_btn.clicked.connect(lambda: self.show_pv_fetch_help(dialog))
            top_row.addWidget(help_btn)
            main_layout.addLayout(top_row)
    
            # Form layout
            input_frame = QFrame()
            theme.set_role(input_frame, "formCard")


            input_layout = QVBoxLayout(input_frame)
            input_layout.setContentsMargins(12, 12, 12, 12)
    
            form_layout = QFormLayout()
    
            # PV System Inputs
            dataset = lock_combobox(QComboBox())
            dataset.addItem(self.last_pv_fetch_inputs["dataset"])
            
            year = lock_combobox(QComboBox())
            year.addItem(self.last_pv_fetch_inputs["year"])
            capacity = QLineEdit(self.last_pv_fetch_inputs["capacity"])
            loss = QLineEdit(self.last_pv_fetch_inputs["loss"])
            tracking = QComboBox()
            tracking.addItems(["None", "Single-axis", "Dual-axis"])
            tracking.setCurrentText(self.last_pv_fetch_inputs["tracking"])
            tilt = QLineEdit(self.last_pv_fetch_inputs["tilt"])
            azimuth = QLineEdit(self.last_pv_fetch_inputs["azimuth"])
    
            form_layout.addRow("Dataset", dataset)
            form_layout.addRow("Year", year)
            form_layout.addRow("Capacity (kW)", capacity)
            form_layout.addRow("System loss (fraction)", loss)
            form_layout.addRow("Tracking", tracking)
            form_layout.addRow("Tilt (°)", tilt)
            form_layout.addRow("Azimuth (°)", azimuth)
    
            # Separator Line
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setFrameShadow(QFrame.Sunken)
            form_layout.addRow(line)
    
            capex = QLineEdit(self.last_pv_fetch_inputs["capex"])
            opex = QLineEdit(self.last_pv_fetch_inputs["opex"])
    
            form_layout.addRow("CapEX (€)", capex)
            form_layout.addRow("OpEX (€/year)", opex)
    
            input_layout.addLayout(form_layout)
            main_layout.addWidget(input_frame)
    
            last_pv_fetch_inputs = self.last_pv_fetch_inputs.copy()
    
            # Save Button
            save_btn = QPushButton("Save")
            theme.set_variant(save_btn, "primary")
            save_btn.setFixedWidth(80)
            save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
                self.last_pv_fetch_inputs.update({
                    "dataset": dataset.currentText(),
                    "year": year.currentText(),
                    "capacity": capacity.text(),
                    "loss": loss.text(),
                    "tracking": tracking.currentText(),
                    "tilt": tilt.text(),
                    "azimuth": azimuth.text(),
                    "capex": capex.text(),
                    "opex": opex.text()
                }),
                last_pv_fetch_inputs.update(self.last_pv_fetch_inputs),
                last_pv_fetch_inputs.update({
                    "latitude": str(self.lat),
                    "longitude": str(self.lon),
                    "capex": capex.text(),
                    "opex": opex.text()
                }),
                self.scraper.pv_inputs.update(self.last_pv_fetch_inputs),
                setattr(self, 'pv_fetch_data', self.scraper.fetch_pv()),
                self.workspace_manager.update("Input", "PV Fetch Inputs", last_pv_fetch_inputs),
                self.workspace_manager.update("Data", "PV Fetch Data", self.pv_fetch_data),
                self.workspace_manager.show_success("PV fetch inputs and data saved successfully!"),
                dialog.accept()
            ))
            main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
            dialog.exec()
        

    def show_pv_fetch_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Fetch PV - Input Help")
        dlg.setFixedSize(350, 260)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Fetch PV - Input Help</b><br><br>
            <b>Dataset:</b> Source of solar irradiance data.<br>
            <b>Year:</b> Simulation year matching dataset.<br>
            <b>Capacity:</b> Installed PV capacity in kW.<br>
            <b>System loss:</b> Fractional loss in the system (e.g. due to wiring, inverter).<br>
            <b>Tracking:</b> Type of PV panel tracking (None, Single, Dual-axis).<br>
            <b>Tilt / Azimuth:</b> Orientation angles of the PV system.<br>
            <b>CapEx / OpEx:</b> Purchase of long-term assets / ongoing, day-to-day operational costs<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

        dlg.exec()

    def _show_wind_fetch_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Fetch Wind Input")
        dialog.setFixedSize(400, 390)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_wind_fetch_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")

        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        dataset = lock_combobox(QComboBox())
        dataset.addItem("MERRA-2 (global)")
        
        year = lock_combobox(QComboBox())
        year.addItem("2023")

        capacity = QLineEdit(self.last_wind_fetch_inputs["capacity"])
        hub_height = QLineEdit(self.last_wind_fetch_inputs["hub_height"])
        hub_height.setValidator(QIntValidator(10, 150))
        hub_height.setToolTip("Enter a hub height between 10 and 150 meters.")


        form_layout.addRow("Dataset", dataset)
        form_layout.addRow("Year", year)
        form_layout.addRow("Capacity (kW)", capacity)
        form_layout.addRow("Hub height (m)", hub_height)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        capex = QLineEdit(self.last_wind_fetch_inputs.get("capex", ""))
        opex = QLineEdit(self.last_wind_fetch_inputs.get("opex", ""))
        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        last_wind_fetch_inputs = self.last_wind_fetch_inputs.copy()

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.setFixedWidth(80)
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self.last_wind_fetch_inputs.update({
                "dataset": dataset.currentText(),
                "year": year.currentText(),
                "capacity": capacity.text(),
                "hub_height": hub_height.text(),
                "turbine_model": self.last_wind_fetch_inputs.get("turbine_model", "Vestas V90 2000"),

                "capex": capex.text(),
                "opex": opex.text()
            }),
            last_wind_fetch_inputs.update(self.last_wind_fetch_inputs),
            last_wind_fetch_inputs.update({
                "latitude": str(self.lat),
                "longitude": str(self.lon)
            }),
            self.scraper.wind_inputs.update(last_wind_fetch_inputs),
            setattr(self, 'wind_fetch_data', self.scraper.fetch_wind()),
            self.workspace_manager.update("Input", "Wind Fetch Inputs", self.last_wind_fetch_inputs),
            self.workspace_manager.update("Data", "Wind Fetch Data", self.wind_fetch_data),
            self.workspace_manager.show_success("Wind inputs and data saved successfully!"),
            dialog.accept()
        ))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def show_wind_fetch_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Fetch Wind - Input Help")
        dlg.setFixedSize(350, 300)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Fetch Wind - Input Help</b><br><br>
            <b>Dataset:</b> Select the meteorological dataset used for wind speeds.<br>
            <b>Year:</b> Choose the year corresponding to available weather data.<br>
            <b>Capacity:</b> Rated power output of the wind turbine.<br>
            <b>Hub height:</b> Height above ground at which the rotor is mounted. Enter values between 10-150 meters.<br>
            <b>Turbine model:</b> Select a predefined wind turbine model for simulation.<br>
            <b>CapEx / OpEx:</b> Purchase of long-term assets / ongoing, day-to-day operational costs<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

        dlg.exec()


    def show_heatpump_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Heat Pump Input")
        dialog.setFixedSize(400, 330)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_heatpump_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        heating_capacity = QLineEdit(self.last_heatpump_inputs["heating_capacity"])
        cooling_capacity = QLineEdit(self.last_heatpump_inputs["cooling_capacity"])
        cop = QLineEdit(self.last_heatpump_inputs["cop"])
        eer = QLineEdit(self.last_heatpump_inputs["eer"])

        form_layout.addRow("Heating Capacity (kW)", heating_capacity)
        form_layout.addRow("Cooling Capacity (kW)", cooling_capacity)
        form_layout.addRow("COP", cop)
        form_layout.addRow("EER", eer)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        capex = QLineEdit(self.last_heatpump_inputs.get("capex", ""))
        opex = QLineEdit(self.last_heatpump_inputs.get("opex", ""))
        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.setFixedWidth(80)
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_heatpump_data(
            heating_capacity, cooling_capacity, cop, eer, capex, opex, dialog
        ))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec()

    def _save_heatpump_data(self, heating_capacity, cooling_capacity, cop, eer, capex, opex, dialog):
        fields = {
            "Heating Capacity (kW)": heating_capacity.text(),
            "Cooling Capacity (kW)": cooling_capacity.text(),
            "COP": cop.text(),
            "EER": eer.text(),
            "capex": capex.text(),
            "opex": opex.text()
        }

        self.validate.validate_heat_pump(fields)

        self.last_heatpump_inputs.update({
            "heating_capacity": heating_capacity.text(),
            "cooling_capacity": cooling_capacity.text(),
            "cop": cop.text(),
            "eer": eer.text(),
            "capex": capex.text(),
            "opex": opex.text()
        })

        self.workspace_manager.update("Input", "Heat Pump Inputs", self.last_heatpump_inputs, coordinates= False)
        self.workspace_manager.show_success("Heat pump inputs saved successfully!")
        dialog.accept()

    def show_heatpump_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Heat Pump Input - Help")
        dlg.setFixedSize(350, 260)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Heat Pump - Input Help</b><br><br>
            <b>Heating capacity:</b> Maximum output when heating.<br>
            <b>Cooling capacity:</b> Maximum output when cooling.<br>
            <b>COP:</b> Efficiency during heating (Coefficient of Performance).<br>
            <b>EER:</b> Efficiency during cooling (Energy Efficiency Ratio).<br>
            <b>CapEx / OpEx:</b> Purchase of long-term assets / ongoing, day-to-day operational costs<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def _show_solar_collector_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Solar Collector Input")
        dialog.setFixedSize(400, 500)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_solar_collector_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        dataset = QComboBox()
        dataset.addItem(self.last_solar_collector_inputs["dataset"])
        lock_combobox(dataset)
        
        year = QComboBox()
        year.addItem(self.last_solar_collector_inputs["year"])
        lock_combobox(year)

        area = QLineEdit(self.last_solar_collector_inputs["area"])
        loss = QLineEdit(self.last_solar_collector_inputs["loss"])
        tracking = QComboBox()
        tracking.addItems(["None", "Single-axis", "Dual-axis"])
        tracking.setCurrentText(self.last_solar_collector_inputs["tracking"])
        tilt = QLineEdit(self.last_solar_collector_inputs["tilt"])
        azimuth = QLineEdit(self.last_solar_collector_inputs["azimuth"])
        water_temp = QLineEdit(self.last_solar_collector_inputs.get("water_temp", "45"))
        
        form_layout.addRow("Dataset", dataset)
        form_layout.addRow("Year", year)
        form_layout.addRow("Area (m\u00b2)", area)
        form_layout.addRow("Loop heat loss (fraction)", loss)
        form_layout.addRow("Tracking", tracking)
        form_layout.addRow("Tilt (°)", tilt)
        form_layout.addRow("Azimuth (°)", azimuth)
        form_layout.addRow("Heating water temperature (°C)", water_temp)
        
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)
        
        capex = QLineEdit(self.last_solar_collector_inputs["capex"])
        opex = QLineEdit(self.last_solar_collector_inputs["opex"])
        
        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)
        
        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.setFixedWidth(80)
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_solar_collector_inputs(
                            dialog, dataset, year,
                            area, loss, tracking,
                            tilt, azimuth, capex, opex, water_temp))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def _save_solar_collector_inputs(self, dialog, dataset, year, area, loss, tracking, tilt, azimuth, capex, opex,
                                     water_temp):
        self.last_solar_collector_inputs.update({
            "dataset": dataset.currentText(),
            "year": year.currentText(),
            "area": area.text(),
            "loss": loss.text(),
            "tracking": tracking.currentText(),
            "tilt": tilt.text(),
            "azimuth": azimuth.text(),
            "water_temp": water_temp.text(),
            "capex": capex.text(),
            "opex": opex.text()
        })

        last_solar_collector_inputs = self.last_solar_collector_inputs.copy()
        last_solar_collector_inputs.update({
            "latitude": str(self.lat),
            "longitude": str(self.lon),
            "capex": capex.text(),
            "opex": opex.text()
        })

        self.scraper.pv_inputs.update(self.last_solar_collector_inputs)
        dialog.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)

        saved_parent = self.scraper.parent
        self.scraper.parent = None

        def do_fetch():
            return self.scraper.fetch_radiance()

        def on_done(data, err):
            self.scraper.parent = saved_parent
            QApplication.restoreOverrideCursor()
            dialog.setEnabled(True)
            if data is None:
                QMessageBox.critical(dialog, "Fetch Error",
                    "Failed to fetch solar irradiance data from Renewables.ninja.\n"
                    "Check your API key and internet connection." + _fetch_reason(err, getattr(self, "scraper", None)))
                return
            self.solar_radiance_data = data
            self.solar_collector_data = self.simulator.solar_collector_simulator(
                last_solar_collector_inputs, data)
            self.workspace_manager.update("Input", "Solar Collector Inputs", last_solar_collector_inputs)
            self.workspace_manager.update("Data", "Solar Collector Data", self.solar_collector_data)
            self.workspace_manager.show_success("Solar Collector inputs and data saved successfully!")
            dialog.accept()

        self._worker = _FetchWorker(do_fetch)
        self._worker.done.connect(on_done)
        self._worker.start()

    def show_solar_collector_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Solar Collector - Input Help")
        dlg.setFixedSize(380, 400)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Solar Collector - Input Help</b><br><br>
            <b>Area:</b> Aperture area of the solar collector (m²).<br>
            <b>Loop heat loss:</b> Share of the collector heat lost in the pipes and the heat exchanger before it
            reaches the buffer tank (0.1 = 10 %). The tank's own heat loss is set in the buffer tank dialog.<br>
            <b>Tracking:</b> Type of collector tracking (None, Single, Dual-axis).<br>
            <b>Tilt / Azimuth:</b> Orientation angles of the collector.<br>
            <b>Heating water temperature:</b> Mean temperature of the water in the collector (°C).
            45 °C for radiators, 35 °C for floor heating. Efficiency = 0.8 − 3.98 · (water − outdoor
            temperature) / irradiance, so a colder day or hotter water gives less heat.<br>
            <b>CapEx / OpEx:</b> Purchase of long-term assets / ongoing, day-to-day operational costs<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()


class StoragePopupHandler:
    last_battery_inputs = {
        "capacity": "1",
        "efficiency": "90",
        "rated_power": "0.5",
        "capex": "1000"
    }

    last_buffer_tank_inputs = {
        "capacity": "1",
        "rated power": "1",
        "loss per day": "1",
        "capex": "1000",
        "opex": "200"
        }


    def __init__(self, parent, toolbar, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.validate = Technology(self.parent)
        self.workspace_manager = workspace_manager

    _menu_style = theme.MENU_QSS

    def show_popup(self, pos=None):
        popup = QFrame(self.parent)
        popup.setWindowFlags(Qt.Popup)
        popup.setFixedWidth(230)
        popup.setStyleSheet(StoragePopupHandler._menu_style)
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(QLabel("ELECTRICITY STORAGE"))
        bat_btn = QPushButton("Battery")
        layout.addWidget(bat_btn)

        layout.addWidget(QLabel("THERMAL STORAGE"))
        buf_btn = QPushButton("Buffer Tank")
        layout.addWidget(buf_btn)

        popup.adjustSize()
        if pos:
            popup.move(pos)
        popup.show()

        bat_btn.clicked.connect(lambda: (popup.close(), self._show_battery_popup()))
        buf_btn.clicked.connect(lambda: (popup.close(), self._show_buffer_tank_popup()))

    def _show_battery_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Battery Input")
        dialog.setFixedSize(400, 270)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self._show_battery_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        capacity = QLineEdit(self.last_battery_inputs["capacity"])
        efficiency = QLineEdit(self.last_battery_inputs["efficiency"])
        rated_power = QLineEdit(self.last_battery_inputs["rated_power"])

        form_layout.addRow("Capacity (kWh)", capacity)
        form_layout.addRow("Efficiency (%)", efficiency)
        form_layout.addRow("Rated Power (kW)", rated_power)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        capex = QLineEdit(self.last_battery_inputs.get("capex", ""))
        form_layout.addRow("CapEX (€)", capex)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.setFixedWidth(80)
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self._save_battery_data(capacity, efficiency, rated_power, capex, dialog)
        ))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec()

    def _save_battery_data(self, capacity, efficiency, rated_power, capex, dialog):
        fields = {
            "Capacity (kWh)": capacity.text(),
            "Efficiency (%)": efficiency.text(),
            "Rated Power (kW)": rated_power.text(),
            "CapEX (€)": capex.text()
        }

        self.validate.validate_battery(fields)

        self.last_battery_inputs.update({
            "capacity": capacity.text(),
            "efficiency": efficiency.text(),
            "rated_power": rated_power.text(),
            "capex": capex.text()
        })

        self.workspace_manager.update("Input", "Battery Inputs", self.last_battery_inputs, coordinates=False)
        self.workspace_manager.show_success("Battery inputs saved successfully!")
        dialog.accept()

    def _show_battery_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Battery - Input Help")
        dlg.setFixedSize(350, 260)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Battery - Input Help</b><br><br>
            <b>Capacity:</b> Total energy the battery can store.<br>
            <b>Efficiency:</b> Charge and discharge efficiency in % (applied once when charging and once when discharging: 90 % gives 81 % round trip).<br>
            <b>Rated Power:</b> Maximum charge/discharge power.<br>
            <b>CapEx:</b> Purchase of long-term assets.<br>
            <br>
            <b>Battery CapEx is counted double due to lifespan!</b><br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

        dlg.exec()

    def _show_buffer_tank_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Buffer Tank Input")
        dialog.setFixedSize(400, 310)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self._show_buffer_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        capacity = QLineEdit(self.last_buffer_tank_inputs["capacity"])
        # heat loss in % per day (decided 1 %/day); replaces the old "retention factor %/h" (98 = 38 %/day lost)
        retention = QLineEdit(self.last_buffer_tank_inputs.get("loss per day", "1"))
        rated_power = QLineEdit(self.last_buffer_tank_inputs["rated power"])

        form_layout.addRow("Capacity (kWh)", capacity)
        form_layout.addRow("Rated Power (kW-thermal)", rated_power)
        form_layout.addRow("Heat loss (%/day)", retention)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        capex = QLineEdit(self.last_buffer_tank_inputs.get("capex", ""))
        opex = QLineEdit(self.last_buffer_tank_inputs.get("opex", ""))
        form_layout.addRow("CapEX (€)", capex)
        form_layout.addRow("OpEX (€/year)", opex)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.setFixedWidth(80)
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_buffer_data(capacity, rated_power, retention, capex, opex, dialog))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec()

    def _save_buffer_data(self, capacity, rated_power, retention, capex, opex, dialog):
        fields = {
            "Capacity (kWh)": capacity.text(),
            "Rated Power (kW-thermal)": rated_power.text(),
            "Heat loss (%/day)": retention.text(),
            "CapEX (€)": capex.text(),
            "OpEX (€/year)": opex.text()
        }

        self.validate.validate_buffer_tank(fields)

        self.last_buffer_tank_inputs.update({
            "capacity": capacity.text(),
            "rated power": rated_power.text(),
            "loss per day": retention.text(),
            "capex": capex.text(),
            "opex": opex.text()
        })

        self.workspace_manager.update("Input", "Buffer Tank Inputs", self.last_buffer_tank_inputs, coordinates=False)
        self.workspace_manager.show_success("Buffer tank inputs saved successfully!")
        dialog.accept()

    def _show_buffer_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Buffer Tank - Input Help")
        dlg.setFixedSize(350, 260)

        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Buffer Tank - Input Help</b><br><br>
            <b>Capacity:</b> Thermal energy capacity of the buffer tank.<br>
            <b>Rated Power:</b> Maximum thermal charge/discharge rate.<br>
            <b>Heat loss:</b> Share of the stored heat lost per day (default 1 %/day).<br>
            <b>CapEx / OpEx:</b> Purchase of long-term assets / ongoing, day-to-day operational costs<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

        dlg.exec()



class ThermalElectricityDemandPopupHandler:

    last_thermal_and_electricity_demand_inputs = {
        "year": "2023", "heating_threshold": "14", "cooling_threshold": "20",
        "base_power": "0", "heating_power": "0.3", "cooling_power": "0.15",
        "smoothing": "0.5", "solar_gains": "0.012", "wind_chill": "-0.2", "humidity_discomfort": "0.05"
    }

    def __init__(self, parent, lat, lon, workspace_manager):
        self.parent = parent
        self.lat = lat
        self.lon = lon
        api_key = get_ninja_api_key()
        if not api_key:
            _warn_missing_key_once(self.parent)   # carry on, see GenerationPopupHandler (DATA-03)

        
        self.scraper = NinjaScraper(
            api_key=api_key,
            lat=self.lat,
            lon=self.lon,
            demand_inputs = self.last_thermal_and_electricity_demand_inputs,
            parent=self.parent
        )
        self.thermal_and_electricity_data = None
        self.workspace_manager = workspace_manager

    def show_popup(self, pos=None):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Heating and Cooling + Electricity Demand Input")
        dialog.setWindowIcon(QIcon(resource_path("Ninja_renewables.png")))
        dialog.setFixedSize(400, 460)
        dialog.setModal(True)

        main_layout = QVBoxLayout(dialog)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        # Form layout
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        dataset = QComboBox(); dataset.addItem("MERRA-2 (global)")
        year = QComboBox(); year.addItem("2023"); year.setCurrentText(self.last_thermal_and_electricity_demand_inputs["year"])
        heating = QLineEdit(self.last_thermal_and_electricity_demand_inputs["heating_threshold"])
        cooling = QLineEdit(self.last_thermal_and_electricity_demand_inputs["cooling_threshold"])
        base = QLineEdit(self.last_thermal_and_electricity_demand_inputs["base_power"])
        heat_pow = QLineEdit(self.last_thermal_and_electricity_demand_inputs["heating_power"])
        cool_pow = QLineEdit(self.last_thermal_and_electricity_demand_inputs["cooling_power"])
        smoothing = QLineEdit(self.last_thermal_and_electricity_demand_inputs["smoothing"])
        solar = QLineEdit(self.last_thermal_and_electricity_demand_inputs["solar_gains"])
        wind = QLineEdit(self.last_thermal_and_electricity_demand_inputs["wind_chill"])
        humidity = QLineEdit(self.last_thermal_and_electricity_demand_inputs["humidity_discomfort"])

        form_layout.addRow("Dataset", dataset)
        form_layout.addRow("Year", year)
        form_layout.addRow("Heating threshold (°C)", heating)
        form_layout.addRow("Cooling threshold (°C)", cooling)
        form_layout.addRow("Base Power (kW)", base)
        form_layout.addRow("Heating Power (kW/°C)", heat_pow)
        form_layout.addRow("Cooling Power (kW/°C)", cool_pow)
        form_layout.addRow("Smoothing (1/days)", smoothing)
        form_layout.addRow("Solar gains (°C per W/m²)", solar)
        form_layout.addRow("Wind chill (°C per m/s)", wind)
        form_layout.addRow("Humidity discomfort (°C per g/kg)", humidity)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        last_thermal_and_electricity_demand_inputs = self.last_thermal_and_electricity_demand_inputs.copy()

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self.last_thermal_and_electricity_demand_inputs.update({
                "year": year.currentText(),
                "heating_threshold": heating.text(),
                "cooling_threshold": cooling.text(),
                "base_power": base.text(),
                "heating_power": heat_pow.text(),
                "cooling_power": cool_pow.text(),
                "smoothing": smoothing.text(),
                "solar_gains": solar.text(),
                "wind_chill": wind.text(),
                "humidity_discomfort": humidity.text()
            }),
            last_thermal_and_electricity_demand_inputs.update(self.last_thermal_and_electricity_demand_inputs),
            last_thermal_and_electricity_demand_inputs.update({
                "latitude": str(self.lat),
                "longitude": str(self.lon)
            }),
            self.scraper.demand_inputs.update(self.last_thermal_and_electricity_demand_inputs),
            setattr(self, 'thermal_and_electricity_data', self.scraper.fetch_demand()),

            self.workspace_manager.update("Input", "Thermal+Electricity Demand Inputs",last_thermal_and_electricity_demand_inputs),
            self.workspace_manager.update("Data", "Thermal+Electricity Demand Data", self.thermal_and_electricity_data),
            self.workspace_manager.show_success("Heating, cooling and electricity demand inputs and data saved!"),
            dialog.accept()
        ))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def show_help(self, parent):
        dlg = QDialog(parent) 
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Heating and Cooling + Electricity Demand - Input Help")
        dlg.setFixedSize(350, 300)
        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Heating and cooling + electricity demand Input Help</b><br><br>
            <b>Dataset:</b> Source of weather data.<br>
            <b>Year:</b> Simulation year (must match dataset availability).<br>
            <b>Heating/Cooling threshold:</b> Temperature below/above which demand is triggered.<br>
            <b>Base Power:</b> Constant demand regardless of temperature.<br>
            <b>Heating/Cooling Power:</b> Additional demand per degree difference from threshold.<br>
            <b>Smoothing:</b> How fast the system responds (higher = slower).<br>
            <b>Solar gains:</b> How much solar radiation adds heat (it lowers the heating demand).<br>
            <b>Wind chill:</b> Cooling effect of wind.<br>
            <b>Humidity discomfort:</b> Perceived temperature increase per unit humidity.<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight); dlg.exec()


class ThermalDemandPopupHandler:
    last_yearly_thermal_demand_inputs = {
        "year": "2023", "heating_threshold": "20", "cooling_threshold": "25",
        "annual_heating": "2000", "annual_cooling": "1000"
    }

    last_monthly_thermal_demand_inputs = {
        "dataset": "MERRA-2 (global)", "year": "2023",
        "heating_threshold": "20", "cooling_threshold": "25"
    }
    for i in range(1, 13):
        last_monthly_thermal_demand_inputs[f"month_{i}_heating"] = ""
        last_monthly_thermal_demand_inputs[f"month_{i}_cooling"] = ""


    def __init__(self, parent, toolbar, lat, lon, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.lat = lat
        self.lon = lon
        self.uploader = DataUpload(parent)
        self.thermal_uploaded_data = None
        self.thermal_simulator = ThermalDemandSimulator(parent=self.parent, lat=self.lat, lon=self.lon)
        self.heating_demand_data_yearly = None
        self.cooling_demand_data_yearly = None
        self.heating_demand_data_monthly = None
        self.cooling_demand_data_monthly = None
        self.workspace_manager = workspace_manager

    def show_popup(self, pos=None):
        popup = QFrame(self.parent)
        popup.setWindowFlags(Qt.Popup)
        popup.setFixedWidth(260)
        popup.setStyleSheet(theme.MENU_QSS)
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 2, 0, 6)
        layout.setSpacing(0)

        layout.addWidget(QLabel("HEATING & COOLING DEMAND"))
        simulate_btn = QPushButton("Simulate (yearly or monthly totals)")
        simulate_btn.clicked.connect(lambda: (popup.close(), self._show_input_method_popup()))
        layout.addWidget(simulate_btn)

        upload_btn = QPushButton("Upload CSV")
        upload_btn.clicked.connect(lambda: (popup.close(), self.show_upload_popup()))
        layout.addWidget(upload_btn)
        popup.adjustSize()

        if pos:
            popup.move(pos)

        QApplication.instance().installEventFilter(self.parent)
        popup.show()

    def _show_input_method_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Heating and Cooling Demand Input Method")
        dialog.setFixedSize(250, 150)
        layout = QVBoxLayout(dialog)

        yearly_btn = QPushButton("Yearly input")
        monthly_btn = QPushButton("Monthly input")

        yearly_btn.clicked.connect(lambda: (dialog.close(), self.show_yearly_input()))
        monthly_btn.clicked.connect(lambda: (dialog.close(), self.show_monthly_input()))

        layout.addWidget(yearly_btn)
        layout.addWidget(monthly_btn)

        dialog.exec()

    def show_yearly_input(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Simulate Yearly Heating and Cooling Input")
        dialog.setFixedSize(400, 370)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_help_popup(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Form layout
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")

        
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        dataset_combo = QComboBox(); dataset_combo.addItem("MERRA-2 (global)")
        lock_combobox(dataset_combo)
        
        year_combo = QComboBox(); year_combo.addItem("2023")
        year_combo.setCurrentText(self.last_yearly_thermal_demand_inputs["year"])
        lock_combobox(year_combo)

        heating_input = QLineEdit(self.last_yearly_thermal_demand_inputs["heating_threshold"])
        cooling_input = QLineEdit(self.last_yearly_thermal_demand_inputs["cooling_threshold"])
        annual_heating = QLineEdit(self.last_yearly_thermal_demand_inputs["annual_heating"])
        annual_cooling = QLineEdit(self.last_yearly_thermal_demand_inputs["annual_cooling"])

        form_layout.addRow("Dataset", dataset_combo)
        form_layout.addRow("Year", year_combo)
        form_layout.addRow("Heating threshold (°C)", heating_input)
        form_layout.addRow("Cooling threshold (°C)", cooling_input)
        form_layout.addRow("Annual heating (kWh)", annual_heating)
        form_layout.addRow("Annual cooling (kWh)", annual_cooling)


        input_layout.addLayout(form_layout)
        layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_yearly(
            year_combo.currentText(), heating_input.text(), cooling_input.text(),
            annual_heating.text(), annual_cooling.text(), dialog
        ))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def _save_yearly(self, year, heating, cooling, annual_heat, annual_cool, dialog):
        self.last_yearly_thermal_demand_inputs.update({
            "year": year,
            "heating_threshold": heating,
            "cooling_threshold": cooling,
            "annual_heating": annual_heat,
            "annual_cooling": annual_cool
        })
        last_yearly_thermal_demand_inputs = self.last_yearly_thermal_demand_inputs.copy()
        last_yearly_thermal_demand_inputs.update({
            "latitude": str(self.lat),
            "longitude": str(self.lon)
        })
        self.heating_demand_data_yearly, self.cooling_demand_data_yearly = self.thermal_simulator.simulate_yearly(
            self.last_yearly_thermal_demand_inputs
        )

        self.workspace_manager.update("Input", "Yearly Thermal Inputs", last_yearly_thermal_demand_inputs)
        self.workspace_manager.update("Data", "Yearly Heating Data", self.heating_demand_data_yearly)
        self.workspace_manager.update("Data", "Yearly Cooling Data", self.cooling_demand_data_yearly)
        self.workspace_manager.show_success("Yearly heating/cooling inputs and data saved successfully!")

        dialog.accept()

    def show_monthly_input(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Simulate Monthly Heating and Cooling Input")
        dialog.setFixedSize(400, 500)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self._show_monthly_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Form layout
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        dataset_combo = QComboBox()
        dataset_combo.addItem("MERRA-2 (global)")
        dataset_combo.setCurrentText(self.last_monthly_thermal_demand_inputs.get("dataset", "MERRA-2 (global)"))
        lock_combobox(dataset_combo)
        
        year_combo = QComboBox()
        year_combo.addItem("2023")
        year_combo.setCurrentText(self.last_monthly_thermal_demand_inputs.get("year", "2023"))
        lock_combobox(year_combo)


        heating_threshold = QLineEdit(self.last_monthly_thermal_demand_inputs.get("heating_threshold"))
        cooling_threshold = QLineEdit(self.last_monthly_thermal_demand_inputs.get("cooling_threshold"))

        form_layout.addRow("Dataset", dataset_combo)
        form_layout.addRow("Year", year_combo)
        form_layout.addRow("Heating threshold (°C)", heating_threshold)
        form_layout.addRow("Cooling threshold (°C)", cooling_threshold)

        input_layout.addLayout(form_layout)
        layout.addWidget(input_frame)

        scroll_content = QWidget()
        scroll_form = QFormLayout(scroll_content)

        self.monthly_inputs = {}
        for i in range(12):
            m = i + 1
            h_key = f"month_{m}_heating"
            c_key = f"month_{m}_cooling"
            h_field = QLineEdit(self.last_monthly_thermal_demand_inputs.get(h_key, ""))
            c_field = QLineEdit(self.last_monthly_thermal_demand_inputs.get(c_key, ""))
            self.monthly_inputs[h_key] = h_field
            self.monthly_inputs[c_key] = c_field
            scroll_form.addRow(f"Month {m} - Heating (kWh)", h_field)
            scroll_form.addRow(f"Month {m} - Cooling (kWh)", c_field)

        scroll_frame = QFrame()
        theme.set_role(scroll_frame, "formCard")

        scroll_frame_layout = QVBoxLayout(scroll_frame)
        scroll_frame_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(scroll_content)
        scroll.setStyleSheet("background-color: white;")
        scroll_frame_layout.addWidget(scroll)
        
        layout.addWidget(scroll_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_monthly(
            dataset_combo.currentText(), year_combo.currentText(),
            heating_threshold.text(), cooling_threshold.text(), dialog
        ))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.setLayout(layout)
        dialog.exec()

    def _save_monthly(self, dataset, year, heating_thr, cooling_thr, dialog):
        self.last_monthly_thermal_demand_inputs.update({
            "dataset": dataset,
            "year": year,
            "heating_threshold": heating_thr,
            "cooling_threshold": cooling_thr
        })


        for key, widget in self.monthly_inputs.items():
            self.last_monthly_thermal_demand_inputs[key] = widget.text()

        last_monthly_thermal_demand_inputs = self.last_monthly_thermal_demand_inputs
        last_monthly_thermal_demand_inputs.update({
            "latitude": str(self.lat),
            "longitude": str(self.lon)
        })

        # Validate API key on main thread before going async
        from greenadvise.services.config import get_ninja_api_key, _config_path as _cp
        if not get_ninja_api_key():
            QMessageBox.warning(dialog, "Missing API Key",
                f"Please set your Renewables.ninja API key in:\n\n{_cp()}\n\nunder 'ninja_api_key'.")
            return

        dialog.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)

        inputs_snapshot = last_monthly_thermal_demand_inputs

        def do_fetch():
            return self.thermal_simulator.simulate_monthly(self.last_monthly_thermal_demand_inputs)

        def on_done(result, err):
            QApplication.restoreOverrideCursor()
            dialog.setEnabled(True)
            if result is None:
                QMessageBox.critical(dialog, "Fetch Error",
                    "Failed to fetch temperature data from Renewables.ninja.\n"
                    "Check your API key and internet connection." + _fetch_reason(err, getattr(self, "scraper", None)))
                return
            self.heating_demand_data_monthly, self.cooling_demand_data_monthly = result
            self.workspace_manager.update("Input", "Monthly Thermal Inputs", inputs_snapshot)
            self.workspace_manager.update("Data", "Monthly Heating Data", self.heating_demand_data_monthly)
            self.workspace_manager.update("Data", "Monthly Cooling Data", self.cooling_demand_data_monthly)
            self.workspace_manager.show_success("Monthly heating/cooling inputs and data saved successfully!")
            dialog.accept()

        self._worker = _FetchWorker(do_fetch)
        self._worker.done.connect(on_done)
        self._worker.start()

    def show_upload_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Upload Thermal Demand - CSV")
        dialog.setFixedSize(360, 360)

        main_layout = QVBoxLayout(dialog)

        # Framed section (instructions + form)
        frame = QFrame()
        theme.set_role(frame, "formCard")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(12, 12, 12, 12)
        frame_layout.setSpacing(10)

        # Instruction label (deterministic + stochastic)
        description = QLabel("""
            <b>CSV Format:</b><br>
            - A header row, then 8760 rows representing hourly thermal demand (one non-leap year). Columns separated by ; , or tab; other columns (e.g. time) are ignored.<br>
            - <u>Deterministic:</u> Two columns named <i>heating_demand</i> and <i>cooling_demand</i> in kWh (decimal “123.45”, or “123,45” when the separator is not a comma).<br>
            - <u>Stochastic:</u> 10 columns side-by-side named
              <i>heating_demand1</i> … <i>heating_demand5</i> and
              <i>cooling_demand1</i> … <i>cooling_demand5</i> (each column has 8760 values).<br>
        """)
        description.setWordWrap(True)
        frame_layout.addWidget(description)

        # Separator line
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        frame_layout.addWidget(line)

        # Mode selection: Deterministic vs Stochastic
        mode_layout = QHBoxLayout()
        deterministic_cb = QCheckBox("Deterministic")
        stochastic_cb = QCheckBox("Stochastic")

        if not hasattr(self, "last_thermal_upload_inputs") or self.last_thermal_upload_inputs is None:
            self.last_thermal_upload_inputs = {}

        deterministic_cb.setChecked(self.last_thermal_upload_inputs.get("mode", "deterministic") == "deterministic")
        stochastic_cb.setChecked(self.last_thermal_upload_inputs.get("mode", "deterministic") == "stochastic")


        mode_group = QButtonGroup(dialog)
        mode_group.setExclusive(True)
        mode_group.addButton(deterministic_cb)
        mode_group.addButton(stochastic_cb)

        mode_layout.addWidget(deterministic_cb)
        mode_layout.addWidget(stochastic_cb)
        frame_layout.addLayout(mode_layout)

        main_layout.addWidget(frame)

        upload_btn = QPushButton("Select CSV File")
        main_layout.addWidget(upload_btn, alignment=Qt.AlignRight)

        def thermal_file_upload():
            selected_mode = "stochastic" if stochastic_cb.isChecked() else "deterministic"

            file_path, _ = QFileDialog.getOpenFileName(dialog, "Select CSV", "", "CSV Files (*.csv)")
            if file_path:
                # Call correct uploader based on mode
                if selected_mode == "deterministic":
                    self.thermal_uploaded_data = self.uploader.upload_thermal_demand_data(file_path)
                    # Expecting 2 columns -> split into heating/cooling like before
                    self.heating_uploaded_data = self.thermal_uploaded_data[0]
                    self.cooling_uploaded_data = self.thermal_uploaded_data[1]
                else:
                    self.thermal_uploaded_data = self.uploader.upload_thermal_demand_data_stochastic(file_path)

                    self.heating_uploaded_data = self.thermal_uploaded_data[0:5]
                    self.cooling_uploaded_data = self.thermal_uploaded_data[5:]

                # Save last inputs including mode
                self.last_thermal_upload_inputs.update({
                    "mode": selected_mode
                })

                # Workspace updates
                if selected_mode == "deterministic":
                    self.workspace_manager.update("Data", "Uploaded Heating Data", self.heating_uploaded_data)
                    self.workspace_manager.update("Data", "Uploaded Cooling Data", self.cooling_uploaded_data)
                    self.workspace_manager.update("Input", "Thermal Upload Inputs", self.last_thermal_upload_inputs, coordinates=False)
                else:
                    self.workspace_manager.update("Data", "Uploaded Heating Data (stochastic)",self.heating_uploaded_data)
                    self.workspace_manager.update("Data", "Uploaded Cooling Data (stochastic)", self.cooling_uploaded_data)
                    self.workspace_manager.update("Input", "Thermal Upload Inputs (stochastic)", self.last_thermal_upload_inputs, coordinates=False)

                self.workspace_manager.show_success("Uploaded Thermal data saved successfully!")
                dialog.accept()

        upload_btn.clicked.connect(thermal_file_upload)
        dialog.exec()


    def show_help_popup(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Simulate Yearly Heating and Cooling Demand Input - Help")
        dlg.setFixedSize(350, 300)
        layout = QVBoxLayout(dlg)
        help_text = QLabel("""
            <b>Simulate heating and cooling demand – Input Help</b><br><br>
            <b>Dataset:</b> The weather dataset used for simulation.<br>
            <b>Year:</b> The simulation year (must match dataset availability).<br>
            <b>Heating threshold:</b> Outdoor temperature below which heating is needed.<br>
            <b>Cooling threshold:</b> Outdoor temperature above which cooling is needed.<br>
            <b>Annual heating:</b> Estimated annual heating energy demand.<br>
            <b>Annual cooling:</b> Estimated annual cooling energy demand.<br>
        """)
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def _show_monthly_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Simulate Monthly Heating and Cooling Demand Input - Help")
        dlg.setFixedSize(350, 260)
        layout = QVBoxLayout(dlg)
        help_text = QLabel("""
            <b>Simulate heating and cooling demand – Input Help</b><br><br>
            <b>Dataset:</b> The weather dataset used for simulation.<br>
            <b>Year:</b> The simulation year (must match dataset availability).<br>
            <b>Heating threshold:</b> Outdoor temperature below which heating is needed.<br>
            <b>Cooling threshold:</b> Outdoor temperature above which cooling is needed.<br>
            Enter estimated heating and cooling demand for each month.<br>
        """)
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()


class ElectricityDemandPopupHandler:
    last_yearly_electricity_demand_inputs = {
        "annual_demand": "3000", "morning_peak": "7", "evening_peak": "19", "dip_hour": "14"
    }

    last_monthly_electricity_demand_inputs = {
        "morning_peak": "7",
        "evening_peak": "19",
        "dip_hour": "14",
        **{f"month_{i+1}": "" for i in range(12)}
    }

    last_yearly_base_electricity_demand_inputs = {
        "annual_demand": "3000"}

    last_monthly_base_electricity_demand_inputs = {
        **{f"month_{i+1}": "" for i in range(12)}
        }

    # which profile was saved last, so the dialog reopens with it (DATA-09, APP-08); stored with the inputs as
    # "profile" so the input list and the export show it
    PROFILE_SIMULATED = "Simulate base curve (peaks and dip from the inputs)"
    PROFILE_BUILT_IN = "Built in base curve (fixed 24-hour curve, same every day)"
    last_yearly_profile = "simulate"
    last_monthly_profile = "simulate"


    def __init__(self, parent, toolbar, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.electricity_simulator = ElectricityDemandSimulator(self.parent)
        self.electricity_uploaded_data = None
        self.electricity_demand_data_yearly = None
        self.electricity_demand_data_monthly = None
        self.uploader = DataUpload(parent)
        self.workspace_manager = workspace_manager

    def show_popup(self, pos=None):
        popup = QFrame(self.parent)
        popup.setWindowFlags(Qt.Popup)
        popup.setFixedWidth(260)
        popup.setStyleSheet(theme.MENU_QSS)

        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 2, 0, 6)
        layout.setSpacing(0)
        layout.addWidget(QLabel("ELECTRICITY DEMAND"))
        sim_btn = QPushButton("Simulate (yearly or monthly totals)")
        upload_btn = QPushButton("Upload CSV")
        sim_btn.clicked.connect(lambda: (popup.close(), self._show_input_method_popup()))
        upload_btn.clicked.connect(lambda: (popup.close(), self.show_upload_popup()))
        layout.addWidget(sim_btn)
        layout.addWidget(upload_btn)
        popup.adjustSize()

        if pos:
            popup.move(pos)

        QApplication.instance().installEventFilter(self.parent)
        popup.show()

    def _show_input_method_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Electricity Demand Input Method")
        dialog.setFixedSize(250, 150)
        layout = QVBoxLayout(dialog)

        yearly_btn = QPushButton("Yearly input")
        monthly_btn = QPushButton("Monthly input")

        yearly_btn.clicked.connect(lambda: (dialog.close(), self.show_yearly_input()))
        monthly_btn.clicked.connect(lambda: (dialog.close(), self.show_monthly_input()))

        layout.addWidget(yearly_btn)
        layout.addWidget(monthly_btn)
        dialog.exec()

    def show_yearly_input(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Simulate Yearly Electricity Demand Input")
        dialog.setFixedSize(400, 300)
        dialog.setModal(True)
    
        layout = QVBoxLayout(dialog)
    
        # Top-right help button
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self._show_yearly_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)
    
        # Framed Section with Checkboxes + Form
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)
    
        # Checkboxes row (inside frame)
        checkbox_row = QHBoxLayout()
        simulate_checkbox = QCheckBox("Simulate base curve")
        base_curve_checkbox = QCheckBox("Built in base curve")
        simulate_checkbox.setChecked(True)
        checkbox_row.addWidget(simulate_checkbox)
        checkbox_row.addWidget(base_curve_checkbox)
        input_layout.addLayout(checkbox_row)
    
        # Form layout
        form_layout = QFormLayout()
    
        last_annual = (self.last_yearly_base_electricity_demand_inputs if self.last_yearly_profile == "base"
                       else self.last_yearly_electricity_demand_inputs)["annual_demand"]
        annual = QLineEdit(last_annual)
        morning_label = QLabel("Morning peak hour")
        morning = QLineEdit(self.last_yearly_electricity_demand_inputs["morning_peak"])
        evening_label = QLabel("Evening peak hour")
        evening = QLineEdit(self.last_yearly_electricity_demand_inputs["evening_peak"])
        dip_label = QLabel("Dip hour")
        dip = QLineEdit(self.last_yearly_electricity_demand_inputs["dip_hour"])
    
        form_layout.addRow("Annual electricity demand (kWh)", annual)
        form_layout.addRow(morning_label, morning)
        form_layout.addRow(evening_label, evening)
        form_layout.addRow(dip_label, dip)
        input_layout.addLayout(form_layout)

        layout.addWidget(input_frame)

        # Toggle logic
        def toggle_checkboxes(source):
            if source == "simulate":
                simulate_checkbox.setChecked(True)
                base_curve_checkbox.setChecked(False)
                morning_label.show()
                morning.show()
                evening_label.show()
                evening.show()
                dip_label.show()
                dip.show()
            else:
                base_curve_checkbox.setChecked(True)
                simulate_checkbox.setChecked(False)
                morning_label.hide()
                morning.hide()
                evening_label.hide()
                evening.hide()
                dip_label.hide()
                dip.hide()

        simulate_checkbox.clicked.connect(lambda: toggle_checkboxes("simulate"))
        base_curve_checkbox.clicked.connect(lambda: toggle_checkboxes("base"))
        toggle_checkboxes(self.last_yearly_profile)

        # Save button
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self._save_yearly(
                annual.text(),
                morning.text(),
                evening.text(),
                dip.text(),
                simulate_checkbox.isChecked(),
                dialog
            )
        ))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec()

    def _save_yearly(self, annual, morning, evening, dip, simulate_enabled, dialog):
        if simulate_enabled:
            self.last_yearly_electricity_demand_inputs.update({
                "annual_demand": annual,
                "morning_peak": morning,
                "evening_peak": evening,
                "dip_hour": dip
            })
            self.last_yearly_profile = ElectricityDemandPopupHandler.last_yearly_profile = "simulate"
            self.last_yearly_electricity_demand_inputs["profile"] = self.PROFILE_SIMULATED
            self.electricity_demand_data_yearly = self.electricity_simulator.simulate_yearly(self.last_yearly_electricity_demand_inputs,
                                                                                             noise = False)
            self.workspace_manager.update("Data", "Yearly Electricity Data", self.electricity_demand_data_yearly)
            self.workspace_manager.update("Input", "Yearly Electricity Inputs", self.last_yearly_electricity_demand_inputs)
            self.workspace_manager.show_success("Yearly electricity inputs and data saved successfully!")
            dialog.accept()
        else:
            self.last_yearly_base_electricity_demand_inputs.update({
                "annual_demand": annual,
                "profile": self.PROFILE_BUILT_IN,
            })
            self.last_yearly_profile = ElectricityDemandPopupHandler.last_yearly_profile = "base"
            self.electricity_demand_data_yearly = self.electricity_simulator.simulate_yearly(
                self.last_yearly_base_electricity_demand_inputs,
                use_base_curve= True,
                noise = False)
            self.workspace_manager.update("Data", "Yearly Electricity Data", self.electricity_demand_data_yearly)
            self.workspace_manager.update("Input", "Yearly Electricity Inputs", self.last_yearly_base_electricity_demand_inputs)
            self.workspace_manager.show_success("Yearly electricity inputs saved (base curve mode).")
            dialog.accept()

    def show_monthly_input(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Simulate Monthly Electricity Demand Input")
        dialog.setFixedSize(400, 540)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Top row with help button
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self._show_monthly_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Input + checkbox frame
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        # Checkboxes inside input_frame
        checkbox_row = QHBoxLayout()
        simulate_checkbox = QCheckBox("Simulate base curve")
        base_curve_checkbox = QCheckBox("Built in base curve")
        simulate_checkbox.setChecked(True)
        checkbox_row.addWidget(simulate_checkbox)
        checkbox_row.addWidget(base_curve_checkbox)
        input_layout.addLayout(checkbox_row)

        # Toggleable form inside frame
        self.meta_input_widget = QWidget()
        meta_form_layout = QFormLayout(self.meta_input_widget)
        morning = QLineEdit(self.last_monthly_electricity_demand_inputs.get("morning_peak", "7"))
        evening = QLineEdit(self.last_monthly_electricity_demand_inputs.get("evening_peak", "19"))
        dip = QLineEdit(self.last_monthly_electricity_demand_inputs.get("dip_hour", "14"))
        meta_form_layout.addRow("Morning peak hour", morning)
        meta_form_layout.addRow("Evening peak hour", evening)
        meta_form_layout.addRow("Dip hour", dip)
        input_layout.addWidget(self.meta_input_widget)

        layout.addWidget(input_frame)

        # Checkbox toggle logic
        def toggle_checkboxes(source):
            if source == "simulate":
                simulate_checkbox.setChecked(True)
                base_curve_checkbox.setChecked(False)
                self.meta_input_widget.show()
            else:
                base_curve_checkbox.setChecked(True)
                simulate_checkbox.setChecked(False)
                self.meta_input_widget.hide()

        simulate_checkbox.clicked.connect(lambda: toggle_checkboxes("simulate"))
        base_curve_checkbox.clicked.connect(lambda: toggle_checkboxes("base"))
        toggle_checkboxes(self.last_monthly_profile)
        last_months = (self.last_monthly_base_electricity_demand_inputs if self.last_monthly_profile == "base"
                       else self.last_monthly_electricity_demand_inputs)

        # Scroll for monthly inputs
        scroll_content = QWidget()
        scroll_form = QFormLayout(scroll_content)

        self.monthly_inputs = {}

        for i in range(12):
            m = i + 1
            key = f"month_{m}"
            field = QLineEdit(last_months.get(key, ""))
            self.monthly_inputs[key] = field
            scroll_form.addRow(f"Month {m} - Electricity (kWh)", field)


        scroll_frame = QFrame()
        theme.set_role(scroll_frame, "formCard")
       
        scroll_frame_layout = QVBoxLayout(scroll_frame)
        scroll_frame_layout.setContentsMargins(0, 0, 0, 0)
       
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(scroll_content)
        scroll.setStyleSheet("background-color: white;")
        scroll_frame_layout.addWidget(scroll)
        
        layout.addWidget(scroll_frame)

        # Save button
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self._save_monthly(
                morning.text(),
                evening.text(),
                dip.text(),
                simulate_checkbox.isChecked(),
                dialog
            )
        ))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec()

    @staticmethod
    def _months_complete(inputs, dialog):
        """A blank month is simulated as 0 kWh (DATA-22): ask before saving."""
        blank = [str(i + 1) for i in range(12) if not str(inputs.get(f"month_{i+1}", "") or "").strip()]
        if not blank:
            return True
        answer = QMessageBox.question(
            dialog, "Months without a value",
            f"No value for month {', '.join(blank)}. These months will have 0 kWh of electricity demand.\n\n"
            "Save anyway?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        return answer == QMessageBox.Yes

    def _save_monthly(self, morning, evening, dip, simulate_enabled, dialog):
        if simulate_enabled:
            self.last_monthly_electricity_demand_inputs["morning_peak"] = morning
            self.last_monthly_electricity_demand_inputs["evening_peak"] = evening
            self.last_monthly_electricity_demand_inputs["dip_hour"] = dip

            for key, widget in self.monthly_inputs.items():
                self.last_monthly_electricity_demand_inputs[key] = widget.text()
            if not self._months_complete(self.last_monthly_electricity_demand_inputs, dialog):
                return
            self.last_monthly_profile = ElectricityDemandPopupHandler.last_monthly_profile = "simulate"
            self.last_monthly_electricity_demand_inputs["profile"] = self.PROFILE_SIMULATED

            self.electricity_demand_data_monthly = self.electricity_simulator.simulate_monthly(self.last_monthly_electricity_demand_inputs,
                                                                                               noise=False)
            self.workspace_manager.update("Data", "Monthly Electricity Data", self.electricity_demand_data_monthly)
            self.workspace_manager.update("Input", "Monthly Electricity Inputs", self.last_monthly_electricity_demand_inputs)
            self.workspace_manager.show_success("Monthly electricity inputs and data saved successfully!")
            dialog.accept()
        else:
            for key, widget in self.monthly_inputs.items():
                self.last_monthly_base_electricity_demand_inputs[key] = widget.text()
            if not self._months_complete(self.last_monthly_base_electricity_demand_inputs, dialog):
                return
            self.last_monthly_profile = ElectricityDemandPopupHandler.last_monthly_profile = "base"
            self.last_monthly_base_electricity_demand_inputs["profile"] = self.PROFILE_BUILT_IN

            self.electricity_demand_data_monthly = self.electricity_simulator.simulate_monthly(
                self.last_monthly_base_electricity_demand_inputs,
                use_base_curve= True,
                noise = False)
            self.workspace_manager.update("Data", "Monthly Electricity Data", self.electricity_demand_data_monthly)
            self.workspace_manager.update("Input", "Monthly Electricity Inputs", self.last_monthly_base_electricity_demand_inputs)
            self.workspace_manager.show_success("Monthly electricity inputs saved (base curve mode).")
            dialog.accept()

    def show_upload_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Upload Electricity Demand - CSV")
        dialog.setFixedSize(360, 360)

        main_layout = QVBoxLayout(dialog)

        # Framed section (instructions + mode)
        frame = QFrame()
        theme.set_role(frame, "formCard")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(12, 12, 12, 12)
        frame_layout.setSpacing(10)

        # Instruction label (deterministic + stochastic)
        description = QLabel("""
            <b>CSV Format:</b><br>
            - A header row, then 8760 rows representing hourly electricity demand (one non-leap year). Columns separated by ; , or tab; other columns (e.g. time) are ignored.<br>
            - <u>Deterministic:</u> Single column named <i>electricity_demand</i> in kWh (decimal “123.45”, or “123,45” when the separator is not a comma).<br>
            - <u>Stochastic:</u> 5 columns side-by-side named
              <i>electricity_demand1</i>, <i>electricity_demand2</i>, <i>electricity_demand3</i>, <i>electricity_demand4</i>, <i>electricity_demand5</i> (each 8760 values).<br>
        """)
        description.setWordWrap(True)
        frame_layout.addWidget(description)

        # Separator line
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        frame_layout.addWidget(line)

        # Mode selection: Deterministic vs Stochastic
        mode_layout = QHBoxLayout()
        deterministic_cb = QCheckBox("Deterministic")
        stochastic_cb = QCheckBox("Stochastic")

        # Ensure memory dict exists
        if not hasattr(self, "last_electricity_upload_inputs") or self.last_electricity_upload_inputs is None:
            self.last_electricity_upload_inputs = {}

        # Restore last selected mode (default deterministic)
        deterministic_cb.setChecked(self.last_electricity_upload_inputs.get("mode", "deterministic") == "deterministic")
        stochastic_cb.setChecked(self.last_electricity_upload_inputs.get("mode", "deterministic") == "stochastic")


        # Exclusive group so only one can be active
        mode_group = QButtonGroup(dialog)
        mode_group.setExclusive(True)
        mode_group.addButton(deterministic_cb)
        mode_group.addButton(stochastic_cb)

        mode_layout.addWidget(deterministic_cb)
        mode_layout.addWidget(stochastic_cb)
        frame_layout.addLayout(mode_layout)

        # Add the full frame to the main layout
        main_layout.addWidget(frame)

        # Upload button (outside the frame)
        upload_btn = QPushButton("Select CSV File")
        main_layout.addWidget(upload_btn, alignment=Qt.AlignRight)

        def electricity_file_upload():
            selected_mode = "stochastic" if stochastic_cb.isChecked() else "deterministic"

            file_path, _ = QFileDialog.getOpenFileName(dialog, "Select CSV File", "", "CSV Files (*.csv)")
            if file_path:
                # Call correct uploader based on mode
                if selected_mode == "deterministic":
                    self.electricity_uploaded_data = self.uploader.upload_electricity_data(file_path)
                    self.workspace_manager.update("Data", "Uploaded Electricity Data", self.electricity_uploaded_data)
                    self.workspace_manager.update("Input", "Electricity Upload Inputs", self.last_electricity_upload_inputs, coordinates=False)
                else:
                    self.electricity_uploaded_data = self.uploader.upload_electricity_data_stochastic(file_path)
                    self.workspace_manager.update("Data", "Uploaded Electricity Data (stochastic)", self.electricity_uploaded_data)
                    self.workspace_manager.update("Input", "Electricity Upload Inputs (stochastic)", self.last_electricity_upload_inputs, coordinates=False)

                # Save last inputs including mode
                self.last_electricity_upload_inputs.update({
                    "mode": selected_mode
                })

                # Workspace updates
                self.workspace_manager.show_success("Uploaded Electricity data saved successfully!")
                dialog.accept()

        upload_btn.clicked.connect(electricity_file_upload)
        dialog.exec()


    def _show_yearly_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Simulate Yearly Electricity Demand Input - Help")
        dlg.setFixedSize(350, 320)
        layout = QVBoxLayout(dlg)
        text = QLabel("""
            <b>Simulate yearly electricity demand – Input Help</b><br><br>
            <b>Simulate base curve</b><br><br>
            <b>Annual electricity demand:</b> Total electricity consumption over the year.<br>
            <b>Morning peak hour:</b> Hour of highest usage in the morning.<br>
            <b>Evening peak hour:</b> Evening highest usage hour.<br>
            <b>Dip hour:</b> Time when usage is lowest.</b><br><br>
            <b>Built in base curve</b><br><br>
            <b>Annual electricity demand:</b> Total electricity consumption over the year.<br>
            <b>Uses predifined daily consumption curve.<br>
        """)
        text.setWordWrap(True)
        layout.addWidget(text)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def _show_monthly_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Simulate Monthly Electricity Demand Input - Help")
        dlg.setFixedSize(350, 320)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Simulate monthly electricity demand – Input Help</b><br><br>
            <b>Simulate base curve</b><br><br>
            <b>Morning peak hour:</b> Hour of highest usage in the morning.<br>
            <b>Evening peak hour:</b> Evening highest usage hour.<br>
            <b>Dip hour:</b> Time when usage is lowest.<br>
            <b>Enter estimated electricity demand for each month.</b><br><br>
            <b>Built in base curve</b><br><br>
            <b>Uses predifined daily consumption curve.<br>
            <b>Enter estimated electricity demand for each month.<br>
             """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()


class PricePopupHandler:
    last_price_inputs_country = {
        "buyback": "0.6",
        "selected_country": "Croatia"
    }
    last_price_inputs_dual = {
        "buyback": "0.6",
        "dual_day": "0.2",
        "dual_night": "0.1",
        "dual_start": "7",
        "dual_end": "22"
    }
    last_price_inputs_single = {
        "buyback": "0.6",
        "one_tariff": "0.15"
    }

    last_price_inputs_upload = {
        "buyback": "0.6",
        }

    def __init__(self, parent, toolbar, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.price_generator = PriceGenerator(self.parent)
        self.price_data_country = None
        self.price_data_dual = None
        self.price_data_single = None
        self.workspace_manager = workspace_manager
        self.uploader = DataUpload(parent)

    def show_popup(self, pos=None):
        popup = QFrame(self.parent)
        popup.setWindowFlags(Qt.Popup)
        popup.setFixedWidth(260)
        popup.setStyleSheet(theme.MENU_QSS)

        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 2, 0, 6)
        layout.setSpacing(0)
        layout.addWidget(QLabel("ELECTRICITY PRICE"))

        country_btn = QPushButton("By country (market prices)")
        dual_btn = QPushButton("Dual tariff")
        one_btn = QPushButton("Single tariff")
        upload_btn = QPushButton("Upload CSV")

        country_btn.clicked.connect(lambda: (popup.close(), self.show_country_price_popup()))
        dual_btn.clicked.connect(lambda: (popup.close(), self.show_dual_tariff_popup()))
        one_btn.clicked.connect(lambda: (popup.close(), self.show_one_tariff_popup()))
        upload_btn.clicked.connect(lambda: (popup.close(), self.show_upload_popup()))

        layout.addWidget(country_btn)
        layout.addWidget(dual_btn)
        layout.addWidget(one_btn)
        layout.addWidget(upload_btn)

        if pos:
            popup.move(pos)

        QApplication.instance().installEventFilter(self.parent)
        popup.show()

    def show_upload_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Upload Price Data - CSV")
        dialog.setFixedSize(360, 360)

        main_layout = QVBoxLayout(dialog)

        # Framed section (instructions + form)
        frame = QFrame()
        theme.set_role(frame, "formCard")
        frame_layout = QFormLayout(frame)
        frame_layout.setContentsMargins(12, 12, 12, 12)
        frame_layout.setSpacing(10)

        # Instruction label (deterministic + stochastic)
        description = QLabel("""
            <b>CSV Format:</b><br>
            - A header row, then 8760 rows representing hourly buy price data (one non-leap year). Columns separated by ; , or tab; other columns (e.g. time) are ignored.<br>
            - <u>Deterministic:</u> Single column named <i>buy_price</i> in €/kWh, e.g. 0.125 (not €/MWh).<br>
            - <u>Stochastic:</u> 5 columns side-by-side named
              <i>buy_price1</i>, <i>buy_price2</i>, <i>buy_price3</i>, <i>buy_price4</i>, <i>buy_price5</i>.<br>
        """)
        description.setWordWrap(True)
        frame_layout.addRow(description)

        # Separator line
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        frame_layout.addRow(line)

        # Mode selection: Deterministic vs Stochastic
        mode_layout = QHBoxLayout()
        deterministic_cb = QCheckBox("Deterministic")
        stochastic_cb = QCheckBox("Stochastic")

        # Ensure dict exists
        if not hasattr(self, "last_price_inputs_upload") or self.last_price_inputs_upload is None:
            self.last_price_inputs_upload = {}

        # Restore last selected mode (default deterministic)
        deterministic_cb.setChecked(self.last_price_inputs_upload.get("mode", "deterministic") == "deterministic")
        stochastic_cb.setChecked(self.last_price_inputs_upload.get("mode", "deterministic") == "stochastic")


        # Exclusive group
        mode_group = QButtonGroup(dialog)
        mode_group.setExclusive(True)
        mode_group.addButton(deterministic_cb)
        mode_group.addButton(stochastic_cb)

        mode_layout.addWidget(deterministic_cb)
        mode_layout.addWidget(stochastic_cb)
        frame_layout.addRow(mode_layout)

        # Buy-back factor input
        buyback_input = QLineEdit(self.last_price_inputs_upload.get("buyback", ""))
        frame_layout.addRow("Buy-back factor", buyback_input)

        # Add the full frame
        main_layout.addWidget(frame)

        # Upload button
        upload_btn = QPushButton("Select CSV File")
        main_layout.addWidget(upload_btn, alignment=Qt.AlignRight)

        def price_file_upload(buyback):
            selected_mode = "stochastic" if stochastic_cb.isChecked() else "deterministic"
            if not _buyback_ok(buyback, dialog):
                return

            file_path, _ = QFileDialog.getOpenFileName(dialog, "Select CSV File", "", "CSV Files (*.csv)")
            if file_path:
                # Save inputs
                self.last_price_inputs_upload.update({
                    "buyback": buyback,
                    "mode": selected_mode
                })

                # Call correct uploader
                if selected_mode == "deterministic":
                    self.price_uploaded_data = self.uploader.upload_price_data(file_path)
                    self.workspace_manager.update("Data", "Uploaded Price Data", self.price_uploaded_data)
                    self.workspace_manager.update("Input", "Uploaded Price Inputs", self.last_price_inputs_upload)

                else:
                    self.price_uploaded_data = self.uploader.upload_price_data_stochastic(file_path)
                    self.workspace_manager.update("Data", "Uploaded Price Data (stochastic)", self.price_uploaded_data)
                    self.workspace_manager.update("Input", "Uploaded Price Inputs (stochastic)", self.last_price_inputs_upload)

                # Workspace updates
                self.workspace_manager.show_success("Uploaded Price data saved successfully!")
                dialog.accept()

        upload_btn.clicked.connect(lambda: price_file_upload(buyback_input.text()))
        dialog.exec()


    def show_country_price_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Price Data Country Input")
        dialog.setFixedSize(400, 330)
        dialog.setModal(True)
        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_country_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        # Form layout
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        buyback_input = QLineEdit(self.last_price_inputs_country["buyback"])
        form_layout.addRow("Buy-back factor", buyback_input)

        # Separator line
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        country_list = QListWidget()
        theme.set_role(country_list, "formList")
        # the Italy file holds 2021 prices (DATA-06); the year is shown so nobody mistakes it for 2023
        country_list.addItems(["Croatia", "Spain", "Italy (2021 prices)", "Germany", "Hungary"])
        country_list.setCurrentRow(0)

        form_layout.addRow("Select country", country_list)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self._save_country(buyback_input.text(), country_list.currentItem().text(), dialog)
        ))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def _save_country(self, buyback, country, dialog):
        if not _buyback_ok(buyback, dialog):
            return
        self.last_price_inputs_country.update({
            "buyback": buyback,
            "selected_country": country.split(" (")[0]
        })

        self.price_data_country = self.price_generator.generate_price_country(self.last_price_inputs_country, noise = False)
        if self.price_generator.last_year:
            self.last_price_inputs_country["price_year"] = str(self.price_generator.last_year)

        self.workspace_manager.update("Input", "Country Price Inputs", self.last_price_inputs_country, coordinates=False)
        self.workspace_manager.update("Data", "Country Price Data", self.price_data_country)
        self.workspace_manager.show_success("Country price inputs and data saved successfully!")

        dialog.accept()


    def show_dual_tariff_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Price Data Dual Tariff Input")
        dialog.setFixedSize(400, 320)
        dialog.setModal(True)
        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_dual_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        # Form layout
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        buyback_input = QLineEdit(self.last_price_inputs_dual["buyback"])
        form_layout.addRow("Buy-back factor", buyback_input)

        # Separator line
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        day = QLineEdit(self.last_price_inputs_dual["dual_day"])
        night = QLineEdit(self.last_price_inputs_dual["dual_night"])
        start = QLineEdit(self.last_price_inputs_dual["dual_start"])
        end = QLineEdit(self.last_price_inputs_dual["dual_end"])

        form_layout.addRow("Day tariff (€/kWh)", day)
        form_layout.addRow("Night tariff (€/kWh)", night)
        form_layout.addRow("Day tariff start hour", start)
        form_layout.addRow("Day tariff end hour", end)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self._save_dual(
                buyback_input.text(), day.text(), night.text(), start.text(), end.text(), dialog
            )
        ))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def _save_dual(self, buyback,  day, night, start, end, dialog):
        if not _buyback_ok(buyback, dialog):
            return
        self.last_price_inputs_dual.update({
            "buyback": buyback,
            "dual_day": day,
            "dual_night": night,
            "dual_start": start,
            "dual_end": end
        })

        self.price_data_dual = self.price_generator.generate_price_dual_tariff(self.last_price_inputs_dual, noise = False)

        self.workspace_manager.update("Input", "Dual Tariff Inputs", self.last_price_inputs_dual, coordinates=False)
        self.workspace_manager.update("Data", "Dual Tariff Data", self.price_data_dual)
        self.workspace_manager.show_success("Dual tariff price inputs and data saved successfully!")

        dialog.accept()

    def show_one_tariff_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Price Data Single Tariff Input")
        dialog.setFixedSize(400, 230)
        dialog.setModal(True)
        main_layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_one_tariff_help(dialog))
        top_row.addWidget(help_btn)
        main_layout.addLayout(top_row)

        # Form layout
        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 12, 12, 12)

        form_layout = QFormLayout()

        buyback_input = QLineEdit(self.last_price_inputs_single["buyback"])
        form_layout.addRow("Buy-back factor", buyback_input)

        # Separator line
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        form_layout.addRow(line)

        flat = QLineEdit(self.last_price_inputs_single["one_tariff"])

        form_layout.addRow("Single tariff (€/kWh)", flat)

        input_layout.addLayout(form_layout)
        main_layout.addWidget(input_frame)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and (
            self._save_single(
                buyback_input.text(), flat.text(), dialog
            )
        ))
        main_layout.addWidget(save_btn, alignment=Qt.AlignRight)
        dialog.exec()

    def _save_single(self, buyback, flat, dialog):
        if not _buyback_ok(buyback, dialog):
            return
        self.last_price_inputs_single.update({
            "buyback": buyback,
            "one_tariff": flat
        })

        self.price_data_single = self.price_generator.generate_price_single_tariff(self.last_price_inputs_single, noise = False)

        self.workspace_manager.update("Input", "Single Tariff Inputs", self.last_price_inputs_single, coordinates=False)
        self.workspace_manager.update("Data", "Single Tariff Data", self.price_data_single)
        self.workspace_manager.show_success("Single tariff price inputs and data saved successfully!")

        dialog.accept()

    def show_country_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Price Data Country Input - Help")
        dlg.setFixedSize(350, 260)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Price Data Country – Input Help</b><br><br>
            <b>Buy-back Factor:</b> Proportion of price at which excess electricity is sold back to grid. Ranges 0 to 1<br><br>
            <b>Select by Country:</b> Load predefined electricity prices from ENTSO-E for selected country for representative year 2023.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_dual_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Price Data Dual Tariff Input - Help")
        dlg.setFixedSize(350, 300)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Price Data Dual Tariff – Input Help</b><br><br>
            <b>Buy-back Factor:</b> Proportion of price at which excess electricity is sold back to grid. Ranges 0 to 1<br><br>
            <b>Day tariff:</b> Electricity price for daytime.<br>
            <b>Night tariff:</b> Electricity price for night-time.<br>
            <b>Day tariff start hour:</b> Hour at which the day tariff starts.<br>
            <b>Day tariff end hour:</b> Hour at which the day tariff ends (the night tariff starts).<br>
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_one_tariff_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Price Data Single Tariff Input - Help")
        dlg.setFixedSize(350, 260)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Price Data Single Tariff – Input Help</b><br><br>
            <b>Buy-back Factor:</b> Proportion of price at which excess electricity is sold back to grid. Ranges 0 to 1<br><br>
            <b>Single tariff:</b> A fixed electricity price is used for the entire day, without any changes.<br>
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

class EmissionsPopupHandler:
    checkbox_style = """
        QCheckBox {
            font-weight: bold;
            font-size: 12px;
        }
    """

    last_emission_fuel_inputs = {
        'emission_price': '0.07',
        'fuel_name': '',
        'emission_metric': '',
        'emission_value': '',
        'system_efficiency': '',
        "fuel_consumption": '',
        'mode': '',
    }

    last_emission_country_inputs = {
        'emission_price': '0.07',
        'emission_metric': '',
        'emission_value': '',
        'mode': 'country',
    }

    last_emission_system_inputs = {
        'emission_price': '',
        'fuel_name': '',
        'emission_metric': "",
        'emission_value': '',
        'system_efficiency': '',
        'mode': 'system',
    }

    last_emission_custom_inputs = {
        'emission_price': '',
        'emission_metric': "",
        'emission_value': '',
        'system_efficiency':'',
        'mode': 'custom',
    }

    last_external_cost_country_inputs = {
        'mode': 'External cost country',
        'country': '',
        'external_pm_cost': '',
        'external_ht_cost': ''
    }

    last_external_cost_fuel_inputs = {
        'mode': 'External cost production',
        'fuel': '',
        'region':'',
        'external_pm_cost':'',
        'external_ht_cost': ''
    }

    last_external_cost_manual_inputs = {
        'mode': 'External cost manual',
        'external_pm_cost': '',
        'external_ht_cost': ''
    }

    def __init__(self, parent, toolbar, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.workspace_manager = workspace_manager
        self.validate = Technology(self.parent)

        self.co2_loader = CO2DataLoader()
        base_dir = "Co2"
        
        co2_country_path = resource_path(os.path.join(base_dir, "co2_country.xlsx"))
        co2_fuels_path   = resource_path(os.path.join(base_dir, "co2_fules.xlsx"))
        co2_prod_path    = resource_path(os.path.join(base_dir, "co2_production_type.xlsx"))
        
        self.co2_by_country = self.co2_loader.get_co2_by_country(co2_country_path)
        self.co2_fuels_tj, self.co2_fuels_units = self.co2_loader.get_co2_by_fuel(co2_fuels_path)
        self.co2_by_production = self.co2_loader.get_co2_by_production_type(co2_prod_path)
        
        self.external_cost_loader = ExternalCostDataLoader()
        ext_country_path = resource_path(os.path.join(base_dir, "External_cost_country_electricity.xlsx"))
        ext_fuel_path    = resource_path(os.path.join(base_dir, "External_cost_production_type_electricity.xlsx"))
        
        self.external_cost_country = self.external_cost_loader.get_external_cost_by_country(ext_country_path)
        self.external_cost_fuel_type = self.external_cost_loader.get_external_cost_by_fuel_type(ext_fuel_path)

        self.last_co2_price = self.last_emission_fuel_inputs.get('emission_price', '0.07')

    # Top-level popup
    def show_popup(self, pos=None):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Emission Inputs")
        dialog.setFixedSize(550, 350)
        dialog.setModal(True)

        theme.set_role(dialog, "formCard")

        layout = QVBoxLayout(dialog)

        # Help button for the main emissions popup
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_emissions_main_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)

        container = QWidget()
        container_layout = QVBoxLayout(container)
        scroll.setWidget(container)

        self.build_content(container_layout)

        # Close button
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(lambda: self._save_and_close_price(dialog))
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

        dialog.exec_()

    def build_content(self, container_layout):
        """CO₂ price, the grid CO₂ factor choices and the external-cost choices (used by the CO₂ and
        Externalities dialog and by show_popup)."""
        group_box = QGroupBox("CO₂ factor of grid electricity")
        group_layout = QVBoxLayout(group_box)

        # CO2 Price Input inside group box
        co2_price_row = QHBoxLayout()
        co2_price_label = QLabel("CO₂ price (€/kg CO₂)")
        co2_price_label.setStyleSheet("font-weight: bold; font-size: 12px;")

        self.co2_price_input = QLineEdit()
        self.co2_price_input.setText(self.last_emission_fuel_inputs['emission_price'])
        self.co2_price_input.setAlignment(Qt.AlignLeft)

        co2_price_row.addWidget(co2_price_label)
        co2_price_row.addWidget(self.co2_price_input)
        group_layout.addLayout(co2_price_row)

        self.fuel_check = QCheckBox("Emissions by Electricity generation based on fuel type")
        self.country_check = QCheckBox("Emissions by Electricity generation based on country")
        self.system_check = QCheckBox("Emissions by Electricity generation based on system type")
        self.custom_check = QCheckBox("Emissions by Electricity generation with custom input")

        self.fuel_tj_check = QCheckBox("Fuels in (kgCO₂/kWh)")
        self.fuel_unit_check = QCheckBox("Fuels in (kgCO₂/physical units)")

        for box in [self.fuel_tj_check, self.fuel_unit_check]:
            box.hide()

        # Child indent
        indent_layout = QVBoxLayout()
        indent_layout.setContentsMargins(25, 0, 0, 0)
        indent_layout.addWidget(self.fuel_tj_check)
        indent_layout.addWidget(self.fuel_unit_check)

        # Top-level group logic
        self.fuel_check.stateChanged.connect(lambda state: self.handle_check('fuel', state))
        self.country_check.stateChanged.connect(lambda state: self.handle_check('country', state))
        self.system_check.stateChanged.connect(lambda state: self.handle_check('system', state))
        self.custom_check.stateChanged.connect(lambda state: self.handle_check('custom', state))

        # Subcheck logic
        self.fuel_tj_check.stateChanged.connect(lambda state, sender=self.fuel_tj_check: self._subcheck_changed(state, sender))
        self.fuel_unit_check.stateChanged.connect(lambda state, sender=self.fuel_unit_check: self._subcheck_changed(state, sender))

        group_layout.addWidget(self.fuel_check)
        group_layout.addLayout(indent_layout)
        group_layout.addWidget(self.country_check)
        group_layout.addWidget(self.system_check)
        group_layout.addWidget(self.custom_check)
        container_layout.addWidget(group_box)

        # External Costs Group
        external_group = QGroupBox("External costs of grid electricity")
        external_layout = QVBoxLayout(external_group)

        self.external_country_check = QCheckBox("External cost based on country")
        self.external_fuel_check = QCheckBox("External cost based on fuel type")
        self.external_manual_check = QCheckBox("External cost with custom input")

        external_layout.addWidget(self.external_country_check)
        external_layout.addWidget(self.external_fuel_check)
        external_layout.addWidget(self.external_manual_check)
        container_layout.addWidget(external_group)

        # Behave like radio buttons
        self.external_country_check.stateChanged.connect(lambda state: self.handle_external_check("country", state))
        self.external_fuel_check.stateChanged.connect(lambda state: self.handle_external_check("production", state))
        self.external_manual_check.stateChanged.connect(lambda state: self.handle_external_check("manual", state))

    # Toggle handlers
    def handle_check(self, selected, state):
        if state != Qt.Checked:
            return

        box_map = {
            'fuel': self.fuel_check,
            'country': self.country_check,
            'system': self.system_check,
            'custom': self.custom_check,
        }
        for key, box in box_map.items():
            box.blockSignals(True)
            box.setChecked(key == selected)
            box.blockSignals(False)

        # Toggle sub-checkboxes for fuel
        if selected == 'fuel':
            self.fuel_tj_check.show()
            self.fuel_unit_check.show()
        else:
            self.fuel_tj_check.hide()
            self.fuel_unit_check.hide()
            self.fuel_tj_check.setChecked(False)
            self.fuel_unit_check.setChecked(False)

        # Branch to sub-popups
        if selected == 'country':
            self.show_country_popup()
        elif selected == 'system':
            self.show_production_popup()
        elif selected == 'custom':
            self.show_custom_popup()

    def _subcheck_changed(self, state, sender):
        if state != Qt.Checked:
            return
        if sender == self.fuel_tj_check:
            self.fuel_unit_check.blockSignals(True)
            self.fuel_unit_check.setChecked(False)
            self.fuel_unit_check.blockSignals(False)
            self.show_fuel_popup("tj")
        elif sender == self.fuel_unit_check:
            self.fuel_tj_check.blockSignals(True)
            self.fuel_tj_check.setChecked(False)
            self.fuel_tj_check.blockSignals(False)
            self.show_fuel_popup("unit")

    def handle_external_check(self, selected, state):
        if state != Qt.Checked:
            return

        box_map = {
            'country': self.external_country_check,
            'production': self.external_fuel_check,
            'manual': self.external_manual_check,
        }
        for key, box in box_map.items():
            box.blockSignals(True)
            box.setChecked(key == selected)
            box.blockSignals(False)

        if selected == 'country':
            self.show_external_country_popup()  
        elif selected == 'production':
            self.show_external_production_popup()  
        elif selected == 'manual':
            self.show_external_manual_popup()  

    # Shared helpers
    def _parse_and_store_price(self, parent_dialog=None):
        """Parse CO2 price and store into all last_* dicts."""
        val = self.co2_price_input.text()
        if not val:
            return True
        try:
            parsed = float(val)
            self.last_co2_price = f"{parsed:.5f}"
            self.last_emission_fuel_inputs['emission_price'] = self.last_co2_price
            self.last_emission_country_inputs['emission_price'] = self.last_co2_price
            self.last_emission_system_inputs['emission_price'] = self.last_co2_price
            self.last_emission_custom_inputs['emission_price'] = self.last_co2_price
            return True
        except ValueError:
            QMessageBox.warning(parent_dialog or self.parent, "Invalid Emission price Input", "Please enter a valid number.")
            return False

    def _save_and_close_price(self, dialog):
        if self._parse_and_store_price(dialog):
            dialog.accept()

    # Fuel popup
    def show_fuel_popup(self, mode="tj"):
        """
        Shows a popup listing fuels with emissions:
        'tj' -> kgCO₂/kWh, 'unit' -> kgCO₂ per physical units (consumption-based).
        """
        import pandas as pd
        data = self.co2_fuels_tj if mode == "tj" else self.co2_fuels_units
        title = "Fuels in (kgCO₂/kWh)" if mode == "tj" else "Fuels in (kgCO₂/physical units)"

        dialog = QDialog(self.parent)

        remove_qt_help_button(dialog)
        dialog.setWindowTitle(title)
        dialog.setFixedSize(400, 380)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_emissions_fuel_help(dialog, mode))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Input field
        input_row = QHBoxLayout()
        input_label = QLabel("System Efficiency:" if mode == "tj" else "Yearly fuel consumption (liters or tons):")
        input_label.setStyleSheet("font-weight: bold; font-size: 12px;")

        input_field = QLineEdit()
        input_field.setPlaceholderText("e.g. 0.85" if mode == "tj" else "e.g. 1500")
        input_field.setAlignment(Qt.AlignLeft)

        if mode == "tj":
            validator = QDoubleValidator(0.0, 1.0, 4, input_field)
            validator.setNotation(QDoubleValidator.StandardNotation)
            input_field.setValidator(validator)

        if mode == "tj" and self.last_emission_fuel_inputs.get("system_efficiency"):
            input_field.setText(str(self.last_emission_fuel_inputs["system_efficiency"]))
        elif mode != "tj" and self.last_emission_fuel_inputs.get("fuel_consumption"):
            input_field.setText(str(self.last_emission_fuel_inputs["fuel_consumption"]))

        input_row.addWidget(input_label)
        input_row.addWidget(input_field)
        layout.addLayout(input_row)

        # Metric selector
        metric_label = QLabel("Select emission metric:")
        metric_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        metric_selector = QComboBox()
        metric_selector.setFixedWidth(150)
        metric_selector.addItems(["kg CO2", "kg CO2e", "kg CO2e incl, unox, carbon"])
        layout.addWidget(metric_label)
        layout.addWidget(metric_selector)

        # Fuel list
        fuel_list = QListWidget()
        theme.set_role(fuel_list, "formList")

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.addWidget(fuel_list)
        layout.addWidget(input_frame)

        metric_map = {
            "kg CO2": "kg_CO2",
            "kg CO2e": "kg_CO2e",
            "kg CO2e incl, unox, carbon": "kg_CO2e_incl_unox"
        }

        def update_fuel_list():
            fuel_list.clear()
            selected_metric = metric_map[metric_selector.currentText()]
            for fuel, values in data.items():
                val = values.get(selected_metric)
                display = f"{fuel} — {'N/A' if pd.isna(val) else f'{val:.5f}'}"
                fuel_list.addItem(display)

        metric_selector.currentTextChanged.connect(update_fuel_list)
        update_fuel_list()

        # Save
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_fuel_emissions(dialog, fuel_list, input_field, metric_selector, mode))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_fuel_emissions(self, dialog, fuel_list, input_field, metric_selector, mode):
        selected_item = fuel_list.currentItem()
        input_value = input_field.text()

        if not selected_item or not input_value:
            QMessageBox.warning(dialog, "Missing Input", "Please select a fuel and provide input.")
            return

        # Validate numeric fields
        try:
            numeric_value = float(input_value)
        except ValueError:
            QMessageBox.warning(dialog, "Invalid Input", "Please enter a valid number.")
            return

        # enforce 0–1 for efficiency when mode == "tj"
        if mode == "tj" and not (0.0 <= numeric_value <= 1.0):
            QMessageBox.warning(dialog, "Invalid Efficiency", "System efficiency must be between 0 and 1.")
            return


        if not self._parse_and_store_price(dialog):
            return

        fuel_text = selected_item.text().split(" — ")[0]
        try:
            emission_value = float(selected_item.text().split(" — ")[1])
        except (IndexError, ValueError):
            emission_value = None

        metric_label_str = metric_selector.currentText()

        # Store and update last dict
        if mode == "tj":
            self.last_emission_fuel_inputs["system_efficiency"] = numeric_value
            self.last_emission_fuel_inputs["fuel_consumption"] = ''
        else:
            self.last_emission_fuel_inputs["fuel_consumption"] = numeric_value
            self.last_emission_fuel_inputs["system_efficiency"] = ''

        self.last_emission_fuel_inputs = {
            'emission_price': self.last_co2_price,
            'fuel_name': fuel_text,
            'emission_metric': metric_label_str,
            'emission_value': emission_value,
            'system_efficiency': numeric_value if mode == 'tj' else '',
            'fuel_consumption': '' if mode == 'tj' else numeric_value,
            'mode': 'fuels in kWh' if mode == 'tj' else 'yearly fuel consumption',
        }

        self.workspace_manager.update("Input", "Emission Inputs", self.last_emission_fuel_inputs, coordinates=False)
        self.workspace_manager.show_success("Fuel emissions input saved successfully.")
        dialog.accept()

    # Country popup
    def show_country_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Emissions by Country")
        dialog.setFixedSize(400, 360)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_emissions_country_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Metric selector
        metric_label = QLabel("Select emission metric:")
        metric_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        metric_selector = QComboBox()
        metric_selector.setFixedWidth(150)
        metric_selector.addItems([
            "Intermittent Gen",
            "Firm Gen/Consumption",
            "HV Grid Loss",
            "MV Grid Loss",
            "LV Grid Loss"
        ])
        layout.addWidget(metric_label)
        layout.addWidget(metric_selector)

        metric_key_map = {
            "Intermittent Gen": "Intermittent Gen (kgCO₂/kWh)",
            "Firm Gen/Consumption": "Firm Gen/Consumption (kgCO₂/kWh)",
            "HV Grid Loss": "HV Grid Loss (kgCO₂/kWh)",
            "MV Grid Loss": "MV Grid Loss (kgCO₂/kWh)",
            "LV Grid Loss": "LV Grid Loss (kgCO₂/kWh)",
        }

        # Country list
        country_list = QListWidget()
        theme.set_role(country_list, "formList")

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.addWidget(country_list)
        layout.addWidget(input_frame)

        def update_country_list():
            selected_label = metric_selector.currentText()
            full_key = metric_key_map.get(selected_label, "")
            country_list.clear()
            for country, values in self.co2_by_country.items():
                val = values.get(full_key, None)
                if isinstance(val, (float, int)):
                    display = f"{country} — {val:.5f}"
                else:
                    display = f"{country} — N/A"
                country_list.addItem(display)

        metric_selector.currentIndexChanged.connect(update_country_list)
        update_country_list()

        # Save
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_country_emissions(dialog, country_list, metric_selector, metric_key_map))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_country_emissions(self, dialog, country_list, metric_selector, metric_key_map):
        selected = country_list.currentItem()
        if not selected:
            QMessageBox.warning(dialog, "Missing Selection", "Please select a country.")
            return

        if not self._parse_and_store_price(dialog):
            return

        metric_label_str = metric_selector.currentText()
        full_key = metric_key_map.get(metric_label_str, "")
        country_text = selected.text().split(" — ")[0]
        try:
            emission_value = float(selected.text().split(" — ")[1])
        except (IndexError, ValueError):
            emission_value = None

        self.last_emission_country_inputs = {
            'emission_price': self.last_co2_price,
            'emission_metric': full_key,
            'emission_value': emission_value,
            'mode': 'country',
            'country': country_text
        }

        self.workspace_manager.update("Input", "Emission Inputs", self.last_emission_country_inputs, coordinates=False)
        self.workspace_manager.show_success("Country emissions input saved successfully.")
        dialog.accept()

    # System/production popup
    def show_production_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Emission Factors by Generation Technology")
        dialog.setFixedSize(400, 360)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_emissions_system_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Efficiency input
        input_row = QHBoxLayout()
        input_label = QLabel("System Efficiency:")
        input_label.setStyleSheet("font-weight: bold; font-size: 12px;")

        efficiency_input = QLineEdit()
        efficiency_input.setPlaceholderText("e.g. 0.85")
        efficiency_input.setAlignment(Qt.AlignLeft)

        validator = QDoubleValidator(0.0, 1.0, 4, efficiency_input)
        validator.setNotation(QDoubleValidator.StandardNotation)
        efficiency_input.setValidator(validator)

        input_row.addWidget(input_label)
        input_row.addWidget(efficiency_input)
        layout.addLayout(input_row)

        # Tech list
        production_list = QListWidget()
        theme.set_role(production_list, "formList")

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.addWidget(production_list)
        layout.addWidget(input_frame)

        for entry in self.co2_by_production:
            unit = entry.get("unit_type", "Unknown")
            ef = entry.get("EF_kgCO2e_per_kWh", None)
            fuel = entry.get("fuel", "Unknown")
            display = f"{unit} / {fuel} — {'N/A' if ef is None else f'{ef:.5f}'}"
            production_list.addItem(display)

        def on_item_selected():
            current_index = production_list.currentRow()
            if current_index >= 0:
                data = self.co2_by_production[current_index]
                eff = data.get("efficiency", "")
                efficiency_input.setText(str(eff))

        production_list.currentRowChanged.connect(on_item_selected)

        # Save
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_system_emissions(dialog, production_list, efficiency_input))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_system_emissions(self, dialog, production_list, efficiency_input):
        selected_item = production_list.currentItem()
        eff_text = efficiency_input.text()

        if not selected_item or not eff_text:
            QMessageBox.warning(dialog, "Missing Input", "Please select a generation unit and provide efficiency.")
            return

        try:
            efficiency = float(eff_text)
        except ValueError:
            QMessageBox.warning(dialog, "Invalid Efficiency", "Please enter a valid number between 0 and 1.")
            return

        # enforce 0–1
        if not (0.0 <= efficiency <= 1.0):
            QMessageBox.warning(dialog, "Invalid Efficiency", "System efficiency must be between 0 and 1.")
            return

        if not self._parse_and_store_price(dialog):
            return

        unit_name = selected_item.text().split(" — ")[0]
        try:
            emission_value = float(selected_item.text().split(" — ")[1])
        except (IndexError, ValueError):
            emission_value = None

        self.last_emission_system_inputs = {
            'emission_price': self.last_co2_price,
            'system_name': unit_name,
            'emission_metric': "kgCO₂e/kWh",
            'emission_value': emission_value,
            'system_efficiency': efficiency,
            'mode': 'System type',
        }

        self.workspace_manager.update("Input", "Emission Inputs", self.last_emission_system_inputs, coordinates=False)
        self.workspace_manager.show_success("Generation emission input saved successfully.")
        dialog.accept()

    # Custom popup
    def show_custom_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Emission factors custom Input")
        dialog.setFixedSize(300, 200)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_emissions_custom_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Efficiency
        eff_row = QHBoxLayout()
        eff_label = QLabel("System Efficiency:")
        eff_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        eff_input = QLineEdit()
        eff_input.setPlaceholderText("e.g. 0.85")
        eff_input.setAlignment(Qt.AlignLeft)
        validator = QDoubleValidator(0.0, 1.0, 4, eff_input)
        validator.setNotation(QDoubleValidator.StandardNotation)
        eff_input.setValidator(validator)
        eff_row.addWidget(eff_label)
        eff_row.addWidget(eff_input)
        layout.addLayout(eff_row)

        # Emission factor
        ef_row = QHBoxLayout()
        ef_label = QLabel("Emission Factor (kgCO₂/kWh):")
        ef_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        ef_input = QLineEdit()
        ef_input.setPlaceholderText("e.g. 0.300")
        ef_input.setAlignment(Qt.AlignLeft)
        ef_row.addWidget(ef_label)
        ef_row.addWidget(ef_input)
        layout.addLayout(ef_row)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_custom_emissions(dialog, eff_input, ef_input))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_custom_emissions(self, dialog, eff_input, ef_input):
        eff_val = eff_input.text()
        ef_val = ef_input.text()

        if not eff_val or not ef_val:
            QMessageBox.warning(dialog, "Missing Input", "Please enter both efficiency and emission factor.")
            return

        try:
            eff = float(eff_val)
            ef = float(ef_val)
        except ValueError:
            QMessageBox.warning(dialog, "Invalid Input", "Please enter valid numbers.")
            return

        # enforce 0–1
        if not (0.0 <= eff <= 1.0):
            QMessageBox.warning(dialog, "Invalid Efficiency", "System efficiency must be between 0 and 1.")
            return


        if not self._parse_and_store_price(dialog):
            return

        self.last_emission_custom_inputs = {
            'emission_price': self.last_co2_price,
            'emission_metric': "kgCO₂/kWh",
            'emission_value': ef,
            'system_efficiency': eff,
            'mode': 'custom',
        }

        self.workspace_manager.update("Input", "Emission Inputs", self.last_emission_custom_inputs, coordinates=False)
        self.workspace_manager.show_success("Custom emission input saved successfully.")
        dialog.accept()

    # Help dialogs
    def show_emissions_main_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("CO₂ and Externalities – Help")
        dlg.setFixedSize(430, 440)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>CO₂ and Externalities – Help</b><br><br>
            <b>CO₂ price:</b> value of one kg of CO₂ (€/kg), used for the CO₂ saved in € (one price for the grid and
            the old heating).<br><br>
            <b>Grid electricity tab</b> – CO₂ factor of the electricity bought from the grid:<br>
            <b>Fuel-based:</b> a fuel and its factor, with the system efficiency (kgCO₂/kWh) or the yearly
            consumption (physical units).<br>
            <b>Country-based:</b> a country and a grid category (intermittent/firm or grid losses).<br>
            <b>System-based:</b> a technology (unit/fuel pair), efficiency can be adjusted.<br>
            <b>Custom:</b> your own emission factor and efficiency.<br><br>
            <b>External costs</b> (both tabs): health costs of particulate matter and toxicity per kWh, by country,
            by fuel or your own values. Climate change is counted once, in the CO₂ price.<br><br>
            The old heating itself (fuel, price, efficiency, CO₂ factor) is entered under <b>Previous system</b>.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_emissions_fuel_help(self, parent, mode):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Fuel-based Emissions – Help")
        dlg.setFixedSize(380, 280)
        layout = QVBoxLayout(dlg)
        mode_text = "kgCO₂/kWh with <i>system efficiency</i>" if mode == "tj" \
            else "kgCO₂ per <i>physical units</i> with <i>yearly consumption</i>"
        msg = QLabel(f"""
            <b>Fuel-based Emissions</b><br><br>
            Select an emission metric and a fuel. This dialog operates in:<br>
            - <b>{mode_text}</b>.<br><br>
            <br>System efficiency input is in the range of <b>(0 – 1).</b>
            <br>For yearly fuel consumption input is needed in liters on tons.<br>
            <br>Make sure to provide a valid numeric input. Click <b>Save</b> to record the selection.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_emissions_country_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Country-based Emissions – Help")
        dlg.setFixedSize(380, 260)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Country-based Emissions</b><br><br>
            Choose the grid category and then select a country. The value is expressed in kgCO₂/kWh.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_emissions_system_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("System-based Emissions – Help")
        dlg.setFixedSize(380, 280)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>System-based Emissions</b><br><br>
            Select a generation technology (unit/fuel). Emission factors are in kgCO₂e/kWh.
            You can enter or adjust <b>system efficiency</b> (0–1). Click <b>Save</b> to record.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_emissions_custom_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Custom Emissions – Help")
        dlg.setFixedSize(380, 260)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Custom Emissions</b><br><br>
            Provide your own emission factor (kgCO₂/kWh) and system efficiency (0–1).
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    # External cost popups (refactored like PricePopupHandler)
    def show_external_country_popup(self):
        """
        Displays a popup showing external costs by country.
        """
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("External Cost by Country")
        dialog.setFixedSize(400, 350)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help Button
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_external_country_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        self.external_country_list = QListWidget()
        theme.set_role(self.external_country_list, "formList")
        layout.addWidget(self.external_country_list)

        # Populate list
        for country, impacts in self.external_cost_country.items():
            try:
                pm = impacts.get("Particulate matter", 0)
                ht = impacts.get("Human Toxicity", 0)
                display = f"{country} — Particulate Matter: {pm:.5f}, Human Toxicity: {ht:.5f}"
                self.external_country_list.addItem(display)
            except Exception as e:
                print(f"Error loading country {country}: {e}")

        # Save Button
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_external_country(dialog))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_external_country(self, dialog):
        selected_item = self.external_country_list.currentItem()
        if not selected_item:
            QMessageBox.warning(dialog, "No Selection", "Please select a country from the list.")
            return

        country_name = selected_item.text().split(" — ")[0]
        try:
            data = self.external_cost_country.get(country_name, {})
            pm = float(data.get("Particulate matter", 0))
            ht = float(data.get("Human Toxicity", 0))
        except Exception as e:
            QMessageBox.warning(dialog, "Error", f"Could not parse selected country data.\n{e}")
            return

        self.last_external_cost_country_inputs = {
            'mode': 'External cost country',
            'country': country_name,
            'external_pm_cost': f'{pm:.10g}',
            'external_ht_cost': f'{ht:.10g}',
        }

        self.workspace_manager.update("Input", "External Cost Inputs", self.last_external_cost_country_inputs, coordinates=False)
        self.workspace_manager.show_success("External cost by country saved successfully.")
        dialog.accept()


    def show_external_production_popup(self):
        """
        Displays a popup showing external costs by production type.
        """
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("External Cost by Production Type")
        dialog.setFixedSize(400, 350)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help Button
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_external_production_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        self.external_fuel_list = QListWidget()
        theme.set_role(self.external_fuel_list, "formList")
        layout.addWidget(self.external_fuel_list)

        # Populate list and attach the full entry as item data (avoid string parsing)
        for entry in self.external_cost_fuel_type:
            try:
                fuel   = entry.get("fuel",  entry.get("Technology", "Unknown"))
                region = entry.get("region", entry.get("Region", ""))
                pm     = entry.get("Particulate matter", 0)
                ht     = entry.get("Human Toxicity", 0)

                text = f"{fuel} ({region}) — Particulate Matter: {pm:.5f}, Human Toxicity: {ht:.5f}"
                item = QListWidgetItem(text)
                item.setData(Qt.UserRole, entry)           # <-- stash raw dict/row here
                self.external_fuel_list.addItem(item)
            except Exception as e:
                print(f"Error loading fuel entry: {e}")

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_external_production(dialog))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()


    def _save_external_production(self, dialog):
        item = self.external_fuel_list.currentItem()
        if not item:
            QMessageBox.warning(dialog, "No Selection", "Please select a fuel/region from the list.")
            return

        # Retrieve the original data instead of parsing the label text
        entry = item.data(Qt.UserRole)
        try:
            fuel   = entry.get("fuel", entry.get("Technology", "Unknown"))
            region = entry.get("region", entry.get("Region", ""))
            pm = float(entry.get("Particulate matter", 0))
            ht = float(entry.get("Human Toxicity", 0))

            self.last_external_cost_fuel_inputs = {
                'mode': 'External cost fuel',
                'fuel': fuel,
                'region': region,
                'external_pm_cost': f'{pm:.10g}',
                'external_ht_cost': f'{ht:.10g}',
            }

            self.workspace_manager.update("Input", "External Cost Inputs", self.last_external_cost_fuel_inputs, coordinates=False)
            self.workspace_manager.show_success("External cost by fuel type saved successfully.")
            dialog.accept()

        except Exception as e:
            QMessageBox.warning(dialog, "Error", f"Could not parse selected fuel entry.\n{e}")



    def show_external_manual_popup(self):
        """
        Popup for user to manually input external cost (€/kWh).
        """
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Custom External Cost Input")
        dialog.setFixedSize(300, 160)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help Button
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_external_manual_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Input 1: Particulate Matter
        row1 = QHBoxLayout()
        label1 = QLabel("Particulate Matter (€/kWh):")
        label1.setStyleSheet("font-weight: bold; font-size: 12px;")
        self.manual_pm_input = QLineEdit()
        self.manual_pm_input.setPlaceholderText("e.g. 0.015")
        row1.addWidget(label1)
        row1.addWidget(self.manual_pm_input)
        layout.addLayout(row1)

        # Input 2: Human Toxicity
        row2 = QHBoxLayout()
        label2 = QLabel("Human Toxicity (€/kWh):")
        label2.setStyleSheet("font-weight: bold; font-size: 12px;")
        self.manual_ht_input = QLineEdit()
        self.manual_ht_input.setPlaceholderText("e.g. 0.030")
        row2.addWidget(label2)
        row2.addWidget(self.manual_ht_input)
        layout.addLayout(row2)

        # Save Button
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_external_manual(dialog))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_external_manual(self, dialog):
        val_pm = self.manual_pm_input.text()
        val_ht = self.manual_ht_input.text()
        try:
            parsed_pm = float(val_pm)
            parsed_ht = float(val_ht)

            self.last_external_cost_manual_inputs = {
                'mode': 'External cost manual',
                'external_pm_cost': parsed_pm,
                'external_ht_cost': parsed_ht
            }

            self.workspace_manager.update("Input", "External Cost Inputs", self.last_external_cost_manual_inputs, coordinates=False)
            self.workspace_manager.show_success("Manual external cost saved successfully.")
            dialog.accept()

        except ValueError:
            QMessageBox.warning(dialog, "Invalid Input", "Please enter valid numbers for both fields.")


    # Help dialogs for external costs
    def show_external_country_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("External Cost by Country – Help")
        dlg.setFixedSize(380, 260)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>External Cost by Country</b><br><br>
            Select a country to use its aggregated external cost factors (€/kWh), including:<br>
            • <b>Particulate matter</b><br>
            • <b>Human toxicity</b><br><br>
            Click <b>Save</b> to record your selection.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_external_production_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("External Cost by Production Type – Help")
        dlg.setFixedSize(380, 280)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>External Cost by Production Type</b><br><br>
            Choose a fuel/technology and its region. Each entry lists external cost factors in €/kWh:<br>
            • <b>Particulate matter</b><br>
            • <b>Human toxicity</b><br><br>
            Click <b>Save</b> to record your selection.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_external_manual_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Custom External Cost – Help")
        dlg.setFixedSize(380, 240)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Custom External Cost</b><br><br>
            Enter your own external cost values in €/kWh for:<br>
            • <b>Particulate matter</b><br>
            • <b>Human toxicity</b><br><br>
            Use decimals (e.g., 0.0250). Click <b>Save</b> to apply.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()


class ThermalEmissionsPopupHandler:
    checkbox_style = """
        QCheckBox {
            font-weight: bold;
            font-size: 12px;
        }
    """

    last_emission_fuel_inputs = {
        'emission_price': '0.07',
        'fuel_name': '',
        'fuel_price': '',
        'emission_metric': '',
        'emission_value': '',
        'system_efficiency': '',
        "fuel_consumption": '',
        'mode': '',
    }

    last_emission_system_inputs = {
        'emission_price': '',
        'fuel_name': '',
        'fuel_price': '',
        'emission_metric': "",
        'emission_value': '',
        'system_efficiency': '',
        'mode': 'system',
    }

    last_emission_custom_inputs = {
        'emission_price': '',
        'fuel_price': '',
        'emission_metric': "",
        'emission_value': '',
        'system_efficiency':'',
        'mode': 'custom',
    }

    last_external_cost_country_inputs = {
        'mode': 'External cost country',
        'country': '',
        'external_pm_cost': '',
        'external_ht_cost': ''
    }

    last_external_cost_fuel_inputs = {
        'mode': 'External cost production',
        'fuel': '',
        'region':'',
        'external_pm_cost':'',
        'external_ht_cost': ''
    }

    last_external_cost_manual_inputs = {
        'mode': 'External cost manual',
        'external_pm_cost': '',
        'external_ht_cost': ''
    }

    def __init__(self, parent, toolbar, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.workspace_manager = workspace_manager
        self.validate = Technology(self.parent)

        self.co2_loader = CO2DataLoader()
        base_dir = "Co2"
        
        co2_fuels_path = resource_path(os.path.join(base_dir, "co2_fules.xlsx"))
        co2_heat_prod_path = resource_path(os.path.join(base_dir, "co2_heating_production_type.xlsx"))
        
        self.co2_fuels_tj, self.co2_fuels_units = self.co2_loader.get_co2_by_fuel(co2_fuels_path)
        self.co2_by_production = self.co2_loader.get_co2_by_production_type(co2_heat_prod_path)
        
        self.external_cost_loader = ExternalCostDataLoader()
        ext_country_heat_path = resource_path(os.path.join(base_dir, "External_cost_country_heating.xlsx"))
        ext_prod_heat_path    = resource_path(os.path.join(base_dir, "External_cost_production_type_heating.xlsx"))
        
        self.external_cost_country = self.external_cost_loader.get_external_cost_by_country(ext_country_heat_path)
        self.external_cost_fuel_type = self.external_cost_loader.get_external_cost_by_fuel_type(ext_prod_heat_path)

        self.last_co2_price = self.last_emission_fuel_inputs.get('emission_price', '0.07')

    # Top-level popup
    def show_popup(self, pos=None):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Thermal Emission Inputs")
        dialog.setFixedSize(550, 350)
        dialog.setModal(True)

        theme.set_role(dialog, "formCard")

        layout = QVBoxLayout(dialog)

        # Help
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_thermal_main_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)

        container = QWidget()
        container_layout = QVBoxLayout(container)
        scroll.setWidget(container)

        self.build_heating_content(container_layout)
        self.build_external_content(container_layout)

        # Close
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(lambda: self._save_and_close_price(dialog))
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)

        dialog.exec_()

    def build_heating_content(self, container_layout):
        """Old heating: fuel / system type / custom (fuel price, efficiency, CO₂ factor) -> Previous system."""
        group_box = QGroupBox("Heat supply before the investment")
        group_layout = QVBoxLayout(group_box)

        # the CO₂ price is asked once, in CO₂ and Externalities; the sub-dialogs read it from here
        self.co2_price_input = QLineEdit(EmissionsPopupHandler.last_emission_fuel_inputs['emission_price'])
        self.co2_price_input.hide()

        self.fuel_check = QCheckBox("By fuel: price, efficiency or yearly consumption, CO₂ factor")
        self.system_check = QCheckBox("By system type (list): efficiency, CO₂ factor, fuel price")
        self.custom_check = QCheckBox("Custom values: efficiency, fuel price, CO₂ factor")

        self.fuel_tj_check = QCheckBox("Fuels in (kgCO₂/kWh)")
        self.fuel_unit_check = QCheckBox("Fuels in (kgCO₂/physical units)")
        for box in [self.fuel_tj_check, self.fuel_unit_check]:
            box.hide()

        indent_layout = QVBoxLayout()
        indent_layout.setContentsMargins(25, 0, 0, 0)
        indent_layout.addWidget(self.fuel_tj_check)
        indent_layout.addWidget(self.fuel_unit_check)

        self.fuel_check.stateChanged.connect(lambda s: self.handle_check('fuel', s))
        self.system_check.stateChanged.connect(lambda s: self.handle_check('system', s))
        self.custom_check.stateChanged.connect(lambda s: self.handle_check('custom', s))

        self.fuel_tj_check.stateChanged.connect(lambda s, sender=self.fuel_tj_check: self._subcheck_changed(s, sender))
        self.fuel_unit_check.stateChanged.connect(lambda s, sender=self.fuel_unit_check: self._subcheck_changed(s, sender))

        group_layout.addWidget(self.fuel_check)
        group_layout.addLayout(indent_layout)
        group_layout.addWidget(self.system_check)
        group_layout.addWidget(self.custom_check)
        container_layout.addWidget(group_box)

    def build_external_content(self, container_layout):
        """External costs of the old heating -> CO₂ and Externalities, tab "Old heating"."""
        if not hasattr(self, "co2_price_input"):
            self.co2_price_input = QLineEdit(EmissionsPopupHandler.last_emission_fuel_inputs['emission_price'])
            self.co2_price_input.hide()
        # External costs group
        external_group = QGroupBox("External costs of the old heating")
        external_layout = QVBoxLayout(external_group)

        self.external_country_check = QCheckBox("External cost based on country")
        self.external_fuel_check = QCheckBox("External cost based on fuel type")
        self.external_manual_check = QCheckBox("External cost with custom input")

        external_layout.addWidget(self.external_country_check)
        external_layout.addWidget(self.external_fuel_check)
        external_layout.addWidget(self.external_manual_check)
        container_layout.addWidget(external_group)

        self.external_country_check.stateChanged.connect(lambda s: self.handle_external_check("country", s))
        self.external_fuel_check.stateChanged.connect(lambda s: self.handle_external_check("production", s))
        self.external_manual_check.stateChanged.connect(lambda s: self.handle_external_check("manual", s))

    # Toggle handlers 
    def handle_check(self, selected, state):
        if state != Qt.Checked:
            return
        box_map = {'fuel': self.fuel_check, 'system': self.system_check, 'custom': self.custom_check}
        for key, box in box_map.items():
            box.blockSignals(True)
            box.setChecked(key == selected)
            box.blockSignals(False)

        if selected == 'fuel':
            self.fuel_tj_check.show()
            self.fuel_unit_check.show()
        else:
            self.fuel_tj_check.hide()
            self.fuel_unit_check.hide()
            self.fuel_tj_check.setChecked(False)
            self.fuel_unit_check.setChecked(False)

        if selected == 'system':
            self.show_production_popup()
        elif selected == 'custom':
            self.show_custom_popup()

    def _subcheck_changed(self, state, sender):
        if state != Qt.Checked:
            return
        if sender == self.fuel_tj_check:
            self.fuel_unit_check.blockSignals(True)
            self.fuel_unit_check.setChecked(False)
            self.fuel_unit_check.blockSignals(False)
            self.show_fuel_popup("tj")
        elif sender == self.fuel_unit_check:
            self.fuel_tj_check.blockSignals(True)
            self.fuel_tj_check.setChecked(False)
            self.fuel_tj_check.blockSignals(False)
            self.show_fuel_popup("unit")

    def handle_external_check(self, selected, state):
        if state != Qt.Checked:
            return
        box_map = {'country': self.external_country_check, 'production': self.external_fuel_check, 'manual': self.external_manual_check}
        for key, box in box_map.items():
            box.blockSignals(True)
            box.setChecked(key == selected)
            box.blockSignals(False)

        if selected == 'country':
            self.show_external_country_popup()
        elif selected == 'production':
            self.show_external_production_popup()
        elif selected == 'manual':
            self.show_external_manual_popup()

    # Shared helpers
    def _parse_and_store_price(self, parent_dialog=None):
        val = self.co2_price_input.text()
        if not val:
            return True
        try:
            parsed = float(val)
            self.last_co2_price = f"{parsed:.5f}"
            self.last_emission_fuel_inputs['emission_price'] = self.last_co2_price
            self.last_emission_system_inputs['emission_price'] = self.last_co2_price
            self.last_emission_custom_inputs['emission_price'] = self.last_co2_price
            return True
        except ValueError:
            QMessageBox.warning(parent_dialog or self.parent, "Invalid Emission price Input", "Please enter a valid number.")
            return False

    def _save_and_close_price(self, dialog):
        if self._parse_and_store_price(dialog):
            dialog.accept()

    # Fuel popup
    def show_fuel_popup(self, mode="tj"):
        import pandas as pd
        data = self.co2_fuels_tj if mode == "tj" else self.co2_fuels_units
        title = "Fuels in (kgCO₂/kWh)" if mode == "tj" else "Fuels in (kgCO₂/physical units)"

        dialog = QDialog(self.parent)

        remove_qt_help_button(dialog)
        dialog.setWindowTitle(title)
        dialog.setFixedSize(400, 380)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_thermal_fuel_help(dialog, mode))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Inputs (efficiency/consumption + fuel price)
        input_container = QVBoxLayout()

        row1 = QHBoxLayout()
        input_label = QLabel("System Efficiency:" if mode == "tj" else "Yearly fuel consumption (liters or tons):")
        input_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        input_field = QLineEdit()
        input_field.setPlaceholderText("e.g. 0.85" if mode == "tj" else "e.g. 1500")
        input_field.setAlignment(Qt.AlignLeft)
        row1.addWidget(input_label)
        row1.addWidget(input_field)

        row2 = QHBoxLayout()
        input_label_price = QLabel("Fuel price (€/kWh):" if mode == "tj" else "Fuel price (€/tons or liters):")
        input_label_price.setStyleSheet("font-weight: bold; font-size: 12px;")
        input_field_price = QLineEdit()
        input_field_price.setAlignment(Qt.AlignLeft)
        row2.addWidget(input_label_price)
        row2.addWidget(input_field_price)

        if mode == "tj":
            validator = QDoubleValidator(0.0, 1.0, 4, input_field)
            validator.setNotation(QDoubleValidator.StandardNotation)
            input_field.setValidator(validator)

        if mode == "tj" and self.last_emission_fuel_inputs.get("system_efficiency"):
            input_field.setText(str(self.last_emission_fuel_inputs["system_efficiency"]))
        elif mode != "tj" and self.last_emission_fuel_inputs.get("fuel_consumption"):
            input_field.setText(str(self.last_emission_fuel_inputs["fuel_consumption"]))
        if self.last_emission_fuel_inputs.get("fuel_price"):
            input_field_price.setText(str(self.last_emission_fuel_inputs["fuel_price"]))

        input_container.addLayout(row1)
        input_container.addLayout(row2)
        layout.addLayout(input_container)

        # Metric selector
        metric_label = QLabel("Select emission metric:")
        metric_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        metric_selector = QComboBox()
        metric_selector.setFixedWidth(150)
        metric_selector.addItems(["kg CO2", "kg CO2e", "kg CO2e incl, unox, carbon"])
        layout.addWidget(metric_label)
        layout.addWidget(metric_selector)

        # Fuel list
        fuel_list = QListWidget()
        theme.set_role(fuel_list, "formList")

        input_frame = QFrame()
        theme.set_role(input_frame, "formCard")
        input_layout = QVBoxLayout(input_frame)
        input_layout.addWidget(fuel_list)
        layout.addWidget(input_frame)

        metric_map = {"kg CO2": "kg_CO2", "kg CO2e": "kg_CO2e", "kg CO2e incl, unox, carbon": "kg_CO2e_incl_unox"}

        def update_fuel_list():
            fuel_list.clear()
            selected_metric = metric_map[metric_selector.currentText()]
            for fuel, values in data.items():
                val = values.get(selected_metric)
                display = f"{fuel} — {'N/A' if pd.isna(val) else f'{val:.5f}'}"
                fuel_list.addItem(display)

        metric_selector.currentTextChanged.connect(update_fuel_list)
        update_fuel_list()

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_fuel_emissions(dialog, fuel_list, input_field, input_field_price, metric_selector, mode))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_fuel_emissions(self, dialog, fuel_list, input_field, input_field_price, metric_selector, mode):
        selected_item = fuel_list.currentItem()
        input_value = input_field.text()
        input_value_price = input_field_price.text()

        if not selected_item or not input_value:
            QMessageBox.warning(dialog, "Missing Input", "Please select a fuel and provide input.")
            return

        try:
            numeric_value = float(input_value)
            numeric_value_price = float(input_value_price)
        except ValueError:
            QMessageBox.warning(dialog, "Invalid Input", "Please enter a valid number.")
            return
        
        # Enforce 0–1 for efficiency when mode == "tj"
        if mode == "tj" and not (0.0 <= numeric_value <= 1.0):
            QMessageBox.warning(dialog, "Invalid Efficiency", "System efficiency must be between 0 and 1.")
            return

        if not self._parse_and_store_price(dialog):
            return

        fuel_text = selected_item.text().split(" — ")[0]
        try:
            emission_value = float(selected_item.text().split(" — ")[1])
        except (IndexError, ValueError):
            emission_value = None
        metric_label_str = metric_selector.currentText()

        if mode == "tj":
            self.last_emission_fuel_inputs["system_efficiency"] = numeric_value
            self.last_emission_fuel_inputs["fuel_consumption"] = ''
        else:
            self.last_emission_fuel_inputs["fuel_consumption"] = numeric_value
            self.last_emission_fuel_inputs["system_efficiency"] = ''
        self.last_emission_fuel_inputs["fuel_price"] = numeric_value_price

        self.last_emission_fuel_inputs = {
            'emission_price': self.last_co2_price,
            'fuel_name': fuel_text,
            'fuel_price': numeric_value_price,
            'emission_metric': metric_label_str,
            'emission_value': emission_value,
            'system_efficiency': numeric_value if mode == 'tj' else '',
            'fuel_consumption': '' if mode == 'tj' else numeric_value,
            'mode': 'fuels in kWh' if mode == 'tj' else 'yearly fuel consumption',
        }

        self.workspace_manager.update("Input", "Previous Heating System", self.last_emission_fuel_inputs, coordinates=False)
        self.workspace_manager.show_success("Fuel emissions input saved successfully.")
        dialog.accept()

    # Production popup
    def show_production_popup(self):
        """
        Thermal production popup: clicking a list item fills the System Efficiency field.
        """
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Emission Factors by Generation Technology")
        dialog.setFixedSize(400, 360)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        # Help Button
        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_thermal_system_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        # Inputs (efficiency + optional fuel price)
        input_container = QVBoxLayout()

        row1 = QHBoxLayout()
        eff_label = QLabel("System Efficiency:")
        eff_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        efficiency_input = QLineEdit()
        efficiency_input.setAlignment(Qt.AlignLeft)
        # EXACTLY two decimals allowed, range 0..1
        eff_validator = QDoubleValidator(0.0, 1.0, 3, efficiency_input)
        eff_validator.setNotation(QDoubleValidator.StandardNotation)
        efficiency_input.setValidator(eff_validator)
        row1.addWidget(eff_label)
        row1.addWidget(efficiency_input)

        row2 = QHBoxLayout()
        price_label = QLabel("Fuel price (€/kWh):")
        price_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        price_input = QLineEdit()
        price_input.setAlignment(Qt.AlignLeft)
        row2.addWidget(price_label)
        row2.addWidget(price_input)

        input_container.addLayout(row1)
        input_container.addLayout(row2)
        layout.addLayout(input_container)

        # List of technologies
        production_list = QListWidget()
        theme.set_role(production_list, "formList")

        frame = QFrame()
        theme.set_role(frame, "formCard")
        fl = QVBoxLayout(frame)
        fl.addWidget(production_list)
        layout.addWidget(frame)

        # Helper to read likely column names
        def _get(entry, key, default=None):
            val = entry.get(key)
            return default if val is None else val

        # Build list items; show EF if present, otherwise price; format to 2 decimals
        for entry in self.co2_by_production:
            unit  = _get(entry, "unit_type", "Unknown")
            fuel  = _get(entry, "fuel", "Unknown")
            ef    = _get(entry, "EF_kgCO2e_per_kWh", None)
            price = _get(entry, "fuel_price", None)

            def _fmt2(val):
                try:
                    return f"{float(val):.2f}"
                except Exception:
                    return "N/A"

            right_val = _fmt2(ef) if ef is not None else (_fmt2(price) if price is not None else "N/A")
            text = f"{unit} / {fuel} — {right_val}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, entry)   
            production_list.addItem(item)

        # On select: fill efficiency if available; else clear. Also prefill price if present.
        def on_item_selected():
            item = production_list.currentItem()
            if not item:
                return
            entry = item.data(Qt.UserRole) or {}

            def to_float_or_none(v):
                try:
                    f = float(v)
                    # NaN check: NaN != NaN
                    return None if f != f else f
                except Exception:
                    s = str(v).strip().lower()
                    return None if s in {"", "na", "n/a", "none", "null", "-"} else None

            eff_f = to_float_or_none(entry.get("efficiency"))
            if eff_f is None:
                efficiency_input.clear()        # leave blank if missing
            else:
                efficiency_input.setText(f"{eff_f:.2f}")

            price_val = entry.get("fuel_price")
            if price_val is not None and not price_input.text().strip():
                try:
                    price_input.setText(f"{float(price_val):.2f}")
                except Exception:
                    price_input.setText(str(price_val))

        production_list.currentRowChanged.connect(lambda _: on_item_selected())
        production_list.itemClicked.connect(lambda _: on_item_selected())


        # Save button
        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_system_emissions(dialog, production_list, efficiency_input, price_input))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_system_emissions(self, dialog, production_list, efficiency_input, price_input):
        item = production_list.currentItem()
        eff_text = efficiency_input.text()
        price_text = price_input.text()

        if not item or not eff_text:
            QMessageBox.warning(dialog, "Missing Input", "Please select a generation unit and provide efficiency.")
            return

        # Validate numbers
        try:
            efficiency = float(eff_text)
            price = float(price_text) if price_text.strip() else 0.0
        except ValueError:
            QMessageBox.warning(dialog, "Invalid Input", "Please enter valid numeric values.")
            return

        # Enforce 0–1
        if not (0.0 <= efficiency <= 1.0):
            QMessageBox.warning(dialog, "Invalid Efficiency", "System efficiency must be between 0 and 1.")
            return

        # Store CO2 price
        val = self.co2_price_input.text()
        if val:
            try:
                parsed = float(val)
                self.last_co2_price = f"{parsed:.5f}"
                self.last_emission_fuel_inputs['emission_price'] = self.last_co2_price
                self.last_emission_system_inputs['emission_price'] = self.last_co2_price
            except ValueError:
                QMessageBox.warning(dialog, "Invalid Emission price Input", "Please enter a valid number.")
                return

        entry = item.data(Qt.UserRole) or {}
        unit = entry.get("unit_type") or entry.get("Unit") or "Unknown"
        fuel = entry.get("fuel") or entry.get("Fuel") or "Unknown"
        display_name = f"{unit} / {fuel}"

        ef = entry.get("EF_kgCO2e_per_kWh") or entry.get("EF_kgCO2_per_kWh")
        try:
            emission_value = float(ef) if ef is not None else None
        except Exception:
            emission_value = None

        self.last_emission_system_inputs = {
            'emission_price': self.last_co2_price,
            'fuel_price': price,
            'system_name': display_name,
            'emission_metric': "kgCO₂e/kWh",
            'emission_value': emission_value,
            'system_efficiency': efficiency,
            'mode': 'System type',
        }

        self.workspace_manager.update("Input", "Previous Heating System", self.last_emission_system_inputs, coordinates=False)
        self.workspace_manager.show_success("Generation emission input saved successfully.")
        dialog.accept()

    # Custom popup
    def show_custom_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Emission factors custom Input")
        dialog.setFixedSize(300, 200)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_thermal_custom_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        input_container = QVBoxLayout()

        row1 = QHBoxLayout()
        input_label = QLabel("System Efficiency:")
        input_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        input_field = QLineEdit()
        input_field.setPlaceholderText("e.g. 0.85")
        input_field.setAlignment(Qt.AlignLeft)
        validator = QDoubleValidator(0.0, 1.0, 4, input_field)
        validator.setNotation(QDoubleValidator.StandardNotation)
        input_field.setValidator(validator)
        row1.addWidget(input_label)
        row1.addWidget(input_field)

        row2 = QHBoxLayout()
        input_label_price = QLabel("Fuel price (€/kWh):")
        input_label_price.setStyleSheet("font-weight: bold; font-size: 12px;")
        input_field_price = QLineEdit()
        input_field_price.setAlignment(Qt.AlignLeft)
        row2.addWidget(input_label_price)
        row2.addWidget(input_field_price)

        row3 = QHBoxLayout()
        input_label_emission = QLabel("Emission Factor (kgCO₂/kWh):")
        input_label_emission.setStyleSheet("font-weight: bold; font-size: 12px;")
        input_field_emission = QLineEdit()
        input_field_emission.setPlaceholderText("e.g. 0.300")
        input_field_emission.setAlignment(Qt.AlignLeft)
        row3.addWidget(input_label_emission)
        row3.addWidget(input_field_emission)

        input_container.addLayout(row1)
        input_container.addLayout(row2)
        input_container.addLayout(row3)
        layout.addLayout(input_container)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_custom_emissions(dialog, input_field, input_field_price, input_field_emission))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_custom_emissions(self, dialog, input_field, input_field_price, input_field_emission):
        eff_val = input_field.text()
        price_val = input_field_price.text()
        ef_val = input_field_emission.text()

        if not eff_val or not ef_val or not price_val:
            QMessageBox.warning(dialog, "Missing Input", "Please enter both efficiency and emission factor.")
            return

        try:
            eff = float(eff_val)
            ef = float(ef_val)
            price = float(price_val)
        except ValueError:
            QMessageBox.warning(dialog, "Invalid Input", "Please enter valid numbers.")
            return
        
        # Enforce 0–1
        if not (0.0 <= eff <= 1.0):
            QMessageBox.warning(dialog, "Invalid Efficiency", "System efficiency must be between 0 and 1.")
            return

        if not self._parse_and_store_price(dialog):
            return

        self.last_emission_custom_inputs = {
            'emission_price': self.last_co2_price,
            "fuel_price": price,
            'emission_metric': "kgCO₂/kWh",
            'emission_value': ef,
            'system_efficiency': eff,
            'mode': 'custom',
        }

        self.workspace_manager.update("Input", "Previous Heating System", self.last_emission_custom_inputs, coordinates=False)
        self.workspace_manager.show_success("Custom emission input saved successfully.")
        dialog.accept()

    # External costs (country)
    def show_external_country_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("External Cost by Country")
        dialog.setFixedSize(400, 350)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_thermal_external_country_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        self.external_country_list = QListWidget()
        theme.set_role(self.external_country_list, "formList")
        layout.addWidget(self.external_country_list)

        for country, impacts in self.external_cost_country.items():
            try:
                pm = impacts.get("Particulate matter", 0)
                ht = impacts.get("Human Toxicity", 0)
                display = f"{country} — Particulate Matter: {pm:.5f}, Human Toxicity: {ht:.5f}"
                self.external_country_list.addItem(display)
            except Exception as e:
                print(f"Error loading country {country}: {e}")

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_external_country(dialog))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_external_country(self, dialog):
        selected_item = self.external_country_list.currentItem()
        if not selected_item:
            QMessageBox.warning(dialog, "No Selection", "Please select a country from the list.")
            return

        country_name = selected_item.text().split(" — ")[0]
        try:
            data = self.external_cost_country.get(country_name, {})
            pm = float(data.get("Particulate matter", 0))
            ht = float(data.get("Human Toxicity", 0))
        except Exception as e:
            QMessageBox.warning(dialog, "Error", f"Could not parse selected country data.\n{e}")
            return

        self.last_external_cost_country_inputs = {
            'mode': 'External cost country',
            'country': country_name,
            'external_pm_cost': f'{pm:.10g}',
            'external_ht_cost': f'{ht:.10g}',
        }

        self.workspace_manager.update("Input", "Thermal External Cost Inputs", self.last_external_cost_country_inputs, coordinates=False)
        self.workspace_manager.show_success("External cost by country saved successfully.")
        dialog.accept()

    # External costs (production) – safe item data
    def show_external_production_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("External Cost by Production Type")
        dialog.setFixedSize(400, 350)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_thermal_external_production_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        self.external_fuel_list = QListWidget()
        theme.set_role(self.external_fuel_list, "formList")
        layout.addWidget(self.external_fuel_list)

        # Attach full row to the item
        for entry in self.external_cost_fuel_type:
            try:
                fuel   = entry.get("fuel", entry.get("Technology", "Unknown"))
                region = entry.get("region", entry.get("Region", ""))
                pm     = entry.get("Particulate matter", 0)
                ht     = entry.get("Human Toxicity", 0)
                text = f"{fuel} ({region}) — Particulate Matter: {pm:.5f}, Human Toxicity: {ht:.5f}"
                item = QListWidgetItem(text)
                item.setData(Qt.UserRole, entry)
                self.external_fuel_list.addItem(item)
            except Exception as e:
                print(f"Error loading fuel entry: {e}")

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_external_production(dialog))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_external_production(self, dialog):
        item = self.external_fuel_list.currentItem()
        if not item:
            QMessageBox.warning(dialog, "No Selection", "Please select a fuel/region from the list.")
            return

        try:
            entry = item.data(Qt.UserRole)
            fuel   = entry.get("fuel", entry.get("Technology", "Unknown"))
            region = entry.get("region", entry.get("Region", ""))
            pm = float(entry.get("Particulate matter", 0))
            ht = float(entry.get("Human Toxicity", 0))

            self.last_external_cost_fuel_inputs = {
                'mode': 'External cost fuel',
                'fuel': fuel,
                'region': region,
                'external_pm_cost': f'{pm:.10g}',
                'external_ht_cost': f'{ht:.10g}',
            }

            self.workspace_manager.update("Input", "Thermal External Cost Inputs", self.last_external_cost_fuel_inputs, coordinates=False)
            self.workspace_manager.show_success("External cost by fuel type saved successfully.")
            dialog.accept()

        except Exception as e:
            QMessageBox.warning(dialog, "Error", f"Could not parse selected fuel entry.\n{e}")

    # External costs 
    def show_external_manual_popup(self):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Custom External Cost Input")
        dialog.setFixedSize(300, 160)
        dialog.setModal(True)

        layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        top_row.addStretch()
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.show_thermal_external_manual_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        row1 = QHBoxLayout()
        label1 = QLabel("Particulate Matter (€/kWh):")
        label1.setStyleSheet("font-weight: bold; font-size: 12px;")
        self.manual_pm_input = QLineEdit()
        self.manual_pm_input.setPlaceholderText("e.g. 0.015")
        row1.addWidget(label1)
        row1.addWidget(self.manual_pm_input)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        label2 = QLabel("Human Toxicity (€/kWh):")
        label2.setStyleSheet("font-weight: bold; font-size: 12px;")
        self.manual_ht_input = QLineEdit()
        self.manual_ht_input.setPlaceholderText("e.g. 0.030")
        row2.addWidget(label2)
        row2.addWidget(self.manual_ht_input)
        layout.addLayout(row2)

        save_btn = QPushButton("Save")
        theme.set_variant(save_btn, "primary")
        save_btn.clicked.connect(lambda: forms.numbers_ok(save_btn.window()) and self._save_external_manual(dialog))
        layout.addWidget(save_btn, alignment=Qt.AlignRight)

        dialog.exec_()

    def _save_external_manual(self, dialog):
        val_pm = self.manual_pm_input.text()
        val_ht = self.manual_ht_input.text()
        try:
            parsed_pm = float(val_pm)
            parsed_ht = float(val_ht)

            self.last_external_cost_manual_inputs = {
                'mode': 'External cost manual',
                'external_pm_cost': parsed_pm,
                'external_ht_cost': parsed_ht
            }

            self.workspace_manager.update("Input", "Thermal External Cost Inputs", self.last_external_cost_manual_inputs, coordinates=False)
            self.workspace_manager.show_success("Manual external cost saved successfully.")
            dialog.accept()

        except ValueError:
            QMessageBox.warning(dialog, "Invalid Input", "Please enter valid numbers for both fields.")

    # Help dialogs
    def show_thermal_main_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Thermal Emissions – Help")
        dlg.setFixedSize(380, 320)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Thermal Emissions – Input Help</b><br><br>
            <b>CO₂ emissions price:</b> €/kgCO₂ used to compute emission costs.<br><br>
            <b>Fuel-based:</b> Pick a fuel and metric. Provide efficiency (kgCO₂/kWh mode) or yearly consumption (physical units) and fuel price.<br><br>
            <b>System-based:</b> Select technology, set efficiency and fuel price.<br><br>
            <b>Custom:</b> Enter your own efficiency, fuel price and emission factor.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_thermal_fuel_help(self, parent, mode):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Fuel-based Thermal Emissions – Help")
        dlg.setFixedSize(380, 300)
        layout = QVBoxLayout(dlg)
        mode_text = "kgCO₂/kWh with efficiency in the range (0 - 1) + fuel price" if mode == "tj" else "kgCO₂ per physical unit with yearly consumption + fuel price"
        msg = QLabel(f"""
            <b>Fuel-based Thermal Emissions</b><br><br>
            Select a metric and a fuel. This dialog uses <b>{mode_text}</b>.<br>
            Provide valid numeric inputs, then press <b>Save</b>.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_thermal_system_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("System-based Thermal Emissions – Help")
        dlg.setFixedSize(380, 280)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>System-based Thermal Emissions</b><br><br>
            Select technology. Emission factors are in kgCO₂e/kWh.
            Enter or adjust system efficiency <b>(0 – 1)</b> and fuel price (€/kWh), then click <b>Save</b>.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_thermal_custom_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Custom Thermal Emissions – Help")
        dlg.setFixedSize(380, 280)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Custom Thermal Emissions</b><br><br>
            Enter system efficiency (0–1), fuel price (€/kWh) and an emission factor (kgCO₂/kWh).
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_thermal_external_country_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Thermal External Cost (Country) – Help")
        dlg.setFixedSize(380, 260)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>External Cost by Country</b><br><br>
            Select country-specific external cost values (€/kWh) for particulate matter and human toxicity.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_thermal_external_production_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Thermal External Cost (Production) – Help")
        dlg.setFixedSize(380, 280)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>External Cost by Production Type</b><br><br>
            Choose fuel/technology and region. Values are €/kWh for particulate matter and human toxicity.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()

    def show_thermal_external_manual_help(self, parent):
        dlg = QDialog(parent)
        remove_qt_help_button(dlg)
        dlg.setWindowTitle("Thermal External Cost (Custom) – Help")
        dlg.setFixedSize(380, 240)
        layout = QVBoxLayout(dlg)
        msg = QLabel("""
            <b>Custom External Cost</b><br><br>
            Enter your own €/kWh values for particulate matter and human toxicity, then Save.
        """)
        msg.setWordWrap(True)
        layout.addWidget(msg)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)
        dlg.exec()


class Co2ExternalitiesPopupHandler:
    """'CO₂ and Externalities' (decision 2026-12-05, option B): one CO₂ price, the grid CO₂ factor and the external
    costs of grid electricity and of the old heating. Replaces the two dialogs 'Electricity CO₂' and 'Thermal CO₂';
    the sub-dialogs and what they store are the same as before."""

    def __init__(self, parent, toolbar, workspace_manager):
        self.parent = parent
        self.grid = EmissionsPopupHandler(parent, toolbar, workspace_manager)
        self.heating = ThermalEmissionsPopupHandler(parent, toolbar, workspace_manager)

    def show_popup(self, pos=None):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("CO₂ and Externalities")
        dialog.setFixedSize(580, 440)
        dialog.setModal(True)
        layout = QVBoxLayout(dialog)

        top_row = QHBoxLayout()
        intro = QLabel("CO₂ factor and external costs of the energy the system replaces. "
                       "The old heating itself (fuel, price, efficiency) is entered under Previous system.")
        intro.setWordWrap(True)
        theme.set_role(intro, "hint")
        top_row.addWidget(intro, 1)
        help_btn = QPushButton("?")
        help_btn.setFixedSize(35, 35)
        help_btn.clicked.connect(lambda: self.grid.show_emissions_main_help(dialog))
        top_row.addWidget(help_btn)
        layout.addLayout(top_row)

        tabs = QTabWidget()
        for title, build in (("Grid electricity", self.grid.build_content),
                             ("Old heating", self.heating.build_external_content)):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            container = QWidget()
            container_layout = QVBoxLayout(container)
            build(container_layout)
            container_layout.addStretch(1)
            scroll.setWidget(container)
            tabs.addTab(scroll, title)
        layout.addWidget(tabs, 1)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(lambda: self._close(dialog))
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)
        dialog.exec_()

    def _close(self, dialog):
        if not self.grid._parse_and_store_price(dialog):
            return
        price = EmissionsPopupHandler.last_emission_fuel_inputs["emission_price"]
        for d in (ThermalEmissionsPopupHandler.last_emission_fuel_inputs,
                  ThermalEmissionsPopupHandler.last_emission_system_inputs,
                  ThermalEmissionsPopupHandler.last_emission_custom_inputs):
            d["emission_price"] = price                 # one CO₂ price for both sides
        dialog.accept()


class PreviousSystemPopupHandler:
    """'Previous system' (decision 2026-12-05, option B): the old heating that the new system replaces. Its fuel cost
    gives the fuel saving in B, its CO₂ factor the CO₂ avoided (stored as 'Previous Heating System')."""

    def __init__(self, parent, toolbar, workspace_manager):
        self.parent = parent
        self.toolbar = toolbar
        self.workspace_manager = workspace_manager
        self.heating = ThermalEmissionsPopupHandler(parent, toolbar, workspace_manager)

    def _saved_summary(self):
        data = {}
        try:
            data = self.workspace_manager.get_workspace_data() or {}
        except Exception:
            pass
        v = data.get("Input: Previous Heating System")
        if not isinstance(v, dict):
            return "Nothing saved yet. Needed when the system covers heating demand."
        parts = [str(v.get("fuel_name") or v.get("mode") or "").strip()]
        if v.get("system_efficiency") not in (None, ""):
            parts.append(f"efficiency {v.get('system_efficiency')}")
        if v.get("fuel_consumption") not in (None, ""):
            parts.append(f"yearly consumption {v.get('fuel_consumption')}")
        if v.get("fuel_price") not in (None, ""):
            parts.append(f"fuel price {v.get('fuel_price')}")
        if v.get("emission_value") not in (None, ""):
            parts.append(f"CO₂ {v.get('emission_value')}")
        return "Saved: " + " · ".join(p for p in parts if p)

    def show_popup(self, pos=None):
        dialog = QDialog(self.parent)
        remove_qt_help_button(dialog)
        dialog.setWindowTitle("Previous system")
        dialog.setFixedSize(560, 430)
        dialog.setModal(True)
        layout = QVBoxLayout(dialog)

        elec = QGroupBox("Electricity before the investment")
        el = QVBoxLayout(elec)
        info = QLabel("All electricity was bought from the grid. Its CO₂ factor and external costs are set in "
                      "CO₂ and Externalities.")
        info.setWordWrap(True)
        theme.set_role(info, "hint")
        el.addWidget(info)
        layout.addWidget(elec)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        container = QWidget()
        container_layout = QVBoxLayout(container)
        hint = QLabel("The fuel cost of the old heating gives the fuel saving in the annual benefit; its CO₂ factor "
                      "gives the CO₂ avoided. Choose one way to describe it:")
        hint.setWordWrap(True)
        theme.set_role(hint, "hint")
        container_layout.addWidget(hint)
        self.heating.build_heating_content(container_layout)
        self.saved_label = QLabel(self._saved_summary())
        self.saved_label.setWordWrap(True)
        theme.set_role(self.saved_label, "hint")
        container_layout.addWidget(self.saved_label)
        container_layout.addStretch(1)
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dialog.accept)
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)
        dialog.exec_()


if __name__ == '__main__':
    print('toolbar_buttons is supporting script')