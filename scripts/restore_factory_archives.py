"""Repair the original two-tone backdrop under the upper LabIcon title."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
from PIL import Image


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def restore(cleanup, output):
    manifest_name = "IMAGE_PATCH_MANIFEST.json"
    manifest = json.loads((cleanup / manifest_name).read_text(encoding="utf-8"))
    record, = (record for record in manifest["files"] if record["image_id"].startswith("d6d8cf9e"))
    original_path = Path(record["source"])
    for path, name in ((original_path, "source_sha256"), (cleanup / record["path"], "sha256"),
                       (cleanup / record["mask"], "mask_sha256")):
        if sha(path) != record[name]:
            raise ValueError(f"Factory sign input has changed: {path}")
    entries = [region for region in manifest["entries"] if region["image_id"] == record["image_id"]]
    title = min(entries, key=lambda region: region["box"][1])
    x1, y1, x2, y2 = (round(coord) for coord in title["box"])
    original = np.asarray(Image.open(original_path).convert("RGBA"))
    if original.shape != (2048, 2048, 4) or y1 <= 56 or y2 >= 300:
        raise ValueError("Unexpected Factory Archives title position")
    corrected = np.asarray(Image.open(cleanup / record["path"]).convert("RGBA")).copy()
    erase = np.asarray(Image.open(cleanup / record["mask"]).convert("L")).copy()
    backdrop = np.median(original[32:56, x1:x2, :3], axis=0).astype(np.uint8)
    old = original[y1:y2, x1:x2, :3].astype(np.int16)
    changed = np.max(np.abs(old - backdrop.astype(np.int16)), axis=2) > 11
    covered = changed | (erase[y1:y2, x1:x2] > 0)
    replacement = np.broadcast_to(backdrop, old.shape)
    corrected[y1:y2, x1:x2, :3][covered] = replacement[covered]
    erase[y1:y2, x1:x2][covered] = 255
    lab = max(entries, key=lambda region: region["box"][1])
    x1, y1, x2, y2 = (round(coord) for coord in lab["box"])
    old = original[y1:y2, x1:x2, :3].astype(np.int16)
    red, green, blue = old.transpose(2, 0, 1)
    rope = (green > 60) & (green > red + 27) & (green > blue + 32)
    dark_backdrop = (red < 29) & (green < 58) & (blue < 30)
    covered = ((erase[y1:y2, x1:x2] > 0) | (blue > green + 40) | dark_backdrop) & ~rope
    corrected[y1:y2, x1:x2, :3][covered] = original[1740, 989, :3]
    erase[y1:y2, x1:x2][covered] = 255
    shutil.copytree(cleanup, output)
    image_path = output / record["path"]
    mask_path = output / record["mask"]
    Image.fromarray(corrected).save(image_path)
    Image.fromarray(erase).save(mask_path)
    record.update(sha256=sha(image_path), mask_sha256=sha(mask_path))
    for entry in entries:
        entry["rendering"]["erase_mask_sha256"] = record["mask_sha256"]
    manifest["cleanup_detail"] = "Sampled both backdrops from unlettered areas and preserved the green light trails."
    (output / manifest_name).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cleanup", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    restore(args.cleanup, args.output)
