"""One number parser for every input field (R0: APP-04, APP-18, MODEL_DET-11, RESULTS-15).

Students on a Croatian locale type a decimal comma ("0,9"). The dialogs used to validate a cleaned copy but store
the raw text, and `float("0,9")` failed later at Start without a message. Now:
- `parse_number()` accepts a decimal point or a decimal comma; for every valid number it returns exactly what
  `float()` returns, so results do not change;
- `normalize_numbers()` is applied where inputs are stored (WorkspaceManager.update), so the stored values always
  use a decimal point.
"""
import re

_COMMA_NUMBER = re.compile(r"^\s*[+-]?\d*,\d+\s*$|^\s*[+-]?\d+,\s*$")


def parse_number(value):
    """float(value), also accepting a decimal comma ("0,9") and surrounding spaces. Raises ValueError."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    if _COMMA_NUMBER.match(text):
        text = text.replace(",", ".")
    try:
        return float(text)
    except (TypeError, ValueError):
        raise ValueError(f"'{value}' is not a number") from None


def normalize_numbers(obj):
    """Copy of obj (dict / list / tuple / str, nested) in which every decimal-comma number string ("10,5") is
    written with a decimal point ("10.5"). Everything else is returned unchanged; arrays are not copied."""
    if isinstance(obj, str):
        return obj.strip().replace(",", ".") if _COMMA_NUMBER.match(obj) else obj
    if isinstance(obj, dict):
        out = type(obj)() if type(obj) is not dict else {}
        for k, v in obj.items():
            out[k] = normalize_numbers(v)
        return out
    if isinstance(obj, list):
        return [normalize_numbers(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(normalize_numbers(v) for v in obj)
    return obj
