"""Decide in code whether a typed reply confirms an action.

Only a reply that is nothing but a clear yes counts. "ممكن" or "yes, but change
the address" goes back to the agent as an ordinary message.
"""

import re

from rafeeq.rag.normalize_ar import normalize_ar

_YES = {
    "ايوه", "ايوا", "ايوة", "اه", "نعم", "اكد", "اؤكد", "موافق", "موافقه", "موافقة",
    "تاكيد", "yes", "yep", "confirm", "confirmed", "i confirm",
}  # fmt: skip
_NO = {
    "لا", "لأ", "لا شكرا", "الغاء", "الغي", "مش موافق", "غير موافق", "no", "cancel",
    "no thanks", "cancel it", "الغي التاكيد", "عايز الغي التاكيد", "الغي الاسترداد",
    "الغي تاكيد الاسترداد", "لا خلاص", "لا مش عايز", "خلاص مش عايز", "مش عايز",
    "ما ابغي", "لا ما ابغي", "خلاص ما ابغي",
}  # fmt: skip


def _clean(text: str) -> str:
    words = re.sub(r"[^\w\s]", " ", normalize_ar(text).lower())
    return " ".join(words.split())


_YES_CLEAN = {_clean(phrase) for phrase in _YES}
_NO_CLEAN = {_clean(phrase) for phrase in _NO}


def read_confirmation(text: str) -> bool | None:
    """True for a clear yes, False for a clear no, None for anything else."""
    reply = _clean(text)
    if reply in _NO_CLEAN:
        return False
    if reply in _YES_CLEAN:
        return True
    # "أيوه، أكد" or "نعم موافق": every word has to be a yes on its own.
    words = reply.split()
    if words and all(word in _YES_CLEAN for word in words):
        return True
    return None
