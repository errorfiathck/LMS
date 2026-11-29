import re
import unicodedata


E164_RE = re.compile(r"^\+[1-9][0-9]{7,14}$")


def normalize_phone_number(value: str) -> str | None:
    """Return a canonical E.164 phone, with Persian/Arabic digits accepted."""
    digits = []
    for char in str(value):
        try:
            digits.append(str(unicodedata.digit(char)))
        except (TypeError, ValueError):
            digits.append(char)
    compact = "".join(digits).strip()
    compact = re.sub(r"[\s().-]", "", compact)
    if re.fullmatch(r"09[0-9]{9}", compact):
        compact = "+98" + compact[1:]
    elif re.fullmatch(r"[1-9][0-9]{7,14}", compact):
        compact = "+" + compact
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    if E164_RE.fullmatch(compact):
        return compact
    return None
