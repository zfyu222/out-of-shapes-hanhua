"""Check published translation checksums and alignment without loading Unity."""

import csv
import hashlib
import json
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]


def verify(data_dir, stem, report):
    base = PROJECT / data_dir
    mapping = json.loads((base / (stem + ".mapping.json")).read_text(encoding="utf-8-sig"))
    approval = json.loads((PROJECT / report).read_text(encoding="utf-8-sig"))
    target = base / (stem + "_translated.csv")
    with target.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    with target.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    if (approval["status"] != "passed" or checksum != approval["translation_sha256"]
            or len(rows) != approval["records"] or any(len(row) != 1 for row in rows)):
        raise ValueError(f"Translation export differs from the approval: {target}")
    if "regions" in mapping:
        if (mapping["csv_sha256"] != approval["source_sha256"] or mapping["records"] != len(rows)
                or {region["csv_row"] for region in mapping["regions"]} != set(range(1, len(rows) + 1))):
            raise ValueError(f"Image map differs from the approved sources: {target}")
    elif (
            mapping["source_sha256"] != approval["source_sha256"]
            or [row["ordinal"] for row in mapping["records"]] != list(range(1, len(rows) + 1))
            or len({row["resource"] for row in mapping["records"]}) != len(rows)):
        raise ValueError(f"Occurrence map differs from the approved sources: {target}")
    print(f"{stem}: {len(rows)}")


if __name__ == "__main__":
    verify(".", "out-of-shapes_text", "TranslateFiles/reports/final_validation.json")
    verify(".", "out-of-shapes_images_text",
           "TranslateFiles/image-text/TranslateFiles/reports/final_validation.json")
    verify("TranslateFiles/led-text", "out-of-shapes_led_text",
           "TranslateFiles/led-text/TranslateFiles/reports/final_validation.json")
    for name in ("wetfloor", "followup-signs", "street-signs", "office-posters", "environment-final",
                 "factory-signs", "factory-posters"):
        data = f"TranslateFiles/{name}"
        stem = name.replace("-", "_") + "_images_text"
        verify(data, stem, f"{data}/TranslateFiles/reports/final_validation.json")
