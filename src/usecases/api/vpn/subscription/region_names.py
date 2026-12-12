def flag(country_code: str | None) -> str:
    """The flag emoji of a two-letter country code; empty for anything else."""
    code = (country_code or "").upper()
    if len(code) != 2 or not code.isalpha():
        return ""
    return "".join(chr(0x1F1E6 + ord(letter) - ord("A")) for letter in code)


def region_name(country_code: str | None) -> str:
    code = (country_code or "??").upper()
    return f"{flag(code)} {code}".strip()
