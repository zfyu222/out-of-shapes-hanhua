"""Build an installable Unity asset patch from the validated localization exports."""

import argparse
from collections import defaultdict
import copy
import hashlib
import io
import json
from pathlib import Path

from fontTools import subset
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image
from UnityPy.enums import TextureFormat
from UnityPy.files.SerializedFile import SerializedFile
from UnityPy.streams.EndianBinaryReader import EndianBinaryReader

from extract_text import collect, field_index
from inspect_assets import BUNDLE, DATA, PROJECT, dump_json, load_assets
from road_sign import ATLAS, FIELDS, RoadSign
from unpack_bundle import unpack
from unity_writer import write_asset, write_bundle
from workflow_resource_occurrences import ResourceResolver


FONT = PROJECT.parents[1] / "Tools" / "Fonts" / "NotoSC" / "NotoSansSC-variable.ttf"
BUILTIN = "Resources/unity default resources"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def get_parent(tree, path):
    for step in path[:-1]:
        tree = tree[step]
    return tree, path[-1]


def serialized_tree(obj):
    original = obj.get_raw_data()
    tree = obj.read_typetree()
    if obj.save_typetree(tree) != original:
        raise ValueError(f"Object cannot be round-tripped: {obj.assets_file.name}#{obj.path_id}")
    return tree


def patch_text(assets, inventory, resolver):
    changes = defaultdict(list)
    for row in collect(inventory):
        changes[row["file"], row["id"]].append(row)
    patched = defaultdict(set)
    for (file, path_id), rows in changes.items():
        asset = assets[file]
        obj = asset.objects[path_id]
        original = obj.get_raw_data()
        tree = serialized_tree(obj)
        for row in rows:
            parent, key = get_parent(tree, row["path"])
            current = parent[key]
            if current != row["source"]:
                raise ValueError(f"Archive and extraction differ: {row['resource']}")
            target = resolver.resolve(row["resource"], current)
            if not target.strip():
                raise ValueError(f"Empty translation: {row['resource']}")
            if row.get("display_alias"):
                item = tree[row["path"][0]][row["path"][1]]
                alias = field_index(item, "Display Name")
                if alias is None:
                    item["fields"].append({"title": "Display Name", "value": target, "type": 0,
                                           "typeString": "CustomFieldType_Text"})
                else:
                    item["fields"][alias]["value"] = target
            else:
                parent[key] = target
        if obj.save_typetree(tree) != original:
            patched[file].add(path_id)
    resolver.finish()
    return patched


def patch_sign_fields(assets, signs, resolver, changed):
    for locator in FIELDS:
        file, field = locator.split("#")
        number, label = field.split("/")
        path_id = int(number)
        obj = assets[file].objects[path_id]
        tree = serialized_tree(obj)
        target = resolver.resolve(locator, tree[label])
        if signs.encode(target) != signs.encoded[locator]:
            raise ValueError(f"LED encoding changed for {locator}")
        tree[label] = signs.encoded[locator]
        obj.save_typetree(tree)
        changed[file].add(path_id)
    resolver.finish()


def subset_font(texts):
    chars = {ord(c) for text in texts for c in text if not c.isspace() and ord(c) > 31}
    chars.update(range(32, 127))
    with TTFont(FONT) as variable:
        static = instantiateVariableFont(variable, {"wght": 400})
        if 0x2082 in chars and 0x2082 not in static.getBestCmap():
            # Keep the approved H₂O spelling with a subscript drawn from Noto's 2.
            glyphs = static.getGlyphSet()
            digit = static.getBestCmap()[ord("2")]
            pen = TTGlyphPen(glyphs)
            glyphs[digit].draw(TransformPen(pen, (0.65, 0, 0, 0.65, 0, -90)))
            subscript = pen.glyph()
            name = "two.subscript"
            static.setGlyphOrder([*static.getGlyphOrder(), name])
            static["glyf"][name] = subscript
            subscript.recalcBounds(static["glyf"])
            advance, _ = static["hmtx"][digit]
            static["hmtx"][name] = (round(advance * 0.65), subscript.xMin)
            static["vmtx"][name] = static["vmtx"][digit]
            for table in static["cmap"].tables:
                if table.isUnicode() and digit in table.cmap.values():
                    table.cmap[0x2082] = name
        missing = chars - static.getBestCmap().keys()
        if missing:
            raise ValueError(f"Noto Sans SC missing glyphs: {''.join(map(chr, sorted(missing)))}")
        font = subset.Subsetter()
        font.populate(unicodes=chars)
        font.subset(static)
        output = io.BytesIO()
        static.save(output)
        output.seek(0)
        with TTFont(output) as saved:
            if chars - saved.getBestCmap().keys():
                raise ValueError("Subset font did not preserve the requested character coverage")
        return list(output.getvalue())


def patch_fonts(assets, builtin, texts, changed):
    font_bytes = subset_font(texts)
    main = assets["sharedassets0.assets"]
    reference = main.objects[54]
    fallback_tree = serialized_tree(reference)
    fallback = copy.copy(reference)
    fallback.path_id = max(main.objects) + 1
    fallback_tree["m_Name"] = "Noto Sans SC"
    fallback_tree["m_FontData"] = font_bytes
    fallback_tree["m_FontNames"] = ["Noto Sans SC", "Microsoft YaHei"]
    fallback_tree["m_FallbackFonts"] = []
    fallback_tree["m_KerningValues"] = []
    fallback.save_typetree(fallback_tree)
    main.objects[fallback.path_id] = fallback
    changed[main.name].add(fallback.path_id)
    for file, ids in {
        "sharedassets0.assets": range(54, 60),
        "resources.assets": range(2193, 2212),
        "sharedassets10.assets": [569],
    }.items():
        asset = assets[file]
        external = 0 if asset == main else next(
            i for i, ref in enumerate(asset.externals, 1) if ref.path == main.name
        )
        for path_id in ids:
            obj = asset.objects[path_id]
            tree = serialized_tree(obj)
            if obj.type.name != "Font":
                raise ValueError(f"Expected font: {file}#{path_id}")
            tree["m_FontNames"].extend(["Noto Sans SC", "Microsoft YaHei"])
            tree["m_FallbackFonts"].append({"m_FileID": external, "m_PathID": fallback.path_id})
            obj.save_typetree(tree)
            changed[file].add(path_id)
    default = builtin.objects[10102]
    tree = serialized_tree(default)
    if tree["m_Name"] != "Arial":
        raise ValueError("Default font address changed")
    tree["m_FontData"] = font_bytes
    tree["m_FontNames"] = ["Noto Sans SC", "Arial", "Microsoft YaHei"]
    default.save_typetree(tree)
    changed[BUILTIN].add(default.path_id)


def patch_images(assets, payload, changed, signs):
    manifest = read_json(payload / "IMAGE_PATCH_MANIFEST.json")
    translated = PROJECT / "out-of-shapes_images_text_translated.csv"
    if (manifest["status"] != "ready_for_engine_adapter" or manifest["mode"] != "texture"
            or manifest["translation_csv_sha256"] != sha(translated)):
        raise ValueError("Expected validated same-size texture payload")
    sources_by_image = {}
    for entry in manifest["entries"]:
        existing = sources_by_image.setdefault(entry["image_id"], entry["sources"])
        if existing != entry["sources"]:
            raise ValueError("Conflicting texture sources in verified manifest")
    atlases = set(ATLAS)
    for record in manifest["files"]:
        image_file = payload / record["path"]
        if (sha(image_file) != record["sha256"]
                or record["visual_evidence"]["decision"]["decision"] != "pass"):
            raise ValueError(f"Texture payload changed: {image_file}")
        with Image.open(image_file) as image:
            for source in sources_by_image[record["image_id"]]:
                provenance = source["provenance"]
                file, path_id = provenance["file"], provenance["id"]
                obj = assets[file].objects[path_id]
                if obj.type.name != "Texture2D" or path_id in changed[file]:
                    raise ValueError(f"Unexpected or duplicate texture: {file}#{path_id}")
                texture = obj.parse_as_object()
                if (texture.m_Name != provenance["name"] or
                        image.size != (texture.m_Width, texture.m_Height)):
                    raise ValueError(f"Texture identity or dimensions changed: {file}#{path_id}")
                if (file, path_id) in atlases:
                    signs.apply(path_id, texture, image)
                    atlases.remove((file, path_id))
                else:
                    texture.set_image(image, TextureFormat.RGBA32, mipmap_count=texture.m_MipCount or 1)
                    texture.save()
                changed[file].add(path_id)
    for file, path_id in sorted(atlases):
        texture = assets[file].objects[path_id].parse_as_object()
        signs.apply(path_id, texture, texture.image)
        changed[file].add(path_id)


def validated_text(project, stem):
    source = project / (stem + ".csv")
    target = project / (stem + "_translated.csv")
    approval = read_json(project / "TranslateFiles" / "reports" / "final_validation.json")
    if (approval["status"] != "passed" or approval["source_sha256"] != sha(source)
            or approval["translation_sha256"] != sha(target)):
        raise ValueError(f"{stem} translation does not match final approval")
    return ResourceResolver(source, target, mapping_path=source.with_suffix(".mapping.json"))


def build(output, image_payload):
    resolver = validated_text(PROJECT, "out-of-shapes_text")
    sign_resolver = validated_text(PROJECT / "TranslateFiles" / "led-text", "out-of-shapes_led_text")
    signs = RoadSign({key: sign_resolver.targets[sign_resolver.mapping[key]] for key in FIELDS}, FONT)
    env = load_assets()
    assets = dict(env.files)
    builtin = env.get_cab("unity default resources")
    inventory = read_json(PROJECT / "Work" / "text-final" / "records.json")
    changed = patch_text(assets, inventory, resolver)
    patch_sign_fields(assets, signs, sign_resolver, changed)
    patch_fonts(assets, builtin, resolver.targets, changed)
    patch_images(assets, image_payload, changed, signs)

    output.mkdir(parents=True, exist_ok=False)
    replacements = {}
    for file, ids in changed.items():
        asset = builtin if file == BUILTIN else assets[file]
        member = output / "members" / file
        member.parent.mkdir(parents=True, exist_ok=True)
        write_asset(asset, member)
        with member.open("rb") as stream:
            rebuilt = SerializedFile(EndianBinaryReader(stream), env, name=asset.name)
            if (set(rebuilt.objects) != set(asset.objects)
                    or any(rebuilt.objects[i].get_raw_data() != asset.objects[i].data for i in ids)):
                raise ValueError(f"Rebuilt asset verification failed: {file}")
        if file != BUILTIN:
            replacements[file] = member
        print(file, len(ids), flush=True)

    bundle = output / "payload" / "data.unity3d"
    bundle.parent.mkdir()
    original_members = unpack(DATA / "data.unity3d")
    if any(sha(BUNDLE / name) != original_members[name] for name in replacements):
        raise ValueError("A modified member has a different original in the installed Steam archive")
    members = write_bundle(BUNDLE, replacements, bundle)
    if original_members.keys() != members.keys() or any(
        value != original_members[name] for name, value in members.items()
        if name not in replacements
    ):
        raise ValueError("An unchanged member differs from the installed Steam archive")
    if unpack(bundle) != members:
        raise ValueError("A rebuilt UnityFS member differs from its input")
    default = output / "payload" / BUILTIN
    default.parent.mkdir()
    (output / "members" / BUILTIN).replace(default)
    artifacts = {}
    for relative in ("data.unity3d", BUILTIN):
        artifacts[relative] = {"original": sha(DATA / relative),
                               "updated": sha(output / "payload" / relative)}
    dump_json(output / "build.json", {"files": artifacts, "members": members,
                                     "led_glyph_slots": signs.slots,
                                     "changed_objects": {k: sorted(v) for k, v in changed.items()}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("image_payload", type=Path)
    args = parser.parse_args()
    build(args.output, args.image_payload)
