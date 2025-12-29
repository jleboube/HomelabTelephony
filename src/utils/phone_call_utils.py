import re


def format_us_phone_number(phone_number: str) -> str:
    """
    Formats a U.S. phone number to E.164 format: +1XXXXXXXXXX

    Accepts input with or without country code, with various formatting.
    Raises ValueError for invalid input.
    """
    if not phone_number or not isinstance(phone_number, str):
        raise ValueError("Phone number must be a non-empty string.")

    # Remove all non-digit characters
    digits = re.sub(r"\D", "", phone_number)

    # Handle leading country code
    if digits.startswith("1") and len(digits) == 11:
        digits = digits[1:]

    # Must now be exactly 10 digits
    if len(digits) != 10:
        raise ValueError(
            f"US phone number must have 10 digits after formatting: {phone_number}"
        )

    # Validate area code (first 3 digits) doesn't start with 0 or 1
    area_code = digits[:3]
    if area_code.startswith(("0", "1")):
        raise ValueError(
            f"Invalid U.S. area code '{area_code}' in phone number: {phone_number}"
        )

    return f"+1{digits}"
