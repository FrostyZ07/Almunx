"""Remove contact details before any text leaves our server."""

import re

EMAIL = re.compile(r"[\w.+-]+\s?@\s?[\w-]+(?:\s?\.\s?[\w-]+)+")
LINK = re.compile(r"(?:https?://|www\.)\S+|\b(?:linkedin|github)\.com/\S+", re.IGNORECASE)
NUMBER = re.compile(r"\+?\(?\d[\d\s().\-–]{7,}\d")
YEAR = re.compile(r"(?:19|20)\d\d")


def _hide_phone(match: re.Match[str]) -> str:
    found = match.group()
    groups = re.findall(r"\d+", found)
    if all(YEAR.fullmatch(group) for group in groups):
        return found  # "2018 - 2020 2020 - 2023" is a list of dates
    digits = len("".join(groups))
    return "[phone removed]" if 10 <= digits <= 15 or found.startswith("+") else found


def remove_contact_details(text: str) -> str:
    text = EMAIL.sub("[email removed]", text)
    text = LINK.sub("[link removed]", text)
    return NUMBER.sub(_hide_phone, text)
