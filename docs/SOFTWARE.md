# Raspberry Pi 5 Greenhouse Inspection Workflow

This package implements the complete greenhouse research workflow around the validated FP16 MobileNetV3-Small classifier. It supports Camera Module 3 video, browser uploads, a lightweight OpenCV leaf-region gate, confidence routing, treatment guidance for expert review, an English/Bangla/Banglish farmer chatbot, 15-second sensor polling, SQLite reports, and an installable Agribot web app for driving, patrols, leaf reports and the assistant.

The classifier remains a **single-leaf image classifier**, not a validated object detector or an autonomous pesticide system. The OpenCV stage is a heuristic gate and crop proposal. It must be evaluated separately on real greenhouse frames.

## Validated model

- Architecture: MobileNetV3-Small
- Model input: 224 x 224 RGB
- Deployment export: FP16 TFLite with float input and output
- Model size: approximately 2.20 MB
- SHA-256: `ab5bcdce4e8681b3d16baa3e6ab5975836c062812f62b194020735224069a5dc`
- PlantVillage locked-test accuracy: 98.99%
- FP16 locked-test macro-F1: 0.98927
- PlantDoc cross-domain macro-F1: 0.26867

The INT8 model remains rejected because locked-test macro-F1 fell to 0.8073. The PlantDoc result shows that field reliability is not established.

## Implemented workflow

1. Camera Module 3 streams 640 x 480 frames. Manual capture or a tour stop selects one fresh frame for analysis; preview alone does not run the classifier.
2. OpenCV creates a 240 x 240 working frame and proposes one coloured leaf-like region.
3. Frames without an accepted region are routed to `recapture_no_leaf`.
4. The detected region is cropped from the original frame.
5. Brightness, contrast, colour, and edge-strength checks run on the crop.
6. The crop is resized to the model's required 224 x 224 input.
7. MobileNetV3-Small performs calibrated ten-class classification.
8. Healthy accepted results route to monitoring.
9. Disease candidates at or above 80% confidence receive curated local integrated-management guidance, always marked for expert review.
10. The app chat first retrieves disease- and language-matched passages from the local treatment knowledge base. Only documents marked `approved` with source and reviewer metadata can be retrieved.
11. For accepted disease predictions at or above 80%, local `qwen2.5:3b` may summarise retrieved English passages. Bangla uses source-preserving extractive output by default because live Pi testing rejected the 3B model's generated Bangla quality. If no approved passage exists, the assistant refuses to invent treatment.
12. Lower-confidence or image-quality-rejected results never receive disease-specific treatment. If a Gemini key is configured, Gemini may explain uncertainty and request recapture or expert review; it receives no image pixels and cannot issue an actuator command.
13. Chat answers support English, Bangla, and Banglish, show one small source footer for plant guidance, are rate limited, are not written to the inspection database, and cannot authorise pesticide use.
14. Each inspection is stored with prediction, confidence, route, leaf gate, image-quality metadata, sensor snapshot, and a pipeline trace.
15. Environmental sensors are polled every 15 seconds when configured.
16. Robot controls drive a four-wheel skid-steer base on two L298N boards (left board: front-left/rear-left, right board: front-right/rear-right), with held manual driving, a buzzer that announces every movement, capture and result, and patrols that stop, photograph and classify leaves (`timed_stops` by default, or `line_follow` with a camera pan stepper). Wheels stay locked until the lifted-wheel test is done and `hardware_verified` is set. Chemical application and automatic treatment actions are explicitly rejected.
17. Each inspection saves the analysed leaf photo; the `/farmer` page shows the latest photos and patrol reports on a phone and can be installed as a home-screen app.

## Install

Use 64-bit Raspberry Pi OS Bookworm or later. With the package copied to the Pi:

```bash
cd ~/AgriBot-Greenhouse-Robot
chmod +x install.sh install_sensor_support.sh install_web_service.sh run_live.sh start_web.sh
./install.sh
source .venv/bin/activate
```

Run the validation checks:

```bash
python check_model.py
python check_samples.py
python check_workflow.py
python check_chatbot.py
python check_banglish.py
python check_robot.py
python motor_test.py --mock wheels
python check_controlroom.py
python camera_check.py
```

Expected known-sample result: `10/10`. This checks the copied software contract; it does not prove accuracy on new greenhouse images.

## Start the web app

Install and start the boot service:

```bash
./install_web_service.sh
```

Open these pages from a device on the same LAN:

```text
http://RASPBERRY_PI_IP:8080/             Agribot web app: home, drive, patrol, leaves, assistant, system
http://RASPBERRY_PI_IP:8080/farmer       farmer phone view: photos, findings, patrols (Add to Home screen)
http://RASPBERRY_PI_IP:8080/health       machine-readable health check
```

The old single-page control room and upload/history pages were removed on 2026-12-14. Their old addresses (`/classic`, `/dashboard`, `/camera`, `/upload`, `/history`) now redirect to the app. Printable reports remain at `/report/<id>` (one leaf) and `/missions/<id>` (one patrol).

Open `http://<pi-address>:8080` on a phone or computer on the same network (`hostname -I` on the Pi prints the address). Open **Drive**, place one leaf clearly in view, press the camera button, then open its result or ask the **Assistant** about it. To check a saved photo, use **Check a photo** on Home or Leaves.

See [WIRING.md](WIRING.md) for the L298N/buzzer pin map, power wiring and the lifted-wheel test (`motor_test.py`), and [ROBOT_SETUP.md](ROBOT_SETUP.md) for settings, patrol behaviour and limitations. The shipped configuration has the pins filled in but keeps the wheels locked (`hardware_verified: false`) until the bench test is done.

Each analysed image is saved as a JPEG under `data/captures/` (with the detected leaf box drawn) and linked from its report; the database stores the path, an image SHA-256 fingerprint and workflow metadata. Set `SAVE_CAPTURE_IMAGES=0` to keep only the fingerprint. The farmer chat is on the app's **Assistant** screen and works before the first inspection. Use it for general conversation, or choose a saved leaf for plant guidance. Greetings such as `hi`, `hlw`, `how r u`, and Bangla greetings use instant local replies. Longer English conversations use local Qwen with recent conversation history; longer generated Bangla remains disabled by default. Auto language follows the current message script. Switching reports or languages starts a fresh conversation. Quick prompts, a reply indicator, retryable errors, and New conversation are included.

## Local Qwen chatbot

Accepted high-confidence reports use the local Ollama service first. Install Ollama on the Raspberry Pi using the current official Ollama installation instructions, then pull the requested model:

```bash
ollama pull qwen2.5:3b
ollama run qwen2.5:3b
```

After confirming that the model answers, stop the interactive prompt with `Ctrl+D`. The Ollama service should remain available at `http://127.0.0.1:11434`. Configure `.env` with:

```text
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:3b
OLLAMA_TIMEOUT_SECONDS=120
OLLAMA_NUM_PREDICT=180
OLLAMA_NUM_CTX=2048
CHAT_HIGH_CONFIDENCE_GEMINI_FALLBACK=0
CHAT_ENABLE_GENERATED_BANGLA=0
CHAT_TREATMENT_CONFIDENCE_THRESHOLD=0.80
TREATMENT_KB_DIR=   # optional; defaults to ./knowledge_base/treatments
CHAT_REQUESTS_PER_MINUTE=12
```

The privacy-first default does not send an accepted result to Gemini if local Qwen is unavailable. Instead, the app returns the curated treatment summary already stored with the inspection. Set `CHAT_HIGH_CONFIDENCE_GEMINI_FALLBACK=1` only if the research protocol explicitly permits cloud fallback.

On the tested Pi, live Qwen 2.5 3B English responses passed a bounded manual safety check, but three generated Bangla trials were grammatically unreliable or truncated. `CHAT_ENABLE_GENERATED_BANGLA=0` therefore keeps Bangla on source-preserving extractive RAG output. Do not enable generated Bangla until a stronger local multilingual model is tested with an expert-reviewed evaluation set.

## Treatment RAG

The deployed knowledge base contains the ten user-provided documents, indexed as 120 passages on 2026-10-13. Their approval metadata was preserved as supplied; this deployment does not independently verify the content or reviewer identities. The example file is a template and is deliberately not indexed. Follow `knowledge_base/README.md` to add one JSON document per source or disease group. Keep a file in `draft` state while editing; change it to `approved` only after a qualified crop expert verifies the content and reviewer metadata is recorded.

Validate and reload after adding documents:

```bash
cd ~/AgriBot-Greenhouse-Robot
.venv/bin/python check_rag.py
curl -X POST http://127.0.0.1:8080/api/rag/reload
curl http://127.0.0.1:8080/api/rag/status
```

The index filters first by exact project class and requested language, then ranks sections lexically against the farmer's question. This transparent retrieval is appropriate for the small ten-class Pi corpus. It can be replaced by a measured vector index later if the approved corpus becomes large.

## Optional Gemini route

Gemini is disabled until an API key is supplied. Create a private environment file:

```bash
cd ~/AgriBot-Greenhouse-Robot
cp .env.example .env
chmod 600 .env
nano .env
sudo systemctl restart greenhouse-upload.service
```

Set `GEMINI_API_KEY` in `.env`. Optional backup keys can be stored as a comma-separated list in `GEMINI_BACKUP_API_KEYS`. Never paste keys into Python files, HTML, screenshots, the thesis log, or source control. Any key exposed in chat or code must be revoked and replaced.

```text
GEMINI_API_KEY=replace_with_a_new_private_key
GEMINI_BACKUP_API_KEYS=replace_with_new_backup_key_1,replace_with_new_backup_key_2
GEMINI_MODEL=gemini-3.8-flash
```

The uncertain-result route sends only the selected report's class, confidence, curated guidance, conversation text, and available sensor metadata. It never sends image pixels. The output is an AI draft requiring expert confirmation. If the API is unavailable, the workflow safely falls back to recapture and expert-review guidance.

After editing `.env`, protect it and restart the service:

```bash
chmod 600 .env
sudo systemctl restart greenhouse-upload.service
```

## Farmer chat routing

The chat route is determined by retained classifier evidence, not by the language model:

- accepted disease prediction, accepted image quality, confidence at least 80%, and approved English RAG passage: local Ollama/Qwen summary with source markers;
- the same accepted route in Bangla: source-preserving extractive RAG by default; generated Qwen Bangla is explicit opt-in only;
- accepted result without an approved matching passage: no-source refusal;
- uncertain or poor-quality prediction: Gemini text-only uncertainty explanation when configured, never treatment selection;
- no usable prediction: recapture instructions;
- unavailable local LLM with approved passages: extractive source-preserving fallback;
- Bangla or English output selected by the farmer.

The prompt limits answers to short farmer-facing explanations, low-risk cultural or biological steps, and spread prevention. It prohibits invented sensor values, pesticide doses, mixing rates, spray intervals, autonomous commands, and claims of diagnostic certainty.

## Optional greenhouse sensors

No environmental sensor hardware was detected or specified during deployment. The app therefore reports `not_configured`; it does not create synthetic readings.

The included hardware adapter supports this explicit configuration:

- DHT22 for air temperature and humidity;
- ADS1115 analogue-to-digital converter;
- an analogue soil-moisture probe on the configured ADS1115 channel;
- an analogue pH interface on the configured ADS1115 channel.

Install optional libraries only after the hardware is selected and wired:

```bash
./install_sensor_support.sh
```

Then edit `sensor_config.json`, set `provider` to `dht22_ads1115`, and enter measured wet/dry soil voltages and pH calibration slope/intercept. Soil moisture and pH remain null until calibration values are provided.

## Agribot control boundary

`agribot_config.json` defaults to `enabled: false` and `monitor_only`. The web page can log these non-actuating requests:

- `capture_again`
- `inspect_area`
- `mark_for_expert_review`

Requests to spray chemicals or apply treatment are rejected. This older monitor interface remains separate from the new motion controller. `robot_config.json` configures the dual-L298N wheels, buzzer, optional stop switch, optional camera pan, and the patrol mode. The lifted-wheel test, a physical main power switch, patrol calibration and supervised testing are required before relying on it. See [WIRING.md](WIRING.md) and [ROBOT_SETUP.md](ROBOT_SETUP.md).

## Service operations

```bash
sudo systemctl status greenhouse-upload.service
sudo systemctl restart greenhouse-upload.service
sudo journalctl -u greenhouse-upload.service -n 100 --no-pager
```

The SQLite database is stored at `data/inspections.sqlite3`. Use `/history.csv` for a bounded metadata export. Reports can be deleted one at a time from the app (`POST /api/inspections/<id>/delete`), or automatically after a set number of days (`GET`/`POST /api/retention`, saved in `data/retention.json`; off by default). Both need the app's `X-Greenhouse-Control` header and remove the saved photo too.

## Scientific limitations

- OpenCV leaf detection is a heuristic region gate, not a trained or annotated object detector.
- The detector makes a padded bounding-box crop. It does not remove or replace the background to imitate PlantVillage; changing the image domain requires a separately validated experiment.
- The deployed TFLite input shape is fixed at `[1, 224, 224, 3]`. Camera frames are processed sequentially, not as a true multi-frame batch.
- The selected model was trained and fine-tuned on PlantVillage development splits. PlantDoc was used for separate external testing and a later adaptation experiment; that adaptation candidate failed its deployment gate. The deployed model remains the original PlantVillage-trained export.
- PlantVillage performance is the primary controlled result.
- PlantDoc and future greenhouse field results must remain separate.
- A confidence score does not prove that an image belongs to the training distribution.
- Treatment text is decision support for expert review, not an application instruction.
- Sensor readings are evidence only after the actual sensor model, wiring, calibration, and validation are recorded.

## Friendly replies and Banglish

Choose Auto, English, বাংলা, or Banglish in the chat language menu. Auto recognises common Banglish words such as `amar`, `kemon`, and `oshudh`; choose Banglish explicitly for ambiguous messages. Greetings are immediate. Accepted plant reports use 60 prepared Banglish summaries of the existing English passages across all ten classes. Each summary is bound to the original document, section and SHA-256; editing a source prevents reuse of its old summary. These translations are not a separate expert review.

Plant answers use at most two relevant sections from one document and show one clickable source in a 12px footer. Greetings show no references. Common English medicine questions also have short prepared answers. Generated conversations may take longer, and unsupported Banglish generation can fall back to a clear retry/language-selection message.

Validate changes with `python check_chatbot.py`, `python check_banglish.py`, and `python check_rag.py`. After editing source passages, update and verify the corresponding summaries in `banglish_summaries.json`.
