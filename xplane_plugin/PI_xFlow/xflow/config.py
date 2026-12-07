"""
Where the plugin lives, which version it is, and what config.ini says.

Nothing here talks to X-Plane or the network, so it can be tested on its own.
"""

from __future__ import annotations

import configparser
import shutil
from dataclasses import dataclass
from pathlib import Path

# ── Plugin folder, version, config file ────────────────────────────────────── #

# Everything the plugin owns lives in the PI_xFlow folder, one level above this
# package. Resolving it from __file__ rather than from X-Plane's system path
# means the folder can be installed anywhere XPPython3 loads plugins from, and
# the tests can load it from the repository.
PLUGIN_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PLUGIN_DIR / "config.ini"
CONFIG_EXAMPLE_PATH = PLUGIN_DIR / "config.ini.example"


def load_version() -> str:
    """
    The release version, from version.txt in the plugin folder.

    One file is the source of truth for the release script, the updater's
    depot lists and the X-Plugin-Version header. "unknown" is what the server
    classifies as a plugin that did not say what it is (a warning, never a
    block), so a missing file degrades to a visible nag rather than a hard stop.
    """
    try:
        return (PLUGIN_DIR / "version.txt").read_text(encoding="utf-8").strip() or "unknown"
    except (OSError, UnicodeDecodeError):
        return "unknown"


def ensure_config(config_path: Path | None = None, example_path: Path | None = None) -> bool:
    """
    Create config.ini from config.ini.example when there is none yet.

    Needed because the updater only ever writes files it ships, and config.ini
    is deliberately not one of them (it would overwrite the user's key). Never
    overwrites an existing file. Returns True only when it created one; a
    failure (read-only folder, example missing) is not fatal, the plugin then
    runs on defaults and says the api_key is not set.
    """
    config_path = CONFIG_PATH if config_path is None else config_path
    example_path = CONFIG_EXAMPLE_PATH if example_path is None else example_path
    if config_path.exists():
        return False
    try:
        shutil.copyfile(example_path, config_path)
    except OSError:
        return False
    return True


def legacy_install_paths() -> list[Path]:
    """Leftovers of the single-file 1.x install, next to this plugin's folder."""
    plugins_dir = PLUGIN_DIR.parent
    return [p for p in (plugins_dir / "PI_xFlow.py", plugins_dir / "xFlow") if p.exists()]


def legacy_install_warning() -> str | None:
    """
    One warning line for whatever is left of the 1.x install, or None.

    The two leftovers are not the same problem, so the line says only what
    applies. The old PI_xFlow.py has the same module name as this folder, so
    X-Plane may load it instead. The old xFlow/ folder only holds the old
    config.ini: nothing loads it, but the api_key may still be only there.
    It is one warning and always a warning: the situation is temporary, and
    the plugin does nothing without a key anyway.
    """
    found = legacy_install_paths()
    if not found:
        return None
    has_file = any(p.name != "xFlow" for p in found)
    has_folder = any(p.name == "xFlow" for p in found)

    steps = []
    if has_folder:
        steps.append(f"copy api_key from xFlow/config.ini into {CONFIG_PATH.name} if you have not")
    steps.append("delete it" if len(found) == 1 else "delete them")
    message = (
        "old 1.x install found at "
        + " and ".join(str(p) for p in found)
        + " — "
        + ", then ".join(steps)
    )
    if has_file:
        message += (
            ": PI_xFlow.py has the same name as this plugin folder, "
            "so X-Plane may load either one"
        )
    return message


PLUGIN_VERSION = load_version()

# ── Config sentinel ────────────────────────────────────────────────────────── #
#
# PLACEHOLDER is the literal string that ships in config.ini.
# Guards against firing requests on an unconfigured install.

PLACEHOLDER = "paste-your-key-here"

# ── Log levels ─────────────────────────────────────────────────────────────── #

LEVELS = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3}

# ── Flight loop interval ───────────────────────────────────────────────────── #

# Seconds between flight-loop ticks. 0.5 halves the wait for a switch change
# to be noticed; the measured main-thread cost of a tick is ~1-2 ms in the
# largest phase, after 3.3 removed the per-tick type lookups.
DEFAULT_LOOP_INTERVAL = 0.5
# Below this the loop re-reads the whole watch list absurdly often for no
# further gain in responsiveness.
MIN_LOOP_INTERVAL = 0.1
# The server marks the sim disconnected when the last contact is 5 s old
# (`sim_connected = age < 5` in checklist/api_views.py). An interval at or
# above that would make the connection badge flap, so the ceiling sits below
# it with room for the request itself.
MAX_LOOP_INTERVAL = 4.0

# Durations that used to be written directly as tick counts, which was only
# correct while a tick was exactly one second. They are converted with
# ticks_for() against the configured interval.
SESSION_RETRY_SECONDS = 30.0
SESSION_REVALIDATE_SECONDS = 300.0


def ticks_for(seconds: float, interval: float) -> int:
    """
    Flight-loop ticks spanning `seconds`, at least one.

    The loop counts ticks, not time, so every duration has to be divided by
    the interval. Before the interval was configurable these divisions were
    written out as literals against a 1.0 s tick.
    """
    return max(1, round(seconds / interval))


# ── config.ini ─────────────────────────────────────────────────────────────── #


@dataclass(frozen=True)
class Settings:
    """What config.ini says, with defaults and limits applied."""

    api_key: str
    backend_url: str
    log_level: int
    # The interval the loop runs at: configured_interval clamped to the limits.
    loop_interval: float
    configured_interval: float
    # The raw poll_interval text when it is not a number, else "".
    bad_interval: str


def read_settings(path: Path | None = None) -> Settings:
    """
    Read config.ini. Never raises on a bad value: this runs while the plugin
    loads, and an unparseable entry must not stop it loading at all.
    """
    cfg = configparser.ConfigParser()
    cfg.read(CONFIG_PATH if path is None else path)

    raw_level = cfg.get("xflow", "log_level", fallback="INFO").upper()

    # getfloat's fallback covers a missing key but not a malformed value — it
    # raises ValueError on one.
    try:
        raw_interval = cfg.getfloat("xflow", "poll_interval", fallback=DEFAULT_LOOP_INTERVAL)
    except ValueError:
        raw_interval = DEFAULT_LOOP_INTERVAL
        bad_interval = cfg.get("xflow", "poll_interval", fallback="")
    else:
        bad_interval = ""

    return Settings(
        api_key=cfg.get("xflow", "api_key", fallback=PLACEHOLDER),
        backend_url=cfg.get("xflow", "backend_url", fallback="http://cortado:8300"),
        log_level=LEVELS.get(raw_level, LEVELS["INFO"]),
        loop_interval=min(max(raw_interval, MIN_LOOP_INTERVAL), MAX_LOOP_INTERVAL),
        configured_interval=raw_interval,
        bad_interval=bad_interval,
    )
