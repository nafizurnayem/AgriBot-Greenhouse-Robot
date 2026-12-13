"""Build the reproducible greenhouse thesis dataset from read-only PlantVillage files."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, UnidentifiedImageError


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
SPLITS = (("train", 0.70), ("validation", 0.10), ("calibration", 0.10), ("test", 0.10))


@dataclass
class ImageRecord:
    class_name: str
    source_split: str
    source_path: Path
    sha256: str
    dhash64: int
    width: int
    height: int
    mode: str
    near_group: str = ""
    split: str = ""


class UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: int, right: int) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root == right_root:
            return
        if self.rank[left_root] < self.rank[right_root]:
            left_root, right_root = right_root, left_root
        self.parent[right_root] = left_root
        if self.rank[left_root] == self.rank[right_root]:
            self.rank[left_root] += 1


class BKTree:
    def __init__(self) -> None:
        self.root: tuple[int, int, dict[int, object]] | None = None

    @staticmethod
    def distance(left: int, right: int) -> int:
        return (left ^ right).bit_count()

    def add(self, value: int, index: int) -> None:
        node = [value, index, {}]
        if self.root is None:
            self.root = node  # type: ignore[assignment]
            return
        current = self.root
        while True:
            distance = self.distance(value, current[0])
            children = current[2]
            if distance not in children:
                children[distance] = node
                return
            current = children[distance]  # type: ignore[assignment]

    def query(self, value: int, threshold: int) -> list[int]:
        if self.root is None:
            return []
        matches: list[int] = []
        stack = [self.root]
        while stack:
            current = stack.pop()
            distance = self.distance(value, current[0])
            if distance <= threshold:
                matches.append(current[1])
            low, high = distance - threshold, distance + threshold
            for edge, child in current[2].items():
                if low <= edge <= high:
                    stack.append(child)
        return matches


def parse_args() -> argparse.Namespace:
    script_path = Path(__file__).resolve()
    package_root = script_path.parents[1]
    repository_root = package_root.parent
    parser = argparse.ArgumentParser(description="Prepare greenhouse thesis dataset")
    parser.add_argument("--source-dir", type=Path, default=repository_root / "PlantVillage")
    parser.add_argument("--package-root", type=Path, default=package_root)
    parser.add_argument("--classes", type=Path, default=package_root / "config" / "classes.txt")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--near-distance", type=int, default=2)
    parser.add_argument("--copy-mode", choices=("hardlink", "copy"), default="hardlink")
    parser.add_argument("--force", action="store_true", help="Replace only generated split folders and manifests")
    return parser.parse_args()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dhash64(image: Image.Image) -> int:
    grayscale = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = np.asarray(grayscale, dtype=np.int16)
    bits = pixels[:, 1:] > pixels[:, :-1]
    value = 0
    for bit in bits.ravel():
        value = (value << 1) | int(bit)
    return value


def read_classes(path: Path) -> list[str]:
    classes = [
        line.strip()
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if len(classes) != 10 or len(set(classes)) != 10:
        raise ValueError("The greenhouse thesis scope must contain exactly 10 unique classes")
    return classes


def allocate(count: int) -> dict[str, int]:
    targets = {name: int(count * fraction) for name, fraction in SPLITS}
    remainder = count - sum(targets.values())
    order = [name for name, _ in SPLITS]
    for index in range(remainder):
        targets[order[index % len(order)]] += 1
    return targets


def stable_key(seed: int, *parts: str) -> str:
    return hashlib.sha256((str(seed) + "|" + "|".join(parts)).encode("utf-8")).hexdigest()


def group_near_duplicates(records: list[ImageRecord], threshold: int) -> list[list[int]]:
    union_find = UnionFind(len(records))
    tree = BKTree()
    for index, record in enumerate(records):
        for match in tree.query(record.dhash64, threshold):
            union_find.union(index, match)
        tree.add(record.dhash64, index)
    groups: dict[int, list[int]] = defaultdict(list)
    for index in range(len(records)):
        groups[union_find.find(index)].append(index)
    return list(groups.values())


def assign_groups(
    records: list[ImageRecord], groups: list[list[int]], seed: int, class_name: str
) -> dict[str, int]:
    targets = allocate(len(records))
    assigned = {name: 0 for name, _ in SPLITS}
    ordered_groups = sorted(
        groups,
        key=lambda group: (
            -len(group),
            stable_key(seed, class_name, *sorted(records[index].sha256 for index in group)),
        ),
    )
    for group_number, group in enumerate(ordered_groups):
        positive = [name for name, _ in SPLITS if targets[name] - assigned[name] > 0]
        candidates = positive or [name for name, _ in SPLITS]
        chosen = max(
            candidates,
            key=lambda name: (
                (targets[name] - assigned[name]) / max(1, targets[name]),
                stable_key(seed, class_name, str(group_number), name),
            ),
        )
        group_hashes = sorted(records[index].sha256 for index in group)
        group_id = hashlib.sha256("|".join(group_hashes).encode("utf-8")).hexdigest()[:16]
        for index in group:
            records[index].split = chosen
            records[index].near_group = group_id
        assigned[chosen] += len(group)
    return assigned


def materialize(source: Path, destination: Path, mode: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if mode == "hardlink":
        try:
            os.link(source, destination)
            return
        except OSError:
            pass
    shutil.copy2(source, destination)


def write_csv(path: Path, rows: list[dict[str, object]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    args = parse_args()
    source_dir = args.source_dir.resolve()
    package_root = args.package_root.resolve()
    dataset_dir = package_root / "dataset"
    manifests_dir = package_root / "manifests"
    classes = read_classes(args.classes)

    generated_paths = [dataset_dir / name for name, _ in SPLITS] + [manifests_dir]
    existing = [path for path in generated_paths if path.exists()]
    if existing and not args.force:
        raise FileExistsError(
            "Generated dataset already exists. Review it or rerun with --force to replace only generated artifacts."
        )
    if args.force:
        for path in generated_paths:
            resolved = path.resolve()
            if package_root not in resolved.parents:
                raise RuntimeError(f"Refusing to remove path outside package: {resolved}")
            if path.exists():
                shutil.rmtree(path)

    manifests_dir.mkdir(parents=True, exist_ok=True)
    inventory: list[dict[str, object]] = []
    duplicates: list[dict[str, object]] = []
    invalid: list[dict[str, object]] = []
    records_by_class: dict[str, list[ImageRecord]] = defaultdict(list)
    global_hashes: dict[str, tuple[str, Path]] = {}
    excluded_augmented = Counter()

    for class_name in classes:
        for source_split in ("train", "val"):
            folder = source_dir / source_split / class_name
            if not folder.is_dir():
                raise FileNotFoundError(folder)
            for path in sorted(folder.iterdir(), key=lambda item: item.name.lower()):
                if path.suffix.lower() not in IMAGE_SUFFIXES:
                    continue
                relative = path.relative_to(source_dir).as_posix()
                if path.name.startswith("aug_"):
                    excluded_augmented[class_name] += 1
                    inventory.append(
                        {
                            "class": class_name,
                            "source_split": source_split,
                            "source_path": relative,
                            "status": "excluded_persisted_augmentation",
                            "sha256": "",
                            "width": "",
                            "height": "",
                            "mode": "",
                        }
                    )
                    continue
                try:
                    with Image.open(path) as image:
                        image.load()
                        width, height, mode = image.width, image.height, image.mode
                        perceptual_hash = dhash64(image)
                except (OSError, ValueError, UnidentifiedImageError) as exc:
                    invalid.append({"class": class_name, "source_path": relative, "error": repr(exc)})
                    inventory.append(
                        {
                            "class": class_name,
                            "source_split": source_split,
                            "source_path": relative,
                            "status": "invalid",
                            "sha256": "",
                            "width": "",
                            "height": "",
                            "mode": "",
                        }
                    )
                    continue
                digest = sha256_file(path)
                inventory.append(
                    {
                        "class": class_name,
                        "source_split": source_split,
                        "source_path": relative,
                        "status": "original",
                        "sha256": digest,
                        "width": width,
                        "height": height,
                        "mode": mode,
                    }
                )
                if digest in global_hashes:
                    kept_class, kept_path = global_hashes[digest]
                    if kept_class != class_name:
                        raise RuntimeError(
                            f"Conflicting cross-class exact duplicate: {kept_path} and {path}"
                        )
                    duplicates.append(
                        {
                            "class": class_name,
                            "sha256": digest,
                            "kept_path": kept_path.relative_to(source_dir).as_posix(),
                            "removed_path": relative,
                        }
                    )
                    continue
                global_hashes[digest] = (class_name, path)
                records_by_class[class_name].append(
                    ImageRecord(
                        class_name=class_name,
                        source_split=source_split,
                        source_path=path,
                        sha256=digest,
                        dhash64=perceptual_hash,
                        width=width,
                        height=height,
                        mode=mode,
                    )
                )

    split_counts: dict[str, dict[str, int]] = {}
    near_group_rows: list[dict[str, object]] = []
    all_records: list[ImageRecord] = []
    for class_name in classes:
        records = records_by_class[class_name]
        groups = group_near_duplicates(records, args.near_distance)
        split_counts[class_name] = assign_groups(records, groups, args.seed, class_name)
        for group in groups:
            group_id = records[group[0]].near_group
            if len(group) > 1:
                near_group_rows.append(
                    {
                        "class": class_name,
                        "group_id": group_id,
                        "size": len(group),
                        "split": records[group[0]].split,
                        "paths": "|".join(
                            records[index].source_path.relative_to(source_dir).as_posix()
                            for index in group
                        ),
                    }
                )
        all_records.extend(records)

    manifest_rows: list[dict[str, object]] = []
    for record in sorted(all_records, key=lambda item: (item.split, item.class_name, item.sha256)):
        destination = (
            dataset_dir
            / record.split
            / record.class_name
            / f"{record.sha256[:12]}_{record.source_path.name}"
        )
        materialize(record.source_path, destination, args.copy_mode)
        manifest_rows.append(
            {
                "sha256": record.sha256,
                "dhash64": f"{record.dhash64:016x}",
                "near_duplicate_group": record.near_group,
                "class": record.class_name,
                "split": record.split,
                "source_split": record.source_split,
                "source_path": record.source_path.relative_to(source_dir).as_posix(),
                "prepared_path": destination.relative_to(package_root).as_posix(),
                "width": record.width,
                "height": record.height,
                "mode": record.mode,
            }
        )

    write_csv(
        manifests_dir / "source_inventory.csv",
        inventory,
        ["class", "source_split", "source_path", "status", "sha256", "width", "height", "mode"],
    )
    write_csv(
        manifests_dir / "duplicate_report.csv",
        duplicates,
        ["class", "sha256", "kept_path", "removed_path"],
    )
    write_csv(
        manifests_dir / "invalid_images.csv",
        invalid,
        ["class", "source_path", "error"],
    )
    write_csv(
        manifests_dir / "near_duplicate_groups.csv",
        near_group_rows,
        ["class", "group_id", "size", "split", "paths"],
    )
    write_csv(
        manifests_dir / "split_manifest.csv",
        manifest_rows,
        [
            "sha256",
            "dhash64",
            "near_duplicate_group",
            "class",
            "split",
            "source_split",
            "source_path",
            "prepared_path",
            "width",
            "height",
            "mode",
        ],
    )

    train_total = sum(split_counts[class_name]["train"] for class_name in classes)
    expected_balanced = train_total / len(classes)
    balance_rows = []
    for class_name in classes:
        natural = split_counts[class_name]["train"]
        balance_rows.append(
            {
                "class": class_name,
                "unique_train_images": natural,
                "natural_sampling_probability": natural / train_total,
                "balanced_sampling_probability": 1 / len(classes),
                "expected_exposures_per_balanced_epoch": expected_balanced,
                "expected_repeat_or_sampling_factor": expected_balanced / natural,
            }
        )
    write_csv(
        manifests_dir / "balanced_sampling_plan.csv",
        balance_rows,
        [
            "class",
            "unique_train_images",
            "natural_sampling_probability",
            "balanced_sampling_probability",
            "expected_exposures_per_balanced_epoch",
            "expected_repeat_or_sampling_factor",
        ],
    )

    unique_counts = {class_name: len(records_by_class[class_name]) for class_name in classes}
    report = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "source_dataset": str(source_dir),
        "class_scope": classes,
        "seed": args.seed,
        "near_duplicate_hash": "64-bit difference hash",
        "near_duplicate_hamming_threshold": args.near_distance,
        "copy_mode": args.copy_mode,
        "source_original_files": sum(unique_counts.values()) + len(duplicates),
        "unique_original_images": sum(unique_counts.values()),
        "exact_duplicates_removed": len(duplicates),
        "persisted_augmentations_excluded": sum(excluded_augmented.values()),
        "invalid_images_excluded": len(invalid),
        "near_duplicate_groups_with_multiple_images": len(near_group_rows),
        "unique_counts_by_class": unique_counts,
        "excluded_augmentations_by_class": dict(excluded_augmented),
        "split_counts_by_class": split_counts,
        "split_totals": {
            split_name: sum(split_counts[class_name][split_name] for class_name in classes)
            for split_name, _ in SPLITS
        },
        "unique_class_imbalance_ratio": max(unique_counts.values()) / min(unique_counts.values()),
        "balance_policy": {
            "disk_dataset": "natural unique-original distribution",
            "primary_training": "equal-probability class-aware sampling with on-the-fly augmentation",
            "ablation": "natural sampling with class-weighted loss",
            "validation_calibration_test": "natural distribution; never oversampled or augmented",
        },
    }
    (manifests_dir / "data_quality_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    manifest_hash = sha256_file(manifests_dir / "split_manifest.csv")
    provenance = {
        "project": package_root.name,
        "created_utc": report["created_utc"],
        "source": "PlantVillage folders bundled with the parent repository",
        "source_path": str(source_dir),
        "class_scope_path": str(args.classes.resolve()),
        "split_manifest_sha256": manifest_hash,
        "dataset_preparation_script_sha256": sha256_file(Path(__file__).resolve()),
    }
    (manifests_dir / "provenance.json").write_text(
        json.dumps(provenance, indent=2), encoding="utf-8"
    )

    print(json.dumps(report, indent=2))
    print("split_manifest_sha256:", manifest_hash)


if __name__ == "__main__":
    main()
