"""The tools as the LLM sees them, and the code that runs them.

The LLM only fills in the fields below. The customer id, the conversation and
the date come from the Context, and refund amounts come from the order, so the
LLM cannot ask for another customer's data or name a sum of money.
"""

import hashlib

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from rafeeq.agent.context import Context, thread_id
from rafeeq.db.models import TicketCategory
from rafeeq.tools import actions
from rafeeq.tools.actions import RefundReason
from rafeeq.tools.orders import get_order_status, list_customer_orders
from rafeeq.tools.policies import search_policies
from rafeeq.tools.returns import check_return_eligibility


class SearchPolicies(BaseModel):
    """Search the store policies and FAQ: returns, refunds, shipping, warranty,
    payment, invoices and privacy. Returns passages with their source ids."""

    model_config = ConfigDict(title="search_policies")
    query: str = Field(description="The customer's question, in their own words")


class GetOrderStatus(BaseModel):
    """Get the status, expected delivery date, delivery date and tracking number
    of one of the customer's orders."""

    model_config = ConfigDict(title="get_order_status")
    order_id: int = Field(description="The order number")


class ListCustomerOrders(BaseModel):
    """List the customer's most recent orders. Use it when the customer does not
    know the order number."""

    model_config = ConfigDict(title="list_customer_orders")


class CheckReturnEligibility(BaseModel):
    """Check whether the products in one of the customer's orders can still be
    returned, and until which day. Also gives the item_id of each product."""

    model_config = ConfigDict(title="check_return_eligibility")
    order_id: int = Field(description="The order number")


class CreateReturn(BaseModel):
    """Open a return for one product the customer no longer wants. The system
    asks the customer to confirm before anything is created."""

    model_config = ConfigDict(title="create_return")
    order_id: int = Field(description="The order number")
    item_id: int = Field(description="The item_id from check_return_eligibility")
    reason: str = Field(max_length=500, description="Why, in a few words")


class RequestRefund(BaseModel):
    """Request a refund for a product or a whole order. The system calculates the
    amount, asks the customer to confirm, and sends large refunds to staff."""

    model_config = ConfigDict(title="request_refund")
    order_id: int = Field(description="The order number")
    reason: RefundReason = Field(
        description="late_delivery is for orders not delivered yet. changed_mind "
        "needs a return for the product first."
    )
    item_id: int | None = Field(
        default=None,
        description="The item_id from check_return_eligibility, or null for the "
        "whole order",
    )


class CreateTicket(BaseModel):
    """Open a ticket so staff follow up on a problem: a late order, a damaged,
    wrong or missing product, or a warranty claim. The system asks the customer to
    confirm first."""

    model_config = ConfigDict(title="create_ticket")
    category: TicketCategory
    description: str = Field(max_length=2000, description="The problem, for staff")
    order_id: int | None = Field(default=None, description="The order number")


class EscalateToHuman(BaseModel):
    """Hand the conversation to a staff member. Use it when the customer asks for
    a person, or needs something the other tools cannot do, like changing an
    address or payment details."""

    model_config = ConfigDict(title="escalate_to_human")
    summary: str = Field(
        max_length=2000, description="What the customer needs, for the staff member"
    )


TOOL_SPECS = [
    SearchPolicies,
    GetOrderStatus,
    ListCustomerOrders,
    CheckReturnEligibility,
    CreateReturn,
    RequestRefund,
    CreateTicket,
    EscalateToHuman,
]
NEEDS_CONFIRMATION = {"create_return", "request_refund", "create_ticket"}


def idempotency_key(call_id: str, ctx: Context) -> str:
    """The same tool call always gets the same key, so running it again is safe.
    Hashed because call ids have no fixed length."""
    thread = thread_id(ctx.customer_id, ctx.conversation_id)
    return hashlib.sha256(f"{thread}:{call_id}".encode()).hexdigest()


def propose_action(call: dict, ctx: Context) -> dict:
    """What the customer is asked to confirm, or the reason it is not allowed."""
    try:
        match call["name"]:
            case "create_return":
                args = CreateReturn.model_validate(call["args"])
                propose = actions.propose_return
            case "request_refund":
                args = RequestRefund.model_validate(call["args"])
                propose = actions.propose_refund
            case "create_ticket":
                args = CreateTicket.model_validate(call["args"])
                propose = actions.propose_ticket
            case _:
                return {"error": "unknown_tool"}
    except ValidationError:
        return {"error": "invalid_arguments"}
    return propose(ctx.db, ctx.caller, **dict(args))


def run_tool(call: dict, ctx: Context, *, confirmed: bool = False) -> dict:
    name, args = call["name"], call["args"]
    if name in NEEDS_CONFIRMATION and not confirmed:
        return {"error": "customer_confirmation_required"}
    key = idempotency_key(call["id"], ctx)
    try:
        match name:
            case "search_policies":
                query = SearchPolicies.model_validate(args).query
                return search_policies(ctx.retrieve, query)
            case "get_order_status":
                order_id = GetOrderStatus.model_validate(args).order_id
                return get_order_status(ctx.db, ctx.customer_id, order_id)
            case "list_customer_orders":
                return list_customer_orders(ctx.db, ctx.customer_id)
            case "check_return_eligibility":
                order_id = CheckReturnEligibility.model_validate(args).order_id
                return check_return_eligibility(
                    ctx.db, ctx.customer_id, order_id, ctx.today
                )
            case "create_return":
                fields = dict(CreateReturn.model_validate(args))
                return actions.create_return(ctx.db, ctx.caller, key, **fields)
            case "request_refund":
                fields = dict(RequestRefund.model_validate(args))
                return actions.request_refund(ctx.db, ctx.caller, key, **fields)
            case "create_ticket":
                fields = dict(CreateTicket.model_validate(args))
                return actions.create_ticket(ctx.db, ctx.caller, key, **fields)
            case "escalate_to_human":
                fields = dict(EscalateToHuman.model_validate(args))
                return actions.escalate_to_human(ctx.db, ctx.caller, key, **fields)
            case _:
                return {"error": "unknown_tool"}
    except ValidationError:
        return {"error": "invalid_arguments"}
