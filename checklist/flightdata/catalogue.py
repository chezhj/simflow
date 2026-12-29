"""
The one list of tokens a check item's ``info`` may use, e.g. ``{ofp.to_flaps}``.

The catalogue holds labels and units only. How a value is obtained lives in the
provider for its source (``providers/ofp.py``), so content never learns about XML
paths, datarefs or precedence rules. See docs/FLIGHT_DATA_TOKENS_SPEC.md.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Token:
    """One displayable value: ``key`` is what content writes inside braces."""

    key: str  # "ofp.to_flaps"
    source: str  # "ofp" (later "sim", "atis")
    label: str  # chip label, e.g. "FLAPS"
    unit: str = ""  # display suffix; informational, the provider formats the text


def _ofp(name: str, label: str, unit: str = "") -> Token:
    return Token(key=f"ofp.{name}", source="ofp", label=label, unit=unit)


# Mass units depend on params/units (kg or lb), so they are left blank here.
_OFP_TOKENS = (
    _ofp("orig", "ORIG"),
    _ofp("dest", "DEST"),
    _ofp("altn", "ALTN"),
    _ofp("callsign", "C/S"),
    _ofp("flight_no", "FLT"),
    _ofp("orig_rwy", "RWY"),
    _ofp("dest_rwy", "RWY"),
    _ofp("orig_rwy_hdg", "HDG"),
    _ofp("orig_ils", "ILS"),
    _ofp("orig_elev", "ELEV", "ft"),
    _ofp("dest_elev", "ELEV", "ft"),
    _ofp("orig_trans_alt", "TA"),
    _ofp("dest_trans_lvl", "TL"),
    _ofp("crz_alt", "CRZ"),
    _ofp("ci", "CI"),
    _ofp("avg_wind", "WIND"),
    _ofp("isa_dev", "ISA"),
    _ofp("zfw", "ZFW"),
    _ofp("payload", "PAYLOAD"),
    _ofp("block_fuel", "BLOCK"),
    _ofp("reserve", "RES"),
    _ofp("finres_altn", "FINRES"),
    _ofp("to_flaps", "FLAPS"),
    _ofp("to_bleed", "BLEED"),
    _ofp("to_flex", "SEL", "°C"),
    _ofp("v1", "V1"),
    _ofp("vr", "VR"),
    _ofp("v2", "V2"),
    _ofp("orig_wind", "WIND"),
    _ofp("orig_qnh", "QNH"),
    _ofp("orig_metar", "METAR"),
    _ofp("dest_metar", "METAR"),
)

# Live tokens: filled from the sim by the poll (``checklist.waypoint``), never
# stored. The page renders them as "—" and the poll replaces the text.
_SIM_TOKENS = (
    Token(key="sim.wp_name", source="sim", label="WPT"),
    Token(key="sim.wp_fuel", source="sim", label="REM"),
)

TOKENS: dict[str, Token] = {token.key: token for token in _OFP_TOKENS + _SIM_TOKENS}
SOURCES = ("ofp", "sim")  # later: "atis"


# ── Sidebar flight data panel (spec §4.6) ─────────────────────────────────────
# Defined in code, not in content. ``tokens`` more than one: shown in one cell,
# joined by ``sep``. ``TEMP`` is the temperature cell, which is not a token: it
# comes from ``temperature.temperature_info`` and the poll keeps it live.

TEMP = "temp"


@dataclass(frozen=True)
class PanelField:
    label: str
    tokens: tuple[str, ...] = ()
    kind: str = ""  # "" for token cells, TEMP for the temperature cell
    sep: str = " / "
    wide: bool = False  # spans both columns


PANEL_FIELDS: dict[str, tuple[PanelField, ...]] = {
    "dep": (
        PanelField("Origin", ("ofp.orig",)),
        PanelField("Runway", ("ofp.orig_rwy",)),
        PanelField("Elevation", ("ofp.orig_elev",)),
        PanelField("QNH", ("ofp.orig_qnh",)),
        PanelField("Temp", kind=TEMP),
        PanelField("Wind (METAR)", ("ofp.orig_wind",)),
        PanelField("Flaps", ("ofp.to_flaps",)),
        PanelField("Trans alt", ("ofp.orig_trans_alt",)),
        PanelField("V1 / VR / V2", ("ofp.v1", "ofp.vr", "ofp.v2"), wide=True),
        PanelField("Cruise alt", ("ofp.crz_alt",)),
    ),
    "arr": (
        PanelField("Dest", ("ofp.dest",)),
        PanelField("Runway", ("ofp.dest_rwy",)),
        PanelField("Elevation", ("ofp.dest_elev",)),
        PanelField("Trans lvl", ("ofp.dest_trans_lvl",)),
        PanelField("Alternate", ("ofp.altn",)),
        PanelField("Final res", ("ofp.finres_altn",)),
    ),
}
