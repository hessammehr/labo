"""Test-wide setup.

Point LABO_DATA_DIR at a throwaway directory *before* the app is imported.
Otherwise backend/.env's real data dir is used: importing app.main runs
create_all() on the real database, and attachment uploads land in real storage.
Environment variables take precedence over .env in pydantic-settings.
"""

import atexit
import os
import shutil
import tempfile

_data_dir = tempfile.mkdtemp(prefix="labo-test-")
atexit.register(shutil.rmtree, _data_dir, ignore_errors=True)
os.environ["LABO_DATA_DIR"] = _data_dir
