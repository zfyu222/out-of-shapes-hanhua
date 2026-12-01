"""Synchronize the verified bundle and font asset to the selected Steam installation."""

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from build_patch import BUILTIN, read_json, sha
from inspect_assets import DATA, PROJECT, dump_json


def stage_copy(source, destination, checksum, cleanup):
    fd, name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp",
                                dir=destination.parent)
    os.close(fd)
    temporary = Path(name)
    cleanup.callback(temporary.unlink, missing_ok=True)
    shutil.copy2(source, temporary)
    if sha(temporary) != checksum:
        raise ValueError(f"Staged file differs: {destination}")
    return temporary


def install(build):
    process = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         "if (Get-Process -Name 'Out of Shapes' -ErrorAction SilentlyContinue) { exit 3 }"],
        check=False,
    )
    if process.returncode:
        raise RuntimeError("Close Out of Shapes before synchronizing the patch")
    target = DATA.resolve(strict=True)
    if not (target.parent / "Out of Shapes.exe").is_file():
        raise ValueError(f"Game installation not found: {target}")
    manifest = read_json(build / "build.json")
    files = manifest["files"]
    if set(files) != {"data.unity3d", BUILTIN}:
        raise ValueError("Unexpected payload targets")
    backup = PROJECT / "Work" / "original-5116474"
    changed = []
    with ExitStack() as cleanup:
        updates = []
        for relative, checksums in files.items():
            dest = target / relative
            source = build / "payload" / relative
            original = backup / relative
            current = sha(dest)
            if sha(source) != checksums["updated"]:
                raise ValueError(f"Invalid build artifact: {source}")
            if current == checksums["updated"]:
                if not original.is_file() or sha(original) != checksums["original"]:
                    raise ValueError(f"Missing original backup: {original}")
                continue
            if current != checksums["original"]:
                raise ValueError(f"Installed file differs from the supported Steam build: {dest}")
            original.parent.mkdir(parents=True, exist_ok=True)
            if not original.exists():
                staged_backup = stage_copy(dest, original, current, cleanup)
                os.replace(staged_backup, original)
            if sha(original) != current:
                raise ValueError(f"Unexpected original backup: {original}")
            pending = stage_copy(source, dest, checksums["updated"], cleanup)
            updates.append((pending, dest, original, current))
        try:
            for pending, dest, original, current in updates:
                if sha(dest) != current:
                    raise ValueError(f"Target changed during staging: {dest}")
                os.replace(pending, dest)
                changed.append((dest, original, current))
            if any(sha(target / p) != v["updated"] for p, v in files.items()):
                raise ValueError("Installed payload checksum mismatch")
        except Exception:
            for dest, original, current in reversed(changed):
                rollback = stage_copy(original, dest, current, cleanup)
                os.replace(rollback, dest)
            raise
    dump_json(build / "installed.json", {"status": "installed", "game_data": str(target),
                                         "backup": str(backup), "files": files})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    install(args.build.resolve(strict=True))
