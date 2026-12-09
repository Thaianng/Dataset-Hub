"""Run a command while holding a Postgres advisory lock on the CVAT database.

Usage: serial_init.py <command> [args...]. The lock is held on this process's own
connection and released when it exits, whatever the command's outcome.
"""

import subprocess
import sys
import time

import psycopg2
from django.conf import settings

LOCK_KEY = 7_086_349_210_001  # arbitrary, distinct from the Hub's advisory lock keys


def main() -> int:
    database = settings.DATABASES["default"]
    connection = psycopg2.connect(
        host=database["HOST"], port=database["PORT"] or 5432, dbname=database["NAME"],
        user=database["USER"], password=database["PASSWORD"], application_name="cvat:init",
    )
    connection.autocommit = True
    with connection.cursor() as cursor:
        started = time.monotonic()
        print("waiting for the init lock...", flush=True)
        cursor.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        print(f"init lock taken after {time.monotonic() - started:.0f}s", flush=True)
        try:
            return subprocess.run(sys.argv[1:]).returncode
        finally:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
            connection.close()


if __name__ == "__main__":
    sys.exit(main())
