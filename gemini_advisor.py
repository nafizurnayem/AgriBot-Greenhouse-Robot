from __future__ import annotations

import json
from typing import Any

from llm_clients import GeminiTextClient, LLMUnavailableError
from treatment_advisor import COMMON_WARNING, TreatmentAdvice, expert_review_advice


class GeminiAdvisor:
    """Optional low-confidence uncertainty draft using the Gemini REST API.

    The draft is never treated as a diagnosis or an actuator command. No image pixels
    are transmitted; only the uncertain class scores and available sensor metadata are sent.
    """

    def __init__(self) -> None:
        self.client = GeminiTextClient()
        self.model = self.client.model

    @property
    def enabled(self) -> bool:
        return self.client.enabled

    def suggest(self, context: dict[str, Any]) -> TreatmentAdvice:
        if not self.enabled:
            return expert_review_advice("Gemini is not configured; GEMINI_API_KEY is absent.")

        prompt = (
            "You are assisting a greenhouse research prototype. The local leaf classifier is below its "
            "acceptance threshold, so do not assert a diagnosis and do not suggest disease-specific treatment. "
            "Provide recapture steps and questions for a qualified crop expert. Do not give organic, biological, or "
            "chemical treatment, mixing rates, doses, or autonomous control instructions. Return only JSON with "
            "string fields summary and warning and arrays of strings recapture, questions, and monitoring. Context: "
            + json.dumps(context, ensure_ascii=True)
        )
        try:
            generated = self.client.generate(
                prompt,
                [{"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
                response_mime_type="application/json",
            )
            parsed = json.loads(generated.text)
            return TreatmentAdvice(
                source=f"gemini_draft:{self.model}",
                title=str(parsed.get("summary", "AI-generated uncertainty review draft")),
                organic=tuple(str(item) for item in parsed.get("recapture", [])[:4])
                or ("Retake a sharp close image of one leaf in even light.",),
                chemical=("No treatment should be selected from an unaccepted prediction.",),
                monitoring=(
                    *tuple(str(item) for item in parsed.get("questions", [])[:3]),
                    *tuple(str(item) for item in parsed.get("monitoring", [])[:3]),
                ),
                warning=str(parsed.get("warning", COMMON_WARNING)) + " " + COMMON_WARNING,
            )
        except (LLMUnavailableError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            return expert_review_advice(f"Gemini advisory request failed: {type(exc).__name__}.")
