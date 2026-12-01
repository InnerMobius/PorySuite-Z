import os

APP_NAME = "PorySuite"
APP_DISPLAY_NAME = "PorySuite-Z"
VERSION = "0.1.57b"
AUTHOR = "InnerMobius"

# Root directory of the application (where app.py / app_info.py live)
_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: Set ONLY by the automated test suite (tests/conftest.py). When set, every
#: file the app writes for itself (logs, cache, settings, project list) goes
#: into this folder instead of the application folder, so a test run cannot
#: touch the real app's settings, its log files or a real project's cache.
#: Read at every call, never cached: the suite sets it before importing.
STATE_DIR_ENV = "PORYSUITE_STATE_DIR"


def app_state_dir() -> str:
    """Where the app keeps its own files: the application folder, or the
    folder the test suite named in ``PORYSUITE_STATE_DIR``."""
    return os.environ.get(STATE_DIR_ENV) or _APP_DIR


def state_path(*parts: str) -> str:
    """A file the app writes for itself (``state_path("eventide.log")``).
    Every log, diagnostic dump and cache path is built through this, so the
    test suite can redirect all of them in one place."""
    return os.path.join(app_state_dir(), *parts)


def get_data_dir() -> str:
    """Local data directory for PorySuite settings, plugins, and project list.

    Returns a ``data/`` folder sitting alongside the application files instead
    of the OS user-data directory (e.g. AppData).  This keeps everything
    self-contained and portable.
    """
    return state_path("data")


def get_settings_path() -> str:
    """Path to the INI settings file in the application root."""
    return state_path("settings.ini")


def get_cache_dir(project_dir: str = "") -> str:
    """Return a cache directory inside the porysuite app folder.

    If *project_dir* is given, returns a project-specific subfolder so
    multiple projects don't collide.  The folder is created automatically.

    All working/temp files go here instead of inside the user's game repo.
    """
    import hashlib
    base = state_path("cache")
    if project_dir:
        # Short hash of the absolute project path for a unique, safe folder name
        slug = hashlib.sha1(os.path.abspath(project_dir).encode()).hexdigest()[:12]
        base = os.path.join(base, slug)
    os.makedirs(base, exist_ok=True)
    return base
