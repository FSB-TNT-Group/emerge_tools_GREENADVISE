# GREENADVISE

**Energy system planning tool: one year, hour by hour – annual benefit, ROI, CO₂ and external costs**

GREENADVISE evaluates an investment in local energy technologies for one site or one aggregated region. The user
describes the site and the system (location, electricity and heat demand, electricity prices and the capacities of PV,
wind turbine, battery, heat pump, solar thermal collector and buffer tank). GREENADVISE then computes the cheapest
hourly operation of that system over one year (8,760 hours) with a linear programme. It compares the result with the
situation before the investment and reports:

- **money:** annual benefit (the reduction of the energy bill), CAPEX, OPEX, ROI and payback time over 20 years;
- **energy:** self-sufficiency, use of the renewable generation on site, unmet demand, curtailment;
- **environment:** CO₂ avoided, the value of the CO₂ avoided, and external (health) costs of air pollution.

A stochastic mode repeats the optimisation for a set of weather scenarios built from 20 years of historical data and
reports the spread of the results.

<p align="center"><img src="docs/manual/img/gs_main_window.png" width="100%" alt="GREENADVISE main window"></p>

## Download

The **portable package** for Windows 10/11 (64-bit) contains Python and every library; nothing is installed.

1. Download `GREENADVISE_V1.2.4_portable.zip` from the
   [Releases page](https://github.com/FSB-TNT-Group/emerge_tools_GREENADVISE/releases).
2. Extract it to a short path, for example `C:\GREENADVISE`.
3. Start `GREENADVISE.exe`.
4. Enter your free [Renewables.ninja](https://www.renewables.ninja) API key on the start screen (needed only for
   downloading PV, wind and weather data).

## Documentation

| Manual | Contents |
|---|---|
| [Getting Started](docs/manual/GREENADVISE_Getting_Started.md) ([PDF](docs/manual/GREENADVISE_Getting_Started.pdf)) | Installation, the main window and five guided tasks with expected results |
| [Technical Manual](docs/manual/GREENADVISE_Technical_Manual.md) ([PDF](docs/manual/GREENADVISE_Technical_Manual.pdf)) | Input data, optimisation model, stochastic model, every reported number, worked example, tests, limitations, developer notes |

## Running from source

Requirements: Windows 10/11, Python 3.11 or newer (the portable package uses Python 3.12).

```
python GREENADVISE_installer.py        # once: installs the pinned packages (or: pip install -r requirements.txt)
python GREENADVISE\main_app.py
```

The CBC solver is included in `GREENADVISE/app_bin/`. PyTorch (CPU, about 250 MB) is needed only for the stochastic
mode.

## Tests

```
python -m unittest discover -s tests -v
```

124 tests (about 5 minutes): regression cases against stored reference results, model and reporting checks, data
handling, user-interface checks. They run without a window and without network access. See
[tests/README.md](tests/README.md).

## Repository layout

| Path | Contents |
|---|---|
| `GREENADVISE/` | Application: `main_app.py`, package `greenadvise/` (core, optimization, inputs, services, ui), data files (prices, CO₂ factors, shipped Zagreb weather data), offline map, CBC solver |
| `docs/manual/` | Manuals (Markdown, PDF, figures) |
| `tests/` | Test suites and reference results |
| `GREENADVISE_installer.py`, `requirements.txt`, `environment.yml` | Package installation |
| `CHANGELOG.md` | Changes since V1.1 |

## Versions

The current version is **V1.2.4**. The original version is kept under the tag
[`v1.1`](https://github.com/FSB-TNT-Group/emerge_tools_GREENADVISE/tree/v1.1). See [CHANGELOG.md](CHANGELOG.md).

## License

GNU General Public License v3.0, see [LICENSE](LICENSE). Third-party components keep their own licenses: Leaflet
(BSD-2-Clause, `GREENADVISE/leaflet/LICENSE`), CBC (Eclipse Public License 2.0), PyQt5 (GPL v3).

## Credits

GREENADVISE is developed by the FSB-TNT Group, Faculty of Mechanical Engineering and Naval Architecture, University
of Zagreb.
