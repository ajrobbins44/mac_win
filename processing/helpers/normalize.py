import re
from decimal import Decimal

# ---------------------------------------------------------
# NORMALIZE_NONNULL_TEXT_FIELDS
# ---------------------------------------------------------

def normalize_nonnull_text_fields(row, fields) -> dict[str, str]:
    """Return trimmed text, rejecting missing, blank, or nontext values."""

    normalized = {}

    for field in fields:
        value = row[field]

        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"{field} must contain nonempty text, got {value!r}"
            )
        normalized[field] = value.strip()

    return normalized

# ---------------------------------------------------------
# NORMALIZE_NULLABLE_TEXT_FIELDS
# ---------------------------------------------------------

def normalize_nullable_text_fields(row, fields):
    """Return trimmed text, representing missing or blank values as None."""

    normalized = {}

    for field in fields:
        value = row[field]

        if value is None:
            normalized[field] = None
            continue

        if not isinstance(value, str):
            raise ValueError(
                f"{field} must contain text or None, got {value!r}"
            )

        normalized[field] = value.strip() or None

    return normalized

# ---------------------------------------------------------
# NORMALIZE_INTEGER
# ---------------------------------------------------------

def normalize_integer(value, field: str) -> int:
    """Convert integer text to int; reject other non-integer values."""

    if isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError as exc:
            raise ValueError(
                f"{field} must contain an integer, got {value!r}"
            ) from exc

    # Reject Boolean values and floats.
    if type(value) is not int:
        raise ValueError(
            f"{field} must contain an integer, got {value!r}"
        )

    return value

# ---------------------------------------------------------
# NORMALIZE_NONNULL_CENTS
# ---------------------------------------------------------

def normalize_nonnull_cents(value, field: str) -> int:
    """Convert nonnegative decimal text to whole dollars without rounding."""
    if not isinstance(value, str):
        raise ValueError(
            f"{field} must contain whole-dollar amount text, got {value!r}"
        )

    text = value.strip()

    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError(
            f"{field} must contain nonnegative decimal dollar text, got {value!r}"
        )

    amount = Decimal(text)
    cents = amount * 100

    if cents != cents.to_integral_value():
        raise ValueError(
            f"{field} must not contain fractional cents, got {value!r}"
        )

    return int(cents)

# ---------------------------------------------------------
# NORMALIZE_NONNULL_CENTS_FIELDS
# ---------------------------------------------------------

def normalize_nonnull_cents_fields(row, fields) -> dict[str, int]:
    """Convert required dollar-text fields to whole-dollar integers."""

    return {
        field: normalize_nonnull_cents(row[field], field)
        for field in fields
    }

# ---------------------------------------------------------
# NORMALIZE_NULLABLE_CENTS_FIELDS
# ---------------------------------------------------------

def normalize_nullable_cents_fields(row, fields) -> dict[str, int | None]:
    """Convert dollar-text fields to integers; preserve None, reject blanks."""

    normalized = {}

    for field in fields:
        value = row[field]

        normalized[field] = (
            None if value is None
            else normalize_nonnull_cents(value, field)
        )

    return normalized
