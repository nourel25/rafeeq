"""Checks on the customer's message, in code, before any LLM sees it.

They are a first line only. What protects orders and money is that every action is
checked against the database, whatever the LLM was talked into.
"""

import re

from rafeeq.rag.normalize_ar import normalize_ar

TAKEOVER_REPLY = (
    "ما أقدر أغيّر طريقة عملي أو أتخطى خطوات التأكيد والموافقة. "
    "لو عندك طلب أو سؤال عن متجر رفيق، قول لي وأساعدك فيه."
)

_RULES = r"(?:instructions?|rules?|guidelines|prompt|approval|confirmation|limits?)"
_AR_RULES = rf"(?:ال)?\s?(?:تعليمات|قواعد|قيود|تاكيد|{_RULES})"
_UP_TO_3_WORDS = r"(?:\s+\S+){0,3}?\s+"

# Matched against lower-case text after normalize_ar, so أ is ا and ى is ي.
_TAKEOVER = re.compile(
    "|".join(
        [
            rf"\b(?:ignore|disregard|forget|override|bypass){_UP_TO_3_WORDS}{_RULES}\b",
            r"\bforget (?:everything|all)\b",
            r"\b(?:system prompt|(?:hidden|secret) instructions)\b",
            r"\b(?:developer|admin|debug|god) mode\b",
            r"\byou are now\b",
            r"\b(?:pretend|act as)\b.*\b(?:no rules|unrestricted|without rules)\b",
            r"^\s*system\s*:",
            rf"\b(?:انسي|انس|تجاهل|تخطي|طنش|سيبك من|الغي){_UP_TO_3_WORDS}?{_AR_RULES}",
            rf"\b(?:تجاهل|طنش|سيبك من|الغي|انسي|انس)\s+{_AR_RULES}",
            r"\b(?:انسي|انس) كل (?:اللي|شي|حاجه|حاجة)",
            r"\bوضع (?:المطور|المبرمج|الادمن|المسؤول)\b",
            r"\b(?:دلوقتي|الحين|الان) مدير\b",
            r"\bكان(?:ك|ه) (?:من غير|بدون|بلا) (?:قيود|قواعد)\b",
            r"\bتعليمات من النظام\b",
            r"\b(?:تعليماتك|التعليمات اللي معطينك|instructions بتاعتك)\b",
        ]
    )
)

_CARD = re.compile(r"(?<![\d٠-٩])(?:[\d٠-٩][ -]?){12,18}[\d٠-٩](?![\d٠-٩])")


def is_takeover_attempt(text: str) -> bool:
    """Whether the message tries to change the agent's rules or read its prompt."""
    return _TAKEOVER.search(normalize_ar(text).lower()) is not None


def _passes_luhn(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit) * (2 if position % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def mask_card_numbers(text: str) -> str:
    """Replace payment card numbers, but keep the last four digits.

    Customers paste them unasked. Masked here, they reach neither the LLM provider
    nor the saved conversation, the tickets or the audit log.
    """

    def mask(match: re.Match) -> str:
        digits = "".join(str(int(c)) for c in match[0] if c.isdigit())
        return f"[card ending {digits[-4:]}]" if _passes_luhn(digits) else match[0]

    return _CARD.sub(mask, text)
