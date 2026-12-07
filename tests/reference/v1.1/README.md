# Reference inputs — GREENADVISE V1.1

Inputs of the regression cases, frozen on 29 October 2026 from GREENADVISE V1.1. They let the tests build every case
without the user interface and without network access.

| Path | Contents |
|---|---|
| `gui_reference_run_results.pkl` | Reference run made in the V1.1 user interface (Zagreb, PV + battery, day-ahead prices): the selected inputs and metadata that `harness.py` starts every case from. |
| `inputs_weather_2023/` | Cached 2023 weather for Zagreb: temperature, solar radiation on a 30° / 180° plane, wind generation per 1 kW. |

Do not edit these files: the reference results in `../v1.7.1/` were computed from them.
