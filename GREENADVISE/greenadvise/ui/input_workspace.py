from PyQt5.QtWidgets import (
    QListWidgetItem, QMessageBox, QMenu, QLabel, QVBoxLayout,
    QWidget, QListWidget, QSizePolicy, QStackedWidget, QTreeWidget, QTreeWidgetItem,
    QStyledItemDelegate, QStyle
)
from PyQt5.QtCore import Qt, QEvent, QSize, QRect, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QFont, QPainter, QFontMetrics
import json
from collections import OrderedDict
from greenadvise.core.numparse import normalize_numbers
import numpy as np
from greenadvise.ui.plots import PlottingHandler
from greenadvise.ui import theme as theme
from greenadvise.ui import icons as icons


# ── Inputs file (Save / Open): the panel's items and the map location as JSON ──
# JSON, not pickle: a file from someone else can be opened without running code from it.
INPUTS_FORMAT = 1
_WARN = "⚠️ "


def _encode(v):
    if isinstance(v, np.ndarray):
        return {"__array__": v.astype(float).tolist()}
    if isinstance(v, dict):
        return {str(k): _encode(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_encode(x) for x in v]
    if isinstance(v, (np.floating, np.integer, np.bool_)):
        return v.item()
    return v


def _decode(v, where):
    if isinstance(v, dict):
        if set(v) == {"__array__"}:
            try:
                return np.asarray(v["__array__"], dtype=float)
            except (TypeError, ValueError):
                raise ValueError(f"'{where}' holds values that are not numbers.") from None
        return {k: _decode(x, where) for k, x in v.items()}
    if isinstance(v, list):
        return [_decode(x, where) for x in v]
    return v


def inputs_to_json(workspace_data, lat, lon):
    """Text of an inputs file: every panel item (warning mark removed) and the map location."""
    items = {key.replace(_WARN, "", 1).strip(): _encode(val) for key, val in workspace_data.items()}
    return json.dumps({"app": "GREENADVISE", "format": INPUTS_FORMAT, "latitude": lat, "longitude": lon,
                       "inputs": items}, ensure_ascii=False)


def inputs_from_json(text):
    """(items {"Input: …"/"Data: …": value}, lat, lon) of an inputs file; ValueError with a message if it is not one."""
    try:
        doc = json.loads(text)
    except ValueError:
        raise ValueError("The file is not a GREENADVISE inputs file (not JSON).") from None
    if not isinstance(doc, dict) or doc.get("app") != "GREENADVISE" or not isinstance(doc.get("inputs"), dict):
        raise ValueError("The file is not a GREENADVISE inputs file.")
    if doc.get("format") != INPUTS_FORMAT:
        raise ValueError(f"Unknown inputs file format {doc.get('format')!r} (this version reads {INPUTS_FORMAT}).")
    items = {}
    for key, val in doc["inputs"].items():
        if not key.startswith(("Input: ", "Data: ")):
            raise ValueError(f"Unknown entry in the inputs file: '{key}'.")
        items[key] = _decode(val, key)
    try:
        lat, lon = float(doc["latitude"]), float(doc["longitude"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("The inputs file has no valid map location.") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("The inputs file has no valid map location.")
    return items, lat, lon


# ── How configured items are grouped and named in the panel ───────────────────
# (first matching keyword wins; matched against the item name, e.g. "PV Fetch Data")
_GROUPS = [
    ("generation",  "Generation",         "sun",     theme.ENERGY["pv"],
     ["PV ", "Wind ", "Heat Pump", "Solar Collector"]),
    ("storage",     "Storage",            "battery", theme.ENERGY["storage"],
     ["Battery", "Buffer Tank"]),
    ("previous",    "Previous system",    "history", theme.TEXT_2,
     ["Previous Heating System", "Thermal Emission"]),
    ("co2",         "CO₂ and Externalities", "cloud", theme.ENERGY["co2"],
     ["Emission Inputs", "External Cost Inputs", "Thermal External Cost"]),
    ("electricity", "Electricity demand", "bolt",    theme.ENERGY["electricity"],
     ["Thermal+Electricity", "Electricity"]),
    ("thermal",     "Thermal demand",     "thermo",  theme.ENERGY["heat"],
     ["Heating", "Cooling", "Thermal"]),
    ("price",       "Prices",             "euro",    theme.ENERGY["price"],
     ["Price", "Tariff"]),
]
_OTHER_GROUP = ("other", "Other", "list", theme.MUTED, [])

_COMPONENTS = [  # keyword in item name -> component label shown to the user
    ("Thermal+Electricity", "Electricity + thermal demand"),
    ("PV ", "PV"), ("Wind ", "Wind turbine"), ("Heat Pump", "Heat pump"),
    ("Solar Collector", "Solar collector"), ("Battery", "Battery"), ("Buffer Tank", "Buffer tank"),
    ("Previous Heating System", "Old heating system"),
    ("Thermal External Cost", "External costs · old heating"), ("Thermal Emission", "Old heating system"),
    ("External Cost", "External costs · grid"), ("Emission", "CO₂ factor · grid"),
    ("Heating", "Heating demand"), ("Cooling", "Cooling demand"),
    ("Thermal", "Heating & cooling demand"), ("Electricity", "Electricity demand"),
    ("Dual Tariff", "Dual tariff"), ("Single Tariff", "Single tariff"),
    ("Country Price", "Country price"), ("Price", "Uploaded prices"),
]

# Parameters worth showing in the one-line summary: key -> unit
_SUMMARY_KEYS = {
    "capacity": None, "Pmax": "kW", "rated_power": "kW", "heating_capacity": "kW heat",
    "cooling_capacity": "kW cool", "cop": "COP", "area": "m²", "efficiency": "%",
    "tilt": "° tilt", "hub_height": "m hub", "buyback": "× buy-back", "capex": "€ CAPEX",
}


def _group_of(name):
    for g in _GROUPS:
        if any(k in name for k in g[4]):
            return g
    return _OTHER_GROUP


def _component_of(name):
    for key, label in _COMPONENTS:
        if key in name:
            return label
    return name


def _source_of(name):
    if "Fetch" in name:
        return "Renewables.ninja"
    if "Upload" in name:
        return "uploaded CSV"
    if "Simulate" in name or name.startswith(("Yearly", "Monthly")):
        return "simulated"
    if "Country" in name:
        return "by country"
    return ""


def _num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _fmt(x):
    if x is None:
        return ""
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.2f}".rstrip("0").rstrip(".")


def _summary(name, value):
    """Short human-readable summary of an input dict or an hourly data series."""
    if isinstance(value, (list, np.ndarray)) and len(value) > 0:
        try:
            arr = np.asarray(value, dtype=float)
        except (TypeError, ValueError):
            return f"{len(value):,} values"
        if "Price" in name or "Tariff" in name:
            return f"{len(arr):,} h · avg {arr.mean():.3f} €/kWh"
        return f"{len(arr):,} h · {_fmt(arr.sum())} kWh/yr · peak {_fmt(arr.max())} kW"
    if isinstance(value, dict):
        arrays = {k: v for k, v in value.items() if isinstance(v, (list, np.ndarray)) and len(v) > 24}
        if arrays:
            return " · ".join(f"{k} {_fmt(float(np.sum(v)))} kWh/yr" for k, v in arrays.items())
        parts = []
        for key, unit in _SUMMARY_KEYS.items():
            if key in value and _num(value[key]) is not None:
                if unit is None:  # "capacity" means kWh for storage, kW for generation
                    unit = "kWh" if any(k in name for k in ("Battery", "Buffer")) else "kW"
                parts.append(f"{_fmt(_num(value[key]))} {unit}")
        if not parts:  # e.g. emission inputs: show the first readable values
            for k, v in value.items():
                if k in ("latitude", "longitude") or isinstance(v, (dict, list, np.ndarray)):
                    continue
                parts.append(f"{str(k).replace('_', ' ')}: {v}")
                if len(parts) == 2:
                    break
        return " · ".join(parts[:3])
    return ""


def _font(base, px, bold=False, spacing=0.0):
    f = QFont(base)
    f.setPixelSize(px)
    f.setBold(bold)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


class _InputDelegate(QStyledItemDelegate):
    """Draws group headers and two-line input rows (title + summary, with a tag on the right)."""

    ROW_H, HEADER_H = 44, 30

    def sizeHint(self, option, index):
        is_header = index.data(Qt.UserRole + 1) == "header"
        return QSize(option.rect.width(), self.HEADER_H if is_header else self.ROW_H)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = option.rect

        if index.data(Qt.UserRole + 1) == "header":
            icon_pm = index.data(Qt.DecorationRole)
            if icon_pm:
                p.drawPixmap(r.left() + 12, r.top() + (r.height() - 16) // 2 + 2, 16, 16, icon_pm)
            p.setFont(_font(option.font, 11, bold=True, spacing=0.7))
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(QRect(r.left() + 36, r.top() + 2, r.width() - 40, r.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, index.data(Qt.DisplayRole).upper())
            p.restore()
            return

        card = r.adjusted(8, 2, -8, -2)
        if option.state & QStyle.State_Selected:
            p.setBrush(QColor(theme.PRIMARY_SOFT))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(card, 6, 6)
        elif option.state & QStyle.State_MouseOver:
            p.setBrush(QColor(theme.SURFACE_2))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(card, 6, 6)

        warn = bool(index.data(Qt.UserRole + 3))
        tag = index.data(Qt.UserRole + 2) or ""
        f_tag = _font(option.font, 9, bold=True, spacing=0.4)
        tag_w = QFontMetrics(f_tag).horizontalAdvance(tag) + 12 if tag else 0

        title_rect = QRect(card.left() + 28, card.top() + 4, card.width() - 36 - tag_w, 20)
        sub_rect = QRect(card.left() + 28, card.top() + 22, card.width() - 36, 18)

        # small dot in the group colour (orange when the location no longer matches the map)
        dot = QColor(theme.WARNING if warn else (index.data(Qt.UserRole + 4) or theme.MUTED))
        p.setBrush(dot)
        p.setPen(Qt.NoPen)
        p.drawEllipse(card.left() + 12, card.top() + 10, 8, 8)

        f_title = _font(option.font, 12, bold=True)
        p.setFont(f_title)
        p.setPen(QColor(theme.WARNING if warn else theme.TEXT))
        title = QFontMetrics(f_title).elidedText(index.data(Qt.DisplayRole), Qt.ElideRight, title_rect.width())
        p.drawText(title_rect, Qt.AlignVCenter | Qt.AlignLeft, title)

        f_sub = _font(option.font, 11)
        p.setFont(f_sub)
        p.setPen(QColor(theme.WARNING if warn else theme.MUTED))
        sub = "Location differs from the map pin" if warn else (index.data(Qt.UserRole + 5) or "")
        p.drawText(sub_rect, Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(f_sub).elidedText(sub, Qt.ElideRight, sub_rect.width()))

        if tag:
            tr = QRect(card.right() - tag_w - 6, card.top() + 6, tag_w, 16)
            p.setBrush(QColor(theme.SURFACE_2))
            p.setPen(QColor(theme.BORDER))
            p.drawRoundedRect(tr, 4, 4)
            p.setFont(f_tag)
            p.setPen(QColor(theme.TEXT_2))
            p.drawText(tr, Qt.AlignCenter, tag)
        p.restore()


class WorkspaceManager(QWidget):
    """Holds every configured input. The hidden QListWidget is the data store (item text
    "Category: Name", data in Qt.UserRole); the tree is the grouped, readable view of it."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._workspace_list = QListWidget(self)
        self._workspace_list.hide()
        self._parent = parent
        self._build_ui()

    def _build_ui(self):
        # ── content stack: page 0 = placeholder, page 1 = grouped view ──
        self._content_stack = QStackedWidget()

        _ph = QLabel(
            "<p><b>No inputs configured yet.</b></p>"
            "<p>Use the toolbar above to describe your system:</p>"
            "<p>&nbsp;1&nbsp; <b>System inputs</b> — generation, storage, demand, prices<br>"
            "&nbsp;2&nbsp; <b>Emissions</b> — electricity and thermal CO₂<br>"
            "&nbsp;3&nbsp; <b>Start optimization</b></p>"
            "<p>Each configured item appears here, grouped by type. "
            "Double-click an item to inspect it, right-click to delete it.</p>"
        )
        _ph.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        _ph.setWordWrap(True)
        theme.set_role(_ph, "placeholder")
        self._content_stack.addWidget(_ph)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setRootIsDecorated(False)
        self._tree.setIndentation(0)
        self._tree.setMouseTracking(True)
        self._tree.setItemDelegate(_InputDelegate(self._tree))
        self._tree.itemDoubleClicked.connect(self._on_double_click)
        self._tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_workspace_menu)
        self._tree.installEventFilter(self)
        self._content_stack.addWidget(self._tree)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._content_stack)

        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        theme.set_role(self, "panelBody")

    def setup(self, parent_window):
        self._parent = parent_window

    def setup_layout(self):
        pass  # styling comes from theme.py

    def create_section_label(self, text):
        label = QLabel(text)
        label.setStyleSheet("font-weight: bold; padding: 4px; border: none;")
        return label

    # ── grouped view ───────────────────────────────────────────────────────────
    def _rebuild_view(self):
        self._tree.clear()
        grouped = OrderedDict((g[0], (g, [])) for g in _GROUPS + [_OTHER_GROUP])
        for i in range(self._workspace_list.count()):
            item = self._workspace_list.item(i)
            text = item.text()
            clean = text.lstrip("⚠️ ").strip()
            category, _, name = clean.partition(": ")
            grouped[_group_of(name)[0]][1].append((item, category, name, text.startswith("⚠")))

        for g, entries in grouped.values():
            if not entries:
                continue
            header = QTreeWidgetItem([g[1]])
            header.setData(0, Qt.UserRole + 1, "header")
            header.setData(0, Qt.DecorationRole, icons.pixmap(g[2], g[3], 16))
            header.setFlags(Qt.ItemIsEnabled)
            self._tree.addTopLevelItem(header)
            for item, category, name, warn in entries:
                tag = "STOCHASTIC" if "(stochastic)" in name else ("DATA" if category == "Data" else "SETTINGS")
                summary = _summary(name, item.data(Qt.UserRole))
                row = QTreeWidgetItem([_component_of(name)])
                row.setData(0, Qt.UserRole, item.text())          # link back to the data store
                row.setData(0, Qt.UserRole + 1, "item")
                row.setData(0, Qt.UserRole + 2, tag)
                row.setData(0, Qt.UserRole + 3, warn)
                row.setData(0, Qt.UserRole + 4, g[3])
                row.setData(0, Qt.UserRole + 5, " · ".join(x for x in (_source_of(name), summary) if x))
                row.setToolTip(0, f"{item.text()}\nDouble-click to inspect · right-click to delete")
                self._tree.addTopLevelItem(row)

        self._content_stack.setCurrentIndex(1 if self._workspace_list.count() else 0)

    def _list_item_for(self, tree_item):
        if tree_item is None or tree_item.data(0, Qt.UserRole + 1) != "item":
            return None
        key = tree_item.data(0, Qt.UserRole)
        for i in range(self._workspace_list.count()):
            if self._workspace_list.item(i).text() == key:
                return self._workspace_list.item(i)
        return None

    def _on_double_click(self, tree_item, _col=0):
        item = self._list_item_for(tree_item)
        if item is not None:
            PlottingHandler.show_workspace_item_details(self._parent, item)

    def _changed(self):
        self._rebuild_view()
        self.changed.emit()

    # ── data store API (used by the toolbar handlers and PrepareData) ──────────
    def update(self, category, name, value, coordinates=True):
        if self._workspace_list is None:
            print("Workspace not initialized.")
            return

        # Store numbers with a decimal point ("0,9" -> "0.9"), so the model and the KPI code can read them (APP-04).
        # This also stores a copy, not the dialog's class-level "last used" dict itself (APP-07).
        value = normalize_numbers(value)

        import inspect
        caller_frame = inspect.currentframe().f_back
        caller_self = caller_frame.f_locals.get('self', None)

        if coordinates and isinstance(value, dict) and caller_self:
            if hasattr(caller_self, 'lat') and hasattr(caller_self, 'lon'):
                lat = str(caller_self.lat)
                lon = str(caller_self.lon)
                new_value = OrderedDict()
                for k, v in value.items():
                    if k not in ("latitude", "longitude"):
                        new_value[k] = v
                new_value["latitude"] = lat
                new_value["longitude"] = lon
                value = new_value

        to_remove = []
        target_text = f"{category}: {name}"
        for i in range(self._workspace_list.count()):
            item = self._workspace_list.item(i)
            item_text = item.text().lstrip("⚠️ ").strip()
            if item_text == target_text:
                to_remove.append(item)
        for item in to_remove:
            self._workspace_list.takeItem(self._workspace_list.row(item))

        try:
            item_text = f"{category}: {name}"
            item = QListWidgetItem(item_text)
            item.setData(Qt.UserRole, value)
            self._workspace_list.addItem(item)

            if coordinates and isinstance(value, dict):
                lat = value.get("latitude")
                lon = value.get("longitude")
                if lat is not None and lon is not None:
                    self.refresh(lat, lon)

        except Exception as e:
            self.show_error(f"Error adding to workspace: {str(e)}")
        self._changed()

    def show_success(self, message):
        QMessageBox.information(self, "Success", message)

    def show_error(self, message):
        QMessageBox.critical(self, "Error", message)

    def clear(self):
        if self._workspace_list:
            self._workspace_list.clear()
            self._changed()

    def refresh(self, current_lat, current_lon):
        if self._workspace_list is None:
            return

        for i in range(self._workspace_list.count()):
            item = self._workspace_list.item(i)
            data = item.data(Qt.UserRole)

            if isinstance(data, dict):
                lat = data.get("latitude")
                lon = data.get("longitude")

                if lat is not None and lon is not None:
                    if str(lat) != str(current_lat) or str(lon) != str(current_lon):
                        item.setForeground(QBrush(QColor("red")))
                        item.setToolTip("Coordinates differ from current map location.")
                        if not item.text().startswith("⚠️"):
                            item.setText(f"⚠️ {item.text()}")
                    else:
                        item.setForeground(QBrush(QColor("black")))
                        item.setToolTip("")
                        if item.text().startswith("⚠️ "):
                            item.setText(item.text()[2:].strip())
        self._changed()

    def delete(self, item):
        if self._workspace_list is None or item is None:
            return
        try:
            self._workspace_list.takeItem(self._workspace_list.row(item))
        except Exception as e:
            self.show_error(f"Error deleting from workspace: {str(e)}")
        self._changed()

    def get_workspace_data(self):
        if self._workspace_list is None:
            return {}

        out = {}
        for i in range(self._workspace_list.count()):
            key = self._workspace_list.item(i).text()
            val = self._workspace_list.item(i).data(Qt.UserRole)
            if isinstance(val, OrderedDict):
                val = dict(val)
            out[key] = val
        return out

    def save_to_file(self, path, lat, lon):
        with open(path, "w", encoding="utf-8") as f:
            f.write(inputs_to_json(self.get_workspace_data(), lat, lon))

    def load_from_file(self, path):
        """Replaces the panel with the items of an inputs file; returns its (lat, lon). The file is read and checked
        completely first: on an error (ValueError, OSError) the panel is not changed."""
        with open(path, encoding="utf-8") as f:
            items, lat, lon = inputs_from_json(f.read())
        self._workspace_list.clear()
        for key, value in items.items():
            item = QListWidgetItem(key)
            item.setData(Qt.UserRole, normalize_numbers(value))      # as update() stores it
            self._workspace_list.addItem(item)
        self._changed()
        return lat, lon

    def eventFilter(self, obj, event):
        if obj == self._tree and event.type() == QEvent.KeyPress and event.key() == Qt.Key_Delete:
            self.delete(self._list_item_for(self._tree.currentItem()))
            return True
        return super().eventFilter(obj, event)

    def _show_workspace_menu(self, pos):
        item = self._list_item_for(self._tree.itemAt(pos))
        if item:
            menu = QMenu(self._parent)
            inspect_action = menu.addAction("Inspect")
            delete_action = menu.addAction("Delete")
            selected_action = menu.exec_(self._tree.viewport().mapToGlobal(pos))
            if selected_action == delete_action:
                self.delete(item)
            elif selected_action == inspect_action:
                PlottingHandler.show_workspace_item_details(self._parent, item)
