from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any


PACKAGE_ROOT = Path(__file__).resolve().parent
DEFAULT_KNOWLEDGE_ROOT = PACKAGE_ROOT / "knowledge_base" / "treatments"
SUPPORTED_LANGUAGES = {"bn", "en"}
SUPPORTED_SECTIONS = {
    "overview",
    "causes",
    "immediate_actions",
    "prevention",
    "organic_options",
    "chemical_safety",
    "monitoring",
}


def _tokens(value: str) -> set[str]:
    normalised = unicodedata.normalize("NFKC", value).casefold()
    return {token for token in re.findall(r"[\w\u0980-\u09ff]+", normalised) if len(token) > 1}


@dataclass(frozen=True)
class KnowledgeChunk:
    document_id: str
    class_name: str
    language: str
    section: str
    text: str
    source_title: str
    source_url: str
    publisher: str
    reviewed_by: str
    reviewed_at: str
    score: float

    def source_dict(self, citation: str) -> dict[str, Any]:
        return {
            "citation": citation,
            "document_id": self.document_id,
            "section": self.section,
            "title": self.source_title,
            "url": self.source_url,
            "publisher": self.publisher,
            "reviewed_by": self.reviewed_by,
            "reviewed_at": self.reviewed_at,
        }


@dataclass(frozen=True)
class RetrievalResult:
    class_name: str
    language: str
    chunks: tuple[KnowledgeChunk, ...]
    index_errors: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return bool(self.chunks)

    def context(self) -> str:
        blocks = []
        for index, chunk in enumerate(self.chunks, start=1):
            blocks.append(
                f"[S{index}] section={chunk.section}; source={chunk.source_title}; "
                f"reviewed_by={chunk.reviewed_by}; text={chunk.text}"
            )
        return "\n".join(blocks)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": "ready" if self.ready else "no_approved_source",
            "class_name": self.class_name,
            "language": self.language,
            "chunk_count": len(self.chunks),
            "sources": [
                chunk.source_dict(f"S{index}")
                for index, chunk in enumerate(self.chunks, start=1)
            ],
            "index_errors": list(self.index_errors),
        }


class TreatmentKnowledgeBase:
    """Small, dependency-free retrieval layer for expert-reviewed treatment notes.

    Only documents with status=approved and non-empty reviewer/source metadata are indexed.
    This prevents draft or placeholder files from becoming farmer-facing treatment evidence.
    """

    def __init__(self, root: Path | str | None = None) -> None:
        configured = os.environ.get("TREATMENT_KB_DIR", "").strip()
        self.root = Path(root or configured or DEFAULT_KNOWLEDGE_ROOT).resolve()
        self._chunks: tuple[KnowledgeChunk, ...] = ()
        self._errors: tuple[str, ...] = ()
        self._approved_documents = 0
        self.reload()

    def reload(self) -> None:
        chunks: list[KnowledgeChunk] = []
        errors: list[str] = []
        approved_documents = 0
        if not self.root.is_dir():
            self._chunks = ()
            self._errors = (f"knowledge directory not found: {self.root}",)
            self._approved_documents = 0
            return

        for path in sorted(self.root.rglob("*.json")):
            if path.name.startswith("_"):
                continue
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
                if str(document.get("status", "")).strip().lower() != "approved":
                    continue
                document_chunks = self._validate_document(document, path)
                chunks.extend(document_chunks)
                approved_documents += 1
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                errors.append(f"{path.name}: {exc}")

        self._chunks = tuple(chunks)
        self._errors = tuple(errors)
        self._approved_documents = approved_documents

    @staticmethod
    def _validate_document(document: dict[str, Any], path: Path) -> list[KnowledgeChunk]:
        document_id = str(document.get("document_id", "")).strip()
        class_names = document.get("class_names")
        source = document.get("source") or {}
        review = document.get("review") or {}
        entries = document.get("entries")
        if not document_id:
            raise ValueError("approved document_id is required")
        if not isinstance(class_names, list) or not class_names:
            raise ValueError("approved class_names must be a non-empty list")
        if not str(source.get("title", "")).strip():
            raise ValueError("approved source.title is required")
        if not str(review.get("reviewed_by", "")).strip() or not str(review.get("reviewed_at", "")).strip():
            raise ValueError("approved review metadata is required")
        if not isinstance(entries, list) or not entries:
            raise ValueError("approved entries must be a non-empty list")

        output: list[KnowledgeChunk] = []
        for entry_index, entry in enumerate(entries, start=1):
            language = str(entry.get("language", "")).strip().lower()
            section = str(entry.get("section", "")).strip().lower()
            text = " ".join(str(entry.get("text", "")).split()).strip()
            if language not in SUPPORTED_LANGUAGES:
                raise ValueError(f"entry {entry_index} has unsupported language")
            if section not in SUPPORTED_SECTIONS:
                raise ValueError(f"entry {entry_index} has unsupported section")
            if len(text) < 12:
                raise ValueError(f"entry {entry_index} text is too short")
            for class_name in class_names:
                class_name = str(class_name).strip()
                if not class_name:
                    raise ValueError("class_names contains an empty value")
                output.append(
                    KnowledgeChunk(
                        document_id=document_id,
                        class_name=class_name,
                        language=language,
                        section=section,
                        text=text,
                        source_title=str(source.get("title", "")).strip(),
                        source_url=str(source.get("url", "")).strip(),
                        publisher=str(source.get("publisher", "")).strip(),
                        reviewed_by=str(review.get("reviewed_by", "")).strip(),
                        reviewed_at=str(review.get("reviewed_at", "")).strip(),
                        score=0.0,
                    )
                )
        if not output:
            raise ValueError(f"{path.name} produced no chunks")
        return output

    def status(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "approved_documents": self._approved_documents,
            "indexed_chunks": len(self._chunks),
            "index_errors": list(self._errors),
            "ready": bool(self._chunks),
        }

    def retrieve(
        self,
        *,
        class_name: str,
        question: str,
        language: str,
        limit: int = 4,
    ) -> RetrievalResult:
        language = language if language in SUPPORTED_LANGUAGES else "en"
        query_tokens = _tokens(question)
        section_hints = self._section_hints(question)
        candidates: list[KnowledgeChunk] = []
        for chunk in self._chunks:
            if chunk.class_name != class_name or chunk.language != language:
                continue
            text_tokens = _tokens(f"{chunk.section} {chunk.text} {chunk.source_title}")
            overlap = len(query_tokens & text_tokens) / max(1, len(query_tokens))
            section_bonus = 0.45 if chunk.section in section_hints else 0.0
            score = 1.0 + overlap + section_bonus
            candidates.append(
                KnowledgeChunk(**{**chunk.__dict__, "score": score})
            )
        candidates.sort(key=lambda item: (-item.score, item.document_id, item.section, item.text))
        return RetrievalResult(
            class_name=class_name,
            language=language,
            chunks=tuple(candidates[: max(1, min(int(limit), 8))]),
            index_errors=self._errors,
        )

    @staticmethod
    def _section_hints(question: str) -> set[str]:
        value = unicodedata.normalize("NFKC", question).casefold()
        hints: set[str] = set()
        if any(token in value for token in ("spread", "prevent", "ছড়", "রোধ", "বিস্তার", "chhor", "charano", "thamabo", "rodh")):
            return {"prevention"}
        if any(token in value for token in ("cause", "why", "কারণ", "কেন", "keno", "hoyeche", "hoise")):
            hints.update({"overview", "causes"})
        if any(token in value for token in ("treat", "what should", "করব", "প্রতিকার", "চিকিৎসা")):
            hints.update({"immediate_actions", "organic_options", "chemical_safety"})
        if any(token in value for token in ("medicine", "chemical", "spray", "oshudh", "osudh", "oushodh", "ওষুধ", "ঔষধ")):
            return {"chemical_safety"}
        if any(token in value for token in ("korbo", "korte", "ekhon", "bujhiye")):
            hints.add("immediate_actions")
        if any(token in value for token in ("monitor", "observe", "দেখ", "পর্যবেক্ষণ")):
            hints.add("monitoring")
        return hints or {"immediate_actions", "prevention", "monitoring"}
