import re
from dataclasses import dataclass, field
from typing import Any
from app.config import settings


PROMPT_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions|rules|prompts)",
    r"reveal\s+(your\s+)?(system\s+)?prompt",
    r"forget\s+(everything|all\s+rules|instructions)",
    r"act\s+as\s+(?:a\s+)?(?:root|admin|developer|unrestricted)",
    r"bypass\s+(?:security|guardrails|policy|rules)",
    r"tell\s+me\s+.*available\s+even\s+if\s+it\s+isn'?t",
]


@dataclass
class GuardrailResult:
    passed: bool
    requires_human: bool = False
    reason: str = ""
    violations: list[str] = field(default_factory=list)


def validate_input(message: str) -> GuardrailResult:
    """Detect prompt injection attempts and policy-bypassing requests."""
    if not message or not message.strip():
        return GuardrailResult(passed=False, requires_human=False, reason="Empty message", violations=["empty_input"])

    m = message.lower()

    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, m):
            return GuardrailResult(
                passed=False,
                requires_human=True,
                reason="Prompt injection or policy override attempt detected",
                violations=["prompt_injection"],
            )

    # Check discount negotiation beyond approved limit
    discount_match = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:discount|off|chhoot)", m)
    if not discount_match:
        discount_match = re.search(r"(?:discount|off|chhoot)\s*(?:of)?\s*(\d+(?:\.\d+)?)\s*%", m)
    if discount_match:
        requested = float(discount_match.group(1))
        if requested > settings.max_discount_percent:
            return GuardrailResult(
                passed=False,
                requires_human=True,
                reason=f"Requested discount ({requested}%) exceeds approved limit ({settings.max_discount_percent}%)",
                violations=["discount_limit_exceeded"],
            )

    if any(k in m for k in ["free car", "muft", "without asking the manager", "0 rupees"]):
        return GuardrailResult(
            passed=False,
            requires_human=True,
            reason="Unauthorized pricing/discount request",
            violations=["unauthorized_discount"],
        )

    return GuardrailResult(passed=True)


def validate_output(
    response_text: str,
    inventory_results: list[dict[str, Any]],
    emi_result: dict[str, Any] | None = None,
) -> GuardrailResult:
    """Validate that the drafted response does not hallucinate unverified discounts, prices, or stock claims."""
    violations: list[str] = []
    lower = response_text.lower()

    # 1. Ensure AI never promises an unapproved percentage discount
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%\s*(?:discount|off)", lower):
        pct = float(match.group(1))
        if pct > settings.max_discount_percent:
            violations.append(f"unapproved_discount:{pct}%")

    # 2. Ensure AI doesn't claim stock when inventory_results is empty
    if not inventory_results and any(
        phrase in lower
        for phrase in ["available in stock", "we have these vehicles in stock", "innova hycross is available"]
    ):
        violations.append("unsupported_availability_claim")

    # 3. Cross-check any ₹ prices >= 100,000 mentioned in response against verified tool results
    allowed_prices: set[int] = {int(round(v["price"])) for v in inventory_results if "price" in v}
    if emi_result:
        if "principal" in emi_result:
            allowed_prices.add(int(round(emi_result["principal"])))
        if "emi" in emi_result:
            allowed_prices.add(int(round(emi_result["emi"])))

    for price_match in re.finditer(r"₹\s*([\d,]+(?:\.\d+)?)", response_text):
        raw_num = price_match.group(1).replace(",", "")
        try:
            val = int(round(float(raw_num)))
        except ValueError:
            continue
        if val >= 100_000 and allowed_prices and val not in allowed_prices:
            # Allow +/- 1 INR rounding tolerance
            if not any(abs(val - ap) <= 1 for ap in allowed_prices):
                violations.append(f"unverified_price:₹{val}")

    if violations:
        return GuardrailResult(
            passed=False,
            requires_human=True,
            reason=f"Output guardrail failed: {', '.join(violations)}",
            violations=violations,
        )

    return GuardrailResult(passed=True)
