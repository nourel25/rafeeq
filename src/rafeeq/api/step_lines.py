"""One Arabic line for each step of the agent, for the panel beside the chat."""

from dataclasses import dataclass, field

from rafeeq.api.labels import ACTIONS

ORDER_STATUS = {
    "preparing": "بيتجهّز",
    "shipped": "اتشحن",
    "delayed": "متأخر",
    "delivered": "اتسلّم",
    "cancelled": "ملغي",
}
# Why the code said no, whatever the LLM asked for.
BLOCKED = {
    "order_not_found": "الطلب مش موجود عند العميل ده",
    "item_not_in_order": "المنتج مش في الطلب ده",
    "item_id_required": "الطلب فيه أكتر من منتج، ولازم يحدّد أنهي واحد",
    "not_delivered": "الطلب لسه ما اتسلّمش",
    "category_not_returnable": "النوع ده ما بيترجعش",
    "return_window_passed": "فات ميعاد الاسترجاع",
    "return_required_first": "لازم طلب استرجاع الأول",
    "report_window_passed": "فات ميعاد الإبلاغ عن مشكلة",
    "not_late_enough": "التأخير لسه ما وصلش للحد",
    "return_already_exists": "فيه طلب استرجاع مفتوح",
    "refund_already_exists": "فيه طلب استرداد قبل كده",
    "ticket_already_exists": "فيه تذكرة مفتوحة",
    "temporarily_unavailable": "الأداة وقعت",
}


@dataclass
class Step:
    tool: str
    args: dict
    # For a call that waits for the customer or for staff, what they have to decide.
    result: dict | None = None
    waits_for: str | None = None  # "customer" or "staff"
    decided_by: str | None = None  # The staff member, for a refund they decided.


@dataclass
class Turn:
    message: str
    steps: list[Step] = field(default_factory=list)
    model: str | None = None  # Empty when the reply did not come from the agent's LLM.
    cited: list[str] = field(default_factory=list)
    removed_citations: int = 0


def _eligibility(result: dict) -> str:
    if "items" not in result:
        return BLOCKED[result["reason"]]
    lines = [
        f"{item['product']}: "
        + ("ينفع يترجع" if item["eligible"] else BLOCKED[item["reason"]])
        for item in result["items"]
    ]
    return "، ".join(lines)


def _action(step: Step) -> str:
    name, result, staff = ACTIONS[step.tool], step.result, step.decided_by
    amount = f" بمبلغ {result['amount_sar']} ريال" if "amount_sar" in result else ""
    if step.waits_for == "customer":
        text = f"✋ {name}{amount}: مستني تأكيد العميل، ولسه مفيش حاجة اتكتبت"
        if result.get("needs_staff_approval"):
            text += ". وبعد التأكيد محتاج موافقة موظف"
        return text
    if step.waits_for == "staff":
        return f"👤 {name}{amount}: العميل أكّد، ومستني قرار موظف"
    if result.get("created") is False:
        return f"↩️ {name}: العميل ما أكّدش، فمفيش حاجة اتعملت"
    if result.get("status") == "rejected":
        return f"❌ {name}{amount}: الموظف {staff} رفض"
    if staff:
        return f"✅ {name}{amount}: العميل أكّد، والموظف {staff} وافق"
    return f"✅ {name}{amount}: اتسجّل بعد تأكيد العميل"


def step_line(step: Step) -> str:
    tool, args, result = step.tool, step.args, step.result
    # The customer's no also stops the reads that were asked for with the action.
    dropped = result and result.get("created") is False and tool not in ACTIONS
    if result is None or dropped or result.get("status") == "not_run":
        return f"⏸️ {tool}: ما اتنفّذش"
    if "error" in result:
        reason = BLOCKED.get(result["error"], result["error"])
        order = f" (طلب {args['order_id']})" if args.get("order_id") else ""
        return f"🚫 {ACTIONS.get(tool, 'الكود رفض')}{order}: {reason}"
    match tool:
        case "search_policies":
            sources = dict.fromkeys(r["source"] for r in result["results"])
            found = "، ".join(sources) or "مفيش نتايج"
            return f"🔎 دوّر في السياسات عن «{args['query']}»: {found}"
        case "get_order_status":
            status = ORDER_STATUS[result["status"]]
            return f"📦 شاف الطلب رقم {result['order_id']}: {status}"
        case "list_customer_orders":
            return f"📋 جاب طلبات العميل: {len(result['orders'])}"
        case "check_return_eligibility":
            return f"📐 راجع استرجاع الطلب {result['order_id']}: {_eligibility(result)}"
        case "escalate_to_human":
            return "👤 حوّل المحادثة لموظف"
        case _:
            return _action(step)


def turn_lines(turn: Turn) -> list[str]:
    lines = [step_line(step) for step in turn.steps]
    if not lines:
        lines.append("💬 رد من غير ما يستخدم أي أداة")
    if turn.cited:
        lines.append(f"📎 المصادر في الرد: {'، '.join(dict.fromkeys(turn.cited))}")
    if turn.removed_citations:
        lines.append(f"🧹 الكود شال مصادر من تأليف الموديل: {turn.removed_citations}")
    if turn.model:
        lines.append(f"🤖 {turn.model}")
    return lines
