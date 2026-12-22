"""Application regression tests.

They never read or write the user's own settings and usage logs: those point
to a temporary folder for the whole run.
"""

import atexit
import shutil
import tempfile
from pathlib import Path

from mwn_app import openai_usage, settings

_FOLDER = Path(tempfile.mkdtemp(prefix="mwn-tests-"))
atexit.register(shutil.rmtree, _FOLDER, ignore_errors=True)
settings.SETTINGS_PATH = _FOLDER / "settings.json"
openai_usage.APP_DIR = _FOLDER
