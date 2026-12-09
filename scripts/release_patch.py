"""Stage and archive the Windows Steam release from a verified local build."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZIP_DEFLATED, ZipFile

from inspect_assets import PROJECT, dump_json
from build_patch import read_json, sha


WORKSPACE = PROJECT.parents[1]
SHARED = WORKSPACE / ".agents/skills/game-release-patch/scripts"
DECODER_SHA = "732980d52f9220dc81817ccdd0c295eadce8a0048a24c2a771a73f791ac824e9"
GAME_EXE = "Out of Shapes.exe"
VERSION = "Steam Build 5116474"
PLATFORM = "Windows（64 位）"
SUPPLEMENTAL_TRANSLATIONS = (
    "wetfloor", "followup-signs", "street-signs", "office-posters", "environment-final",
    "factory-signs", "factory-posters",
)
DISTRIBUTION = {
    "Out of Shapes_Data/data.unity3d": "bundle-stream.vcdiff",
    "Out of Shapes_Data/Resources/unity default resources": "unity-font.vcdiff",
}


def replace_once(script, old, new):
    if script.count(old) != 1:
        raise ValueError(f"Shared player installer changed at: {old}")
    return script.replace(old, new)


def player_installer():
    script = (SHARED / "player_installer.ps1").read_text(encoding="utf-8-sig")
    fragment = Path(__file__).with_name("release_materialize.ps1").read_text(encoding="utf-8")
    script = replace_once(script, "    $manifest=Get-Content", """    if ((Digest (Within $root $ManifestPath)) -ne $config.manifest_sha256) {
        throw '补丁清单不完整，请重新解压。'
    }
    $manifest=Get-Content""")
    script = replace_once(script,
        "            if((Digest (Within $root $file.archive_path)) -ne $file.sha256) "
        "{ throw '补丁文件不完整，请重新解压。' }\n", "")
    script = replace_once(script, "        $records=[Collections.Generic.List[object]]::new()",
        """        $deltaStage=Within $stateDir ('delta-'+[Guid]::NewGuid().ToString('N'))
        $null=New-Item -ItemType Directory -Path $deltaStage
""" + fragment + "\n        $records=[Collections.Generic.List[object]]::new()")
    script = replace_once(script,
        "            CopyChecked (Within $root $file.archive_path) (Within $root $file.path) $file.sha256",
        """            $target=Within $root $file.path
            if ($materialized.ContainsKey($file.path)) {
                CopyChecked $materialized[$file.path] $target $file.sha256
            } elseif ((Digest $target) -ne $file.sha256) {
                throw ('游戏文件在安装期间发生变化：' + $file.path)
            }""")
    return replace_once(script, "finally { if($lock) { $lock.Dispose() } }", """finally {
    try {
        if ($deltaStage -and [IO.Directory]::Exists($deltaStage)) {
            foreach ($file in $manifest.files) {
                [IO.File]::Delete((Within $deltaStage ($file.id + '.bin')))
            }
            [IO.File]::Delete((Within $deltaStage 'original.raw'))
            [IO.File]::Delete((Within $deltaStage 'updated.raw'))
            [IO.Directory]::Delete($deltaStage)
        }
    } finally { if ($lock) { $lock.Dispose() } }
}""")


def stage(output, trial, inputs, decoder, version="1.0"):
    if sha(decoder) != DECODER_SHA:
        raise ValueError("Unexpected xdelta 3.2.2 binary")
    build = read_json(trial / "build.json")
    receipt = read_json(trial / "installed.json")
    if receipt["status"] != "installed" or build["files"] != receipt["files"]:
        raise ValueError("Local install must match the verified test build")
    output.mkdir()
    (output / "汉化文件").mkdir()
    helpers = output / "汉化工具"
    helpers.mkdir()
    rows = []
    for index, (target, filename) in enumerate(DISTRIBUTION.items()):
        relative = target.split("/", 1)[1]
        checksums = build["files"][relative]
        if (sha(trial / "payload" / relative) != checksums["updated"]
                or sha(Path(receipt["game_data"]) / relative) != checksums["updated"]
                or sha(Path(receipt["backup"]) / relative) != checksums["original"]):
            raise ValueError(f"Test payload, installation, or backup changed: {target}")
        delta = "汉化文件/" + filename
        staged = output / delta
        shutil.copyfile(inputs / filename, staged)
        codec = "unityfs-stream" if relative == "data.unity3d" else "file"
        rows.append(dict(id=str(index), path=target, sha256=checksums["updated"], codec=codec,
            source_sha256=checksums["original"], archive_path=delta, archive_sha256=sha(staged),
            size=staged.stat().st_size))
    manifest = output / "PATCH_MANIFEST.json"
    dump_json(manifest, dict(archive=f"失形_子非鱼汉化{version}.zip", version=version, game_version=VERSION,
        platform=PLATFORM, install_mode="vcdiff", files=rows))
    codec_files = {
        "ReleaseBundleCodec.cs": Path(__file__).with_name("ReleaseBundleCodec.cs"),
        **{name: inputs / name for name in ("bundle-prefix.bin", "lz4-local.dll")},
    }
    tail_recipe = inputs / "bundle-tail.bin"
    if tail_recipe.is_file():
        codec_files[tail_recipe.name] = tail_recipe
    for name, source in codec_files.items():
        shutil.copyfile(source, helpers / name)
    config = dict(exe=GAME_EXE, exe_sha256=sha(PROJECT / "Game" / GAME_EXE), steam_app_id=1308240,
        strict_original_hashes=True, legacy=[], preserve_on_retire=[], decoder_sha256=DECODER_SHA,
        codec_sha256={name: sha(helpers / name) for name in codec_files},
        manifest_sha256=sha(manifest), originals=[dict(path=row["path"], sha256=row["source_sha256"])
                                                 for row in rows])
    dump_json(helpers / "config.json", config)
    (helpers / "patch.ps1").write_text(player_installer(), encoding="utf-8-sig")
    shutil.copyfile(decoder, helpers / "xdelta3.exe")
    for name in ("xdelta-LICENSE.txt", "NotoSansSC-OFL.txt", "LZ4-LICENSE.txt"):
        shutil.copyfile(inputs / name, helpers / name)
    (helpers / "xdelta-NOTICE.txt").write_text(
        "Xdelta 3.2.2 — https://github.com/jmacd/xdelta/releases/tag/v3.2.2\n"
        "LZ4 1.9.4 — https://github.com/lz4/lz4/tree/v1.9.4/lib\n", encoding="utf-8")
    for label, action in (("安装汉化", "install"), ("卸载汉化", "uninstall")):
        (output / (label + ".cmd")).write_text('@echo off\nchcp 65001 >nul\n'
            'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0汉化工具\\patch.ps1"'
            ' -Action ' + action + '\nset "patchExit=%errorlevel%"\npause\nexit /b %patchExit%\n',
            encoding="utf-8", newline="\r\n")


def archive(stage_dir, replay_path, links_path, release_date, output, previous_guide=None, changes=None):
    links = read_json(links_path)
    for key in ("download_url", "share_name", "mirror_url", "feedback_name", "feedback_url"):
        if not links.get(key):
            raise ValueError(f"Missing game-specific release configuration: {key}")
    manifest = read_json(stage_dir / "PATCH_MANIFEST.json")
    version = manifest["version"]
    replay = read_json(replay_path)
    if (replay["status"] != "passed" or replay["files"] != manifest["files"]
            or replay["manifest_sha256"] != sha(stage_dir / "PATCH_MANIFEST.json")):
        raise ValueError("The staged installer must pass an isolated installation replay")
    history = ""
    if version != "1.0":
        if not previous_guide or not changes or "previous_package_upgrade" not in replay["checks"]:
            raise ValueError("Upgrades require prior release notes, changes, and a previous-package replay")
        _, _, history = previous_guide.read_text(encoding="utf-8-sig").partition("\n更新日志\n")
        if not history.strip():
            raise ValueError("The previous guide has no release history")
        history = history.rstrip() + "\n"
    sys.path.insert(0, str(WORKSPACE / "Tools/localization"))
    from translation_workflow import Workflow
    expected = {(row["path"], row["sha256"]) for row in manifest["files"]}
    datasets = ("image-text", "led-text")
    if version != "1.0":
        datasets += SUPPLEMENTAL_TRANSLATIONS
    for project in (PROJECT, *(PROJECT / "TranslateFiles" / name for name in datasets)):
        checked = Workflow(project).release_check()
        if (checked["game_version"] != VERSION or checked["platform"] != PLATFORM
                or {(row["game_path"], row["sha256"]) for row in checked["payload_files"]} != expected):
            raise ValueError(f"Release scope changed: {project}")
    spec = importlib.util.spec_from_file_location("shared_release", SHARED / "create_release_patch.py")
    shared = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shared)
    title = "[子非鱼Ai汉化]《失形》/《Out of Shapes》"
    args = argparse.Namespace(**links, title=title, steam_url="https://store.steampowered.com/app/1308240/",
        game_version=VERSION, platform=PLATFORM, release_date=release_date, changes=changes or "首次发布",
        introduction="《Out of Shapes》是一款第一人称讽刺角色扮演游戏。你要在一座由机器人经营的工厂里"
        "完成差事、靠对话和属性检定一步步晋升，帮助工厂把神秘的「产品」送到大众手上。不同选择会影响故事走向和结局。",
        coverage="简体中文菜单、设置、教程、对白、选项和任务文本，另含部分场景贴图及滚动电子牌。",
        install="解压到 Out of Shapes.exe 所在文件夹，双击「安装汉化.cmd」，完成后从 Steam 启动。",
        upgrade="覆盖解压新版补丁后，再运行「安装汉化.cmd」。",
        uninstall="双击「卸载汉化.cmd」。")
    guide = shared.make_guide(args, version, history)
    guide = guide.replace(f"{'=' * len(title)}\n\nSteam商店:", "Steam商店:", 1)
    guide = guide.replace(f"- v1.0（{release_date}）：首次发布", "- v1.0：首次发布")
    (stage_dir / "补丁说明.txt").write_text(guide, encoding="utf-8-sig")
    (stage_dir / "SHA256SUMS.txt").unlink(missing_ok=True)
    files = {path.relative_to(stage_dir).as_posix(): sha(path) for path in stage_dir.rglob("*") if path.is_file()}
    (stage_dir / "SHA256SUMS.txt").write_text(
        "".join(f"{checksum}  {name}\n" for name, checksum in sorted(files.items())), encoding="utf-8")
    if output.exists():
        raise FileExistsError(output)
    temp = output.with_suffix(".tmp")
    with ZipFile(temp, "x", compression=ZIP_DEFLATED) as bundle:
        for name in sorted(set(files) | {"SHA256SUMS.txt"}):
            bundle.write(stage_dir / name, name)
    with ZipFile(temp) as bundle:
        if (bundle.testzip() or set(bundle.namelist()) != set(files) | {"SHA256SUMS.txt"}
                or any(sha(stage_dir / row["archive_path"]) != row["archive_sha256"] for row in manifest["files"])):
            raise ValueError("Archive or staged payload verification failed")
        import hashlib
        for name, checksum in files.items():
            with bundle.open(name) as member:
                if hashlib.file_digest(member, "sha256").hexdigest() != checksum:
                    raise ValueError(f"Archive member changed: {name}")
    temp.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    prepare = commands.add_parser("stage")
    for arg in ("output", "trial", "inputs", "decoder"):
        prepare.add_argument(arg, type=Path)
    prepare.add_argument("--version", default="1.0")
    finish = commands.add_parser("archive")
    finish.add_argument("stage", type=Path)
    finish.add_argument("replay", type=Path)
    finish.add_argument("links", type=Path)
    finish.add_argument("release_date")
    finish.add_argument("output", type=Path)
    finish.add_argument("--previous-guide", type=Path)
    finish.add_argument("--changes")
    options = parser.parse_args()
    if options.command == "stage":
        stage(options.output, options.trial, options.inputs, options.decoder, options.version)
    else:
        archive(options.stage, options.replay, options.links, options.release_date, options.output,
                options.previous_guide, options.changes)
