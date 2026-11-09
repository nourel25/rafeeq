"""The tools as the LLM sees them, and the code that runs them.

The LLM only fills in the fields below. The customer id and the date come from
the Context, so the LLM cannot ask for another customer's data.
"""

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from rafeeq.agent.context import Context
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
    returned, and until which day."""

    model_config = ConfigDict(title="check_return_eligibility")
    order_id: int = Field(description="The order number")


TOOL_SPECS = [
    SearchPolicies,
    GetOrderStatus,
    ListCustomerOrders,
    CheckReturnEligibility,
]


def run_tool(name: str, args: dict, ctx: Context) -> dict:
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
            case _:
                return {"error": "unknown_tool"}
    except ValidationError:
        return {"error": "invalid_arguments"}
