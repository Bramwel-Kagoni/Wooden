"""Mask contact details and credentials before values reach application logs."""
import re


_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{6,}\d)(?!\w)")


def mask_email(value) -> str:
    if not value or "@" not in str(value):
        return "***"
    local, _, domain = str(value).partition("@")
    return f"{local[:1]}***@{domain}"


def mask_phone(value) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    prefix = "+" if str(value or "").strip().startswith("+") else ""
    if len(digits) <= 6:
        return "***"
    return f"{prefix}{digits[:4]}{'*' * max(len(digits) - 6, 2)}{digits[-2:]}"


def mask_sensitive_text(value) -> str:
    text = str(value or "")
    text = _EMAIL_RE.sub(lambda match: mask_email(match.group(0)), text)
    return _PHONE_RE.sub(lambda match: mask_phone(match.group(0)), text)


def sanitize_provider_response(value):
    """Return JSON-safe provider details with contact info and credentials masked."""
    private_keys = {"apikey", "api_key", "authorization", "token", "secret", "password"}
    contact_keys = {"phone", "number", "to", "email", "recipient"}

    def clean(item, key=""):
        normalized_key = str(key).lower().replace("-", "_")
        if normalized_key in private_keys:
            return "[redacted]"
        if isinstance(item, dict):
            return {str(k): clean(v, k) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [clean(value, key) for value in item]
        if normalized_key in contact_keys and item:
            raw = str(item)
            return mask_email(raw) if "@" in raw else mask_phone(raw)
        if isinstance(item, str):
            return mask_sensitive_text(item)
        if item is None or isinstance(item, (bool, int, float)):
            return item
        return mask_sensitive_text(item)

    return clean(value)
