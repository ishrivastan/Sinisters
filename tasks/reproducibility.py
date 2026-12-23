
import argparse
import hashlib
import json
import sqlite3

from pathlib import Path
from tempfile import TemporaryDirectory

from store.db import reset_db


# Generate a fingerprint of the database contents
def database_fingerprint(db_path):

    connection = sqlite3.connect(db_path)

    try:
        tables = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()

        snapshot = {}

        for (table,) in tables:

            safe_name = table.replace('"', '""')

            cursor = connection.execute(
                f'SELECT * FROM "{safe_name}"'
            )

            rows = cursor.fetchall()

            snapshot[table] = {
                "columns": [
                    column[0]
                    for column in cursor.description
                ],
                "rows": sorted(
                    rows,
                    key=lambda row: json.dumps(row)
                )
            }

        serialized = json.dumps(
            snapshot,
            sort_keys=True
        )

        return hashlib.sha256(
            serialized.encode("utf-8")
        ).hexdigest()

    finally:
        connection.close()


# Test seeded database reproducibility
def test_reproducibility(seed=42, trials=3):

    if trials < 2:
        raise ValueError("At least two trials are required")

    fingerprints = []

    with TemporaryDirectory() as directory:

        for trial in range(trials):

            db_path = (
                Path(directory) / f"trial_{trial + 1}.db"
            )

            reset_db(seed=seed, db_path=db_path)

            fingerprint = database_fingerprint(db_path)

            fingerprints.append(fingerprint)

    reproducible = len(set(fingerprints)) == 1

    return {
        "seed": seed,
        "trials": trials,
        "fingerprints": fingerprints,
        "unique_fingerprints": len(set(fingerprints)),
        "world_reproducible": reproducible,
        "fault_reproducible": None
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--trials", type=int, default=3)

    args = parser.parse_args()

    result = test_reproducibility(
        seed=args.seed,
        trials=args.trials
    )

    print(json.dumps(result, indent=4))


if __name__ == "__main__":
    main()
