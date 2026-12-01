"""Inventory readable Unity assets and export textures for the OCR workflow."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

import UnityPy
from UnityPy.files.SerializedFile import SerializedFile
from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator
from UnityPy.streams.EndianBinaryReader import EndianBinaryReader


PROJECT = Path(__file__).resolve().parents[1]
GAME = PROJECT / "Game"
DATA = GAME / "Out of Shapes_Data"
BUNDLE = PROJECT / "Work" / "unityfs"


def load_assets():
    env = UnityPy.Environment(path=str(BUNDLE))
    for path in sorted(BUNDLE.iterdir()):
        if path.suffix == ".assets" or re.fullmatch(r"level\d+|globalgamemanagers", path.name):
            asset = SerializedFile(EndianBinaryReader(str(path)), env, name=path.name)
            env.register_cab(path.name, asset)
            env.files[path.name] = asset
    for path in DATA.glob("*.resource"):
        env.register_cab(path.name, EndianBinaryReader(str(path)))
    for path in (DATA / "Resources" / "unity default resources",
                 BUNDLE / "Resources" / "unity_builtin_extra"):
        env.register_cab(path.name, SerializedFile(EndianBinaryReader(str(path)), env, name=path.name))
    env.typetree_generator = TypeTreeGenerator("2019.2.21f1")
    env.typetree_generator.load_local_dll_folder(str(DATA / "Managed"))
    return env


def dump_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")


def inspect(env, output, mode):
    output.mkdir(parents=True, exist_ok=False)
    textures = output / "textures"
    if mode == "images":
        textures.mkdir()
    classes = Counter()
    errors = []
    records = []
    script_cache = {}
    for file, asset in env.files.items():
        previous = len(records)
        for obj in asset.objects.values():
            kind = obj.type.name
            locator = {"file": file, "id": obj.path_id, "type": kind}
            try:
                if mode == "images":
                    if kind != "Texture2D":
                        continue
                    texture = obj.parse_as_object()
                    classes[texture.m_TextureFormat] += 1
                    name = texture.m_Name
                    safe = re.sub(r"[^a-zA-Z0-9._-]", "_", name)[:80]
                    filename = f"{file}__{obj.path_id}__{safe}.png"
                    locator.update(name=name, image=filename, size=[texture.m_Width, texture.m_Height])
                    if min(texture.m_Width, texture.m_Height) < 8:
                        locator["skipped"] = "dimension_below_8"
                    else:
                        texture.image.convert("RGBA").save(textures / filename, compress_level=1)
                    records.append(locator)
                    continue
                if kind == "MonoBehaviour":
                    header = obj.parse_monobehaviour_head()
                    script_id = (file, header.m_Script.m_FileID, header.m_Script.m_PathID)
                    if script_id not in script_cache:
                        script_cache[script_id] = (
                            header.m_Script.deref_parse_as_object().m_ClassName
                            if header.m_Script.m_PathID else ""
                        )
                    script = script_cache[script_id]
                    classes[script] += 1
                    locator["script"] = script
                    if script not in {
                        "DialogueDatabase", "TextMeshPro", "TextMeshProUGUI", "Text", "Dropdown",
                        "HorizontalSelector", "MainPanelManager", "TooltipContent", "LocalizedText",
                        "LocalizedTextTable", "TextTable", "Selector", "ProximitySelector",
                        "SaveHelper", "DialogueSystemController", "ElectronicRoadSignScript",
                        "Usable", "StandardUIQuestLogWindow", "UnityGUIQuestLogWindow",
                        "StandardUIQuestTracker", "StandardUISelectorElements", "StandardDialogueUI",
                        "UnityUIDialogueUI", "BarkUI", "UnityUIBarkUI", "StandardUIBarkUI",
                    }:
                        continue
                    locator.update(script=script, fields=obj.read_typetree())
                    if header.m_GameObject.m_PathID:
                        locator["object_name"] = header.m_GameObject.deref_parse_as_object().m_Name
                elif kind == "QualitySettings":
                    locator["fields"] = obj.read_typetree()
                elif kind in {"TextAsset", "TextMesh", "VideoClip"}:
                    data = obj.parse_as_object()
                    locator["name"] = getattr(data, "m_Name", "")
                    if kind == "TextAsset":
                        script = data.m_Script
                        locator["text"] = script if isinstance(script, str) else script.decode("utf-8", "replace")
                    if kind == "TextMesh":
                        locator["text"] = data.m_Text
                        locator["object_name"] = data.m_GameObject.deref_parse_as_object().m_Name
                else:
                    continue
                records.append(locator)
            except Exception as error:
                errors.append(dict(locator, error=str(error)))
        print(file, len(asset.objects), len(records) - previous, flush=True)
    dump_json(output / "records.json", records)
    dump_json(output / "errors.json", errors)
    dump_json(output / "classes.json", classes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["text", "images"])
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    inspect(load_assets(), args.output, args.mode)
