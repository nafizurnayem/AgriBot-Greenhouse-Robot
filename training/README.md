# Training the leaf model

This folder rebuilds the deployed MobileNetV3-Small model from the PlantVillage dataset. A GPU is strongly recommended. The reference run used an RTX 3070.

| File | Purpose |
|---|---|
| `TRAINING_PROTOCOL.md` | the pre-registered protocol: splits, optimisation, metrics, seeds |
| `config/classes.txt` | the 10 classes, in model output order |
| `config/experiment.yaml` | split ratios, augmentation, model and training settings |
| `scripts/prepare_dataset.py` | de-duplicates the images and makes the train / validation / calibration / test split |
| `manifests/split_manifest.csv` | the exact split used for the published results (SHA-256 of every image) |
| `notebooks/train_mobilenetv3.ipynb` | training, temperature calibration, locked test and TFLite export (outputs cleared) |

## Steps

1. Download the PlantVillage colour images. Put the class folders, named as in `config/classes.txt`, in a folder such as `../PlantVillage`.
2. Install the training requirements: `pip install -r requirements.txt`.
3. Build the split:
   ```bash
   python scripts/prepare_dataset.py --source-dir ../PlantVillage --copy-mode copy
   ```
   This writes `dataset/` and `manifests/`. If you use the same images, the split should match the committed `manifests/split_manifest.csv`. Compare the `sha256` and `split` columns. Use `--force` to replace an existing split.
4. Open `notebooks/train_mobilenetv3.ipynb` from inside this `training/` folder and run all cells. Results and exported models go to `results/`, which git ignores.
5. To deploy a new model, copy the FP16 `.tflite` file to `../models/`. Update `model_file`, `model_sha256` and `temperature` in `../config.json` and the class list in `../classes.txt`. Then run `python check_model.py` and `python check_samples.py` in the repository root.

The PlantDoc cross-domain section is off by default (`RUN_EXTERNAL_PLANTDOC = False`). Turning it on needs the PlantDoc dataset and its manifest, which are not included here.

To add a crop or disease, add its folder to the dataset and its name to `config/classes.txt`, rebuild the split, and retrain. Then add a matching knowledge-base document and the Bangla display name (`DISPLAY_NAMES_BN` in `web_app.py` and `static/app/i18n.js`).
