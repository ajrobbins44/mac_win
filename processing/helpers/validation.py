
# ----------------------------------------------------------------------
# VALIDATE_NONNULL_BOOLEAN
# ----------------------------------------------------------------------

def validate_nonnull_boolean(value, field: str) -> int:
    """Require a Boolean or integer 0/1 and return integer 0/1."""

    # Check the type explicitly so floats such as 1.0 are rejected.
    if type(value) not in (bool, int) or value not in (0, 1):
        raise ValueError(
            f"{field}: expected a Boolean or integer 0/1, "
            f"got {value!r}"
        )

    return int(value)
    
# ----------------------------------------------------------------------
# VALIDATE_NONNULL_BOOLEAN_FIELDS
# ----------------------------------------------------------------------

def validate_nonnull_boolean_fields(row, fields) -> dict[str, int]:
    """Validate the specified Boolean fields and return integer 0/1 values."""

    return {
        field: validate_nonnull_boolean(row[field], field)
        for field in fields
    }

# ---------------------------------------------------------
# VALIDATE_NONNULL_POSITIVE_INTEGERS
# ---------------------------------------------------------

def validate_nonnull_positive_integers(row, fields) -> dict[str, int]:
    """Require positive integers; reject None and Boolean values."""

    validated = {}

    for field in fields:
        value = row[field]

        if type(value) is not int or value <= 0:
            raise ValueError(
                f"{field} must be a positive integer, got {value!r}"
            )

        validated[field] = value

    return validated

# ---------------------------------------------------------
# VALIDATE_NULLABLE_POSITIVE_INTEGERS
# ---------------------------------------------------------
def validate_nullable_positive_integers(row, fields):
    """Require positive integers when populated, or preserve None."""

    validated = {}

    for field in fields:
        value = row[field]

        if value is None:
            validated[field] = None
            continue

        if type(value) is not int or value <= 0:
            raise ValueError(
                f"{field} must be a positive integer or None, "
                f"got {value!r}"
            )

        validated[field] = value

    return validated

# ---------------------------------------------------------
# VALIDATE_NONNULL_NONNEGATIVE_INTEGERS
# ---------------------------------------------------------

def validate_nonnull_nonnegative_integers(row, fields) -> dict[str, int]:
    """Require nonnegative integers; reject None and Boolean values."""
    
    validated = {}

    for field in fields:
        value = row[field]

        if type(value) is not int or value < 0:
            raise ValueError(
                f"{field} must be a non-negative integer, got {value!r}"
            )

        validated[field] = value

    return validated

# ---------------------------------------------------------
# VALIDATE_NULLABLE_NONNEGATIVE_INTEGERS
# ---------------------------------------------------------

def validate_nullable_nonnegative_integers(
    row,
    fields,
) -> dict[str, int | None]:
    """Require nonnegative integers when populated, or preserve None."""

    validated = {}

    for field in fields:
        value = row[field]

        if value is None:
            validated[field] = None
            continue

        if type(value) is not int or value < 0:
            raise ValueError(
                f"{field} must be a non-negative integer or None, "
                f"got {value!r}"
            )

        validated[field] = value

    return validated

# ---------------------------------------------------------
# VERIFY_KEYS_MATCH
# ---------------------------------------------------------

def verify_keys_match(expected_keys, actual_keys, *, context):
    """Raise ValueError when imported keys differ from the expected keys."""
    expected = set(expected_keys)
    actual = set(actual_keys)

    missing = expected - actual
    unexpected = actual - expected

    if missing or unexpected:
        raise ValueError(
            f"{context}: {len(missing)} missing keys, "
            f"{len(unexpected)} unexpected keys. "
            f"Missing examples: {list(missing)[:5]}. "
            f"Unexpected examples: {list(unexpected)[:5]}."
        )