"""Export player-visible fields with resource addresses and dialogue context."""

import argparse
import json
from pathlib import Path
import re
import sys

from inspect_assets import PROJECT, dump_json

sys.path.insert(0, str(PROJECT.parents[1] / "Tools" / "localization"))
from workflow_resource_occurrences import export_occurrences


UI_FIELDS = {
    "Text": ("m_Text",),
    "TextMeshPro": ("m_text",),
    "TextMeshProUGUI": ("m_text",),
    "Selector": ("defaultUseMessage", "tooFarMessage"),
    "Usable": ("overrideName", "overrideUseMessage"),
    "SaveHelper": ("emptySlotText", "quickSaveSummaryText"),
    "StandardUIQuestLogWindow": ("noActiveQuestsText", "noCompletedQuestsText"),
    "UnityGUIQuestLogWindow": ("noActiveQuestsText", "noCompletedQuestsText"),
    "TooltipContent": ("title", "description"),
}
TEMPLATE_LABELS = {"Option A", "Bark Text", "GAME\nTITLE"}
DISPLAY_VARIABLES = {"buddy", "CEO1", "CEO2"}


def field_index(asset, title):
    return next((i for i, f in enumerate(asset["fields"]) if f["title"] == title), None)


def field_value(asset, title):
    index = field_index(asset, title)
    return asset["fields"][index]["value"] if index is not None else ""


def human_text(value):
    return isinstance(value, str) and (
        re.search(r"[A-Za-z]", value) or value.strip() == "???"
    ) and not re.fullmatch(r"\s*(?:\d+\s*[xX]\s*\d+|\[var=[^\]]+\])\s*", value)


def collect(inventory):
    rows = []

    def add(record, path, value, kind, group, speaker=None, note=None, display_alias=False):
        if not human_text(value):
            return
        address = f"{record['file']}#{record['id']}/" + "/".join(map(str, path))
        row = {"resource": address, "source": value, "path": path, "file": record["file"],
               "id": record["id"], "text_type": kind, "group": group}
        if speaker:
            row["speaker"] = speaker
        if note:
            row["note"] = note
        if display_alias:
            row["display_alias"] = True
        rows.append(row)

    for record in inventory:
        fields = record.get("fields", {})
        script = record.get("script")
        if record["type"] == "QualitySettings":
            for index, option in enumerate(fields["m_QualitySettings"]):
                add(record, ["m_QualitySettings", index, "name"], option["name"],
                    "画质设置", "系统画质档位", note="设置中运行时生成的实际画质选项")
            continue
        if script == "DialogueDatabase":
            actors = {a["id"]: field_value(a, "Name") for a in fields["actors"]}
            for index, conversation in enumerate(fields["conversations"]):
                title = field_value(conversation, "Title")
                scene = re.split(r"\s+-\s+", title, maxsplit=1)[0] if " - " in title else "独立对话"
                group = f"对白 / {scene.casefold()}"
                for entry_index, entry in enumerate(conversation["dialogueEntries"]):
                    speaker = actors.get(int(field_value(entry, "Actor")))
                    listener = actors.get(int(field_value(entry, "Conversant")))
                    note = f"{title}，节点 {entry['id']}，交谈对象 {listener or '未指定'}。"
                    for name, kind in (("Dialogue Text", "对白"), ("Menu Text", "玩家选项")):
                        n = field_index(entry, name)
                        if n is not None:
                            add(record, ["conversations", index, "dialogueEntries", entry_index,
                                         "fields", n, "value"],
                                entry["fields"][n]["value"], kind, group, speaker, note)
            for category, kind in (("actors", "角色显示名"), ("items", "任务或道具"),
                                   ("variables", "动态角色名")):
                for index, item in enumerate(fields[category]):
                    label = field_value(item, "Name")
                    for n, field in enumerate(item["fields"]):
                        title = field["title"]
                        if category == "variables":
                            if label not in DISPLAY_VARIABLES or title != "Initial Value":
                                continue
                        elif title != "Name" and not (
                            category == "items" and (
                                title in {"Description", "Success_Description", "Failure_Description"}
                                or re.fullmatch(r"Entry \d+", title)
                            )
                        ):
                            continue
                        add(record, [category, index, "fields", n, "value"], field["value"],
                            kind, "对白数据库显示字段", note=f"{label} / {title}",
                            display_alias=title == "Name")
            continue
        name = record.get("object_name", "")
        group = f"{record['file']} 界面与场景"
        for field in UI_FIELDS.get(script, ()):
            value = fields.get(field)
            if script == "Text" and isinstance(value, str):
                if value.strip() in TEMPLATE_LABELS or (value.strip() == "Name" and name == "Name Text"):
                    continue
                if name.startswith("ArtCredits") and not value.strip().startswith(
                    ("PATREON DONORS", "LICENSED STOCK IMAGES")
                ):
                    continue
            note = name
            if re.search(r"credit|actor|tester|qa|voiceover|violin", name, re.IGNORECASE):
                note += "（保留署名、用户名及第三方作品名，仅翻译栏目或角色称呼）"
            add(record, [field], value, "界面或场景文字", group, note=note)
        if script == "Dropdown" and name in {"GraphicsQualityDropdown", "LanguageDropdown"}:
            for index, option in enumerate(fields["m_Options"]["m_Options"]):
                add(record, ["m_Options", "m_Options", index, "m_Text"], option["m_Text"],
                    "设置选项", group, note=name)
        for field in {"HorizontalSelector": ("elements",), "MainPanelManager": ("titles",)}.get(script, ()):
            for index, value in enumerate(fields[field]):
                add(record, [field, index], value, "界面选项", group, note=name)
    return rows


def write_context(rows):
    context = {}
    for ordinal, row in enumerate(rows, start=1):
        context[str(ordinal)] = {
            k: row[k] for k in ("resource", "group", "speaker", "text_type", "note") if k in row
        }
    dump_json(PROJECT / "TranslateFiles" / "text_context.json", context)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--context-only", action="store_true")
    args = parser.parse_args()
    (PROJECT / "TranslateFiles").mkdir(exist_ok=True)
    source = PROJECT / "out-of-shapes_text.csv"
    rows = collect(json.loads(args.inventory.read_text(encoding="utf-8")))
    if args.context_only:
        from workflow_resource_occurrences import column
        mapping = json.loads(source.with_suffix(".mapping.json").read_text(encoding="utf-8"))
        if (column(source) != [row["source"] for row in rows]
                or [row["resource"] for row in mapping["records"]] != [row["resource"] for row in rows]):
            raise ValueError("Context differs from the established source and mapping")
    else:
        export_occurrences(rows, source, source.with_suffix(".mapping.json"))
    write_context(rows)
    print(f"{len(rows)} player-visible fields")
