"""Renewables.ninja client: the one place in the app that talks to the API (R3).

Every fetch (PV, wind, irradiance + temperature for the simulators, wind speed, air temperature, demand) goes through
`_request`, which uses the user's own key, waits between calls (burst limit 1 request/s), has a timeout and turns every
failure into a `NinjaError` with a message a student can act on.

Cache (DATA-14, STO-11):
- PV and wind are stored per 1 kW and scaled by the capacity (Renewables.ninja output is linear in capacity), so one
  download serves every system size.
- A series is checked before it is used or cached (complete, finite, not all zero, temperature in a plausible range).
  A failed or empty download is never cached.
- New files go to %LOCALAPPDATA%\\GREENADVISE\\ninja_cache (writable in every install). The `ninja_cache` folder next to
  main_app.py is read as a shipped cache (Zagreb 2003–2022), never written.

The never-print rule applies here: the API key is sent in the request header only and never logged.
"""
import hashlib
import os
import re
import threading
import time

import numpy as np
import requests

from greenadvise.paths import APP_ROOT

BASE_URL = "https://www.renewables.ninja/api"
TIMEOUT = 60                    # seconds; a stalled connection must not freeze the window (DATA-15)
MIN_INTERVAL = 1.1              # seconds between two requests (burst limit 1/s; sustained limit 50/hour)
N_HOURS = 8760
TRACKING = {"None": 0, "none": 0, "Single-axis": 1, "Dual-axis": 2, None: 0, "": 0, "0": 0, "1": 1, "2": 2}

SHIPPED_CACHE = os.path.join(str(APP_ROOT), "ninja_cache")


def user_cache_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "GREENADVISE", "ninja_cache")


class NinjaError(Exception):
    """A fetch that did not give usable data. `status` is the HTTP status (None for connection or data errors)."""

    def __init__(self, message, status=None, title="Renewables.ninja error"):
        super().__init__(message)
        self.status = status
        self.title = title

    @property
    def rate_limited(self):
        return self.status == 429


# ── messages ────────────────────────────────────────────────────────────────────

def status_message(code, what="data"):
    """A message a student can act on, for a non-200 answer of Renewables.ninja."""
    if code == 429:
        return ("Renewables.ninja refused the request: too many requests in the last hour (status 429).\n\n"
                "The free service allows about 50 requests per hour. Wait a while and try again, "
                "or upload the data from a CSV file.")
    if code in (401, 403):
        return (f"Renewables.ninja did not accept the API key (status {code}).\n\n"
                "Check the key in the start-up dialog.")
    if code >= 500:
        return f"Renewables.ninja is not available at the moment (status {code}). Try again later."
    return f"Failed to retrieve {what} (status code {code})."


def connection_message(e):
    if isinstance(e, requests.Timeout):
        return f"Renewables.ninja did not answer within {TIMEOUT} s. Check the internet connection and try again."
    if isinstance(e, requests.ConnectionError):
        return "Could not connect to Renewables.ninja. Check the internet connection and try again."
    return f"Error during the request to Renewables.ninja: {type(e).__name__}"


# ── HTTP ────────────────────────────────────────────────────────────────────────

_lock = threading.Lock()
_last_request = [0.0]


def _request(api_key, endpoint, params, what="data"):
    """GET <BASE_URL>/data/<endpoint> as JSON; returns the decoded answer or raises NinjaError."""
    api_key = (api_key or "").strip()
    if not api_key:
        raise NinjaError("Fetching needs your own Renewables.ninja API key (free at renewables.ninja, Profile → API). "
                         "Enter it in the start-up dialog, or upload the data from a CSV file.",
                         title="Renewables.ninja API key missing")
    params = dict(params, format="json")
    with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        try:
            r = requests.get(f"{BASE_URL}/data/{endpoint}", headers={"Authorization": f"Token {api_key}"},
                             params=params, timeout=TIMEOUT)
        except Exception as e:
            raise NinjaError(connection_message(e), title="Connection Error") from None
        finally:
            _last_request[0] = time.monotonic()
    if r.status_code != 200:
        raise NinjaError(status_message(r.status_code, what), status=r.status_code)
    try:
        return r.json()
    except ValueError:
        raise NinjaError(f"Renewables.ninja sent {what} in an unexpected format.") from None


def _columns(answer, names, what):
    """Hourly columns of a JSON answer in time order, cut to 8760 h (a leap year loses 31 December, DATA-21)."""
    rows = (answer or {}).get("data") or {}
    if not rows:
        raise NinjaError(f"Renewables.ninja sent no {what}.")
    stamps = sorted(rows)
    out = {}
    for name in names:
        try:
            out[name] = np.array([float(rows[t][name]) for t in stamps], dtype=float)[:N_HOURS]
        except (KeyError, TypeError, ValueError):
            raise NinjaError(f"Renewables.ninja sent {what} without the column '{name}'.") from None
    return out


def check_series(arr, what, kind="energy"):
    """Raise NinjaError unless `arr` is a complete, plausible hourly series. kind: energy | temperature | speed."""
    arr = np.asarray(arr, dtype=float)
    if arr.shape != (N_HOURS,):
        raise NinjaError(f"Renewables.ninja sent an incomplete {what} series ({arr.size} of {N_HOURS} hours).")
    if not np.all(np.isfinite(arr)):
        raise NinjaError(f"Renewables.ninja sent {what} with missing hours.")
    if kind == "temperature":
        if arr.min() < -70 or arr.max() > 60 or arr.std() < 0.5:
            raise NinjaError(f"Renewables.ninja sent implausible {what} "
                             f"(min {arr.min():.1f} °C, max {arr.max():.1f} °C).")
    else:
        if arr.min() < -1e-6:
            raise NinjaError(f"Renewables.ninja sent negative {what}.")
        if not np.any(arr > 0):
            raise NinjaError(f"Renewables.ninja sent {what} that is zero in every hour.")
    return arr


# ── cache ───────────────────────────────────────────────────────────────────────

def _num(x):
    return f"{float(x):g}"


def cache_key(*parts) -> str:
    safe = re.sub(r"[^A-Za-z0-9_\-.]", "_", "_".join(str(p) for p in parts))
    if len(safe) > 180:
        safe = safe[:160] + "_" + hashlib.md5(safe.encode()).hexdigest()[:12]
    return safe


def _cache_load(key):
    for folder in (user_cache_dir(), SHIPPED_CACHE):
        for ext in (".npy", ".npz"):
            path = os.path.join(folder, key + ext)
            if os.path.isfile(path):
                try:
                    data = np.load(path)
                    return dict(data) if ext == ".npz" else np.asarray(data, dtype=float)
                except Exception:
                    continue          # unreadable file: fetch again
    return None


def _cache_save(key, value):
    folder = user_cache_dir()
    try:
        os.makedirs(folder, exist_ok=True)
        if isinstance(value, dict):
            np.savez(os.path.join(folder, key + ".npz"), **value)
        else:
            np.save(os.path.join(folder, key + ".npy"), value)
    except OSError:
        pass                          # no cache is not an error; the data is still returned


def _latlon(lat, lon):
    try:
        return round(float(lat), 6), round(float(lon), 6)
    except (TypeError, ValueError):
        raise NinjaError("Choose a location on the map first.", title="Missing Input") from None


def _year(year):
    try:
        return int(float(year))
    except (TypeError, ValueError):
        raise NinjaError(f"'{year}' is not a year.", title="Missing Input") from None


def _period(year):
    y = _year(year)
    return {"date_from": f"{y}-01-01", "date_to": f"{y}-12-31", "dataset": "merra2"}


# ── fetches ─────────────────────────────────────────────────────────────────────

def pv_per_kw(api_key, lat, lon, year, tracking=0, tilt=35, azimuth=180, system_loss=0.1):
    """Hourly PV output of a 1 kW system [kWh]."""
    lat, lon = _latlon(lat, lon)
    tracking = TRACKING.get(tracking, tracking)
    key = cache_key("pv", lat, lon, _year(year), int(tracking), _num(tilt), _num(azimuth), _num(system_loss))
    arr = _cache_load(key)
    if arr is None:
        ans = _request(api_key, "pv", dict(_period(year), lat=lat, lon=lon, capacity=1.0,
                                           system_loss=float(system_loss), tracking=int(tracking),
                                           tilt=float(tilt), azim=float(azimuth)), "PV data")
        arr = check_series(_columns(ans, ["electricity"], "PV data")["electricity"], "PV generation")
        _cache_save(key, arr)
    return check_series(arr, "PV generation")


def fetch_pv(api_key, lat, lon, year, capacity_kw=1.0, tracking=0, tilt=35, azimuth=180, system_loss=0.1):
    """Hourly PV output [kWh] of a `capacity_kw` system."""
    return pv_per_kw(api_key, lat, lon, year, tracking, tilt, azimuth, system_loss) * float(capacity_kw)


def wind_per_kw(api_key, lat, lon, year, hub_height=80, turbine="Vestas V80 2000"):
    """Hourly wind output of a 1 kW turbine [kWh]."""
    lat, lon = _latlon(lat, lon)
    key = cache_key("wind", lat, lon, _year(year), _num(hub_height), turbine)
    arr = _cache_load(key)
    if arr is None:
        ans = _request(api_key, "wind", dict(_period(year), lat=lat, lon=lon, capacity=1.0,
                                             height=float(hub_height), turbine=turbine), "wind data")
        arr = check_series(_columns(ans, ["electricity"], "wind data")["electricity"], "wind generation")
        _cache_save(key, arr)
    return check_series(arr, "wind generation")


def fetch_wind(api_key, lat, lon, year, capacity_kw=1.0, hub_height=80, turbine="Vestas V80 2000"):
    """Hourly wind output [kWh] of a `capacity_kw` turbine."""
    return wind_per_kw(api_key, lat, lon, year, hub_height, turbine) * float(capacity_kw)


def fetch_irradiance(api_key, lat, lon, year, tracking=0, tilt=35, azimuth=180):
    """Hourly irradiance on the module plane (direct, diffuse [kW/m²]) and air temperature [°C] for the PV and
    collector simulators."""
    lat, lon = _latlon(lat, lon)
    tracking = TRACKING.get(tracking, tracking)
    key = cache_key("irr", lat, lon, _year(year), int(tracking), _num(tilt), _num(azimuth))
    d = _cache_load(key)
    if d is None:
        ans = _request(api_key, "pv", dict(_period(year), lat=lat, lon=lon, capacity=1.0, system_loss=0.1,
                                           tracking=int(tracking), tilt=float(tilt), azim=float(azimuth), raw="true"),
                       "irradiance data")
        c = _columns(ans, ["irradiance_direct", "irradiance_diffuse", "temperature"], "irradiance data")
        d = {"direct": c["irradiance_direct"], "diffuse": c["irradiance_diffuse"], "temperature": c["temperature"]}
        _check_irradiance(d)
        _cache_save(key, d)
    _check_irradiance(d)
    return d


def _check_irradiance(d):
    check_series(d["direct"] + d["diffuse"], "solar irradiance")
    check_series(d["temperature"], "air temperature", kind="temperature")


def fetch_wind_speed(api_key, lat, lon, year, hub_height=80, turbine="Vestas V80 2000"):
    """Hourly wind speed at hub height [m/s] for the wind simulator."""
    lat, lon = _latlon(lat, lon)
    key = cache_key("windspeed", lat, lon, _year(year), _num(hub_height))
    arr = _cache_load(key)
    if arr is None:
        ans = _request(api_key, "wind", dict(_period(year), lat=lat, lon=lon, capacity=1.0,
                                             height=float(hub_height), turbine=turbine, raw="true"), "wind speed")
        arr = check_series(_columns(ans, ["wind_speed"], "wind speed")["wind_speed"], "wind speed")
        _cache_save(key, arr)
    return check_series(arr, "wind speed")


def fetch_temperature(api_key, lat, lon, year):
    """Hourly air temperature 2 m above ground [°C] from the weather endpoint (MERRA-2 t2m).

    Before R3 the stochastic path asked the PV endpoint without raw=true, got no temperature column and cached zeros
    for all 20 years (STO-11). This is now the only temperature fetch (thermal demand and the scenario history)."""
    lat, lon = _latlon(lat, lon)
    key = cache_key("t2m", lat, lon, _year(year))
    arr = _cache_load(key)
    if arr is None:
        ans = _request(api_key, "weather", dict(_period(year), lat=lat, lon=lon, local_time="true", var_t2m="true"),
                       "temperature")
        arr = check_series(_columns(ans, ["t2m"], "temperature")["t2m"], "air temperature", kind="temperature")
        _cache_save(key, arr)
    return check_series(arr, "air temperature", kind="temperature")


def fetch_demand(api_key, lat, lon, year, inputs):
    """Hourly total demand [kW] of the Renewables.ninja demand model (not cached: many free parameters)."""
    lat, lon = _latlon(lat, lon)
    names = ("heating_threshold", "cooling_threshold", "base_power", "heating_power", "cooling_power", "smoothing",
             "solar_gains", "wind_chill", "humidity_discomfort")
    params = dict(_period(year), lat=lat, lon=lon, use_diurnal_profile="true", local_time="true",
                  **{n: inputs[n] for n in names})
    ans = _request(api_key, "demand", params, "demand data")
    return check_series(_columns(ans, ["total_demand"], "demand data")["total_demand"], "demand")


def fetch_all_historical_years(api_key, lat, lon, pv_capacity, wind_capacity,
                               hub_height=80, turbine="Vestas V80 2000",
                               pv_tracking=0, pv_tilt=35, pv_azimuth=180,
                               progress_callback=None, max_years=20):
    """PV, wind and temperature of the most recent `max_years` MERRA-2 years (2003–2022) for the scenario generator.

    A year with a failed download is skipped and reported through `progress_callback` ("  Skipped year …"); a rate
    limit stops the whole fetch (NinjaError with status 429). Temperature is no longer replaced by zeros."""
    years = list(range(2000, 2023))[-max_years:]
    historical = []
    for year in years:
        try:
            if progress_callback:
                progress_callback(f"Fetching historical year {year}...")
            scen = {"year": year}
            scen["pv"] = (fetch_pv(api_key, lat, lon, year, pv_capacity, pv_tracking, pv_tilt, pv_azimuth)
                          if pv_capacity > 0 else np.zeros(N_HOURS))
            scen["wind"] = (fetch_wind(api_key, lat, lon, year, wind_capacity, hub_height, turbine)
                            if wind_capacity > 0 else np.zeros(N_HOURS))
            scen["temp"] = fetch_temperature(api_key, lat, lon, year)
            historical.append(scen)
        except NinjaError as e:
            if e.rate_limited:
                raise NinjaError(f"Renewables.ninja rate limit reached while fetching year {year}.\n\n{e}",
                                 status=429) from None
            if progress_callback:
                progress_callback(f"  Skipped year {year}: {e}")
    if progress_callback:
        progress_callback(f"Fetched {len(historical)} historical years.")
    return historical
