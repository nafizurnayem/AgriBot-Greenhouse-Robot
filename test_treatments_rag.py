#!/usr/bin/env python3
"""Validation and interactive test script for the Treatment RAG Knowledge Base."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Add raspberry_pi_5 to python path
PACKAGE_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE_ROOT))

from treatment_rag import TreatmentKnowledgeBase

CLASSES_LIST = [
    "Pepper,_bell___Bacterial_spot",
    "Pepper,_bell___healthy",
    "Strawberry___Leaf_scorch",
    "Strawberry___healthy",
    "Tomato___Bacterial_spot",
    "Tomato___Early_blight",
    "Tomato___Late_blight",
    "Tomato___Leaf_Mold",
    "Tomato___Tomato_Yellow_Leaf_Curl_Virus",
    "Tomato___healthy",
]


def run_full_validation(kb: TreatmentKnowledgeBase) -> bool:
    status = kb.status()
    print("=" * 78)
    print("           TREATMENT RAG KNOWLEDGE BASE - VALIDATION REPORT")
    print("=" * 78)
    print(f"Knowledge Directory : {status['root']}")
    print(f"Approved Documents  : {status['approved_documents']}/10")
    print(f"Total Indexed Chunks: {status['indexed_chunks']}")
    print(f"Index Errors        : {len(status['index_errors'])}")
    print(f"Knowledge Status    : {'READY (Operational)' if status['ready'] else 'NOT READY'}")
    print("-" * 78)

    if status["index_errors"]:
        print("[!] Index Errors:")
        for err in status["index_errors"]:
            print(f"    - {err}")
        return False

    all_passed = True
    for idx, class_name in enumerate(CLASSES_LIST, start=1):
        # Test English retrieval
        res_en = kb.retrieve(
            class_name=class_name,
            question="What are the symptoms, treatment, and prevention?",
            language="en",
            limit=4,
        )
        # Test Bangla retrieval
        res_bn = kb.retrieve(
            class_name=class_name,
            question="রোগের লক্ষণ, প্রতিরোধ ও চিকিৎসা কী?",
            language="bn",
            limit=4,
        )

        ok_en = res_en.ready and len(res_en.chunks) > 0
        ok_bn = res_bn.ready and len(res_bn.chunks) > 0

        status_tag = "[PASS]" if (ok_en and ok_bn) else "[FAIL]"
        if not (ok_en and ok_bn):
            all_passed = False

        first_chunk = res_en.chunks[0] if res_en.chunks else (res_bn.chunks[0] if res_bn.chunks else None)
        source_title = first_chunk.source_title if first_chunk else "N/A"
        doc_id = first_chunk.document_id if first_chunk else "N/A"

        print(f"{idx:2d}. {class_name:<38} {status_tag}")
        print(f"    ID: {doc_id}")
        print(f"    Source: {source_title}")
        print(f"    EN Chunks: {len(res_en.chunks)} | BN Chunks: {len(res_bn.chunks)}")

    print("=" * 78)
    if all_passed:
        print("✔ ALL 10 CLASSES PASSED VALIDATION WITH ZERO ERRORS.")
    else:
        print("✘ VALIDATION FAILED FOR ONE OR MORE CLASSES.")
    print("=" * 78)
    return all_passed


def query_single(
    kb: TreatmentKnowledgeBase,
    class_name: str,
    question: str,
    language: str,
    limit: int = 4,
) -> None:
    print("-" * 78)
    print(f"Class    : {class_name}")
    print(f"Language : {language}")
    print(f"Question : {question}")
    print("-" * 78)

    result = kb.retrieve(
        class_name=class_name,
        question=question,
        language=language,
        limit=limit,
    )

    if not result.ready:
        print("[!] No approved treatment source found for this class and language.")
        return

    print(f"Retrieved {len(result.chunks)} chunk(s):")
    for idx, chunk in enumerate(result.chunks, start=1):
        print(f"\n[S{idx}] Section: {chunk.section.upper()} (score: {chunk.score:.2f})")
        print(f"Source : {chunk.source_title} ({chunk.publisher})")
        print(f"Text   : {chunk.text}")
    print("\nFormatted Context for LLM:\n")
    print(result.context())
    print("-" * 78)


def main() -> None:
    parser = argparse.ArgumentParser(description="Test Treatment RAG knowledge base")
    parser.add_argument("--class-name", "-c", choices=CLASSES_LIST, help="Specific disease class to query")
    parser.add_argument("--query", "-q", help="Test question")
    parser.add_argument("--lang", "-l", choices=["en", "bn"], default="en", help="Language (en or bn)")
    parser.add_argument("--limit", type=int, default=4, help="Max chunks to retrieve")
    args = parser.parse_args()

    kb = TreatmentKnowledgeBase()

    if args.class_name and args.query:
        query_single(kb, args.class_name, args.query, args.lang, args.limit)
    else:
        success = run_full_validation(kb)
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
