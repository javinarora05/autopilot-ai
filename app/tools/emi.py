from typing import Any


def calculate_emi(
    principal: float,
    annual_rate: float = 9.0,
    months: int = 60,
) -> dict[str, Any]:
    """Deterministic EMI calculation tool. Never let the LLM invent financial math."""
    if principal <= 0:
        raise ValueError("Principal loan amount must be positive")
    if annual_rate < 0:
        raise ValueError("Interest rate cannot be negative")
    if months <= 0:
        raise ValueError("Tenure in months must be positive")

    monthly_rate = annual_rate / 12.0 / 100.0
    if monthly_rate == 0:
        emi = principal / months
    else:
        factor = (1 + monthly_rate) ** months
        emi = principal * monthly_rate * factor / (factor - 1)

    total_payable = emi * months
    total_interest = total_payable - principal

    return {
        "principal": round(principal, 2),
        "annual_rate": annual_rate,
        "months": months,
        "emi": round(emi, 2),
        "total_payable": round(total_payable, 2),
        "total_interest": round(total_interest, 2),
    }
