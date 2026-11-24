
# ----------------------------------------------------------------------
# VALIDATE_BOOLEAN
# ----------------------------------------------------------------------

def validate_boolean(value, field: str) -> int:
    """Require a Boolean or integer 0/1 and return integer 0/1."""

    # Check the type explicitly so floats such as 1.0 are rejected.
    if type(value) not in (bool, int) or value not in (0, 1):
        raise ValueError(
            f"{field}: expected a Boolean or integer 0/1, "
            f"got {value!r}"
        )

    return int(value)

# ----------------------------------------------------------------------
# VALIDATE_BOOLEAN_FIELDS
# ----------------------------------------------------------------------

def validate_boolean_fields(row, fields) -> dict[str, int]:
    """Validate the specified Boolean fields and return integer 0/1 values."""

    return {
        field: validate_boolean(row[field], field)
        for field in fields
    }

# ---------------------------------------------------------
# VALIDATE_POSITIVE_INTEGERS
# ---------------------------------------------------------

def validate_positive_integers(row, fields) -> dict[str, int]:
    """Return the specified fields after validating positive integer values."""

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
# VALIDATE_NONNEGATIVE_INTEGERS
# ---------------------------------------------------------

def validate_nonnegative_integers(row, fields) -> dict[str, int]:
    """Return the specified fields after validating non-negative integer values."""
    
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
# VALIDATE_NONEMPTY_TEXT_FIELDS
# ---------------------------------------------------------

def validate_nonempty_text_fields(row, fields) -> dict[str, str]:
    """Return trimmed text values, rejecting missing or blank text."""

    validated = {}

    for field in fields:
        value = row[field]

        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"{field} must contain nonempty text, got {value!r}"
            )
        validated[field] = value.strip()

    return validated
        
# ---------------------------------------------------------
# VERIFY_KEYS_MATCH
# ---------------------------------------------------------

def verify_keys_match(expected_keys, actual_keys, *, context):
    """
    Verify that the actual keys match the expected keys.

    Args:
        expected_keys (iterable): The expected set of keys.
        actual_keys (iterable): The actual set of keys.
        context (str): A descriptive context for the error message.
        
    """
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