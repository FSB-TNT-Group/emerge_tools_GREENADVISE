import sys
from greenadvise.errors import ShownError, already_shown, in_gui_thread
import pandas as pd
from PyQt5.QtWidgets import QMessageBox

class DataUpload:
    def __init__(self, parent=None):
        self.parent = parent

    # Hourly CSV upload (DATA-10): header row with the named column(s), one row per hour of a non-leap year.
    # Separator ";" "," or tab (found from the header); decimal point, or decimal comma when the separator is not ",".
    # Other columns (e.g. a timestamp) are ignored. Rows that are not numbers are refused with their row numbers.
    N_HOURS = 8760
    MAX_PRICE_MEDIAN = 2.0          # €/kWh; a higher median means the file is in €/MWh

    def upload_pv_data_stochastic(self, filepath):
        return self._read_columns(filepath, [f"pv_generation{i}" for i in range(1, 6)], "energy")

    def upload_wind_data_stochastic(self, filepath):
        return self._read_columns(filepath, [f"wind_generation{i}" for i in range(1, 6)], "energy")

    def upload_electricity_data_stochastic(self, filepath):
        return self._read_columns(filepath, [f"electricity_demand{i}" for i in range(1, 6)], "energy")

    def upload_price_data_stochastic(self, filepath):
        return self._read_columns(filepath, [f"buy_price{i}" for i in range(1, 6)], "price")

    def upload_thermal_demand_data_stochastic(self, filepath):
        cols = [f"heating_demand{i}" for i in range(1, 6)] + [f"cooling_demand{i}" for i in range(1, 6)]
        return self._read_columns(filepath, cols, "energy")

    def upload_pv_data(self, filepath):
        return self._one(self._read_columns(filepath, ["pv_generation"], "energy"))

    def upload_wind_data(self, filepath):
        return self._one(self._read_columns(filepath, ["wind_generation"], "energy"))

    def upload_electricity_data(self, filepath):
        return self._one(self._read_columns(filepath, ["electricity_demand"], "energy"))

    def upload_price_data(self, filepath):
        return self._one(self._read_columns(filepath, ["buy_price"], "price"))

    def upload_thermal_demand_data(self, filepath):
        cols = self._read_columns(filepath, ["heating_demand", "cooling_demand"], "energy")
        return None if cols is None else (cols[0], cols[1])

    @staticmethod
    def _one(cols):
        return None if cols is None else cols[0]

    @staticmethod
    def _read_text(filepath):
        for enc in ("utf-8-sig", "cp1250"):
            try:
                with open(filepath, encoding=enc) as f:
                    return f.read()
            except UnicodeDecodeError:
                continue
        raise ValueError("the file is not a text (CSV) file")

    def _read_columns(self, filepath, column_names, kind):
        """List of numpy arrays, one per column in `column_names` (kind "energy": no negative values; "price": €/kWh).
        On a problem: message to the user and None."""
        import csv
        import io
        import numpy as np
        if not filepath or not str(filepath).lower().endswith(".csv"):
            self._notify("Choose a .csv file.")
            return
        try:
            text = self._read_text(filepath)
        except (OSError, ValueError) as e:
            self._notify(f"Could not read the file: {e}")
            return
        lines = text.splitlines()
        header_line = next((ln for ln in lines if ln.strip()), "")
        sep = None
        for cand in (";", "\t", ","):
            names = [h.strip().strip('"').strip() for h in header_line.split(cand)]
            if all(c in names for c in column_names):
                sep = cand
                break
        if sep is None:
            self._notify("The first row of the file must name the column(s): " + ", ".join(column_names) +
                         ".\nColumns may be separated by ';', ',' or a tab.")
            return
        rows = list(csv.reader(io.StringIO(text), delimiter=sep))
        header = [h.strip().strip('"').strip() for h in rows[0]]
        idx = [header.index(c) for c in column_names]
        data, bad = [], []
        for n, row in enumerate(rows[1:], start=2):              # n = row number as shown in Excel
            if not any(cell.strip() for cell in row):
                continue                                          # empty line
            vals = []
            for i in idx:
                cell = row[i].strip() if i < len(row) else ""
                if sep != ",":
                    cell = cell.replace(",", ".")
                try:
                    v = float(cell)
                    if not np.isfinite(v):
                        raise ValueError
                    vals.append(v)
                except ValueError:
                    bad.append(n)
                    break
            else:
                data.append(vals)
        if bad:
            shown = ", ".join(str(r) for r in bad[:10]) + (f" … ({len(bad)} rows)" if len(bad) > 10 else "")
            self._notify(f"Rows that are not numbers in the column(s) {', '.join(column_names)}: row {shown}.\n"
                         "Fix or delete them; every row must be one hour.")
            return
        if len(data) != self.N_HOURS:
            self._notify(f"The file has {len(data)} rows of data; it needs {self.N_HOURS}, one per hour of a year "
                         "(for a leap year delete 29 February).")
            return
        arr = np.array(data, dtype=float)
        if kind == "energy" and (arr < 0).any():
            r = int(np.argwhere(arr < 0)[0][0]) + 2
            self._notify(f"Energy values cannot be negative (first one in row {r}).")
            return
        if kind == "price":
            med = float(np.median(arr))
            if med > self.MAX_PRICE_MEDIAN:
                self._notify(f"Prices must be in €/kWh, but the median of the file is {med:.2f}. It looks like "
                             "€/MWh: divide the values by 1000.")
                return
        return [arr[:, j].copy() for j in range(len(column_names))]

    def _notify(self, message):
        if self.parent:
            if already_shown():   # already shown to the user: re-raise it without a second message box
                raise sys.exc_info()[1]
            if not in_gui_thread():   # worker thread: no message box here, the worker passes the text on
                raise ValueError(f"File Upload Error: {message}")
            QMessageBox.warning(self.parent, "File Upload Error", message)
            raise ShownError("File Upload Error", message)
        else:
            try:
                print("[Upload Error]", message)
            except (UnicodeEncodeError, AttributeError, OSError):   # cp1250 console / no console
                pass


class CO2DataLoader:
    @staticmethod
    def get_co2_by_country(filepath):
        df = pd.read_excel(filepath)
        df.columns = df.columns.str.strip()  
        df = df.rename(columns={df.columns[0]: "Country"})
        return {
            row["Country"]: {
                "Intermittent Gen (kgCO₂/kWh)": row[df.columns[1]]*10**-3,#gCO2/kWh to kgCO2/kWH
                "Firm Gen/Consumption (kgCO₂/kWh)": row[df.columns[2]]*10**-3,
                "HV Grid Loss (kgCO₂/kWh)": row[df.columns[3]]*10**-3,
                "MV Grid Loss (kgCO₂/kWh)": row[df.columns[4]]*10**-3,
                "LV Grid Loss (kgCO₂/kWh)": row[df.columns[5]]*10**-3,
            }
            for _, row in df.iterrows()
        }

    @staticmethod
    def get_co2_by_fuel(filepath):
        df = pd.read_excel(filepath)
        df.columns = df.columns.str.strip()  
    
        tj_dict = {}
        unit_dict = {}
    
        expected_cols = ["kg CO2", "kg CH4", "kg N2O", "kg CO2e", "kg CO2e incl, unox, carbon"]
        for col in expected_cols:
            if col not in df.columns:
                df[col] = None  
    
        for _, row in df.iterrows():
            fuel = str(row.get("Fuel Name", "")).strip()
            unit = str(row.get("Units", "")).strip()

            if not fuel or not unit:
                continue
            # DATA-12: a TJ row is in t/TJ (plausible 0–150), a per-unit row in t/t, kg/l or kg/m³ (0–5); a value
            # outside that range is a unit error in the table and the row is left out
            co2e = pd.to_numeric(row.get("kg CO2e"), errors="coerce")
            if pd.isna(co2e) or not (0 < co2e <= (150 if unit == "TJ" else 5)):
                continue

            if unit == 'TJ':

                fuel_data = {
                    "unit": unit,
                    # t/TJ ÷ 277.8 (kWh per GJ × 1000/1000) = kg/kWh of fuel energy
                    "kg_CO2": row["kg CO2"]/((10**12)/(1000*3.6*10**6)),
                    "kg_CH4": row["kg CH4"],
                    "kg_N2O": row["kg N2O"],
                    "kg_CO2e": row["kg CO2e"]/((10**12)/(1000*3.6*10**6)),
                    "kg_CO2e_incl_unox": row["kg CO2e incl, unox, carbon"]/((10**12)/(1000*3.6*10**6)),
                }
            else:
                fuel_data = {
                    "unit": unit,
                    "kg_CO2": row["kg CO2"],
                    "kg_CH4": row["kg CH4"],
                    "kg_N2O": row["kg N2O"],
                    "kg_CO2e": row["kg CO2e"],
                    "kg_CO2e_incl_unox": row["kg CO2e incl, unox, carbon"],
                }

            if unit == "TJ":
                tj_dict[fuel] = fuel_data
            elif unit in ["cubic metre (m3)", "metric tonne (t)", "litres (l)"]:
                unit_dict[fuel] = fuel_data

        return tj_dict, unit_dict


    @staticmethod
    def get_co2_by_production_type(filepath):
        df = pd.read_excel(filepath)
        df.columns = df.columns.str.strip()

        if "Unit type" in df.columns:
            df["Unit type"] = df["Unit type"].ffill()

        def to_float_or_none(x):
            try:
                return float(x) if pd.notna(x) else None
            except Exception:
                return None

        records = []
        for _, row in df.iterrows():
            if pd.isna(row.get("Fuel")):
                continue

            ef_kwh = row.get("Emissions Factor tCO2e /GWh")
            ef_kwh = to_float_or_none(ef_kwh)
            if ef_kwh is not None:
                ef_kwh = ef_kwh / 1_000  # if your column is in g/kWh, convert to kg/kWh

            records.append({
                "unit_type": (None if pd.isna(row.get("Unit type")) else str(row.get("Unit type")).strip()),
                "fuel": str(row.get("Fuel")).strip(),
                "efficiency": to_float_or_none(row.get("Generation Efficiency")),  
                "EF_tCO2e_per_TJ": to_float_or_none(row.get("Emissions Factor t CO2e/TJ")),
                "oxidised_combustion": to_float_or_none(row.get("oxidised combustio n")),
                "EF_kgCO2e_per_kWh": ef_kwh,
            })

        return records

class ExternalCostDataLoader:

    @staticmethod
    def get_external_cost_by_country(filepath):
        df = pd.read_excel(filepath)
        df.columns = df.columns.str.strip()  
        df = df.rename(columns={df.columns[0]: "Country"})

        return {
            row["Country"]: {
                col: row[col] / 1000  
                for col in df.columns[1:]
            }
            for _, row in df.iterrows()
        }

    @staticmethod
    def get_external_cost_by_fuel_type(filepath):
        df = pd.read_excel(filepath)
        df.columns = df.columns.str.strip()
        df = df.rename(columns={df.columns[0]: "Technology", df.columns[1]: "Region"})

        return [
            {
                "fuel": row["Technology"],
                "region": row["Region"],
                **{col: row[col] / 1000 for col in df.columns[2:]}  
            }
            for _, row in df.iterrows()
        ]
