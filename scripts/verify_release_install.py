"""Replay the player-facing installer against an isolated, verified Steam copy."""

import argparse
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile

from build_patch import read_json, sha
from inspect_assets import PROJECT, dump_json
from release_patch import GAME_EXE


def verify_release(stage, trial, output, previous_zip=None):
    manifest = read_json(stage / "PATCH_MANIFEST.json")
    config = read_json(stage / "汉化工具/config.json")
    receipt = read_json(trial / "installed.json")
    rows = manifest["files"]
    game = output / "含空格 游戏目录"
    shutil.copytree(stage, game)
    shutil.copyfile(PROJECT / "Game" / GAME_EXE, game / GAME_EXE)
    for row in rows:
        source = Path(receipt["backup"]) / row["path"].split("/", 1)[1]
        target = game / row["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    keep = game / "本机测试设置.txt"
    keep.write_text("persist\n", encoding="utf-8")
    recorded = []

    def run(action, expected=0):
        label = "安装汉化.cmd" if action == "install" else "卸载汉化.cmd"
        result = subprocess.run(["cmd.exe", "/d", "/c", label], cwd=game,
                                input=b"\r\n", stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, check=False)
        if result.returncode != expected:
            raise RuntimeError(result.stdout.decode("utf-8", errors="replace"))
        if keep.read_text(encoding="utf-8") != "persist\n":
            raise ValueError("Installer changed an unrelated file")

    def verify(key):
        for row in rows:
            if sha(game / row["path"]) != row[key]:
                raise ValueError(f"Unexpected {key} for {row['path']}")

    delta = game / rows[-1]["archive_path"]
    delta.write_bytes(b"broken delta")
    run("install", expected=1)
    verify("source_sha256")
    shutil.copyfile(stage / rows[-1]["archive_path"], delta)
    recorded.append("bad_delta_preserves_originals")

    run("install")
    verify("sha256")
    recorded.append("clean_install")
    times = [(game / row["path"]).stat().st_mtime_ns for row in rows]
    run("install")
    verify("sha256")
    if times != [(game / row["path"]).stat().st_mtime_ns for row in rows]:
        raise ValueError("Repeat install rewrote game files")
    recorded.append("idempotent_install")

    state_dir = game / ".zfy-localization"
    run("uninstall")
    verify("source_sha256")
    recorded.append("uninstall_restores_originals")

    previous = None
    if previous_zip:
        with ZipFile(previous_zip) as bundle:
            bundle.extractall(game)
        previous = read_json(game / "PATCH_MANIFEST.json")
        if previous["version"] == manifest["version"] or previous["game_version"] != manifest["game_version"]:
            raise ValueError("Expected an earlier package for the same game build")
        run("install")
        for row in previous["files"]:
            if sha(game / row["path"]) != row["sha256"]:
                raise ValueError(f"Previous package did not install: {row['path']}")
        shutil.copytree(stage, game, dirs_exist_ok=True)
        run("install")
        verify("sha256")
        recorded.append("previous_package_upgrade")
        run("uninstall")
        verify("source_sha256")
        recorded.append("uninstall_after_upgrade_restores_originals")
    for row in rows:
        if sha(state_dir / "original" / row["path"]) != row["source_sha256"]:
            raise ValueError("Installer changed a protected backup")
    if sha(game / GAME_EXE) != config["exe_sha256"]:
        raise ValueError("Installer changed the original game executable")
    report = dict(status="passed", checks=recorded,
        manifest_sha256=sha(stage / "PATCH_MANIFEST.json"), files=rows)
    if previous:
        report["previous_package"] = {"version": previous["version"], "sha256": sha(previous_zip)}
    dump_json(output / "replay.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("stage", "trial", "output"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("--previous-zip", type=Path)
    args = parser.parse_args()
    verify_release(args.stage, args.trial, args.output, args.previous_zip)
