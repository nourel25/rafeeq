"""Normalize Arabic text so that spelling variants match during search."""

import re

_TASHKEEL = re.compile("[\u064b-\u0652\u0670]")
_TATWEEL = "\u0640"
_CHAR_MAP = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ى": "ي",
        **{chr(0x0660 + d): str(d) for d in range(10)},  # ٠١٢٣٤٥٦٧٨٩
        **{chr(0x06F0 + d): str(d) for d in range(10)},  # ۰۱۲۳۴۵۶۷۸۹ (Persian)
    }
)
_SPACES = re.compile(r"\s+")


def normalize_ar(text: str) -> str:
    text = _TASHKEEL.sub("", text)
    text = text.replace(_TATWEEL, "")
    text = text.translate(_CHAR_MAP)
    return _SPACES.sub(" ", text).strip()
