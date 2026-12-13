from __future__ import annotations

import os
import re
import json
import hashlib
from pathlib import Path
from typing import Any

from llm_clients import GeminiTextClient, LLMUnavailableError, OllamaChatClient
from treatment_rag import RetrievalResult, TreatmentKnowledgeBase


LANGUAGES = {"bn": "বাংলা", "en": "English", "bn-Latn": "Banglish (Bangla written with English letters)"}
MAX_MESSAGE_CHARS = 700


def detect_language(message: str) -> str:
    if re.search(r"[\u0980-\u09ff]", message):
        return "bn"
    if re.search(r"\b(?:ami|amar|amake|apni|apnar|tumi|tomar|kemon|achen|acho|achi|bhalo|valo|dhonnobad|dhanyabad|korbo|korben|korte|hobe|hoise|hoyese|hoyeche|oshudh|osudh|oushodh|dibo|debo|bolen|bolo|bujhiye|bujhai|bujhlam|gacher|patay|rog|roge|chhorano|charano|thamabo)\b", message, re.I):
        return "bn-Latn"
    return "en"


def language_instruction(language: str) -> str:
    if language == "bn-Latn":
        return ("Reply in natural Banglish: Bangla sentences written ONLY with English letters. "
                "Use Bangla grammar, not English or Hindi sentences. Examples of tone: "
                "'Bujhlam. Ami sohoj kore bolchi.' and 'Ar kichu jante chan?' "
                "Keep plant and product names unchanged. ")
    return "Write easy everyday Bangla. " if language == "bn" else "Write easy everyday English. "


class FarmerChatAdvisor:
    """Source-gated farmer chat with local/high-confidence and cloud/uncertain routing."""

    def __init__(
        self,
        *,
        ollama: OllamaChatClient | None = None,
        gemini: GeminiTextClient | None = None,
        knowledge_base: TreatmentKnowledgeBase | None = None,
        allow_generated_bangla: bool | None = None,
    ) -> None:
        self.ollama = ollama or OllamaChatClient()
        self.gemini = gemini or GeminiTextClient()
        self.knowledge_base = knowledge_base or TreatmentKnowledgeBase()
        try:
            summary_data = json.loads(Path(__file__).with_name("banglish_summaries.json").read_text())
            self.phrase_summaries = {
                (item["document_id"], item["section"], item["source_sha256"]): item
                for item in summary_data["entries"]
            }
        except (OSError, ValueError, KeyError, TypeError):
            self.phrase_summaries = {}
        self.treatment_threshold = float(
            os.environ.get("CHAT_TREATMENT_CONFIDENCE_THRESHOLD", "0.80")
        )
        self.allow_generated_bangla = (
            os.environ.get("CHAT_ENABLE_GENERATED_BANGLA", "0").strip() == "1"
            if allow_generated_bangla is None
            else allow_generated_bangla
        )

    def status(self) -> dict[str, Any]:
        return {
            "ollama_configured": self.ollama.enabled,
            "ollama_model": self.ollama.model,
            "gemini_configured": self.gemini.enabled,
            "gemini_model": self.gemini.model,
            "generated_bangla_enabled": self.allow_generated_bangla,
            "treatment_confidence_threshold": self.treatment_threshold,
            "treatment_rag": self.knowledge_base.status(),
        }

    def answer(
        self,
        *,
        inspection_id: str,
        workflow: dict[str, Any],
        message: str,
        language: str,
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        if language == "auto":
            language = detect_language(message)
        language = language if language in LANGUAGES else "bn"
        question = " ".join(str(message).split()).strip()
        if not question:
            raise ValueError("Write a question before sending.")
        if len(question) > MAX_MESSAGE_CHARS:
            raise ValueError(f"Keep the question within {MAX_MESSAGE_CHARS} characters.")

        friendly = self._smalltalk(question, language)
        if friendly:
            return self._conversation_result(inspection_id, friendly, language, "friendly_chat")

        prediction = workflow.get("prediction") or {}
        if not prediction:
            if not inspection_id:
                return self._general_chat(question, language, history or [])
            return self._no_prediction_reply(inspection_id, language)

        quality = prediction.get("quality") or {}
        confidence = float(prediction.get("confidence", 0.0))
        accepted = bool(
            prediction.get("accepted")
            and quality.get("accepted")
            and confidence >= self.treatment_threshold
        )
        class_name = str(prediction.get("class_name", ""))

        if accepted and class_name.endswith("___healthy"):
            return self._healthy_reply(inspection_id, language, confidence)

        if accepted:
            retrieval = self.knowledge_base.retrieve(
                class_name=class_name,
                question=question,
                language="en" if language == "bn-Latn" else language,
                limit=8,
            )
            # Every answer uses one document, so its single displayed reference
            # supports all passages rather than hiding other sources.
            if retrieval.ready:
                document_id = retrieval.chunks[0].document_id
                candidates = tuple(c for c in retrieval.chunks if c.document_id == document_id)
                hints = self.knowledge_base._section_hints(question)
                relevant = tuple(c for c in candidates if c.section in hints)
                retrieval = RetrievalResult(
                    class_name=retrieval.class_name, language=retrieval.language,
                    chunks=(relevant or candidates)[:2],
                    index_errors=retrieval.index_errors,
                )
            if not retrieval.ready:
                return self._result(
                    inspection_id=inspection_id,
                    reply=self._missing_source_reply(language),
                    backend="treatment_knowledge_base",
                    route="rag_no_approved_source",
                    language=language,
                    confidence=confidence,
                    accepted=True,
                    rag=retrieval.as_dict(),
                )

            messages = self._validated_history(history or [])
            messages.append({"role": "user", "content": question})
            prepared = self._prepared_reply(retrieval, language, question)
            if prepared:
                return self._result(
                    inspection_id=inspection_id, reply=prepared,
                    backend="local_source_summary", route="rag_plain_summary",
                    language=language, confidence=confidence, accepted=True, rag=retrieval.as_dict(),
                )
            if language == "bn" and not self.allow_generated_bangla:
                return self._result(
                    inspection_id=inspection_id,
                    reply=self._extractive_reply(retrieval, language),
                    backend="local_rag_extractive",
                    route="rag_extractive_bangla",
                    language=language,
                    confidence=confidence,
                    accepted=True,
                    rag=retrieval.as_dict(),
                )

            try:
                generated = self.ollama.generate(
                    self._rag_system_prompt(workflow, language, retrieval), messages
                )
                if language == "bn-Latn" and (re.search(r"[\u0900-\u09ff]", generated.text) or detect_language(generated.text) != "bn-Latn"):
                    raise LLMUnavailableError("The generated reply was not Banglish.")
                if not self._citations_are_valid(generated.text, len(retrieval.chunks)):
                    raise LLMUnavailableError("Ollama answer did not retain valid RAG citations.")
                return self._result(
                    inspection_id=inspection_id,
                    reply=generated.text,
                    backend=generated.backend,
                    route="local_rag_high_confidence",
                    language=language,
                    confidence=confidence,
                    accepted=True,
                    rag=retrieval.as_dict(),
                )
            except LLMUnavailableError:
                return self._result(
                    inspection_id=inspection_id,
                    reply=self._extractive_reply(retrieval, language),
                    backend="local_rag_extractive",
                    route="rag_extractive_fallback",
                    language=language,
                    confidence=confidence,
                    accepted=True,
                    rag=retrieval.as_dict(),
                )

        messages = self._validated_history(history or [])
        messages.append({"role": "user", "content": question})
        try:
            generated = self.gemini.generate(
                self._uncertain_system_prompt(workflow, language), messages
            )
            return self._result(
                inspection_id=inspection_id,
                reply=generated.text,
                backend=generated.backend,
                route="cloud_uncertain_review_no_treatment",
                language=language,
                confidence=confidence,
                accepted=False,
                rag=self._not_used_rag(class_name, language, "prediction_not_accepted"),
            )
        except LLMUnavailableError:
            return self._result(
                inspection_id=inspection_id,
                reply=self._uncertain_reply(language, confidence),
                backend="uncertainty_guardrail",
                route="uncertain_no_treatment",
                language=language,
                confidence=confidence,
                accepted=False,
                rag=self._not_used_rag(class_name, language, "prediction_not_accepted"),
            )

    @staticmethod
    def _smalltalk(question: str, language: str) -> str | None:
        # Match whole messages so "hi, what should I spray?" still uses the report gates.
        text = re.sub(r"[^\w\s\u0980-\u09ff]", " ", question.casefold())
        text = " ".join(text.split())
        groups = [
            (r"(?:hi+|hey+|hello+|hlo|hlw|helo|hiya|হাই|হ্যালো|হ্যালো|হেলো)(?: there| bot| friend)?|good (?:morning|evening|afternoon)|সুপ্রভাত|আসসালামু আলাইকুম|assalamu alaikum|salam", "Hi! I'm your greenhouse assistant. How's your day going? We can chat, or you can choose an inspection to talk about your plants.", "হ্যালো! আমি আপনার গ্রিনহাউস সহকারী। কেমন আছেন? আমার সঙ্গে কথা বলতে পারেন, অথবা গাছ নিয়ে জানতে একটি রিপোর্ট বেছে নিন।"),
            (r"(?:(?:hi|hey|hello|hlw) )?(?:how are you(?: doing)?|how r u|how are u|what s up|whats up|sup|কেমন আছো|কেমন আছেন|কেমন আছ|kemon acho|kemon achen)", "I'm here and ready to help! How are you doing today?", "আমি আছি আপনাকে সাহায্য করতে! আজ আপনি কেমন আছেন?"),
            (r"(?:i m |im |i am )?(?:fine|good|great|okay|ok|doing well)(?: thanks| thank you)?|ভালো আছি|ভাল আছি|bhalo achi", "Glad to hear it! What would you like to talk about?", "শুনে ভালো লাগল! কী নিয়ে কথা বলতে চান?"),
            (r"(?:thank you|thanks|thank u|thankyou|thx|tnx)(?: so much| a lot)?|ধন্যবাদ", "You're welcome! Anything else you'd like to ask?", "আপনাকেও ধন্যবাদ! আর কিছু জানতে চান?"),
            (r"bye|goodbye|see you|good night|বিদায়|বিদায়|শুভরাত্রি", "Bye! Come back anytime. Hope your plants have a good day too!", "আবার কথা হবে! ভালো থাকুন, গাছেরও যত্ন নিন।"),
            (r"who are you|what is your name|what s your name|তুমি কে|আপনি কে|তোমার নাম কি|আপনার নাম কী", "I'm your greenhouse assistant. I can chat, help you use this dashboard, and explain plant inspection reports using your knowledge base.", "আমি আপনার গ্রিনহাউস সহকারী। কথা বলতে, ড্যাশবোর্ড ব্যবহার করতে এবং জ্ঞানভান্ডারের সাহায্যে গাছের রিপোর্ট বুঝতে সাহায্য করি।"),
            (r"help|help me|what can you do|how do i use (?:this|the dashboard)|সাহায্য|সাহায্য করুন", "Say hi or ask me a question! For a plant check, open Upload image or Live camera, then select the saved inspection here. Try 'Explain this result' or 'How can I prevent spread?'. Choose General chat to talk about other things.", "কথা বলতে বা প্রশ্ন করতে পারেন! গাছ পরীক্ষা করতে Upload image বা Live camera খুলুন। তারপর এখানে রিপোর্ট বেছে নিন। লিখতে পারেন: 'ফলটি বুঝিয়ে বলুন'। অন্য কথা বলতে General chat বেছে নিন।"),
        ]
        banglish = [
            "Hi! Kemon achen? Bolun, ki niye kotha bolte chan?",
            "Ami achi apnake help korte! Apni kemon achen?",
            "Shune bhalo laglo! Ki niye kotha bolbo?",
            "Apnakeo dhonnobad! Ar kichu jante chan?",
            "Abar kotha hobe! Bhalo thakben.",
            "Ami apnar greenhouse assistant. Golpo korte pari, ar gacher report sohoj kore bujhiye dite pari.",
            "Amake proshno korun! Gacher jonno age ekta patar chhobi upload korun, tarpor report bachhun. Emni kotha bolte General chat rakhun.",
        ]
        aliases = {"ami bhalo achi": 2, "ami valo achi": 2, "valo achi": 2,
                   "dhonnobad": 3, "dhanyabad": 3, "tumi ke": 5, "apni ke": 5,
                   "tomar nam ki": 5, "apnar nam ki": 5, "ki korte paro": 6}
        if text in aliases:
            index = aliases[text]
            return banglish[index] if language == "bn-Latn" else groups[index][2 if language == "bn" else 1]
        for index, (pattern, english, bangla) in enumerate(groups):
            if re.fullmatch(pattern, text):
                if language == "bn-Latn":
                    return banglish[index]
                return bangla if language == "bn" else english
        return None

    def _prepared_reply(self, retrieval: RetrievalResult, language: str, question: str) -> str | None:
        summaries = []
        for chunk in retrieval.chunks:
            digest = hashlib.sha256(chunk.text.encode()).hexdigest()
            entry = self.phrase_summaries.get((chunk.document_id, chunk.section, digest))
            if language == "bn-Latn":
                if not entry:
                    return None
                summaries.append(entry["text"])
            elif (language == "en" and chunk.section == "chemical_safety" and entry
                  and re.search(r"\b(?:medicine|chemical|spray|pesticide|fungicide)\w*\b", question, re.I)):
                return entry.get("english_text")
        return "Bujhlam. " + "\n\n".join(summaries) if summaries else None

    @staticmethod
    def _conversation_result(inspection_id: str, text: str, language: str, route: str,
                             backend: str = "instant_reply") -> dict[str, Any]:
        result = FarmerChatAdvisor._result(
            inspection_id=inspection_id, reply=text, backend=backend, route=route,
            language=language, confidence=0.0, accepted=False,
            rag=FarmerChatAdvisor._not_used_rag("", language, "general_conversation"),
        )
        result["disclaimer"] = ""
        return result

    def _general_chat(self, question: str, language: str,
                      history: list[dict[str, str]]) -> dict[str, Any]:
        # Plant questions belong to the evidence-based inspection flow.
        plant_terms = r"\b(?:plant\w*|leaf|leaves|crop\w*|tomato\w*|pepper\w*|strawberr\w*|disease\w*|blight|mold|mould|fung\w*|pesticid\w*|spray\w*|treat\w*|dosage|dose|chemical\w*|fertiliz\w*|fertilis\w*|organic|symptom\w*|prevent\w*|soil|watering)\b|গাছ|পাতা|ফসল|রোগ|কীট|কিটনাশক|চিকিৎসা|সার|টমেটো|মরিচ|স্প্রে"
        plant_terms += r"|\b(?:gach\w*|pata|patay|patar|rog|roge|oshudh|osudh|oushodh|shar|chash|chikitsa)\b"
        if re.search(plant_terms, question, re.IGNORECASE):
            text = ("গাছের বিষয়ে সাহায্য করতে একটি ছবি আপলোড করুন বা উপরের তালিকা থেকে রিপোর্ট বেছে নিন। তারপর রিপোর্ট ও জ্ঞানভান্ডারের তথ্য অনুযায়ী উত্তর দিতে পারব।"
                    if language == "bn" else "I'd be happy to help with your plants. Upload a leaf photo or choose an inspection above, then ask your question so I can use its result and your knowledge base.")
            if language == "bn-Latn":
                text = "Obosshoi help korbo! Age ekta patar chhobi upload korun, ba upore ekta report bachhun. Tarpor apnar gacher bishoyta sohoj kore bolbo."
            return self._conversation_result("", text, language, "inspection_needed")
        if language == "bn" and not self.allow_generated_bangla:
            return self._conversation_result("", "আমি বাংলায় শুভেচ্ছা, পরিচয় ও ড্যাশবোর্ড ব্যবহারে সাহায্য করতে পারি। গাছ নিয়ে জানতে রিপোর্ট বেছে নিন। অন্য বিষয়ে খোলামেলা কথা বলতে English বেছে প্রশ্ন করুন।", language, "general_chat_fallback")
        messages = self._validated_history(history)
        messages.append({"role": "user", "content": question})
        try:
            generated = self.ollama.generate(
                "You are a friendly greenhouse dashboard assistant having general conversation. "
                + language_instruction(language) + "Keep replies warm and short: 2-3 sentences. "
                "Use conversation history for follow-ups. You can chat about everyday topics and explain the dashboard. "
                "You have no inspection, live sensor data, web access or ability to perform actions in this mode. "
                "Do not invent those facts. For ANY plant diagnosis, treatment, chemical, dose or disease prevention "
                "question, including indirect follow-ups, ask the user to select an inspection report. "
                "Never give agricultural treatment recommendations in general chat. "
                "The dashboard has Upload image, Live camera, and an inspection selector. Do not invent controls.",
                messages, max_tokens=96, timeout_seconds=45)
            return self._conversation_result("", generated.text, language, "general_chat", generated.backend)
        except LLMUnavailableError:
            if language == "bn-Latn":
                return self._conversation_result("", "Ektu shomossa hocche, boro uttor dite parchi na. Abar chhoto kore proshno korben? Ami greetings ar report-er help dite parbo.", language, "general_chat_fallback")
            return self._conversation_result("", "I'm having trouble with longer replies right now. You can still say hi, ask for help using the dashboard, or choose a report to ask about your plants.", language, "general_chat_fallback")

    @staticmethod
    def _validated_history(history: list[dict[str, str]]) -> list[dict[str, str]]:
        cleaned: list[dict[str, str]] = []
        for item in history[-6:]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role", "")).strip().lower()
            content = " ".join(str(item.get("content", "")).split()).strip()
            if role in {"user", "assistant"} and content:
                cleaned.append({"role": role, "content": content[:MAX_MESSAGE_CHARS]})
        return cleaned

    def _rag_system_prompt(
        self,
        workflow: dict[str, Any],
        language: str,
        retrieval: RetrievalResult,
    ) -> str:
        prediction = workflow.get("prediction") or {}
        language_rule = language_instruction(language)
        return (
            "You are a kind, practical greenhouse helper talking with a farmer. "
            + language_rule
            + " Use only the SOURCE BLOCKS below. Do not use model memory for treatment facts. "
            "Every treatment or prevention statement must end with its exact source marker such as [S1]. "
            "Answer the actual question first. Use 2-3 short sentences, under 65 words, with one idea per sentence. "
            "Avoid 'Based on the information provided', jargon, long lists and formal disclaimers. "
            "Say 'remove sick leaves' rather than 'prune infected foliage'. Do not sound certain about a diagnosis. "
            "Do not repeat mixing rates or pesticide doses from the notes; ask a crop expert to confirm the product and label. "
            "If the sources do not answer the question, say that the approved knowledge base does not contain "
            "the answer. Describe the classifier output as a model finding requiring field confirmation. "
            "Never invent sensor readings, product names, pesticide doses, mixing rates, spray intervals, "
            "pre-harvest intervals, or actuator commands. Keep the answer under 100 words and state that a "
            "qualified crop expert and the locally registered label are required before chemical use. "
            f"Model finding: {prediction.get('display_name')} at "
            f"{float(prediction.get('confidence', 0.0)) * 100:.1f}% confidence.\n"
            "SOURCE BLOCKS:\n"
            + retrieval.context()
        )

    @staticmethod
    def _uncertain_system_prompt(workflow: dict[str, Any], language: str) -> str:
        prediction = workflow.get("prediction") or {}
        language_rule = language_instruction(language)
        return (
            "You explain an unaccepted greenhouse classifier result. "
            + language_rule
            + " The result is below the treatment threshold or failed image quality. Do not diagnose and do "
            "not suggest disease-specific, organic, biological, or chemical treatment. Tell the farmer to retake "
            "a sharp close image of one leaf in even light and seek qualified expert review. Do not invent sensor "
            "values or actuator commands. Keep the answer under 70 words. Context: predicted label="
            + str(prediction.get("display_name"))
            + ", confidence="
            + f"{float(prediction.get('confidence', 0.0)) * 100:.1f}%."
        )

    @staticmethod
    def _citations_are_valid(text: str, source_count: int) -> bool:
        references = [int(value) for value in re.findall(r"\[S(\d+)\]", text)]
        return bool(references) and all(1 <= value <= source_count for value in references)

    @staticmethod
    def _extractive_reply(retrieval: RetrievalResult, language: str) -> str:
        if language == "bn-Latn":
            return "Dukkho, ei uttor ta Banglish-e thikmoto toiri korte parlam na. English ba Bangla bachhle source-er tothyo dekhate parbo."
        lines = []
        for index, chunk in enumerate(retrieval.chunks[:2], start=1):
            lines.append(f"{chunk.text} [S{index}]")
        if language == "bn":
            return (
                "সহজ করে বলি:\n"
                + "\n".join(lines)
                + "\nওষুধ ব্যবহারের আগে কৃষি বিশেষজ্ঞের সঙ্গে কথা বলুন।"
            )
        return (
            "Here's what the plant guide says:\n"
            + "\n".join(lines)
            + "\nCheck with a crop expert before using a chemical treatment."
        )

    @staticmethod
    def _missing_source_reply(language: str) -> str:
        if language == "bn-Latn":
            return "Ei proshner jonno jachai kora tothyo pelam na. Bhul oshudher kotha bolte chai na. Ekjon krishi bisheshogger sathe kotha bolben?"
        if language == "bn":
            return (
                "এই রোগ ও ভাষার জন্য অনুমোদিত treatment source জ্ঞানভান্ডারে নেই। তাই AI কোনো চিকিৎসা বানিয়ে বলবে না। "
                "বিশেষজ্ঞ-যাচাইকৃত উৎস যোগ ও অনুমোদন করুন; ততক্ষণ রোগ নিশ্চিত করতে কৃষি বিশেষজ্ঞের পরামর্শ নিন।"
            )
        return (
            "No approved treatment source exists in the knowledge base for this disease and language, so the AI "
            "will not invent an answer. Add and approve an expert-reviewed source; meanwhile, seek qualified crop-expert confirmation."
        )

    @staticmethod
    def _uncertain_reply(language: str, confidence: float) -> str:
        if language == "bn-Latn":
            return "Chhobita theke rog niye nishchit howa jacche na. Bhalo aloy ekta patar porishkar chhobi abar tulben? Ekhoni oshudh bachhben na."
        if language == "bn":
            return (
                f"মডেলের ফল গ্রহণযোগ্য নয় ({confidence * 100:.1f}%)। এই ফল থেকে treatment নির্বাচন করবেন না। "
                "সমান আলোতে একটি পাতার কাছ থেকে পরিষ্কার ছবি আবার তুলুন এবং কৃষি বিশেষজ্ঞকে দেখান।"
            )
        return (
            f"The model result is not accepted ({confidence * 100:.1f}%). Do not choose treatment from it. "
            "Retake a sharp close image of one leaf in even light and ask a qualified crop expert."
        )

    @staticmethod
    def _healthy_reply(inspection_id: str, language: str, confidence: float) -> dict[str, Any]:
        text = (
            "মডেল পাতাটিকে healthy শ্রেণিতে রেখেছে। কোনো রোগের treatment প্রয়োজন বলে ধরা যাবে না; নিয়মিত পর্যবেক্ষণ করুন এবং নতুন লক্ষণ দেখা দিলে আবার ছবি তুলুন।"
            if language == "bn"
            else "The model placed the leaf in a healthy class. Do not apply disease treatment from this result; continue monitoring and capture another image if symptoms appear."
        )
        if language == "bn-Latn":
            text = "Report-e patata shustho mone hocche. Ekhon oshudh dewar dorkar dhore neben na. Notun dag dekhle abar chhobi tulben."
        return FarmerChatAdvisor._result(
            inspection_id=inspection_id,
            reply=text,
            backend="healthy_guardrail",
            route="healthy_no_treatment",
            language=language,
            confidence=confidence,
            accepted=True,
            rag=FarmerChatAdvisor._not_used_rag("healthy", language, "healthy_prediction"),
        )

    @staticmethod
    def _no_prediction_reply(inspection_id: str, language: str) -> dict[str, Any]:
        text = (
            "এই রিপোর্টে গ্রহণযোগ্য পাতার prediction নেই। ভালো আলোতে একটি পাতার কাছ থেকে পরিষ্কার ছবি আবার তুলুন।"
            if language == "bn"
            else "This report has no usable leaf prediction. Retake a clear close-up of one leaf in good light."
        )
        if language == "bn-Latn":
            text = "Ei report-e patata thikmoto bojha jayni. Bhalo aloy ekta patar kachh theke porishkar chhobi abar tulben?"
        return FarmerChatAdvisor._result(
            inspection_id=inspection_id,
            reply=text,
            backend="capture_guidance",
            route="no_prediction",
            language=language,
            confidence=0.0,
            accepted=False,
            rag=FarmerChatAdvisor._not_used_rag("", language, "no_prediction"),
        )

    @staticmethod
    def _not_used_rag(class_name: str, language: str, reason: str) -> dict[str, Any]:
        return {
            "status": "not_used",
            "reason": reason,
            "class_name": class_name,
            "language": language,
            "chunk_count": 0,
            "sources": [],
            "index_errors": [],
        }

    @staticmethod
    def _result(
        *,
        inspection_id: str,
        reply: str,
        backend: str,
        route: str,
        language: str,
        confidence: float,
        accepted: bool,
        rag: dict[str, Any],
    ) -> dict[str, Any]:
        sources = rag.get("sources") or []
        if sources:
            rag = {**rag, "sources": [{**sources[0], "citation": "S1"}]}
        reply = re.sub(r"\s*\[S\d+\]", "", reply).strip()
        return {
            "inspection_id": inspection_id,
            "reply": reply.strip(),
            "backend": backend,
            "chat_route": route,
            "language": language,
            "confidence": confidence,
            "classification_accepted": accepted,
            "rag": rag,
            "disclaimer": (
                "রোগ নিশ্চিত করতে কৃষি বিশেষজ্ঞের পরামর্শ নিন।"
                if language == "bn"
                else "Rog nishchit korte krishi bisheshogger poramorsho nin." if language == "bn-Latn"
                else "Ask a crop expert to confirm the diagnosis."
            ),
        }
