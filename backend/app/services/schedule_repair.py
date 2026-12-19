"""Inspect or reconcile obsolete pending doses for one patient."""

import argparse
from datetime import UTC, datetime
from uuid import UUID

from app.database import get_session_factory
from app.services.schedule_reconciliation import repair_obsolete_pending


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--patient-id", required=True, type=UUID)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Apply changes to the selected patient.")
    mode.add_argument("--dry-run", action="store_true", help="Report the number of obsolete doses (default).")
    args = parser.parse_args()
    with get_session_factory()() as db:
        try:
            result = repair_obsolete_pending(db, args.patient_id, datetime.now(UTC), apply=args.apply)
        except ValueError as error:
            parser.error(str(error))
        if args.apply:
            db.commit()
    print(f"{'Cancelled' if args.apply else 'Dry run: would cancel'} {result.obsolete_doses} obsolete pending dose(s)"
          f" and {result.queued_reminders} queued reminder(s).")


if __name__ == "__main__":
    main()
