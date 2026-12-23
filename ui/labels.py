"""Arabic labels shared by the customer page and the staff page."""

ACTIONS = {
    "create_return": "فتح طلب استرجاع",
    "request_refund": "طلب استرداد مبلغ",
    "create_ticket": "فتح تذكرة متابعة",
}
REASONS = {
    "changed_mind": "العميل غيّر رأيه",
    "damaged": "منتج تالف",
    "wrong_item": "منتج غلط",
    "missing_item": "منتج ناقص",
    "late_delivery": "تأخير في التوصيل",
    "other": "سبب تاني",
}


# The page runs from right to left. Inside it, each paragraph takes its direction from
# its first letter, so an English reply still reads from left to right.
RTL_CSS = """
<style>
[data-testid="stMain"], [data-testid="stSidebarUserContent"] { direction: rtl; }
[data-testid="stHeading"] * { text-align: right; }
[data-testid="stMarkdownContainer"] p, [data-testid="stCaptionContainer"] p, [data-testid="stChatInput"] textarea {
    unicode-bidi: plaintext;
    text-align: start;
}
</style>
"""


def confirmation_lines(action: dict) -> list[str]:
    """What the customer agrees to. Built from the checked action, not by the LLM."""
    lines = [f"**{ACTIONS[action['action']]}**"]
    if action.get("order_id"):
        lines.append(f"الطلب رقم: {action['order_id']}")
    products = action.get("products") or [action.get("product")]
    if products[0]:
        lines.append(f"المنتج: {'، '.join(products)}")
    if action.get("amount_sar"):
        lines.append(f"المبلغ: {action['amount_sar']} ريال")
    reason = action.get("category") or action.get("reason")
    if reason:
        lines.append(f"السبب: {REASONS.get(reason, reason)}")
    if action.get("description"):
        lines.append(f"التفاصيل: {action['description']}")
    if action.get("needs_staff_approval"):
        lines.append("المبلغ أكبر من الحد، فهيتراجع من موظف بعد تأكيدك.")
    return lines
