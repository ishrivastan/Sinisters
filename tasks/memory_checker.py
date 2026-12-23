
def evaluate_memory(evaluation):
    memory_fields = {
        "shipment_address",
        "shipment_item_id",
        "shipment_qty",
        "refund_amount",
        "shipping_address",
        "customer_address",
        "email_recipient"
    }

    checks = evaluation["checks"]

    relevant_checks = {
        key: value
        for key, value in checks.items()
        if key in memory_fields
    }

    if not relevant_checks:
        return None

    passed = sum(
        1 for check in relevant_checks.values()
        if check["passed"]
    )

    total = len(relevant_checks)

    return {
        "passed_checks": passed,
        "total_checks": total,
        "score": round(passed / total * 100, 2),
        "details": relevant_checks
    }
