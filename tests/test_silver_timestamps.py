"""SQL literals and days: the same value whatever zone the session is on.

The test session runs on America/Chicago (conftest), five hours behind UTC in September.
"""

from datetime import date, datetime, timedelta, timezone

import pytest

from silver.timestamps import date_literal, timestamp_literal, utc_day

MIDNIGHT = datetime(2026, 9, 19, tzinfo=timezone.utc)
MIDNIGHT_MICROS = 1_789_776_000_000_000


def test_a_literal_names_the_same_instant_on_a_session_off_utc(con):
    # Read as the session's wall time, midnight would land five hours late. The epoch value
    # is compared so nothing converts back.
    micros = con.execute(f"SELECT epoch_us({timestamp_literal(MIDNIGHT)})").fetchone()[0]

    assert micros == MIDNIGHT_MICROS


def test_a_naive_datetime_is_refused_rather_than_guessed_at():
    with pytest.raises(ValueError, match="naive"):
        timestamp_literal(datetime(2026, 9, 19))


def test_a_date_literal_holds_the_calendar_day_it_names(con):
    day = con.execute(f"SELECT {date_literal(date(2026, 9, 19))}").fetchone()[0]

    assert day == date(2026, 9, 19)


def test_a_datetime_is_refused_where_a_day_is_meant():
    # A datetime is a date to Python, so it would pass the type check and be truncated to
    # its own local day: 23:00 at UTC-5 on the 18th is already the 19th in UTC.
    late_evening = datetime(2026, 9, 18, 23, 0, tzinfo=timezone(timedelta(hours=-5)))

    with pytest.raises(TypeError, match="datetime"):
        date_literal(late_evening)


def test_an_instant_belongs_to_its_utc_day_not_the_sessions(con):
    # 02:00 UTC on the 19th is still the evening of the 18th in Chicago. Partitions and
    # snapshot gaps are per UTC day, so the session's calendar must never decide.
    early = timestamp_literal(datetime(2026, 9, 19, 2, 0, tzinfo=timezone.utc))

    assert con.execute(f"SELECT {utc_day(early)}").fetchone()[0] == "2026-09-19"
