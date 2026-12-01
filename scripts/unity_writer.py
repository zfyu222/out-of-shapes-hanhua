"""Streaming writers for Unity 2019.2 serialized files and UnityFS v6."""

import hashlib
import json
import shutil
import struct
import tempfile

import lz4.block
from UnityPy.streams.EndianBinaryWriter import EndianBinaryWriter


def write_asset(asset, path):
    header = asset.header
    if header.version != 20 or header.endian != "<":
        raise ValueError(f"Unsupported serialized file header: {asset.name} {header}")
    metadata = EndianBinaryWriter(endian=header.endian)
    metadata.write_string_to_null(asset.unity_version)
    metadata.write_int(asset._m_target_platform)
    metadata.write_boolean(asset._enable_type_tree)
    metadata.write_int(len(asset.types))
    for value in asset.types:
        value.write(asset, metadata, False)

    metadata.write_int(len(asset.objects))
    with tempfile.TemporaryFile(dir=path.parent) as objects:
        writer = EndianBinaryWriter(getattr(objects, "file", objects), endian=header.endian)
        for obj in sorted(asset.objects.values(), key=lambda o: o.path_id):
            obj.write(header, metadata, writer)
            writer.align_stream(8)
        for values in (asset.script_types, asset.externals):
            metadata.write_int(len(values))
            for value in values:
                value.write(header, metadata)
        metadata.write_int(len(asset.ref_types))
        for value in asset.ref_types:
            value.write(asset, metadata, True)
        metadata.write_string_to_null(asset.userInformation)
        size = metadata.Length
        offset = (20 + size + 15) & ~15
        objects.seek(0)
        with path.open("xb") as result:
            result.write(struct.pack(">IIII", size, offset + writer.Length, header.version, offset))
            result.write(b"\x00" + header.reserved)
            result.write(metadata.bytes)
            result.write(bytes(offset - result.tell()))
            shutil.copyfileobj(objects, result, length=4 * 1024 * 1024)


def write_bundle(original, replacements, output):
    reader = json.loads((original / "archive.json").read_text(encoding="utf-8"))
    entries = sorted(reader["entries"])
    chunk_size = 128 * 1024
    position = 0
    nodes = []
    hashes = {}
    blocks = []
    with tempfile.TemporaryFile(dir=output.parent) as compressed:
        def write_block(raw):
            packed = lz4.block.compress(raw, mode="fast", acceleration=1, store_size=False)
            codec = 2
            if len(packed) >= len(raw):
                packed = raw
                codec = 0
            blocks.append((len(raw), len(packed), codec))
            compressed.write(packed)

        pending = bytearray()
        for _, _, flags, name in entries:
            source = replacements.get(name, original / name)
            length = source.stat().st_size
            nodes.append((position, length, flags, name))
            position += length
            digest = hashlib.sha256()
            with source.open("rb") as file:
                while (raw := file.read(chunk_size - len(pending))):
                    digest.update(raw)
                    pending.extend(raw)
                    if len(pending) == chunk_size:
                        write_block(bytes(pending))
                        pending.clear()
            hashes[name] = digest.hexdigest()
        if pending:
            write_block(bytes(pending))
        raw_info = bytearray(16)
        raw_info.extend(struct.pack(">I", len(blocks)))
        for block in blocks:
            raw_info.extend(struct.pack(">IIH", *block))
        raw_info.extend(struct.pack(">I", len(nodes)))
        for offset, length, flags, name in nodes:
            raw_info.extend(struct.pack(">QQI", offset, length, flags))
            raw_info.extend(name.encode("utf-8") + b"\0")
        packed_info = lz4.block.compress(raw_info, mode="high_compression", store_size=False)
        prefix = b"UnityFS\0" + struct.pack(">I", 6) + b"5.x.x\0" + reader["engine"].encode() + b"\0"
        size = len(prefix) + 20 + len(packed_info) + compressed.tell()
        header = prefix + struct.pack(">QIII", size, len(packed_info), len(raw_info), 0x43)
        compressed.seek(0)
        with output.open("xb") as stream:
            stream.write(header)
            stream.write(packed_info)
            shutil.copyfileobj(compressed, stream, length=4 * 1024 * 1024)
    return hashes
