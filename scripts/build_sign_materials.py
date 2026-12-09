"""Derive matching material maps from visually approved sign color textures."""

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


# Use the real texture channels of the three Unity materials. The IDs identify
# the original texture snapshots, including channels that have no display text.
GROUPS = {
    "189e9773": {
        "file": "sharedassets2.assets", "color": 383,
        "channels": {300: ("c2a6cea6", "surface"), 416: ("251625bb", "emission")},
    },
    "864663fa": {
        "file": "sharedassets10.assets", "color": 186,
        "channels": {206: ("26035d46", "surface"), 237: ("4e939a25", "surface")},
    },
    "dbc316f5": {
        "file": "sharedassets19.assets", "color": 218,
        "channels": {233: ("0427056c", "surface")},
    },
}
ENVIRONMENT_GROUPS = {
    "f271054d": {
        "file": "sharedassets15.assets", "color": 31,
        "channels": {27: ("d1d0622a", "surface")},
    },
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pixels(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("RGBA")).copy()


def region_masks(original, cleaned, localized):
    old = cv2.absdiff(original[:, :, :3], cleaned[:, :, :3]).max(axis=2)
    new = cv2.absdiff(localized[:, :, :3], cleaned[:, :, :3]).max(axis=2)
    footprint = (old > 11).astype(np.uint8) * 255
    return footprint, new


def repair_surface(surface, footprint):
    # Enlarge the original visible glyph mask slightly to include the offset
    # edges of the embossed letters. Keep the original packed channels.
    mask = cv2.dilate(footprint, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    result = surface.copy()
    for channel in range(4):
        image = surface[:, :, channel].copy()
        filled = cv2.inpaint(image, mask, 4, cv2.INPAINT_NS)
        result[:, :, channel][mask != 0] = filled[mask != 0]
    return result


def repair_emission(surface, footprint, localized_ink, regions):
    result = surface.copy()
    old_glow = cv2.dilate(footprint, np.ones((5, 5), dtype=np.uint8))
    for x1, y1, x2, y2 in regions:
        area = np.s_[y1:y2, x1:x2]
        previous = old_glow[area] != 0
        original = surface[area]
        lit = original[:, :, :3][previous]
        if not lit.size:
            raise ValueError("No original emission found at the translated label")
        tint = np.percentile(lit, 95, axis=0)
        ink = localized_ink[area].astype(np.float32)
        strong = ink[ink > 12]
        if not strong.size:
            raise ValueError("No new emission footprint at the translated label")
        opacity = np.clip(ink / float(np.percentile(strong, 85)), 0, 1)
        mask = previous | (ink > 12)
        result[:, :, :3][area][mask] = np.round(tint * opacity[mask, None]).astype(np.uint8)
    return result


def build(work, cleanup, verified, out, groups):
    manifest = json.loads((verified / "IMAGE_PATCH_MANIFEST.json").read_text(encoding="utf-8"))
    clean_manifest = json.loads((cleanup / "IMAGE_PATCH_MANIFEST.json").read_text(encoding="utf-8"))
    clean_files = {f["image_id"]: f for f in clean_manifest["files"]}
    out.mkdir()
    results = []
    for entry in manifest["files"]:
        image_id = entry["image_id"]
        group = groups.get(image_id[:8])
        if group is None:
            continue
        source = work / "images" / (image_id + ".png")
        fixed = verified / entry["path"]
        clean_entry = clean_files[image_id]
        clean = cleanup / clean_entry["path"]
        if sha(fixed) != entry["sha256"] or sha(clean) != clean_entry["sha256"]:
            raise ValueError(f"Color or cleanup texture changed: {image_id}")
        a, b, c = map(pixels, (source, clean, fixed))
        if a.shape != b.shape or a.shape != c.shape:
            raise ValueError("Material textures must retain their original size")
        old, new = region_masks(a, b, c)
        regions = [tuple(map(round, x["box"])) for x in manifest["entries"] if x["image_id"] == image_id]
        for path_id, (prefix, method) in group["channels"].items():
            original = next((work / "images").glob(prefix + "*.png"))
            material = pixels(original)
            if material.shape != a.shape:
                raise ValueError(f"Material coordinates differ: {original}")
            if method == "emission":
                output = repair_emission(material, old, new, regions)
            else:
                output = repair_surface(material, old)
            destination = out / f"{group['file']}-{path_id}.png"
            Image.fromarray(output).save(destination)
            results.append(dict(file=group["file"], id=path_id, image_id=image_id,
                                albedo_sha256=entry["sha256"], source_sha256=sha(original),
                                path=destination.name, sha256=sha(destination), method=method))
    (out / "materials.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("work", "cleanup", "verified", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--environment", action="store_true")
    opt = parser.parse_args()
    build(opt.work, opt.cleanup, opt.verified, opt.out,
          ENVIRONMENT_GROUPS if opt.environment else GROUPS)
