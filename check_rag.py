from __future__ import annotations

import json
import tempfile
from pathlib import Path

from treatment_rag import TreatmentKnowledgeBase


def write_document(root: Path, name: str, *, status: str, class_name: str, language: str) -> None:
    document = {
        "schema_version": 1,
        "document_id": name,
        "status": status,
        "class_names": [class_name],
        "source": {
            "title": f"Verified source {name}",
            "url": "https://example.invalid/source",
            "publisher": "Test publisher",
        },
        "review": {"reviewed_by": "Test crop expert", "reviewed_at": "2026-10-05"},
        "entries": [
            {
                "language": language,
                "section": "prevention",
                "text": "Use the retained reviewed prevention passage for this test disease only.",
            }
        ],
    }
    (root / f"{name}.json").write_text(json.dumps(document), encoding="utf-8")


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        write_document(
            root,
            "approved-early-blight",
            status="approved",
            class_name="Tomato___Early_blight",
            language="en",
        )
        write_document(
            root,
            "draft-early-blight",
            status="draft",
            class_name="Tomato___Early_blight",
            language="en",
        )
        write_document(
            root,
            "approved-late-blight",
            status="approved",
            class_name="Tomato___Late_blight",
            language="en",
        )

        knowledge = TreatmentKnowledgeBase(root)
        status = knowledge.status()
        assert status["approved_documents"] == 2
        assert status["indexed_chunks"] == 2
        assert not status["index_errors"]

        result = knowledge.retrieve(
            class_name="Tomato___Early_blight",
            question="How do I prevent spread?",
            language="en",
        )
        assert result.ready
        assert len(result.chunks) == 1
        assert result.chunks[0].document_id == "approved-early-blight"
        assert result.as_dict()["sources"][0]["citation"] == "S1"
        assert "[S1]" in result.context()

        missing_language = knowledge.retrieve(
            class_name="Tomato___Early_blight",
            question="এখন কী করব?",
            language="bn",
        )
        assert not missing_language.ready

        missing_class = knowledge.retrieve(
            class_name="Strawberry___Leaf_scorch",
            question="What should I do?",
            language="en",
        )
        assert not missing_class.ready

    print("PASS: approved-only class/language retrieval, citations, and no-source refusal")


if __name__ == "__main__":
    main()
