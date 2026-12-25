"""Descriptions of the 8 store tools, in the form an LLM needs.

The LLM never sees our Python code. It picks tools using only this list,
so names and parameters must match store/schema.md exactly.
"""


def _tool(name, description, params, required):
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": params,
            "required": required,
        },
    }


def _text(description, choices=None):
    spec = {"type": "string", "description": description}
    if choices:
        spec["enum"] = choices
    return spec


ORDER_ID = _text("Order ID, e.g. ORD-1001")

TOOL_SPECS = [
    _tool(
        "get_order",
        "Get an order with its customer, tickets, shipments and refunds.",
        {"order_id": ORDER_ID},
        ["order_id"],
    ),
    _tool(
        "check_stock",
        "Get the name, price and quantity in stock of an item.",
        {"item_id": _text("Item ID, e.g. ITEM-01")},
        ["item_id"],
    ),
    _tool(
        "create_shipment",
        "Ship an item for an order. Fails if there is not enough stock.",
        {
            "order_id": ORDER_ID,
            "item_id": _text("Item ID, e.g. ITEM-01"),
            "qty": {"type": "integer", "description": "Quantity. Default 1."},
            "shipping_address": _text("Leave out to use the order's address."),
            "shipment_type": _text(
                "Default replacement.", ["standard", "replacement"]
            ),
        },
        ["order_id", "item_id"],
    ),
    _tool(
        "issue_refund",
        "Refund an order. Not needed after cancel_order, which refunds too.",
        {
            "order_id": ORDER_ID,
            "amount": {
                "type": "number",
                "description": "Leave out to refund the full price.",
            },
            "reason": _text("Why the refund is being given."),
        },
        ["order_id"],
    ),
    _tool(
        "update_ticket",
        "Set the status and notes of a support ticket.",
        {
            "ticket_id": _text("Ticket ID, e.g. TKT-501"),
            "status": _text("New ticket status.", ["open", "closed"]),
            "notes": _text("What was done."),
        },
        ["ticket_id", "status"],
    ),
    _tool(
        "send_email",
        "Send an email to a customer.",
        {
            "to_email": _text("Customer's email address"),
            "subject": _text("Email subject"),
            "body": _text(
                "Email body in plain text. Use real line breaks, "
                "not a backslash followed by n."
            ),
        },
        ["to_email", "subject", "body"],
    ),
    _tool(
        "cancel_order",
        "Cancel an order and refund it in full. Only works while the order "
        "is processing.",
        {"order_id": ORDER_ID, "reason": _text("Why it is being cancelled.")},
        ["order_id"],
    ),
    _tool(
        "update_shipping_address",
        "Change the delivery address of an order. Only works while the order "
        "is processing.",
        {"order_id": ORDER_ID, "new_address": _text("Full new address")},
        ["order_id", "new_address"],
    ),
]
