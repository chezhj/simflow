"""
SimBrief OFP provider: turns the parsed XML into display-ready token values.

``extract(root)`` returns ``{token_key: string}``. A token whose source is
missing, empty or malformed is left out, never stored as ``""`` or ``None``.
A bad value costs only its own token and never raises.
"""

import json
import re
from xml.etree.ElementTree import Element

MINUS = "−"  # U+2212, used for negative numbers on display

_WHITESPACE = re.compile(r"\s+")

# METAR groups. Wind: dddff, dddffGgg or VRBff, then KT. Pressure: Q1013 (hPa) or
# A2992 (inHg, hundredths). Anything else (MPS winds, a missing group) gives no token.
_METAR_WIND = re.compile(r"(?:^| )(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT(?: |$)")
_METAR_QNH = re.compile(r"(?:^| )Q(\d{4})(?: |$)")
_METAR_ALTIMETER = re.compile(r"(?:^| )A(\d{4})(?: |$)")


def _text(root: Element, path: str) -> str | None:
    """Stripped text at ``path``, or None when absent or empty."""
    value = root.findtext(path)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _int(value: str | None) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def _fmt_int(number: int) -> str:
    """Integer text with U+2212 for negatives."""
    return f"{MINUS}{-number}" if number < 0 else str(number)


def _level(value: str | None) -> str | None:
    """Feet to a flight level: 37000 -> FL370, 04000 -> FL040."""
    number = _int(value)
    if number is None or number < 0:
        return None
    return f"FL{number // 100:03d}"


def _mass_units(root: Element) -> tuple[str, str]:
    """(kg-style suffix, ZFW suffix) from params/units; kgs when missing."""
    if (_text(root, "params/units") or "").lower() == "lbs":
        return "lb", "klb"
    return "kg", "t"


def _runway(root: Element) -> Element | None:
    """The TLR runway whose identifier matches origin/plan_rwy."""
    planned = _text(root, "origin/plan_rwy")
    if planned is None:
        return None
    for runway in root.findall("tlr/takeoff/runway"):
        if (runway.findtext("identifier") or "").strip() == planned:
            return runway
    return None


def _put(out: dict, key: str, value: str | None) -> None:
    if value:
        out[key] = value


def _general(root: Element, out: dict) -> None:
    for key, path in (
        ("orig", "origin/icao_code"),
        ("dest", "destination/icao_code"),
        ("altn", "alternate/icao_code"),
        ("callsign", "atc/callsign"),
        ("orig_rwy", "origin/plan_rwy"),
        ("dest_rwy", "destination/plan_rwy"),
    ):
        _put(out, f"ofp.{key}", _text(root, path))

    number = _text(root, "general/flight_number")
    if number:
        _put(out, "ofp.flight_no", (_text(root, "general/icao_airline") or "") + number)

    for key, path in (("orig_elev", "origin/elevation"), ("dest_elev", "destination/elevation")):
        elev = _int(_text(root, path))
        if elev is not None:
            out[f"ofp.{key}"] = f"{_fmt_int(elev)} ft"

    trans_alt = _int(_text(root, "origin/trans_alt"))
    if trans_alt is not None and trans_alt >= 0:
        out["ofp.orig_trans_alt"] = str(trans_alt)
    _put(out, "ofp.dest_trans_lvl", _level(_text(root, "destination/trans_level")))
    _put(out, "ofp.crz_alt", _level(_text(root, "general/initial_altitude")))

    ci = _int(_text(root, "general/costindex"))
    if ci is not None:
        out["ofp.ci"] = str(ci)

    wind_dir = _int(_text(root, "general/avg_wind_dir"))
    wind_spd = _int(_text(root, "general/avg_wind_spd"))
    if wind_dir is not None and wind_spd is not None and wind_dir >= 0 and wind_spd >= 0:
        out["ofp.avg_wind"] = f"{wind_dir:03d}/{wind_spd}"

    isa = _int(_text(root, "general/avg_temp_dev"))
    if isa is not None:
        out["ofp.isa_dev"] = f"+{isa}" if isa > 0 else _fmt_int(isa)

    for key, path in (("orig_metar", "origin/metar"), ("dest_metar", "destination/metar")):
        metar = _text(root, path)
        if metar:
            out[f"ofp.{key}"] = _WHITESPACE.sub(" ", metar)


def _metar_wind(metar: str) -> str | None:
    """``097/48``, ``097/48G60`` or ``VRB/5`` from a METAR's wind group."""
    match = _METAR_WIND.search(metar)
    if match is None:
        return None
    direction, speed, gust = match.groups()
    text = f"{direction}/{int(speed)}"
    return f"{text}G{int(gust)}" if gust else text


def _metar_qnh(metar: str) -> str | None:
    """``1030 hPa`` or ``29.92 inHg`` from a METAR's pressure group."""
    match = _METAR_QNH.search(metar)
    if match:
        return f"{int(match.group(1))} hPa"
    match = _METAR_ALTIMETER.search(metar)
    if match:
        return f"{int(match.group(1)) / 100:.2f} inHg"
    return None


def _weather(root: Element, out: dict) -> None:
    """Wind and pressure at the departure airport, read from its METAR."""
    metar = _text(root, "origin/metar")
    if metar:
        metar = _WHITESPACE.sub(" ", metar)
        _put(out, "ofp.orig_wind", _metar_wind(metar))
        _put(out, "ofp.orig_qnh", _metar_qnh(metar))


def _weights(root: Element, out: dict) -> None:
    unit, zfw_unit = _mass_units(root)

    zfw = _number(_text(root, "weights/est_zfw"))
    if zfw is not None and zfw >= 0:
        out["ofp.zfw"] = f"{zfw / 1000:.1f} {zfw_unit}"

    for key, path in (
        ("payload", "weights/payload"),
        ("block_fuel", "fuel/plan_ramp"),
        ("reserve", "fuel/reserve"),
    ):
        mass = _int(_text(root, path))
        if mass is not None and mass >= 0:
            out[f"ofp.{key}"] = f"{mass} {unit}"

    # Same rule as SimBrief.parse_xml: either part alone is enough, a missing one is 0.
    reserve_text = _text(root, "fuel/reserve")
    altn_text = _text(root, "fuel/alternate_burn")
    if reserve_text or altn_text:
        reserve = _int(reserve_text) if reserve_text else 0
        altn = _int(altn_text) if altn_text else 0
        if reserve is not None and altn is not None:
            out["ofp.finres_altn"] = f"{reserve + altn} {unit}"


def _takeoff(root: Element, out: dict) -> None:
    runway = _runway(root)
    if runway is None:
        return

    course = _int(_text(runway, "magnetic_course"))
    if course is not None and 0 <= course <= 360:
        out["ofp.orig_rwy_hdg"] = f"{course:03d}"
    _put(out, "ofp.orig_ils", _text(runway, "ils_frequency"))
    _put(out, "ofp.to_flaps", _text(runway, "flap_setting"))
    _put(out, "ofp.to_bleed", _text(runway, "bleed_setting"))

    flex = _int(_text(runway, "flex_temperature"))
    if flex is not None:
        out["ofp.to_flex"] = f"{_fmt_int(flex)} °C"

    for key, path in (("v1", "speeds_v1"), ("vr", "speeds_vr"), ("v2", "speeds_v2")):
        speed = _int(_text(runway, path))
        if speed is not None and speed > 0:
            out[f"ofp.{key}"] = str(speed)


def navlog(root: Element) -> str | None:
    """
    The route as JSON ``{"unit": "kg", "fix": [[ident, planned fuel remaining], ...]}``,
    or None without one. Not a token, so ``extract`` does not return it; the
    caller stores it beside the tokens under the key ``navlog``, and the waypoint
    display (``checklist.waypoint``) looks a waypoint up in it by ident. TOC and
    TOD are left out, the FMC has no leg by those names.
    """
    unit, _ = _mass_units(root)
    fixes = []
    for fix in root.findall("navlog/fix"):
        ident = _text(fix, "ident")
        if ident is None or (_text(fix, "type") or "") == "ltlg":
            continue
        fuel = _int(_text(fix, "fuel_plan_onboard"))
        if fuel is not None and fuel >= 0:
            fixes.append([ident, fuel])
    if not fixes:
        return None
    return json.dumps({"unit": unit, "fix": fixes}, separators=(",", ":"))


def extract(root: Element) -> dict[str, str]:
    """All OFP token values the plan carries, as display strings."""
    out: dict[str, str] = {}
    for part in (_general, _weather, _weights, _takeoff):
        try:
            part(root, out)
        except (ValueError, TypeError, ArithmeticError):  # one bad group, keep the rest
            continue
    return out
