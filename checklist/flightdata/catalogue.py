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
    _ofp("orig_metar", "METAR"),
    _ofp("dest_metar", "METAR"),
)

TOKENS: dict[str, Token] = {token.key: token for token in _OFP_TOKENS}
SOURCES = ("ofp",)  # later: "sim", "atis"
