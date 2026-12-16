from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def nonnegative_decimal(value: object) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number >= 0 else None


def financial_impact(
    unit_price: Decimal | None,
    suggested_quantity: int,
    on_hand: int | None,
    target_stock: object,
    diagnostics: dict,
    *,
    price_source: str,
) -> dict | None:
    price = nonnegative_decimal(unit_price)
    if price is None:
        return None

    def amount(units: Decimal | None) -> str | None:
        return None if units is None else str((units * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    shortage_units = None
    if diagnostics.get("status") == "available":
        shortage_units = nonnegative_decimal(diagnostics.get("first_shortage_quantity", 0) or 0)

    target = nonnegative_decimal(target_stock)
    stock = nonnegative_decimal(on_hand)
    excess_units = max(Decimal(0), stock - target) if stock is not None and target is not None else None
    return {
        "unit_price": str(price),
        "price_source": price_source,
        "order_cost": amount(Decimal(suggested_quantity)),
        "revenue_at_risk": amount(shortage_units),
        "excess_stock_value": amount(excess_units),
        "first_shortage_units": None if shortage_units is None else str(shortage_units),
        "excess_on_hand_units": None if excess_units is None else str(excess_units),
    }
