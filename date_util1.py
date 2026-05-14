from datetime import datetime, timezone


def get_current_time_utc():
    """Return the current date and time in UTC timezone."""
    return datetime.now(timezone.utc)
