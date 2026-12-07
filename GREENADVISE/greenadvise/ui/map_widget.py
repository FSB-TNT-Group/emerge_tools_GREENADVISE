from PyQt5.QtWebEngineWidgets import QWebEngineView
from PyQt5.QtCore import pyqtSignal, QObject, pyqtSlot, QUrl
from PyQt5.QtWebChannel import QWebChannel
from PyQt5.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame, QMessageBox, QSizePolicy
import os
from PyQt5.QtCore import Qt
from greenadvise.paths import resource_path
from greenadvise.ui import theme as theme



class MapBridge(QObject):
    coordinatesChanged = pyqtSignal(float, float)

    @pyqtSlot(float, float)
    def sendCoordinates(self, lat, lon):
        self.coordinatesChanged.emit(lat, lon)

class MapWidget(QWidget):
    def __init__(self, workspace_manager):
        super().__init__()

        self.workspace_manager = workspace_manager

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        theme.set_role(self, "panelBody")

        # Initial Zagreb coordinates
        self.initial_lat = 45.8150
        self.initial_lon = 15.9819

        self.view = QWebEngineView()
        self.view.setStyleSheet("border: none;")

        self.bridge = MapBridge()

        self.channel = QWebChannel()
        self.channel.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(self.channel)

        self.view.load(QUrl.fromLocalFile(resource_path("map.html")))
        
        self.lat_entry = QLineEdit(f"{self.initial_lat}")
        self.lon_entry = QLineEdit(f"{self.initial_lon}")

        update_button = QPushButton("Go to location")
        update_button.setCursor(Qt.PointingHandCursor)
        update_button.setToolTip("Move the map pin to these coordinates (or click on the map)")

        # Compact coordinates bar: short fields, the rest of the width goes to a hint
        input_frame = QFrame()
        theme.set_role(input_frame, "panelBody")
        for entry in (self.lat_entry, self.lon_entry):
            entry.setFixedWidth(120)
        coords_layout = QHBoxLayout(input_frame)
        coords_layout.setContentsMargins(12, 8, 12, 8)
        coords_layout.setSpacing(6)
        for text, entry in (("Latitude", self.lat_entry), ("Longitude", self.lon_entry)):
            lbl = QLabel(text)
            lbl.setStyleSheet(f"color: {theme.TEXT_2}; font-weight: 600; border: none;")
            coords_layout.addWidget(lbl)
            coords_layout.addWidget(entry)
            coords_layout.addSpacing(8)
        coords_layout.addWidget(update_button)
        coords_layout.addStretch()
        hint = QLabel("Tip: click on the map to set the location")
        theme.set_role(hint, "hint")
        coords_layout.addWidget(hint)

        border_frame = QFrame()
        theme.set_role(border_frame, "panelBody")

        border_layout = QVBoxLayout(border_frame)
        border_layout.setContentsMargins(0, 0, 0, 0)
        border_layout.setSpacing(0)
        border_layout.addWidget(input_frame)
        border_layout.addWidget(self.view)
    
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)
        outer_layout.addWidget(border_frame)

        update_button.clicked.connect(self.update_map)
        self.bridge.coordinatesChanged.connect(self.update_entries)

    def update_entries(self, lat, lon):
        self.lat_entry.setText(f"{lat:.6f}")
        self.lon_entry.setText(f"{lon:.6f}")

    def update_map(self):
        try:
            lat = float(self.lat_entry.text())
            lon = float(self.lon_entry.text())

            if not (-90.0 <= lat <= 90.0):
                QMessageBox.warning(self, "Invalid Latitude", "Latitude must be between -90 and 90.")
                return

            if not (-180.0 <= lon <= 180.0):
                QMessageBox.warning(self, "Invalid Longitude", "Longitude must be between -180 and 180.")
                return

            self.set_location(lat, lon)

            self.workspace_manager.refresh(lat, lon)

        except ValueError:
            QMessageBox.warning(self, "Invalid Input", "Please enter valid numeric coordinates.")

    def set_location(self, lat, lon):
        js = f"setMapLocation({lat}, {lon});"
        self.view.page().runJavaScript(js)

    def get_coordinates(self):
        try:
            lat = float(self.lat_entry.text())
            lon = float(self.lon_entry.text())
            return lat, lon
        except ValueError:
            return None, None