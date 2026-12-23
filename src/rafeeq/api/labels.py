"""Arabic labels for the store page and the staff page."""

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


def confirmation_lines(action: dict) -> list[str]:
    """The title and the details the customer agrees to. Built from the checked action,
    not by the LLM."""
    lines = [ACTIONS[action["action"]]]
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
        lines.append("الطلب ده هيتراجع من موظف بعد تأكيدك.")
    if action["action"] == "create_return":
        lines.append("المنتج لازم يكون غير مستخدم وبتغليفه الأصلي.")
        lines.append("الشحن العكسي عليك، إلا لو الطلب كان متأخر.")
    return lines
