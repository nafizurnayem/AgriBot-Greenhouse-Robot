# Treatment RAG knowledge base

The chatbot retrieves treatment text only from JSON files in `treatments/` that have `status` set to `approved` and complete source and reviewer metadata. Drafts, templates, malformed documents, and the wrong disease class or language are not returned.

## Add information later

1. Copy `treatments/example_template.json` to a descriptive filename.
2. Keep the PlantVillage project class name exactly as written in `classes.txt`.
3. Add short source-grounded entries in English (`en`) and/or Bangla (`bn`).
4. Record the publication title, URL or reference, reviewer name, and review date.
5. Keep `status` as `draft` while editing.
6. After a qualified crop expert checks the content, change `status` to `approved`.
7. Run `python check_rag.py`, then restart `greenhouse-upload.service`.

No approved document means no treatment answer. The assistant must not fill the gap from model memory.

Allowed sections are `overview`, `causes`, `immediate_actions`, `prevention`, `organic_options`, `chemical_safety`, and `monitoring`.

The current retrieval layer is a transparent class-filtered lexical index rather than a vector database. This is intentional for the Raspberry Pi prototype: the ten disease classes already provide a strong metadata filter, the index is inspectable, and no embedding model or external service is required. A vector index should be introduced only after the treatment corpus becomes large enough to justify it and retrieval quality is measured.

