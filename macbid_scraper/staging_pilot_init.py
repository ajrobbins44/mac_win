import sqlite3
from contextlib import closing
from pathlib import Path

from config import STAGING_DATABASE_PATHS


source_path = Path(STAGING_DATABASE_PATHS[1]).resolve()
pilot_path = Path("pilot_01_db.sqlite").resolve()

if not source_path.is_file():
    raise FileNotFoundError(f"January staging database not found: {source_path}")

# Open the original read-only and reserve a new destination file.
# "xb" raises FileExistsError if the pilot file already exists.
source_uri = f"{source_path.as_uri()}?mode=ro"
with closing(sqlite3.connect(source_uri, uri=True)) as source:
    with pilot_path.open("xb"):
        pass

    with closing(sqlite3.connect(pilot_path)) as destination:
        source.backup(destination)

print(f"Pilot database ready: {pilot_path}")