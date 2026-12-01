"""The clock and the datetime helpers every area shares.

Call `clock.utcnow()` through the module (`from .core import clock`), not `from .core.clock import utcnow`:
tests move time with `monkeypatch.setattr(clock, "utcnow", ...)`, which only reaches calls made through the module.
"""

from datetime import datetime, time, timedelta, timezone


def utcnow():
    """The current time in UTC."""
    return datetime.now(timezone.utc)


def as_utc(value):
    """The same moment in UTC. Postgres returns aware datetimes; SQLite returns naive ones in UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def aware(value):
    """Naive datetimes treated as UTC; aware ones returned as they are (their zone kept)."""
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


def day_bounds(day, tz):
    """[start, end) of a calendar day in the patient's zone, in UTC."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)
