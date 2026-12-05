import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

# Require UTC timestamps with exactly three millisecond digits and a trailing Z.
UTC_TIMESTAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z"

# Require calendar dates in YYYY-MM-DD format.
CALENDAR_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"

# Set the timezone for Henderson, NV, which is in the Pacific Time Zone.
# Features like scheduled open and close times are based on this timezone, 
# so they must be converted from UTC to Henderson time for validation and processing.
HENDERSON_TIMEZONE = ZoneInfo("America/Los_Angeles")

# ----------------------------------------------------------------------
# PARSE_UTC_TIMESTAMP
# ----------------------------------------------------------------------

def parse_utc_timestamp(value, field):

    if not isinstance(value, str) or not re.fullmatch(UTC_TIMESTAMP, value):
        raise ValueError(f"{field}: expected YYYY-MM-DDTHH:MM:SS.sssZ, got {value!r}")
    try:
        # datetime object needed if timestamps are to be compared or converted.
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{field}: invalid timestamp {value!r}")

# ----------------------------------------------------------------------
# PARSE_UTC_TIMESTAMP_FIELDS
# ----------------------------------------------------------------------

def parse_utc_timestamp_fields(row, fields) -> dict[str, datetime]:
    """Wrapper function to validate and parse the specified UTC timestamp fields."""
    return {
        field: parse_utc_timestamp(row[field], field)
        for field in fields
    }

# ----------------------------------------------------------------------
# VALIDATE_TIMESTAMP_RANGE
# ----------------------------------------------------------------------

def validate_timestamp_range(
    row,
    *,
    start_field: str,
    end_field: str,
    reference_time=None,
) -> dict[str, datetime]:
    """Parse UTC timestamps and require start <= end < reference time."""

    if reference_time is None:
        reference_time = datetime.now(timezone.utc)

    if type(reference_time) is not datetime:
        raise ValueError("reference_time must be a datetime object")

    if reference_time.utcoffset() is None:
        raise ValueError("reference_time must include a time-zone offset")

    timestamps = parse_utc_timestamp_fields(
        row,
        (start_field, end_field),
    )

    started = timestamps[start_field]
    ended = timestamps[end_field]

    if ended < started:
        raise ValueError(
            f"{end_field} precedes {start_field}"
        )

    if ended >= reference_time:
        raise ValueError(
            f"{end_field} must be before the reference time"
        )

    return timestamps

# ----------------------------------------------------------------------
# VALIDATE_CLOSING_TIMESTAMP
# ----------------------------------------------------------------------

def validate_closing_timestamp(
    row,
    *,
    close_field: str,
    reference_time=None,
) -> dict[str, datetime]:
    """Parse a closing timestamp and require it to precede reference_time."""

    if reference_time is None:
        reference_time = datetime.now(timezone.utc)

    if type(reference_time) is not datetime:
        raise ValueError("reference_time must be a datetime object")

    if reference_time.utcoffset() is None:
        raise ValueError("reference_time must include a time-zone offset")

    reference_time = reference_time.astimezone(timezone.utc)

    timestamps = parse_utc_timestamp_fields(
        row,
        (close_field,),
    )

    if timestamps[close_field] >= reference_time:
        raise ValueError(
            f"{close_field} must be before the reference time"
        )

    return timestamps
# ----------------------------------------------------------------------
# PARSE_CALENDAR_DATE
# ----------------------------------------------------------------------

def parse_calendar_date(value, field):

    if not isinstance(value, str) or not re.fullmatch(CALENDAR_DATE, value):
        raise ValueError(f"{field}: expected YYYY-MM-DD, got {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field}: invalid date {value!r}")

# ----------------------------------------------------------------------
# PARSE_CALENDAR_DATE_FIELDS
# ----------------------------------------------------------------------

def parse_calendar_date_fields(row, fields) -> dict[str, date]:
    """Wrapper function to validate and parse the specified calendar-date fields."""
    return {
        field: parse_calendar_date(row[field], field)
        for field in fields
    }

# ----------------------------------------------------------------------
# VALIDATE_PAST_CALENDAR_DATE
# ----------------------------------------------------------------------

def validate_past_calendar_date(
    calendar_date: date,
    *,
    field: str,
    reference_time: datetime,
) -> date:
    """Require a date to precede the Henderson collection date."""

    if type(calendar_date) is not date:
        raise ValueError(f"{field} must be a date without a time")

    if not isinstance(reference_time, datetime):
        raise ValueError("reference_time must be a datetime")

    if reference_time.utcoffset() is None:
        raise ValueError(
            "reference_time must include a time-zone offset"
        )

    reference_date = reference_time.astimezone(
        HENDERSON_TIMEZONE
    ).date()

    if calendar_date >= reference_date:
        raise ValueError(
            f"{field} must precede the Henderson collection date: "
            f"got {calendar_date} and {reference_date}"
        )

    return calendar_date

# ----------------------------------------------------------------------
# NORMALIZE_HENDERSON_TIMESTAMP
# ----------------------------------------------------------------------

def normalize_henderson_timestamp(value: str, field: str = "timestamp") -> str:
    """
    Convert a UTC timestamp to Henderson, Nevada local time.

    Return an ISO 8601 timestamp with millisecond precision and a
    numeric UTC offset, using America/Los_Angeles daylight-saving rules.

    Example:
        2025-12-25T03:00:00.000Z -> 2025-12-24T19:00:00.000-08:00
    """
    timestamp = parse_utc_timestamp(value, field)

    if timestamp.tzinfo is None:
        raise ValueError(f"Timestamp has no time-zone offset: {value!r}")


    # .isoformat() will handle the UTC offset internally
    return timestamp.astimezone(HENDERSON_TIMEZONE).isoformat(
        timespec="milliseconds"
    )

# ----------------------------------------------------------------------
# NORMALIZE_HENDERSON_TIMESTAMP_FIELDS
# ----------------------------------------------------------------------

def normalize_henderson_timestamp_fields(
        row, 
        fields,
) -> dict[str, str | None]:
    """Convert UTC fields to Henderson timestamp strings if they are not None."""

    return {
        field: (
            None
            if row[field] is None
            else normalize_henderson_timestamp(row[field], field)
        )
        for field in fields
    }