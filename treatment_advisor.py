from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TreatmentAdvice:
    source: str
    title: str
    organic: tuple[str, ...]
    chemical: tuple[str, ...]
    monitoring: tuple[str, ...]
    warning: str
    requires_expert_review: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "title": self.title,
            "organic": list(self.organic),
            "chemical": list(self.chemical),
            "monitoring": list(self.monitoring),
            "warning": self.warning,
            "requires_expert_review": self.requires_expert_review,
        }


COMMON_WARNING = (
    "Research guidance only. Confirm the diagnosis with a qualified crop expert and follow local "
    "registration, label, pre-harvest interval, protective-equipment, and resistance-management rules. "
    "The software never authorises or activates pesticide application."
)


def rag_required_advice() -> TreatmentAdvice:
    return TreatmentAdvice(
        source="rag_required",
        title="Treatment is not embedded in the classifier result",
        organic=(
            "Open Farmer Chat to retrieve information from the approved treatment knowledge base.",
        ),
        chemical=(
            "No chemical recommendation is available without an approved source and expert confirmation.",
        ),
        monitoring=(
            "Record the plant and symptoms while the treatment source is reviewed.",
        ),
        warning=COMMON_WARNING,
    )


def healthy_monitor_advice() -> TreatmentAdvice:
    return TreatmentAdvice(
        source="healthy_guardrail",
        title="No disease treatment suggested",
        organic=("Continue routine observation and greenhouse hygiene.",),
        chemical=("No chemical treatment is suggested from a healthy model classification.",),
        monitoring=("Capture another image if symptoms appear or worsen.",),
        warning=COMMON_WARNING,
    )


def expert_review_advice(reason: str) -> TreatmentAdvice:
    return TreatmentAdvice(
        source="expert_review",
        title="Do not select treatment from this uncertain result",
        organic=("Retake a sharp close-up image of one leaf in even light.",),
        chemical=("No chemical treatment should be selected until a qualified expert confirms the diagnosis.",),
        monitoring=("Record the plant, location, symptoms, and available environmental readings for expert review.",),
        warning=f"{reason} {COMMON_WARNING}",
    )


def local_advice(class_name: str) -> TreatmentAdvice:
    """Backward-compatible safe alias; treatment now comes only from the RAG layer."""
    return healthy_monitor_advice() if class_name.endswith("___healthy") else rag_required_advice()

