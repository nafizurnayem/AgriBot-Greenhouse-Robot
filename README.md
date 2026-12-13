# AgriBot Greenhouse Robot

A Raspberry Pi 5 robot that drives along greenhouse plant rows, photographs leaves, and checks them for disease with an on-device model. You control it, and read its reports, from a phone app in English or Bangla.

It recognises 10 leaf classes of tomato, bell pepper (capsicum) and strawberry: 7 diseases plus a healthy class for each crop. Everything runs on the Pi and no internet connection is needed. The optional AI chat helpers (Ollama, Gemini) are switched off unless you configure them.

> **Research prototype.** Results are decision support for an expert, not a diagnosis. The robot never sprays or applies treatment. See [Limitations](#limitations).

## What it does

- **Leaf check:** the Camera Module 3 takes a photo. OpenCV finds the leaf, image-quality checks reject bad shots, and a MobileNetV3-Small model (FP16 TFLite, 2.2 MB) classifies it. Results below 80% confidence are sent back for a retake instead of being guessed.
- **Phone app (PWA):** six screens, Home, Drive, Patrol, Leaves, Assistant and System, with a red **STOP** button on every screen. It works on any phone or computer on the same Wi-Fi and can be added to the home screen.
- **Driving:** a four-wheel skid-steer base on two L298N boards. Drive buttons only move the robot while held, and the robot stops if the page closes or loses connection.
- **Patrols:** the robot drives, stops at each plant, photographs and checks the leaf, beeps the result, and continues. You get a printable patrol report.
- **Farm report** (`/farmer`): a simple read-only page that shows which plants need attention.
- **Assistant:** a chat about a checked leaf in English, Bangla or Banglish. Treatment text comes only from the approved documents in `knowledge_base/`, and it never invents treatment.
- **English / Bangla switch** in the header, including Bangla plant and disease names.
- **Reports:** saved in SQLite with photos and a CSV export. You can delete a single report, or set auto delete to 7 days, 30 days or any number of days you choose.
- **Optional sensors:** DHT22 for temperature and humidity, plus an ADS1115 for soil moisture and pH.

## Model results

| Test | Result |
|---|---|
| PlantVillage locked test set, accuracy | 98.99% |
| PlantVillage locked test set, macro-F1 (FP16 TFLite) | 0.989 |
| PlantDoc (real-world photos, different source), macro-F1 | 0.269 |

The model works very well on PlantVillage-style photos but much worse on real field photos. **Greenhouse accuracy has not been established yet.** Collect and label your own greenhouse photos before trusting it in the field. An INT8 version was rejected because its macro-F1 fell to 0.807.

## Hardware

| Part | Notes |
|---|---|
| Raspberry Pi 5 | 64-bit Raspberry Pi OS (Bookworm or later) |
| Camera Module 3 | on the CSI connector |
| 4 DC gear motors + 2 × L298N boards | one board per side (front and rear wheel) |
| Battery for the motors | shares ground with the Pi |
| Buzzer | GPIO17 (optional) |
| Normally-closed emergency stop switch | GPIO27 (optional, recommended) |
| DHT22, ADS1115, soil and pH probes | optional |

Pin-by-pin wiring is in [docs/WIRING.md](docs/WIRING.md).

## Install on the Raspberry Pi

```bash
git clone https://github.com/nafizurnayem/AgriBot-Greenhouse-Robot.git
cd AgriBot-Greenhouse-Robot
chmod +x *.sh
./install.sh                    # system packages + Python virtual environment
source .venv/bin/activate
python check_model.py           # model loads and matches its checksum
python check_samples.py         # expect 10/10 on the bundled sample leaves
./install_web_service.sh        # start the app now and at every boot
```

Open `http://<pi-address>:8080` on your phone. `hostname -I` on the Pi prints the address.

**Wheels stay locked** until you have tested them with the robot lifted off the floor: see "First power-up and wheel check" in [docs/WIRING.md](docs/WIRING.md). After that, set `"hardware_verified": true` in `robot_config.json`. Patrols also need `travel_seconds` measured for your plant spacing, then `autopilot.calibrated` set to `true`.

## Try it on a laptop (no robot needed)

The app runs on a normal computer with the camera and motors turned off (tested on Linux; macOS and Windows should work the same way). You can still check uploaded photos, use the app and farm report, and try the assistant.

```bash
git clone https://github.com/nafizurnayem/AgriBot-Greenhouse-Robot.git
cd AgriBot-Greenhouse-Robot
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-laptop.txt
AGRIBOT_DISABLE_GPIO=1 ENABLE_CAMERA_STREAM=0 python web_app.py --port 8080
```

On Windows PowerShell, set the two variables first: `$env:AGRIBOT_DISABLE_GPIO=1; $env:ENABLE_CAMERA_STREAM=0`. Then open <http://localhost:8080>, go to **Leaves → Check a photo**, and pick an image from `test_samples/`.

## Project layout

```
web_app.py               Flask app: pages, API, reports, auto delete
workflow.py              leaf gate → quality checks → classifier → routing
greenhouse_classifier.py TFLite model wrapper and class names
leaf_detector.py         OpenCV leaf-region proposal
robot_controller.py      driving, patrols, safety stops
robot_hardware.py        L298N motors, buzzer, stop switch (gpiozero/lgpio)
chat_advisor.py          English/Bangla/Banglish assistant
treatment_rag.py         retrieval from approved knowledge-base documents
inspection_store.py      SQLite storage
sensor_manager.py        optional DHT22 / ADS1115 sensors
templates/, static/app/  phone app, farm report, translations (i18n.js)
knowledge_base/          approved treatment documents (JSON)
models/                  deployed FP16 TFLite model
test_samples/            one sample leaf per class
check_*.py               self-tests (run on the Pi after changes)
training/                dataset split, training notebook, protocol
docs/                    wiring, robot setup, full software notes
```

## Configuration

| File | What it sets |
|---|---|
| `robot_config.json` | motor pins, speed limits, buzzer, stop switch, patrol timing, `hardware_verified` |
| `config.json` | model file, checksum, confidence threshold |
| `sensor_config.json` | sensor type and calibration (off by default) |
| `.env` (copy from `.env.example`) | optional Ollama or Gemini settings and API keys. Never commit this file. |

## Changing it

- **Add or edit treatment advice:** copy `knowledge_base/treatments/example_template.json` and follow [knowledge_base/README.md](knowledge_base/README.md). Only documents marked `approved`, with source and reviewer filled in, are used.
- **Change the Bangla wording or add a language:** app text is in `static/app/i18n.js`. Farm report text is in `FARMER_TEXT` in `web_app.py`.
- **Different pins or motor driver:** edit `robot_config.json`, then run `python motor_test.py --mock wheels` before trying the real wheels.
- **Retrain the model or add crops:** see [training/README.md](training/README.md). Put the new `.tflite` file in `models/`, and update `classes.txt` and the checksum in `config.json`.
- **After any change,** run `python check_controlroom.py` and `python check_workflow.py`. Run them on a laptop with `AGRIBOT_DISABLE_GPIO=1 ENABLE_CAMERA_STREAM=0`.

More detail: [docs/SOFTWARE.md](docs/SOFTWARE.md) covers the full workflow, chat routing, sensors and service commands. [docs/ROBOT_SETUP.md](docs/ROBOT_SETUP.md) covers the app screens and robot setup.

## Safety

- Lift the wheels off the floor for the first test, and keep the STOP button or the physical stop switch within reach.
- The app only accepts control commands from its own page. Other websites can't drive the robot.
- There is no login. Run it only on a network you trust.

## Limitations

- Leaf detection is a hand-tuned OpenCV step, not a trained object detector.
- The model was trained on PlantVillage lab-style photos. The low PlantDoc score shows that real-field accuracy must be measured before relying on it.
- A high confidence score doesn't prove the photo is like the training data.
- Treatment text is for an expert to review. It is not an instruction to apply chemicals.
- Bangla interface text and disease names should be reviewed by a native-speaking agronomist.

## Licence and credits

The code, model and documentation are released under the [MIT Licence](LICENSE). You may use, copy, modify and share them, including for commercial use, as long as the licence notice is kept.

- The model was trained on the public [PlantVillage](https://arxiv.org/abs/1511.08060) dataset (Hughes and Salathé), and the images in `test_samples/` come from it. Those images keep the dataset's own terms.
- Treatment summaries in `knowledge_base/` credit their sources, mainly the Agriculture Information Service (AIS), Bangladesh. Check the original publications before relying on them.

This project was built as part of a 2026 thesis on greenhouse leaf-disease detection with an edge robot.
