"""
tools/move_files.py - move task files that are still kept in the database into the S3 storage (TaskFlow 1.4).

Needs DATABASE_URL (or the SQLite file) and S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY (+ S3_ENDPOINT, S3_REGION) in the
environment, exactly like the web app. Files are moved 50 at a time until none is left; a file that cannot be
uploaded stays in the database and the tool stops, so it never loops.
Run:  python tools/move_files.py            (or on Fly.io:  fly ssh console -C "python tools/move_files.py")
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from store import Store  # noqa: E402


def main():
    store = Store(os.environ.get("DATABASE_URL") or os.path.join(ROOT, "taskflow.db"))
    total = 0
    while True:
        r = store.move_files_to_storage(limit=50)
        total += r["moved"]
        print(f"moved {r['moved']}, failed {r['failed']}, left {r['left']}")
        if not r["left"] or not r["moved"]:
            break
    print(f"done: {total} files moved")


if __name__ == "__main__":
    main()
