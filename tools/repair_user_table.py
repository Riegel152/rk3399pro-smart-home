from __future__ import annotations

import argparse
import shutil
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path


def repair_user_table(db_path: Path) -> dict:
    if not db_path.exists():
        raise FileNotFoundError("database not found: %s" % db_path)

    backup_path = db_path.with_name(
        "%s.backup_%s%s"
        % (db_path.stem, datetime.now().strftime("%Y%m%d_%H%M%S"), db_path.suffix)
    )
    shutil.copy2(str(db_path), str(backup_path))

    deleted_ids = []
    normalized_both = 0
    filled_utype = 0

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, username, utype, role, register_mode, image, features, finger_id
            FROM user
            ORDER BY id
            """
        ).fetchall()

        groups = defaultdict(list)
        for row in rows:
            key = (
                row["username"],
                row["role"],
                row["register_mode"],
                row["image"],
                row["features"],
                row["finger_id"],
            )
            groups[key].append(row)

        for group_rows in groups.values():
            if len(group_rows) < 2:
                continue
            keep = None
            for row in group_rows:
                if row["utype"]:
                    keep = row
                    break
            if keep is None:
                keep = group_rows[0]

            for row in group_rows:
                if row["id"] == keep["id"]:
                    continue
                if not row["utype"] or row["utype"] == keep["utype"]:
                    deleted_ids.append(int(row["id"]))

        if deleted_ids:
            placeholders = ",".join("?" for _ in deleted_ids)
            conn.execute("DELETE FROM user WHERE id IN (%s)" % placeholders, deleted_ids)

        cursor = conn.execute(
            """
            UPDATE user
            SET utype = role
            WHERE (utype IS NULL OR utype = '') AND role IS NOT NULL AND role != ''
            """
        )
        filled_utype = cursor.rowcount

        cursor = conn.execute(
            """
            UPDATE user
            SET register_mode = 'face'
            WHERE register_mode = 'both' AND finger_id IS NULL
            """
        )
        normalized_both = cursor.rowcount
        conn.commit()

    return {
        "backup": str(backup_path),
        "deleted_duplicate_ids": deleted_ids,
        "filled_utype": filled_utype,
        "normalized_both_without_finger": normalized_both,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("db_path", nargs="?", default="data/face.db")
    args = parser.parse_args()

    result = repair_user_table(Path(args.db_path))
    print("backup=%s" % result["backup"])
    print("deleted_duplicate_ids=%s" % result["deleted_duplicate_ids"])
    print("filled_utype=%s" % result["filled_utype"])
    print("normalized_both_without_finger=%s" % result["normalized_both_without_finger"])


if __name__ == "__main__":
    main()
