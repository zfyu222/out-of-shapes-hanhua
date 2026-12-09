"""Build an installable Unity asset patch from the validated localization exports."""

import argparse
from collections import defaultdict
import copy
import hashlib
import io
import json
from pathlib import Path
import shutil

from fontTools import subset
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from PIL import Image, ImageChops
from UnityPy.enums import TextureFormat
from UnityPy.files.SerializedFile import SerializedFile
from UnityPy.streams.EndianBinaryReader import EndianBinaryReader

from extract_text import collect, field_index
from inspect_assets import BUNDLE, DATA, PROJECT, dump_json, load_assets
from legacy_ui import (MENU_SCALERS, QUEST_CONTROLS, QUEST_POPUPS, patch_dialogue,
                       patch_legacy_followup, patch_quest_controls, patch_quest_skin, quest_labels)
from road_sign import ATLAS, FIELDS, RoadSign
from unpack_bundle import unpack
from unity_writer import write_asset, write_bundle
from workflow_resource_occurrences import ResourceResolver


FONT = PROJECT.parents[1] / "Tools" / "Fonts" / "NotoSC" / "NotoSansSC-variable.ttf"
BUILTIN = "Resources/unity default resources"
SUBTITLE_ASSET = "sharedassets0.assets"
WETFLOOR_ASSET = "sharedassets1.assets"
WETFLOOR = PROJECT / "TranslateFiles" / "wetfloor"
FOLLOWUP_SIGNS = PROJECT / "TranslateFiles" / "followup-signs"
SIGN_TARGETS = {("sharedassets2.assets", 230), ("sharedassets2.assets", 464), ("sharedassets3.assets", 25)}
OFFICE_POSTERS = PROJECT / "TranslateFiles" / "office-posters"
OFFICE_TARGETS = {("sharedassets10.assets", 376), ("sharedassets10.assets", 257),
                  ("sharedassets5.assets", 107), ("sharedassets5.assets", 87),
                  ("sharedassets8.assets", 151), ("sharedassets11.assets", 21)}
STREET_SIGNS = PROJECT / "TranslateFiles" / "street-signs"
STREET_MATERIALS = {
    ("sharedassets2.assets", 383): {300: "surface", 416: "emission"},
    ("sharedassets10.assets", 186): {206: "surface", 237: "surface"},
    ("sharedassets19.assets", 218): {233: "surface"},
}
ENVIRONMENT_TEXT = PROJECT / "TranslateFiles" / "environment-final"
ENVIRONMENT_TARGETS = {
    ("sharedassets5.assets", 85), ("sharedassets5.assets", 99), ("sharedassets5.assets", 100),
    ("sharedassets5.assets", 107), ("sharedassets5.assets", 87), ("sharedassets10.assets", 376),
    ("sharedassets11.assets", 21), ("sharedassets12.assets", 119), ("sharedassets12.assets", 132),
    ("sharedassets14.assets", 68), ("sharedassets15.assets", 31), ("sharedassets19.assets", 264),
    ("sharedassets19.assets", 286), ("sharedassets19.assets", 305), ("sharedassets8.assets", 104),
    ("sharedassets4.assets", 23),
}
ENVIRONMENT_MATERIALS = {("sharedassets15.assets", 31): {27: "surface"}}
FACTORY_SIGNS = PROJECT / "TranslateFiles" / "factory-signs"
FACTORY_TARGETS = {("sharedassets2.assets", 246), ("sharedassets2.assets", 480),
                   ("sharedassets2.assets", 493), ("sharedassets4.assets", 30)}
FACTORY_POSTERS = PROJECT / "TranslateFiles" / "factory-posters"
FACTORY_POSTER_TARGETS = {("sharedassets2.assets", 287), ("sharedassets2.assets", 447),
                          ("sharedassets4.assets", 19), ("sharedassets4.assets", 24),
                          ("sharedassets4.assets", 31)}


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


def patch_subtitle(asset):
    ui = asset.objects[735].read_typetree()
    lines = [ui["dialogue"][speaker]["line"] for speaker in ("npcSubtitle", "pcSubtitle")]
    root = asset.objects[734].read_typetree()
    if (ui["guiRoot"] != {"m_FileID": 0, "m_PathID": 734}
            or root["guiSkin"] != {"m_FileID": 0, "m_PathID": 715}
            or any(line != {"m_FileID": 0, "m_PathID": 727} for line in lines)):
        raise ValueError("Dialogue subtitle references changed")
    changed = patch_dialogue(asset, serialized_tree)
    patch_quest_skin(asset, serialized_tree)
    return changed | {716}


def rebuild_layout(output, baseline, wetfloor, *, followup=False, member_bases=(), signs=None,
                   art_only=False, office_posters=None, street_signs=None, street_materials=None,
                   environment_text=None, environment_materials=None, factory_signs=None,
                   factory_posters=None):
    report = read_json(baseline / "build.json")
    if unpack(baseline / "payload/data.unity3d") != report["members"]:
        raise ValueError("Baseline archive differs from its verified member list")
    env = load_assets()
    labels = None if art_only else quest_labels(validated_text(PROJECT, "out-of-shapes_text"))
    output.mkdir(parents=True)
    (output / "members").mkdir()
    replacements = {}
    for file in report["changed_objects"]:
        if file == BUILTIN:
            continue
        for layer in (baseline, *member_bases):
            source = layer / "members" / file
            if source.is_file():
                if sha(source) != report["members"][file]:
                    raise ValueError(f"Baseline member differs from its verified checksum: {file}")
                replacements[file] = source
                break
        else:
            raise ValueError(f"Missing modified baseline member: {file}")
    patched = {}
    names = set() if art_only else {SUBTITLE_ASSET, *QUEST_CONTROLS}
    if followup:
        names.update(MENU_SCALERS | QUEST_POPUPS)
    if wetfloor:
        names.add(WETFLOOR_ASSET)
    sign_targets = verified_sign_targets(signs) if signs else {}
    office_stem = "office_posters_images_text"
    office_targets = (verified_texture_targets(office_posters, OFFICE_POSTERS, office_stem, OFFICE_TARGETS)
                      if office_posters else {})
    street_stem = "street_signs_images_text"
    street_targets = (verified_texture_targets(street_signs, STREET_SIGNS, street_stem, STREET_MATERIALS.keys())
                      if street_signs else {})
    companions = material_targets(street_signs, street_materials, STREET_MATERIALS) if street_signs else {}
    environment_stem = "environment_final_images_text"
    environment_targets = (verified_texture_targets(environment_text, ENVIRONMENT_TEXT, environment_stem,
                                                     ENVIRONMENT_TARGETS) if environment_text else {})
    environment_companions = (material_targets(environment_text, environment_materials,
                                               ENVIRONMENT_MATERIALS) if environment_text else {})
    factory_patches = (
        (factory_signs, FACTORY_SIGNS, "factory_signs_images_text", FACTORY_TARGETS),
        (factory_posters, FACTORY_POSTERS, "factory_posters_images_text", FACTORY_POSTER_TARGETS),
    )
    factory_by_member = defaultdict(list)
    for payload, project, stem, allowed in factory_patches:
        if payload:
            for member, expected in verified_texture_targets(payload, project, stem, allowed).items():
                factory_by_member[member].append((payload, expected, project, stem))
    names.update(sign_targets)
    names.update(office_targets)
    names.update(street_targets)
    names.update(environment_targets)
    names.update(factory_by_member)
    for name in sorted(names):
        previous = replacements.get(name, BUNDLE / name)
        if sha(previous) != report["members"][name]:
            raise ValueError(f"Baseline member differs from its verified checksum: {name}")
        destination = output / "members" / name
        with previous.open("rb") as stream:
            asset = SerializedFile(EndianBinaryReader(stream), env, name=name)
            if art_only:
                changed = set()
            elif name == WETFLOOR_ASSET:
                changed = patch_wetfloor(asset, wetfloor)
            elif followup:
                changed = patch_legacy_followup(asset, labels, serialized_tree)
            elif name == SUBTITLE_ASSET:
                changed = patch_subtitle(asset)
            elif name in QUEST_CONTROLS:
                changed = patch_quest_controls(asset, labels, serialized_tree)
            else:
                changed = set()
            if name in sign_targets:
                changed.update(patch_followup_signs(asset, signs, sign_targets[name]))
            if name in office_targets:
                changed.update(patch_verified_textures(asset, office_posters, office_targets[name],
                                                       OFFICE_POSTERS, office_stem))
            if name in street_targets:
                changed.update(patch_verified_textures(asset, street_signs, street_targets[name],
                                                       STREET_SIGNS, street_stem))
                changed.update(patch_material_maps(asset, street_materials, companions[name]))
            if name in environment_targets:
                changed.update(patch_verified_textures(asset, environment_text, environment_targets[name],
                                                       ENVIRONMENT_TEXT, environment_stem,
                                                       original_assets=env.files))
                changed.update(patch_material_maps(asset, environment_materials,
                                                   environment_companions.get(name, ())))
            for payload, expected, project, stem in factory_by_member.get(name, ()):
                changed.update(patch_verified_textures(asset, payload, expected, project, stem,
                                                       original_assets=env.files))
            write_asset(asset, destination)
            with destination.open("rb") as written:
                actual = SerializedFile(EndianBinaryReader(written), env, name=name)
                if actual.objects.keys() != asset.objects.keys() or any(
                    obj.get_raw_data() != (asset.objects[id_].data if id_ in changed
                                           else asset.objects[id_].get_raw_data())
                    for id_, obj in actual.objects.items()
                ):
                    raise ValueError(f"Layout rebuild changed unrelated objects: {name}")
        replacements[name] = destination
        patched[name] = changed
    payload = output / "payload"
    payload.mkdir()
    bundle = payload / "data.unity3d"
    members = write_bundle(BUNDLE, replacements, bundle)
    expected = {**report["members"], **{name: sha(replacements[name]) for name in patched}}
    if members != expected or unpack(bundle) != expected:
        raise ValueError("Layout rebuild changed unrelated archive members")
    font = payload / BUILTIN
    font.parent.mkdir()
    shutil.copyfile(baseline / "payload" / BUILTIN, font)
    if sha(font) != report["files"][BUILTIN]["updated"]:
        raise ValueError("Baseline font differs from its verified checksum")
    report["files"]["data.unity3d"]["updated"] = sha(bundle)
    report["members"] = members
    for name, changed in patched.items():
        report["changed_objects"][name] = sorted(set(report["changed_objects"].get(name, ())) | changed)
    report["art_update" if art_only else "layout_update"] = {
        name: sorted(ids) for name, ids in patched.items()
    }
    dump_json(output / "build.json", report)


def material_targets(color_payload, material_payload, groups):
    manifest = read_json(color_payload / "IMAGE_PATCH_MANIFEST.json")
    checksums = {record["image_id"]: record["sha256"] for record in manifest["files"]}
    expected = {}
    for entry in manifest["entries"]:
        for source in entry["sources"]:
            provenance = source["provenance"]
            file = provenance["file"]
            for channel, method in groups.get((file, provenance["id"]), {}).items():
                expected[file, channel] = (entry["image_id"], checksums[entry["image_id"]], method)
    companions = defaultdict(list)
    actual = set()
    records = read_json(material_payload / "materials.json") if material_payload else []
    for record in records:
        file, channel = record["file"], record["id"]
        key = (file, channel)
        if (key in actual or expected.get(key) != (record["image_id"], record["albedo_sha256"], record["method"])
                or record["path"] != f"{file}-{channel}.png"
                or sha(material_payload / record["path"]) != record["sha256"]):
            raise ValueError(f"Material map does not match approved albedo: {file}#{channel}")
        actual.add(key)
        companions[file].append(record)
    if actual != expected.keys():
        raise ValueError("Approved sign textures are missing required material maps")
    return companions


def patch_material_maps(asset, payload, records):
    changed = set()
    for record in records:
        obj = asset.objects[record["id"]]
        if obj.type.name != "Texture2D":
            raise ValueError(f"Expected material texture for {record['path']}")
        texture = obj.parse_as_object()
        with Image.open(payload / record["path"]) as image:
            if image.mode != "RGBA" or image.size != (texture.m_Width, texture.m_Height):
                raise ValueError(f"Expected original dimensions and packed RGBA for {record['path']}")
            texture.set_image(image, TextureFormat.RGBA32, mipmap_count=texture.m_MipCount or 1)
            texture.save()
        changed.add(obj.path_id)
    return changed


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


def changed_pixels(first, second):
    r, g, b, a = ImageChops.difference(first, second).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b, a))


def merge_texture(original, installed, localized):
    """Apply only pixels changed by the new patch, preserving past atlas edits."""
    original = original.convert("RGBA")
    installed = installed.convert("RGBA")
    localized = localized.convert("RGBA")
    if original.size != installed.size or localized.size != original.size:
        raise ValueError("Cannot merge textures with different dimensions")
    mask = changed_pixels(original, localized).point(lambda v: 255 if v else 0)
    previous = changed_pixels(original, installed)
    different = changed_pixels(localized, installed)
    if ImageChops.multiply(mask, ImageChops.darker(previous, different)).getbbox():
        raise ValueError("The new localization overlaps a different installed texture patch")
    return Image.composite(localized, installed, mask)


def patch_images(assets, payload, changed, signs=None, translated=None, only_file=None,
                 original_assets=None):
    manifest = read_json(payload / "IMAGE_PATCH_MANIFEST.json")
    if translated is None:
        translated = PROJECT / "out-of-shapes_images_text_translated.csv"
    if (manifest["status"] != "ready_for_engine_adapter" or manifest["mode"] != "texture"
            or manifest["translation_csv_sha256"] != sha(translated)):
        raise ValueError("Expected validated same-size texture payload")
    sources_by_image = {}
    for entry in manifest["entries"]:
        existing = sources_by_image.setdefault(entry["image_id"], entry["sources"])
        if existing != entry["sources"]:
            raise ValueError("Conflicting texture sources in verified manifest")
    atlases = set(ATLAS) if signs else set()
    for record in manifest["files"]:
        image_file = payload / record["path"]
        if (sha(image_file) != record["sha256"]
                or record["visual_evidence"]["decision"]["decision"] != "pass"):
            raise ValueError(f"Texture payload changed: {image_file}")
        with Image.open(image_file) as image:
            for source in sources_by_image[record["image_id"]]:
                provenance = source["provenance"]
                file, path_id = provenance["file"], provenance["id"]
                if only_file is not None and file != only_file:
                    continue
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
                    localized = image
                    if original_assets is not None:
                        original = original_assets[file].objects[path_id].parse_as_object()
                        localized = merge_texture(original.image, texture.image, image)
                    texture.set_image(localized, TextureFormat.RGBA32, mipmap_count=texture.m_MipCount or 1)
                    texture.save()
                changed[file].add(path_id)
    for file, path_id in sorted(atlases):
        texture = assets[file].objects[path_id].parse_as_object()
        signs.apply(path_id, texture, texture.image)
        changed[file].add(path_id)


def patch_wetfloor(asset, payload):
    source = WETFLOOR / "wetfloor_images_text.csv"
    translated = WETFLOOR / "wetfloor_images_text_translated.csv"
    approval = read_json(WETFLOOR / "TranslateFiles/reports/final_validation.json")
    if (approval["status"] != "passed" or approval["source_sha256"] != sha(source)
            or approval["translation_sha256"] != sha(translated)):
        raise ValueError("Wet-floor translation does not match final approval")
    changed = defaultdict(set)
    patch_images({asset.name: asset}, payload, changed, translated=translated)
    if changed != {WETFLOOR_ASSET: {87, 88}}:
        raise ValueError("Expected both wet-floor albedo LODs and no other texture")
    return changed[asset.name]


def verified_sign_targets(payload):
    return verified_texture_targets(payload, FOLLOWUP_SIGNS, "followup_signs_images_text", SIGN_TARGETS)


def verified_texture_targets(payload, project, stem, allowed):
    approval = read_json(project / "TranslateFiles/reports/final_validation.json")
    if (approval["status"] != "passed" or approval["source_sha256"] != sha(project / (stem + ".csv"))
            or approval["translation_sha256"] != sha(project / (stem + "_translated.csv"))):
        raise ValueError(f"{stem} does not match final approval")
    manifest = read_json(payload / "IMAGE_PATCH_MANIFEST.json")
    entries = {(s["provenance"]["file"], s["provenance"]["id"])
               for row in manifest["entries"] for s in row["sources"]}
    if not entries or not entries <= allowed:
        raise ValueError(f"Unexpected texture for {stem}")
    names = defaultdict(set)
    for file, id_ in entries:
        names[file].add(id_)
    return names


def patch_followup_signs(asset, payload, expected):
    return patch_verified_textures(asset, payload, expected, FOLLOWUP_SIGNS, "followup_signs_images_text")


def patch_verified_textures(asset, payload, expected, project, stem, *, original_assets=None):
    changed = defaultdict(set)
    patch_images({asset.name: asset}, payload, changed,
                 translated=project / (stem + "_translated.csv"),
                 only_file=asset.name, original_assets=original_assets)
    if changed != {asset.name: expected}:
        raise ValueError(f"Verified texture set changed: {asset.name}")
    return changed[asset.name]


def validated_text(project, stem):
    source = project / (stem + ".csv")
    target = project / (stem + "_translated.csv")
    approval = read_json(project / "TranslateFiles" / "reports" / "final_validation.json")
    if (approval["status"] != "passed" or approval["source_sha256"] != sha(source)
            or approval["translation_sha256"] != sha(target)):
        raise ValueError(f"{stem} translation does not match final approval")
    return ResourceResolver(source, target, mapping_path=source.with_suffix(".mapping.json"))


def build(output, image_payload, wetfloor, signs_payload):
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
    changed[SUBTITLE_ASSET].update(patch_subtitle(assets[SUBTITLE_ASSET]))
    labels = quest_labels(resolver)
    for name in QUEST_CONTROLS:
        changed[name].update(patch_quest_controls(assets[name], labels, serialized_tree))
    for name in sorted(MENU_SCALERS | QUEST_POPUPS):
        changed[name].update(patch_legacy_followup(assets[name], labels, serialized_tree))
    if wetfloor:
        changed[WETFLOOR_ASSET].update(patch_wetfloor(assets[WETFLOOR_ASSET], wetfloor))
    if signs_payload:
        for name, expected in verified_sign_targets(signs_payload).items():
            changed[name].update(patch_followup_signs(assets[name], signs_payload, expected))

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
    parser.add_argument("image_payload", type=Path, nargs="?")
    parser.add_argument("--layout-from", type=Path)
    parser.add_argument("--audit-from", type=Path)
    parser.add_argument("--art-from", type=Path)
    parser.add_argument("--member-base", type=Path, action="append", default=[])
    parser.add_argument("--wetfloor", type=Path)
    parser.add_argument("--signs", type=Path)
    parser.add_argument("--office-posters", type=Path)
    parser.add_argument("--street-signs", type=Path)
    parser.add_argument("--street-materials", type=Path)
    parser.add_argument("--environment-text", type=Path)
    parser.add_argument("--environment-materials", type=Path)
    parser.add_argument("--factory-signs", type=Path)
    parser.add_argument("--factory-posters", type=Path)
    args = parser.parse_args()
    if sum(x is not None for x in (args.layout_from, args.audit_from, args.art_from, args.image_payload)) != 1:
        parser.error("Provide an image payload for a full build, --layout-from, --audit-from, or --art-from")
    extra_art = (args.office_posters, args.street_signs, args.environment_text, args.factory_signs,
                 args.factory_posters)
    if args.art_from and (args.wetfloor or not any((args.signs, *extra_art))):
        parser.error("--art-from expects at least one verified texture payload")
    if any(extra_art) and not args.art_from:
        parser.error("Additional texture payloads require --art-from")
    if bool(args.street_signs) != bool(args.street_materials):
        parser.error("--street-signs and --street-materials must be used together")
    if args.environment_materials and not args.environment_text:
        parser.error("--environment-materials requires --environment-text")
    baseline = args.layout_from or args.audit_from or args.art_from
    if baseline:
        rebuild_layout(args.output, baseline, args.wetfloor, followup=bool(args.audit_from),
                       member_bases=args.member_base, signs=args.signs, art_only=bool(args.art_from),
                       office_posters=args.office_posters, street_signs=args.street_signs,
                       street_materials=args.street_materials, environment_text=args.environment_text,
                       environment_materials=args.environment_materials, factory_signs=args.factory_signs,
                       factory_posters=args.factory_posters)
    else:
        build(args.output, args.image_payload, args.wetfloor, args.signs)
