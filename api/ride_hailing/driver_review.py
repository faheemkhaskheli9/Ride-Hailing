"""Operator-only local driver verification. No public approval endpoint."""
from __future__ import annotations

import argparse
import time

from .main import database, init_db


def review_driver(email: str, action: str, operator: str, reason: str) -> None:
    if action not in ("approve", "suspend", "reset"):
        raise ValueError("Invalid review action")
    if not operator.strip() or not reason.strip():
        raise ValueError("Operator and reason are required for an auditable review")
    init_db()
    with database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""SELECT d.* FROM drivers d JOIN users u ON u.id=d.user_id
            WHERE u.email=? AND u.role='driver'""", (email.strip().lower(),)).fetchone()
        if row is None:
            raise ValueError("Driver not found")
        if action == "approve" and (not row["vehicle"].strip() or not row["plate"].strip()):
            raise ValueError("Cannot approve without reviewed vehicle and plate")
        state = {"approve": "verified", "suspend": "suspended", "reset": "pending"}[action]
        conn.execute("""UPDATE drivers SET verification_status=?,
            vehicle_verification_status=?, online=0 WHERE user_id=?""",
            (state, state, row["user_id"]))
        conn.execute("""INSERT INTO driver_reviews (driver_id, reviewer, action, reason, created_at)
            VALUES (?,?,?,?,?)""",
            (row["user_id"], operator.strip(), action, reason.strip(), int(time.time())))
        conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Review a driver using local database operator access")
    parser.add_argument("email")
    parser.add_argument("action", choices=("approve", "suspend", "reset"))
    parser.add_argument("--operator", required=True, help="Accountable staff identifier")
    parser.add_argument("--reason", required=True, help="External verification case reference")
    args = parser.parse_args()
    review_driver(args.email, args.action, args.operator, args.reason)
    print(f"Driver review saved: {args.action} (operator audit recorded)")


if __name__ == "__main__":
    main()
