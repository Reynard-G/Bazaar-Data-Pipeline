"""Preserve the workflow interface while selecting the writer by UTC partition."""

from datetime import date, datetime, timezone
import os
from pathlib import Path

from silver import daily, job


def main(argv=None, today=None):
    today = today or datetime.now(timezone.utc).date()
    plan = job.plan_run(argv, today)
    configured = os.environ.get("SILVER_DAILY_FROM")
    if not configured or date.fromisoformat(configured) < daily.FIRST_NEW_DAY:
        raise ValueError("Set SILVER_DAILY_FROM to a date after the historical extension backfill")
    if plan.day >= today or Path(plan.output_root) != Path("/lake/silver"):
        raise ValueError("Expected a closed UTC day and the production lake mount")
    args = ["--lake=/lake", f"--date={plan.day}"]
    if plan.day < date.fromisoformat(configured):
        return job.main(args)
    return daily.main([*args, "--publish"])


if __name__ == "__main__":
    raise SystemExit(main())
