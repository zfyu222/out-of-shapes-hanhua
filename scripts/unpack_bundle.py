"""Extract the game's UnityFS v6 archive without loading gigabytes into RAM."""

import argparse
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path, PurePosixPath

from UnityPy.helpers.CompressionHelper import DECOMPRESSION_MAP
from UnityPy.streams.EndianBinaryReader import EndianBinaryReader


def unpack(source, output=None):
    if output is not None:
        output.mkdir(parents=True, exist_ok=False)
    hashes = {}
    with source.open("rb") as stream:
        reader = EndianBinaryReader(stream)
        signature = reader.read_string_to_null()
        version = reader.read_u_int()
        reader.read_string_to_null()
        engine = reader.read_string_to_null()
        if (signature, version, engine) != ("UnityFS", 6, "2019.2.21f1"):
            raise ValueError(f"Unsupported archive: {signature} {version} {engine}")
        size = reader.read_long()
        packed_metadata = reader.read_u_int()
        raw_metadata = reader.read_u_int()
        flags = reader.read_u_int()
        if size != source.stat().st_size or flags != 0x43:
            raise ValueError(f"Unexpected archive size or flags: {size} {flags:#x}")
        metadata = EndianBinaryReader(
            DECOMPRESSION_MAP[flags & 0x3F](reader.read_bytes(packed_metadata), raw_metadata)
        )
        metadata.read_bytes(16)
        blocks = [
            (metadata.read_u_int(), metadata.read_u_int(), metadata.read_u_short())
            for _ in range(metadata.read_int())
        ]
        entries = [
            (metadata.read_long(), metadata.read_long(), metadata.read_u_int(),
             metadata.read_string_to_null())
            for _ in range(metadata.read_int())
        ]
        position = 0
        block = b""
        cursor = 0

        def copy_bytes(count, destination=None, digest=None):
            nonlocal position, block, cursor
            while count:
                if cursor == len(block):
                    raw, packed, codec = next(blocks_iter)
                    block = DECOMPRESSION_MAP[codec & 0x3F](reader.read_bytes(packed), raw)
                    if len(block) != raw:
                        raise ValueError("Truncated UnityFS block")
                    cursor = 0
                chunk = min(count, len(block) - cursor)
                if destination is not None or digest is not None:
                    data = block[cursor:cursor + chunk]
                    if destination is not None:
                        destination.write(data)
                    if digest is not None:
                        digest.update(data)
                cursor += chunk
                position += chunk
                count -= chunk

        blocks_iter = iter(blocks)
        for offset, length, _, name in sorted(entries):
            member = PurePosixPath(name)
            if (offset < position or member.is_absolute() or ".." in member.parts
                    or ":" in name or "\\" in name or not member.name):
                raise ValueError(f"Unexpected archive entry: {name}")
            copy_bytes(offset - position)
            writer = nullcontext()
            if output is not None:
                path = output / member
                path.parent.mkdir(parents=True, exist_ok=True)
                writer = path.open("xb")
            digest = hashlib.sha256()
            with writer as destination:
                copy_bytes(length, destination, digest)
            hashes[name] = digest.hexdigest()
            if len(member.parts) == 1 and output is not None:
                print(f"{length:12,d} {name}", flush=True)
        if output is not None:
            (output / "archive.json").write_text(
                json.dumps({"engine": engine, "entries": entries, "sha256": hashes}, indent=2),
                encoding="utf-8",
            )
    return hashes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    unpack(args.source, args.output)
