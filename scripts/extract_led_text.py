"""Extract the LED signs into a supplemental, resource-bound translation project."""

import json

from extract_text import export_occurrences
from inspect_assets import PROJECT, dump_json
from road_sign import FIELDS


def main():
    project = PROJECT / "TranslateFiles" / "led-text"
    project.mkdir(parents=True, exist_ok=True)
    records = json.loads((PROJECT / "Work" / "text-final" / "records.json").read_text(encoding="utf-8"))
    source = project / "out-of-shapes_led_text.csv"
    by_address = {
        f"{row['file']}#{row['id']}/MessageText": row["fields"]["MessageText"]
        for row in records if row.get("script") == "ElectronicRoadSignScript"
    }
    if set(by_address) != set(FIELDS):
        raise ValueError("LED sign resource locations changed")
    occurrences = [dict(resource=key, source=by_address[key]) for key in FIELDS]
    print(export_occurrences(occurrences, source, source.with_suffix(".mapping.json")))
    dump_json(project / "text_context.json", {
        str(i): {"resource": key, "text_type": "剧情场景电子警示牌", "group": "工厂办公室入口",
                 "note": "同款滚动电子牌出现在工厂的两个时段。保留两句强调，译文尽量简短。"}
        for i, key in enumerate(FIELDS, 1)
    })
    (project / "README.md").write_text(
        "# Out of Shapes 电子牌补充工程\n\n"
        "工厂办公室入口有两处相同内容的电子牌。每屏三行，每行最多八个字，显示区域自动翻页。\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
