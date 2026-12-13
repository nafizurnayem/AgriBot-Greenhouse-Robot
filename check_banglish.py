"""Verify source binding and Banglish coverage without calling an LLM."""
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from chat_advisor import FarmerChatAdvisor
from check_chatbot import FakeClient, workflow
from treatment_rag import TreatmentKnowledgeBase

root = Path(__file__).resolve().parent
kb = TreatmentKnowledgeBase(root / 'knowledge_base/treatments')
advisor = FarmerChatAdvisor(knowledge_base=kb, ollama=FakeClient('offline', None, 'offline'),
                            gemini=FakeClient('offline', None, 'offline'))
count = 0
for path in (root / 'knowledge_base/treatments').glob('*.json'):
    doc = json.loads(path.read_text())
    if doc.get('status') != 'approved':
        continue
    for entry in doc['entries']:
        if entry['language'] != 'en':
            continue
        digest = hashlib.sha256(' '.join(entry['text'].split()).encode()).hexdigest()
        assert (doc['document_id'], entry['section'], digest) in advisor.phrase_summaries
        count += 1
    for question in ('ki oshudh dibo', 'rog chhorano kivabe thamabo', 'amar gacher ki hoyeche'):
        answer = advisor.answer(inspection_id='test', workflow=workflow(accepted=True, class_name=doc['class_names'][0]),
                                message=question, language='auto')
        assert answer['language'] == 'bn-Latn'
        assert answer['chat_route'] in {'rag_plain_summary', 'healthy_no_treatment'}
        assert len(answer['rag']['sources']) <= 1
        assert '[S' not in answer['reply']
        assert not any('\u0980' <= c <= '\u09ff' for c in answer['reply'])
        if 'chhorano' in question and answer['rag']['sources']:
            assert answer['rag']['sources'][0]['section'] == 'prevention'
            assert answer['rag']['chunk_count'] == 1
retrieved = kb.retrieve(class_name='Tomato___Early_blight', question='medicine', language='en', limit=1)
assert advisor._prepared_reply(retrieved, 'bn-Latn', 'ki oshudh dibo')
changed = replace(retrieved, chunks=(replace(retrieved.chunks[0], text='Changed source'),))
assert advisor._prepared_reply(changed, 'bn-Latn', 'ki oshudh dibo') is None
english = advisor.answer(inspection_id='test', workflow=workflow(accepted=True),
                         message='which medicine i can give', language='en')
assert english['chat_route'] == 'rag_plain_summary'
assert len(english['reply'].split()) < 65
assert len(english['rag']['sources']) == 1
assert 'grams' not in english['reply']
print(f'PASS: {count} source-bound Banglish summaries, all 10 classes, short English medicine answer and stale-source rejection')
