from typing import Any

DEALERSHIP_KNOWLEDGE_BASE = [
    {
        "id": "policy_warranty",
        "title": "Vehicle Warranty & EV Battery Coverage",
        "keywords": {"warranty", "battery", "ev", "years", "km", "guarantee", "nexon", "tiago"},
        "content": "All new ICE vehicles include a standard 3-year / 1,00,000 km manufacturer warranty. EV models (Nexon EV, Tiago EV) include an 8-year / 1,60,000 km battery pack warranty. Pre-owned certified cars include a 1-year / 15,000 km powertrain warranty.",
    },
    {
        "id": "policy_exchange",
        "title": "Old Car Exchange & Loyalty Bonus",
        "keywords": {"exchange", "purani", "old", "trade", "bonus", "swap", "resale"},
        "content": "Customers trading in an existing car receive free doorstep valuation and an exchange bonus of ₹15,000 to ₹35,000 depending on the new model.",
    },
    {
        "id": "policy_insurance",
        "title": "Insurance & Zero-Depreciation Cover",
        "keywords": {"insurance", "zero", "dep", "depreciation", "bima", "policy", "claim"},
        "content": "Comprehensive 1-year own-damage + 3-year third-party insurance with Zero-Depreciation and Roadside Assistance add-ons is available at the dealership desk.",
    },
    {
        "id": "policy_financing",
        "title": "Car Loan, EMI & Documents Required",
        "keywords": {"loan", "emi", "finance", "documents", "cibil", "interest", "bank", "down"},
        "content": "Auto loans are available from 8.75% to 9.50% p.a. for up to 7 years (84 months) with up to 90% on-road funding. Required documents: PAN, Aadhaar, last 3 months salary slips / 2 years ITR, and 6 months bank statement.",
    },
    {
        "id": "policy_discount",
        "title": "Approved Discount & Booking Cancellation Policy",
        "keywords": {"discount", "offer", "chhoot", "booking", "cancel", "refund", "token"},
        "content": "Automated agents can share standard festival/corporate offers up to 5%. Any higher discount requires Senior Sales Manager approval. Booking token of ₹11,000 is 100% refundable if cancelled prior to invoicing.",
    },
]


def search_dealership_policies(query: str, top_k: int = 2) -> list[dict[str, Any]]:
    """Lightweight keyword-overlap RAG retriever over dealership policies and FAQs."""
    tokens = set(query.lower().replace("?", "").replace(",", "").split())
    scored: list[tuple[int, dict[str, Any]]] = []
    for doc in DEALERSHIP_KNOWLEDGE_BASE:
        overlap = len(tokens & doc["keywords"])
        if overlap > 0:
            scored.append((overlap, doc))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {"id": doc["id"], "title": doc["title"], "content": doc["content"], "score": score}
        for score, doc in scored[:top_k]
    ]
