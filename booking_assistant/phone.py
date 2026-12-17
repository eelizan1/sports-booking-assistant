"""Phone number helper."""


def normalize_phone(phone: str) -> str:
    """Reduce a phone number to E.164 (+ and digits). Ten-digit numbers are taken as US numbers."""
    phone = (phone or "").strip()
    digits = "".join(ch for ch in phone if ch.isdigit())
    if not phone.startswith("+") and len(digits) == 10:
        digits = "1" + digits
    return "+" + digits
