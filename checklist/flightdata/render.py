"""
Turn an item's ``info`` template into parts a template can render.

No HTML is built here: the template renders the parts, so Django autoescaping
applies. Never raises on bad input.
"""

import re
from dataclasses import dataclass

from .resolve import Value

SEPARATOR = " · "  # space, U+00B7, space
_TOKEN = re.compile(r"\{([a-z]+\.[a-z0-9_]+)\}")


@dataclass(frozen=True)
class Part:
    text: str = ""  # literal text, when not a chip
    chip: Value | None = None
    token: str = ""  # token key, for the data-token attribute


def _parts(segment: str, values: dict[str, Value]) -> list[Part] | None:
    """Parts of one segment, or None when a token has no value."""
    parts = []
    position = 0
    for match in _TOKEN.finditer(segment):
        value = values.get(match.group(1))
        if value is None:
            return None
        if match.start() > position:
            parts.append(Part(text=segment[position : match.start()]))
        parts.append(Part(chip=value, token=match.group(1)))
        position = match.end()
    if position < len(segment):
        parts.append(Part(text=segment[position:]))
    return parts


def render_info(template: str, values: dict[str, Value]) -> list[list[Part]]:
    """Segments that can be shown, each a list of parts. [] renders nothing."""
    if not isinstance(template, str) or not template:
        return []
    segments = []
    for raw in template.split(SEPARATOR):
        segment = raw.strip()
        if not segment:
            continue
        parts = _parts(segment, values)
        if parts:
            segments.append(parts)
    return segments
