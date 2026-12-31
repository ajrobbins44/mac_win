from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3


staging_folder = Path(
    "/Volumes/WD_easystore/macbid_data/staging"
)

databases = sorted(
    staging_folder.glob("macbid_staging_*.sqlite")
)

if not databases:
    raise SystemExit(
        f"No staging databases found in {staging_folder}"
    )

backup_folder = (
    staging_folder.parent
    / "backups"
    / f"staging_{datetime.now():%Y%m%d_%H%M%S_%f}"
)

backup_folder.mkdir(parents=True, exist_ok=False)

for source_path in databases:
    backup_path = backup_folder / source_path.name
    source_uri = source_path.resolve().as_uri() + "?mode=ro"

    print(f"Backing up {source_path.name}...", flush=True)

    with closing(sqlite3.connect(source_uri, uri=True)) as source:
        with closing(sqlite3.connect(backup_path)) as backup:
            source.backup(backup)

            checks = backup.execute(
                "PRAGMA quick_check"
            ).fetchall()

            if checks != [("ok",)]:
                raise RuntimeError(
                    f"Backup check failed: {source_path.name}"
                )

    print("  Backup verified.", flush=True)

print(f"\nBacked up {len(databases)} databases.")
print(f"Backup folder: {backup_folder}")