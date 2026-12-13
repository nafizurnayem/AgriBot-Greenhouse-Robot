# Pre-registered training protocol

## Primary question

Can a calibrated MobileNetV3-Small classifier provide useful selective disease predictions for tomato, bell pepper, and strawberry under an edge-oriented greenhouse workflow, and how much performance is lost after quantization and external-domain transfer?

## Primary model and baseline

- Primary: MobileNetV3-Small initialized from ImageNet.
- Architecture baseline: MobileNetV2 initialized from ImageNet.
- Input: 224×224 RGB in the 0–255 range, with backbone-appropriate preprocessing embedded in the model.

## Data roles

- Training: parameter estimation with training-only balanced sampling and augmentation.
- Validation: checkpoint and predefined ablation selection.
- Calibration: temperature scaling and routing-threshold selection.
- Locked test: one final IID evaluation after all choices are frozen.
- PlantDoc: separately reported external-domain evaluation for nine compatible classes.
- Local greenhouse data: required final deployment-domain evaluation, grouped by plant/site/session.

## Optimization

- Frozen-backbone phase: maximum 15 epochs, AdamW, learning rate 1e-3, patience 4.
- Fine-tuning phase: final 30% of backbone trainable, Batch Normalization frozen, maximum 50 epochs, learning rate 1e-4, patience 8.
- Reduce learning rate on validation-loss stagnation; restore the checkpoint with maximum validation macro-F1.
- Final seeds: 42, 123, and 2026.

## Metrics

Primary model-selection metric: validation macro-F1. Final reporting includes accuracy, balanced accuracy, macro-F1, weighted-F1, per-class precision/recall/F1, normalized confusion matrix, NLL, Brier score, ECE, reliability diagrams, risk–coverage behavior, and bootstrap confidence intervals where appropriate.

## Non-negotiable safeguards

- No persisted augmentation file enters the prepared source pool.
- No exact duplicate or perceptual near-duplicate group crosses a split.
- Validation, calibration, external-test, and locked-test images are never augmented or oversampled.
- PlantDoc and local greenhouse results are not pooled with PlantVillage test results.
- Hyperparameters and thresholds are never selected on the locked test set.
