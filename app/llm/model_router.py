from dataclasses import dataclass
from typing import Optional
from app.config import settings


@dataclass
class ModelSelection:
    tier: str  # "small_model" | "strong_model"
    model_name: str
    reason: str


def select_model(
    task: str,
    message: str,
    confidence: Optional[float] = None,
    force_tier: Optional[str] = None,
) -> ModelSelection:
    """Route routine tasks to small/cheap model and complex tasks to strong model."""
    if force_tier == "strong_model":
        return ModelSelection("strong_model", settings.strong_model, "forced_strong")
    if force_tier == "small_model":
        return ModelSelection("small_model", settings.small_model, "forced_small")

    if task in ("classification", "extraction"):
        return ModelSelection("small_model", settings.small_model, f"routine_task:{task}")

    if task == "response_generation":
        if confidence is not None and confidence < 0.65:
            return ModelSelection("strong_model", settings.strong_model, "low_confidence")
        if len(message) > 300:
            return ModelSelection("strong_model", settings.strong_model, "long_complex_message")
        return ModelSelection("small_model", settings.small_model, "standard_response")

    if task == "complex_reasoning":
        return ModelSelection("strong_model", settings.strong_model, "complex_reasoning")

    return ModelSelection("small_model", settings.small_model, "default_small")


def estimate_cost_usd(tier: str, tokens_input: int, tokens_output: int) -> float:
    if tier == "strong_model":
        in_rate = settings.strong_model_input_cost
        out_rate = settings.strong_model_output_cost
    else:
        in_rate = settings.small_model_input_cost
        out_rate = settings.small_model_output_cost

    cost = (tokens_input / 1_000_000) * in_rate + (tokens_output / 1_000_000) * out_rate
    return round(cost, 6)
