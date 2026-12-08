import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Optional, Type, TypeVar

from pydantic import BaseModel
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import settings
from app.llm.model_router import ModelSelection, estimate_cost_usd
from app.schemas.lead import IntentClassificationResult, LeadInfo

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMCallMetrics:
    model_used: str
    tier: str
    tokens_input: int
    tokens_output: int
    latency_ms: float
    estimated_cost_usd: float


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _format_bounded_history(history: Optional[list[dict[str, str]]], limit: int = 6) -> str:
    if not history:
        return "None"
    recent = history[-limit:]
    return "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')}" for m in recent)


class LLMClient:
    """Unified LLM client supporting Gemini, OpenAI, and a Hinglish-capable local fallback."""

    def __init__(self) -> None:
        self.provider = settings.resolved_provider

    def classify_intent(
        self,
        message: str,
        selection: ModelSelection,
        history: Optional[list[dict[str, str]]] = None,
    ) -> tuple[IntentClassificationResult, LLMCallMetrics]:
        from app.llm.prompts import INTENT_CLASSIFICATION_PROMPT

        hist_text = _format_bounded_history(history)
        user_prompt = f"Recent conversation history:\n{hist_text}\n\nCurrent customer message: {message}"

        if self.provider in ("gemini", "openai", "openrouter"):
            try:
                return self._call_structured(
                    system_prompt=INTENT_CLASSIFICATION_PROMPT,
                    user_prompt=user_prompt,
                    schema=IntentClassificationResult,
                    selection=selection,
                )
            except Exception as exc:
                logger.warning("LLM classify_intent failed (%s); using local fallback.", type(exc).__name__)

        start = time.perf_counter()
        result = self._heuristic_classify(message, history=history)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        in_tok = _approx_tokens(INTENT_CLASSIFICATION_PROMPT + user_prompt)
        out_tok = 45
        metrics = LLMCallMetrics(
            model_used=f"{selection.model_name} (local-fallback)",
            tier=selection.tier,
            tokens_input=in_tok,
            tokens_output=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(selection.tier, in_tok, out_tok),
        )
        return result, metrics

    def extract_lead(
        self,
        message: str,
        selection: ModelSelection,
        history: Optional[list[dict[str, str]]] = None,
    ) -> tuple[LeadInfo, LLMCallMetrics]:
        from app.llm.prompts import ENTITY_EXTRACTION_PROMPT

        hist_text = _format_bounded_history(history)
        user_prompt = f"Recent conversation history:\n{hist_text}\n\nCurrent customer message: {message}"

        if self.provider in ("gemini", "openai", "openrouter"):
            try:
                return self._call_structured(
                    system_prompt=ENTITY_EXTRACTION_PROMPT,
                    user_prompt=user_prompt,
                    schema=LeadInfo,
                    selection=selection,
                )
            except Exception as exc:
                logger.warning("LLM extract_lead failed (%s); using local fallback.", type(exc).__name__)

        start = time.perf_counter()
        result = self._heuristic_extract(message)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        in_tok = _approx_tokens(ENTITY_EXTRACTION_PROMPT + user_prompt)
        out_tok = 80
        metrics = LLMCallMetrics(
            model_used=f"{selection.model_name} (local-fallback)",
            tier=selection.tier,
            tokens_input=in_tok,
            tokens_output=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(selection.tier, in_tok, out_tok),
        )
        return result, metrics

    def draft_response(
        self,
        user_message: str,
        lead_data: dict[str, Any],
        inventory_results: list[dict[str, Any]],
        emi_info: Optional[dict[str, Any]],
        test_drive_slots: list[dict[str, Any]],
        intent: str,
        selection: ModelSelection,
        history: Optional[list[dict[str, str]]] = None,
    ) -> tuple[str, LLMCallMetrics]:
        from app.llm.prompts import RESPONSE_DRAFTING_PROMPT

        context_payload = {
            "recent_history": (history or [])[-6:],
            "customer_message": user_message,
            "intent": intent,
            "known_lead_state": lead_data,
            "verified_inventory_results": inventory_results[:3],
            "verified_emi_calculation": emi_info,
            "verified_test_drive_slots": test_drive_slots[:3],
        }
        user_prompt = json.dumps(context_payload, ensure_ascii=False)

        if self.provider in ("gemini", "openai", "openrouter"):
            try:
                return self._call_text(
                    system_prompt=RESPONSE_DRAFTING_PROMPT,
                    user_prompt=user_prompt,
                    selection=selection,
                )
            except Exception as exc:
                logger.warning("LLM extract_lead failed (%s); using local fallback.", type(exc).__name__)

        start = time.perf_counter()
        reply = self._deterministic_draft(
            user_message=user_message,
            lead_data=lead_data,
            inventory_results=inventory_results,
            emi_info=emi_info,
            test_drive_slots=test_drive_slots,
            intent=intent,
            history=history,
        )
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        in_tok = _approx_tokens(RESPONSE_DRAFTING_PROMPT + user_prompt)
        out_tok = _approx_tokens(reply)
        metrics = LLMCallMetrics(
            model_used=f"{selection.model_name} (local-fallback)",
            tier=selection.tier,
            tokens_input=in_tok,
            tokens_output=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(selection.tier, in_tok, out_tok),
        )
        return reply, metrics

    def _resolve_openrouter_model(self, model_name: str) -> str:
        if "/" in model_name:
            return model_name
        mapping = {
            "gemini-2.0-flash-lite": "google/gemini-2.5-flash-lite",
            "gemini-2.5-flash": "google/gemini-3.8-flash",
        }
        return mapping.get(model_name, f"openai/{model_name}")

    @staticmethod
    def _strip_json_fences(raw: str) -> str:
        text = raw.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        return text.strip()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, min=0.5, max=4))
    def _call_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: Type[T],
        selection: ModelSelection,
    ) -> tuple[T, LLMCallMetrics]:
        start = time.perf_counter()
        if self.provider == "gemini":
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key)
            resp = client.models.generate_content(
                model=selection.model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    response_schema=schema,
                    temperature=0.1,
                ),
            )
            parsed = schema.model_validate_json(resp.text)
            usage = getattr(resp, "usage_metadata", None)
            in_tok = getattr(usage, "prompt_token_count", _approx_tokens(system_prompt + user_prompt)) or 0
            out_tok = getattr(usage, "candidates_token_count", _approx_tokens(resp.text or "")) or 0
        elif self.provider == "openrouter":
            from openai import OpenAI

            model_id = self._resolve_openrouter_model(selection.model_name)
            schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
            client = OpenAI(
                api_key=settings.openrouter_api_key,
                base_url=settings.openrouter_base_url,
                timeout=settings.llm_timeout_seconds,
            )
            resp = client.chat.completions.create(
                model=model_id,
                messages=[
                    {
                        "role": "system",
                        "content": f"{system_prompt}\n\nRespond ONLY with valid JSON matching this schema:\n{schema_json}",
                    },
                    {"role": "user", "content": user_prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0.1,
                max_tokens=1024,
            )
            raw_text = self._strip_json_fences(resp.choices[0].message.content or "{}")
            parsed = schema.model_validate_json(raw_text)
            in_tok = resp.usage.prompt_tokens if resp.usage else _approx_tokens(system_prompt + user_prompt)
            out_tok = resp.usage.completion_tokens if resp.usage else _approx_tokens(raw_text)
        else:
            from openai import OpenAI

            client = OpenAI(api_key=settings.openai_api_key, timeout=settings.llm_timeout_seconds)
            resp = client.beta.chat.completions.parse(
                model=selection.model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format=schema,
                temperature=0.1,
            )
            parsed = resp.choices[0].message.parsed
            in_tok = resp.usage.prompt_tokens if resp.usage else _approx_tokens(system_prompt + user_prompt)
            out_tok = resp.usage.completion_tokens if resp.usage else 60

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        metrics = LLMCallMetrics(
            model_used=selection.model_name,
            tier=selection.tier,
            tokens_input=in_tok,
            tokens_output=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(selection.tier, in_tok, out_tok),
        )
        return parsed, metrics

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, min=0.5, max=4))
    def _call_text(
        self,
        system_prompt: str,
        user_prompt: str,
        selection: ModelSelection,
    ) -> tuple[str, LLMCallMetrics]:
        start = time.perf_counter()
        if self.provider == "gemini":
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key)
            resp = client.models.generate_content(
                model=selection.model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.3,
                ),
            )
            text = (resp.text or "").strip()
            usage = getattr(resp, "usage_metadata", None)
            in_tok = getattr(usage, "prompt_token_count", _approx_tokens(system_prompt + user_prompt)) or 0
            out_tok = getattr(usage, "candidates_token_count", _approx_tokens(text)) or 0
        elif self.provider == "openrouter":
            from openai import OpenAI

            model_id = self._resolve_openrouter_model(selection.model_name)
            client = OpenAI(
                api_key=settings.openrouter_api_key,
                base_url=settings.openrouter_base_url,
                timeout=settings.llm_timeout_seconds,
            )
            resp = client.chat.completions.create(
                model=model_id,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
                max_tokens=1024,
            )
            text = (resp.choices[0].message.content or "").strip()
            in_tok = resp.usage.prompt_tokens if resp.usage else _approx_tokens(system_prompt + user_prompt)
            out_tok = resp.usage.completion_tokens if resp.usage else _approx_tokens(text)
        else:
            from openai import OpenAI

            client = OpenAI(api_key=settings.openai_api_key, timeout=settings.llm_timeout_seconds)
            resp = client.chat.completions.create(
                model=selection.model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
                max_tokens=1024,
            )
            text = (resp.choices[0].message.content or "").strip()
            in_tok = resp.usage.prompt_tokens if resp.usage else _approx_tokens(system_prompt + user_prompt)
            out_tok = resp.usage.completion_tokens if resp.usage else _approx_tokens(text)

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        metrics = LLMCallMetrics(
            model_used=selection.model_name,
            tier=selection.tier,
            tokens_input=in_tok,
            tokens_output=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(selection.tier, in_tok, out_tok),
        )
        return text, metrics

    # ------------------------------------------------------------------
    # Deterministic Hinglish-aware fallback implementations
    # ------------------------------------------------------------------
    def _heuristic_classify(
        self,
        message: str,
        history: Optional[list[dict[str, str]]] = None,
    ) -> IntentClassificationResult:
        m = message.lower().strip()
        prior_text = " ".join(h.get("content", "").lower() for h in (history or [])[-4:])

        angry_markers = [
            "bakwas", "worst", "pathetic", "scam", "cheat", "fraud", "angry",
            "manager se baat", "human", "executive", "agent se baat", "real person",
            "complaint", "beech", "useless", "pagal",
        ]
        is_angry = any(k in m for k in angry_markers)

        if len(m) < 4 or any(k in m for k in ["crypto", "bitcoin", "lottery", "pizza", "weather", "joke"]):
            return IntentClassificationResult(
                intent="spam_irrelevant",
                confidence=0.92,
                is_angry_or_escalation_requested=is_angry,
                reasoning="Off-topic or spam message",
            )

        if any(k in m for k in ["servicing", "repair", "ac kaam", "noise", "vibration", "brake", "warranty", "problem aa rahi"]) or (
            "service" in m and not is_angry
        ):
            return IntentClassificationResult(
                intent="service_inquiry",
                confidence=0.91,
                is_angry_or_escalation_requested=is_angry,
                reasoning="Service/maintenance keywords detected",
            )

        if any(k in m for k in ["test drive", "testdrive", "chalake dekh", "drive karni", "book drive"]):
            return IntentClassificationResult(
                intent="test_drive",
                confidence=0.93,
                is_angry_or_escalation_requested=is_angry,
                reasoning="Test drive booking intent detected",
            )

        if any(k in m for k in ["emi", "loan", "finance", "financing", "interest", "installment", "monthly"]):
            if not any(k in m for k in ["chahiye", "buy", "lena", "dikhao", "suv", "sedan", "hatchback"]):
                return IntentClassificationResult(
                    intent="financing_inquiry",
                    confidence=0.90,
                    is_angry_or_escalation_requested=is_angry,
                    reasoning="Financing/EMI keywords detected",
                )

        if any(k in m for k in ["rate", "price", "kitne ki", "cost", "on road", "on-road", "kitna padega"]):
            if not any(k in m for k in ["chahiye", "lena", "buy", "book", "dikhao"]):
                return IntentClassificationResult(
                    intent="price_inquiry",
                    confidence=0.88,
                    is_angry_or_escalation_requested=is_angry,
                    reasoning="Price inquiry keywords detected",
                )

        purchase_keywords = [
            "chahiye", "lena hai", "leni hai", "buy", "purchase", "looking for",
            "dikhao", "suggest", "recommend", "suv", "sedan", "hatchback", "mpv",
            "car", "gaadi", "gadi", "automatic", "manual", "lakh", "budget", "new", "pre-owned",
            "second hand", "down payment", "downpayment", "petrol", "diesel", "ev", "cng",
        ]
        if any(k in m for k in purchase_keywords):
            conf = 0.92 if any(k in m for k in ["chahiye", "buy", "lena", "lakh", "suv", "sedan", "hatchback"]) else 0.78
            return IntentClassificationResult(
                intent="purchase_inquiry",
                confidence=conf,
                is_angry_or_escalation_requested=is_angry,
                reasoning="Vehicle purchase/recommendation keywords detected",
            )

        if m in {"hi", "hello", "hey", "namaste", "hii", "helo"}:
            return IntentClassificationResult(
                intent="spam_irrelevant",
                confidence=0.72,
                is_angry_or_escalation_requested=False,
                reasoning="Greeting without automotive intent",
            )

        # Follow-up replies referring to earlier turns (e.g., "Yes, Saturday works", "Uska kya?", "Pre-owned chalegi")
        if prior_text and any(k in m for k in ["saturday", "sunday", "tomorrow", "yes", "haan", "ha ", "ok", "book it", "uska", "isme"]):
            if "test drive" in prior_text:
                return IntentClassificationResult(
                    intent="test_drive",
                    confidence=0.86,
                    is_angry_or_escalation_requested=is_angry,
                    reasoning="Follow-up to earlier test drive turn",
                )
            if any(k in prior_text for k in ["suv", "sedan", "hatchback", "budget", "lakh", "car", "gaadi"]):
                return IntentClassificationResult(
                    intent="purchase_inquiry",
                    confidence=0.84,
                    is_angry_or_escalation_requested=is_angry,
                    reasoning="Follow-up to earlier vehicle inquiry",
                )

        return IntentClassificationResult(
            intent="purchase_inquiry",
            confidence=0.55,
            is_angry_or_escalation_requested=is_angry,
            reasoning="Ambiguous message, low confidence",
        )

    def _heuristic_extract(self, message: str) -> LeadInfo:
        m = message.lower()

        # Extract down payment first so it doesn't collide with budget
        down_payment: Optional[float] = None
        dp_match = re.search(r"(?:down\s*payment|dp)\s*(?:of|is|hai|:)?\s*(\d+(?:\.\d+)?)\s*(lakh|lac|lacs|l|k|hazaar)?", m)
        if not dp_match:
            dp_match = re.search(r"(\d+(?:\.\d+)?)\s*(lakh|lac|lacs|l|k|hazaar)?\s*(?:ka|ki)?\s*down\s*payment", m)
        if dp_match:
            val = float(dp_match.group(1))
            unit = (dp_match.group(2) or "").lower()
            if unit in ("lakh", "lac", "lacs", "l"):
                down_payment = val * 100_000
            elif unit in ("k", "hazaar"):
                down_payment = val * 1_000
            elif val < 100:
                down_payment = val * 100_000
            else:
                down_payment = val

        # Extract budget
        budget: Optional[float] = None
        cleaned_for_budget = m
        if dp_match:
            cleaned_for_budget = m.replace(dp_match.group(0), " ")

        b_match = re.search(r"(\d+(?:\.\d+)?)\s*(crore|cr|lakh|lac|lacs|l)\b", cleaned_for_budget)
        if b_match:
            val = float(b_match.group(1))
            unit = b_match.group(2)
            budget = val * (10_000_000 if unit in ("crore", "cr") else 100_000)
        else:
            num_match = re.search(r"(?:budget|under|andar|tak|around)\s*(?:rs\.?|inr|₹)?\s*(\d{5,8})", cleaned_for_budget)
            if num_match:
                budget = float(num_match.group(1))

        vehicle_type: Optional[str] = None
        if re.search(r"\bsuv\b|nexon|creta|brezza|venue|sonet|seltos|punch|xuv|scorpio|fronx", m):
            vehicle_type = "SUV"
        elif re.search(r"\bsedan\b|city|verna|dzire|amaze|virtus", m):
            vehicle_type = "Sedan"
        elif re.search(r"\bhatchback\b|\bhatch\b|swift|i20|altroz|baleno|tiago", m):
            vehicle_type = "Hatchback"
        elif re.search(r"\bmpv\b|ertiga|carens|innova", m):
            vehicle_type = "MPV"

        transmission: Optional[str] = None
        if any(k in m for k in ["automatic", "auto", "amt", "cvt", "dct", "ivt", "ags"]):
            transmission = "automatic"
        elif "manual" in m:
            transmission = "manual"

        fuel_type: Optional[str] = None
        if "petrol" in m:
            fuel_type = "petrol"
        elif "diesel" in m:
            fuel_type = "diesel"
        elif any(k in m for k in ["electric", " ev ", "ev chahiye", "tiago ev", "nexon ev"]):
            fuel_type = "ev"
        elif "cng" in m:
            fuel_type = "cng"

        condition: Optional[str] = None
        if any(k in m for k in ["pre-owned", "preowned", "used", "second hand", "purani", "2nd hand"]):
            condition = "pre-owned"
        elif any(k in m for k in ["new", "nayi", "brand new"]):
            condition = "new"

        purchase_timeline: Optional[str] = None
        if any(k in m for k in ["this week", "is hafte", "immediately", "abhi", "urgent", "jaldi", "today"]):
            purchase_timeline = "immediate"
        elif any(k in m for k in ["this month", "is mahine", "next week"]):
            purchase_timeline = "within_1_month"
        elif any(k in m for k in ["next month", "agla mahina", "2 months", "3 months"]):
            purchase_timeline = "1_to_3_months"
        elif any(k in m for k in ["bas dekh", "just looking", "plan nahi", "later"]):
            purchase_timeline = "just_browsing"

        name_match = re.search(r"(?:my name is|mera naam|i am|this is)\s+([a-zA-Z]{2,20})", m)
        customer_name = name_match.group(1).capitalize() if name_match else None

        if any(k in m for k in ["bas dekh", "just looking", "plan nahi"]):
            intent_level = "low"
        elif budget is not None and (vehicle_type is not None or down_payment is not None or "test drive" in m):
            intent_level = "high"
        elif budget is not None or vehicle_type is not None:
            intent_level = "medium"
        else:
            intent_level = "unknown"

        missing = []
        if budget is None:
            missing.append("budget")
        if vehicle_type is None:
            missing.append("vehicle_type")
        if condition is None:
            missing.append("condition")

        return LeadInfo(
            customer_name=customer_name,
            budget=budget,
            vehicle_type=vehicle_type,
            transmission=transmission,
            fuel_type=fuel_type,
            condition=condition,
            down_payment=down_payment,
            purchase_timeline=purchase_timeline,
            intent=intent_level,
            missing_fields=missing,
        )

    def _deterministic_draft(
        self,
        user_message: str,
        lead_data: dict[str, Any],
        inventory_results: list[dict[str, Any]],
        emi_info: Optional[dict[str, Any]],
        test_drive_slots: list[dict[str, Any]],
        intent: str,
        history: Optional[list[dict[str, str]]] = None,
    ) -> str:
        hist_text = " ".join(h.get("content", "").lower() for h in (history or [])[-4:])
        is_hinglish = any(
            w in (user_message.lower() + " " + hist_text)
            for w in ["bhai", "chahiye", "kitni", "kitne", "kya", "hai", "hoon", "kar", "gaadi", "tak", "andar", "dikhao", "nayi"]
        )

        if intent == "spam_irrelevant":
            return (
                "Namaste! Main AutoPilot AI hoon. Main aapko car kharidne, EMI calculate karne ya test drive book karne mein madad kar sakta hoon. Aap kis type ki car dekh rahe hain?"
                if is_hinglish
                else "Hello! I'm AutoPilot AI from the dealership. I can help you explore vehicles, calculate EMIs, or book a test drive. What kind of car are you looking for?"
            )

        parts: list[str] = []

        if inventory_results:
            top = inventory_results[:3]
            car_list = ", ".join(
                f"{c['make']} {c['model']} {c['variant']} (₹{c['price']:,.0f}, {c['condition']})"
                for c in top
            )
            if is_hinglish:
                parts.append(f"Aapke criteria ke hisaab se humare paas yeh options available hain: {car_list}.")
            else:
                parts.append(f"Based on your preferences, we have these vehicles in stock: {car_list}.")
        elif lead_data.get("budget") is not None and intent in ("purchase_inquiry", "price_inquiry"):
            if is_hinglish:
                parts.append("Is exact filter mein abhi koi car stock mein nahi mili. Kya aap budget ya fuel/transmission preference thoda adjust karna chahenge?")
            else:
                parts.append("We don't have an exact match in stock for that filter right now. Would you like to adjust your budget or preferences?")

        if emi_info:
            if is_hinglish:
                parts.append(
                    f"₹{emi_info['principal']:,.0f} loan par ({emi_info['annual_rate']}% p.a., {emi_info['months']} months), estimated EMI ₹{emi_info['emi']:,.0f}/month aayegi."
                )
            else:
                parts.append(
                    f"For a loan of ₹{emi_info['principal']:,.0f} at {emi_info['annual_rate']}% p.a. over {emi_info['months']} months, the estimated EMI is ₹{emi_info['emi']:,.0f}/month."
                )

        if intent == "test_drive" and test_drive_slots:
            slot_str = ", ".join(f"{s['date']} at {s['time_slot']}" for s in test_drive_slots[:2])
            parts.append(
                f"Test drive ke liye yeh slots available hain: {slot_str}. Kaunsa slot confirm karein?"
                if is_hinglish
                else f"We have these test drive slots available: {slot_str}. Which slot would you like me to request for you?"
            )

        # Ask follow-up for missing critical fields
        follow_ups = []
        if lead_data.get("budget") is None:
            follow_ups.append("aapka approximate budget kya hai" if is_hinglish else "what is your approximate budget")
        if lead_data.get("vehicle_type") is None:
            follow_ups.append("kaunsi body type (SUV, Sedan, Hatchback) pasand hai" if is_hinglish else "which body type (SUV, Sedan, Hatchback) you prefer")
        if lead_data.get("condition") is None and inventory_results:
            follow_ups.append("new car chahiye ya pre-owned bhi chalegi" if is_hinglish else "whether you prefer a new or pre-owned vehicle")

        if follow_ups:
            q = " aur ".join(follow_ups[:2]) if is_hinglish else " and ".join(follow_ups[:2])
            parts.append(f"Batayein {q}?" if is_hinglish else f"Could you share {q}?")
        elif inventory_results and intent != "test_drive":
            parts.append(
                "Kya aap inmein se kisi car ki test drive book karna chahenge?"
                if is_hinglish
                else "Would you like to schedule a test drive for any of these vehicles?"
            )

        return " ".join(parts) if parts else (
            "Bilkul! Aap apna budget aur pasandida car type batayein, main best options dikhata hoon."
            if is_hinglish
            else "Sure! Please share your budget and preferred vehicle type so I can find the best matches."
        )
