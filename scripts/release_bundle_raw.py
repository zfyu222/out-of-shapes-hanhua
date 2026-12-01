"""Export UnityFS block streams for a compact delta of the existing test build."""

import argparse
from pathlib import Path
import struct

import lz4.block


def extract(source, raw, prefix=None):
    with source.open("rb") as stream, raw.open("xb") as result:
        header = bytearray()
        while not header.endswith(b"2019.2.21f1\0"):
            byte = stream.read(1)
            if not byte or len(header) >= 64:
                raise ValueError("Unexpected UnityFS header")
            header.extend(byte)
        size, compressed_info, raw_info, flags = struct.unpack(">QIII", stream.read(20))
        if size != source.stat().st_size or flags != 0x43:
            raise ValueError("Unsupported UnityFS container")
        metadata = stream.read(compressed_info)
        if prefix:
            prefix.write_bytes(header + struct.pack(">QIII", size, compressed_info, raw_info, flags) + metadata)
        decoded = lz4.block.decompress(metadata, uncompressed_size=raw_info)
        count, = struct.unpack_from(">I", decoded, 16)
        for i in range(count):
            plain, packed, codec = struct.unpack_from(">IIH", decoded, 20 + i * 10)
            block = stream.read(packed)
            if codec & 0x3F in (2, 3):
                block = lz4.block.decompress(block, uncompressed_size=plain)
            elif codec & 0x3F != 0:
                raise ValueError(f"Unsupported block compression: {codec}")
            if len(block) != plain:
                raise ValueError("Incomplete UnityFS block")
            result.write(block)
        if stream.read(1):
            raise ValueError("Unexpected trailing archive bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("raw", type=Path)
    parser.add_argument("--prefix", type=Path)
    args = parser.parse_args()
    extract(args.archive, args.raw, args.prefix)
