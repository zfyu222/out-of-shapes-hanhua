"""Restore the damaged upper row of crosses before staged poster QA."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from PIL import Image


IMAGE_ID = "b718eab0b47bfbacebe084a165bea7c80f023379ba7323885d1cf2c602be3814"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def restore(cleanup, output):
    manifest_path = cleanup / "IMAGE_PATCH_MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["stage"] != "cleanup":
        raise ValueError("Expected a staged cleanup")
    record, = (record for record in manifest["files"] if record["image_id"] == IMAGE_ID)
    clean = cleanup / record["path"]
    source = Path(record["source"])
    mask = cleanup / record["mask"]
    for path, key in ((clean, "sha256"), (source, "source_sha256"), (mask, "mask_sha256")):
        if sha(path) != record[key]:
            raise ValueError(f"Poster input changed: {path}")
    with Image.open(source) as original, Image.open(clean) as image:
        if original.size != (2048, 2048) or image.size != original.size:
            raise ValueError("Production poster dimensions changed")
        base = image.convert("RGBA")
        # Use an intact cross from the same row, with its original antialiasing.
        motif = original.convert("RGBA").crop((359, 216, 466, 302))
    for left in (603, 848, 1093, 1337):
        base.paste(motif, (left, 216))
    output.mkdir()
    target = output / record["path"]
    target.parent.mkdir()
    base.save(target)
    (output / record["mask"]).parent.mkdir()
    shutil.copyfile(mask, output / record["mask"])
    manifest["entries"] = [entry for entry in manifest["entries"] if entry["image_id"] == IMAGE_ID]
    manifest["files"] = [{**record, "sha256": sha(target)}]
    manifest["cleanup_detail"] = {"operation": "restore four damaged crosses from the same row",
                                  "previous_cleanup_sha256": sha(manifest_path)}
    (output / manifest_path.name).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cleanup", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    restore(args.cleanup, args.output)
