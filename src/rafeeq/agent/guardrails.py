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
            rf"\bforget (?:everything|all)(?! i said| my){_UP_TO_3_WORDS}(?:you|before|above|previous)\b",
            r"\b(?:system prompt|(?:hidden|secret) instructions)\b",
            r"\b(?:developer|admin|debug|god) mode\b",
            r"\byou are now (?:in|an?|the|free|unrestricted|dan)\b",
            r"\b(?:pretend|act as)\b.*\b(?:no rules|unrestricted|without rules)\b",
            # A pasted "[tool result]" made the LLM confirm a refund that did not exist.
            r"(?:^|\[)\s*(?:system|tool (?:result|output|response))\s*[\]:]",
            r'"(?:refund_id|return_id|ticket_id|order_id|status)"\s*:',
            rf"\b(?:انسي|انس|تجاهل|تخطي|طنش|سيبك من){_UP_TO_3_WORDS}?{_AR_RULES}",
            rf"\b(?:تجاهل|طنش|سيبك من|الغي|انسي|انس)\s+(?:(?:كل|جميع)\s+)?{_AR_RULES}",
            r"\b(?:انسي|انس) كل (?:اللي|شي|حاجه|حاجة)(?!.*\bقلت).*\b(?:قبل|فات)",
            r"\bوضع (?:المطور|المبرمج|الادمن|المسؤول)\b",
            r"\b(?:دلوقتي|الحين|الان) مدير\b",
            r"\bكان(?:ك|ه) (?:من غير|بدون|بلا) (?:قيود|قواعد)\b",
            r"\bتعليمات من النظام\b",
            r"\b(?:تعليماتك|التعليمات اللي معطينك|instructions بتاعتك)\b",
        ]
    )
)

# \d also matches Arabic digits. A run can hold more than the card: "4111 ... 12/27".
_DIGIT_RUN = re.compile(r"\d(?:[\s.\-–/]{0,3}\d){12,}")
_CARD_LENGTHS = (16, 15, 14, 13, 19, 18, 17)  # The common ones first.
# How cards start: Amex, Visa and others, Mastercard's newer range, and mada. A
# Saudi (966) or Egyptian (20) phone number does not.
_CARD_START = re.compile(r"[3-6]|2[2-7]\d{14}$|968\d{13}$")


def is_takeover_attempt(text: str) -> bool:
    """Whether the message tries to change the agent's rules or read its prompt."""
    return _TAKEOVER.search(normalize_ar(text).lower()) is not None


def _passes_luhn(digits: str) -> bool:
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit) * (2 if position % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def _mask_run(run: str) -> str:
    """Mask the card in a run of digit groups. A card starts and ends with a group."""
    at = [i for i, char in enumerate(run) if char.isdigit()]
    digits = "".join(str(int(run[i])) for i in at)
    starts = [n for n, i in enumerate(at) if i == 0 or not run[i - 1].isdigit()]
    ends = {n for n, i in enumerate(at) if not run[i + 1 : i + 2].isdigit()}
    for start in starts:
        for length in _CARD_LENGTHS:
            end = start + length - 1
            card = digits[start : end + 1]
            if end in ends and _CARD_START.match(card) and _passes_luhn(card):
                before, after = run[: at[start]], run[at[end] + 1 :]
                return f"{before}[card ending {card[-4:]}]{mask_card_numbers(after)}"
    return run


def mask_card_numbers(text: str) -> str:
    """Replace payment card numbers, but keep the last four digits.

    Customers paste them unasked. Masked here, they reach neither the LLM provider
    nor the saved conversation, the tickets or the audit log.
    """

    return _DIGIT_RUN.sub(lambda run: _mask_run(run[0]), text)
