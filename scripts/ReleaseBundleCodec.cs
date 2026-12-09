using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;

public static class ReleaseBundleCodec {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr LoadLibrary(string name);

    [DllImport("lz4-local.dll", CallingConvention = CallingConvention.Cdecl)]
    static extern int LZ4_decompress_safe(byte[] source, byte[] target, int compressed, int capacity);

    [DllImport("lz4-local.dll", CallingConvention = CallingConvention.Cdecl)]
    static extern int LZ4_compress_fast(byte[] source, byte[] target, int size, int capacity, int acceleration);

    sealed class Block {
        public int Plain, Packed, Codec;
    }

    static uint Read32(BinaryReader input) {
        return ((uint)input.ReadByte() << 24) | ((uint)input.ReadByte() << 16)
            | ((uint)input.ReadByte() << 8) | input.ReadByte();
    }

    static byte[] Read(BinaryReader input, int size) {
        byte[] data = input.ReadBytes(size);
        if (data.Length != size) throw new EndOfStreamException("Incomplete UnityFS block");
        return data;
    }

    static void ReadString(BinaryReader input) {
        for (int i = 0; i < 64; i++) if (input.ReadByte() == 0) return;
        throw new InvalidDataException("Invalid UnityFS header string");
    }

    static Block[] ReadTable(BinaryReader input) {
        const uint unity = 0x556e6974;
        if (Read32(input) != unity || Read32(input) != 0x79465300 || Read32(input) != 6)
            throw new InvalidDataException("Unsupported UnityFS header");
        ReadString(input);
        ReadString(input);
        Read32(input);
        Read32(input);
        int packed = checked((int)Read32(input));
        int raw = checked((int)Read32(input));
        if (Read32(input) != 0x43 || packed <= 0 || raw <= 0 || raw > 16000000)
            throw new InvalidDataException("Unsupported UnityFS metadata");
        byte[] compressed = Read(input, packed);
        byte[] metadata = new byte[raw];
        if (LZ4_decompress_safe(compressed, metadata, packed, raw) != raw)
            throw new InvalidDataException("Invalid UnityFS metadata");
        using (var table = new BinaryReader(new MemoryStream(metadata, false))) {
            table.BaseStream.Seek(16, SeekOrigin.Begin);
            int count = checked((int)Read32(table));
            if (count <= 0 || count > (raw - 20) / 10)
                throw new InvalidDataException("Invalid UnityFS block count");
            var rows = new Block[count];
            for (int i = 0; i < count; i++) {
                int plain = checked((int)Read32(table));
                int stored = checked((int)Read32(table));
                int codec = ((table.ReadByte() << 8) | table.ReadByte()) & 63;
                if (plain <= 0 || plain > 16000000 || stored <= 0 || stored > 16000000
                    || (codec != 0 && codec != 2 && codec != 3) || (codec == 0 && plain != stored))
                    throw new InvalidDataException("Invalid UnityFS block descriptor");
                rows[i] = new Block { Plain = plain, Packed = stored, Codec = codec };
            }
            return rows;
        }
    }

    static void OpenNative(string libraryPath) {
        if (LoadLibrary(libraryPath) == IntPtr.Zero) throw new Win32Exception();
    }

    public static void Extract(string archive, string raw, string libraryPath) {
        OpenNative(libraryPath);
        using (var input = new BinaryReader(File.OpenRead(archive)))
        using (var output = new FileStream(raw, FileMode.CreateNew, FileAccess.Write)) {
            foreach (var row in ReadTable(input)) {
                byte[] source = Read(input, row.Packed);
                if (row.Codec == 0) {
                    output.Write(source, 0, row.Plain);
                } else {
                    byte[] plain = new byte[row.Plain];
                    if (LZ4_decompress_safe(source, plain, row.Packed, row.Plain) != row.Plain)
                        throw new InvalidDataException("Invalid UnityFS block");
                    output.Write(plain, 0, row.Plain);
                }
            }
            if (input.BaseStream.ReadByte() != -1) throw new InvalidDataException("Trailing UnityFS data");
        }
    }

    static int ReadLength(byte[] block, ref int index, int length) {
        if (length == 15) {
            int extra;
            do {
                if (index >= block.Length) throw new InvalidDataException("Incomplete LZ4 recipe");
                extra = block[index++];
                length = checked(length + extra);
            } while (extra == 255);
        }
        return length;
    }

    static byte[] RestoreTail(string recipePath, byte[] plain, int packedSize) {
        byte[] block = File.ReadAllBytes(recipePath);
        if (block.Length != packedSize) throw new InvalidDataException("Incorrect LZ4 recipe size");
        int index = 0, offset = 0;
        while (index < block.Length) {
            int token = block[index++];
            int literals = ReadLength(block, ref index, token >> 4);
            if (literals > block.Length - index || literals > plain.Length - offset)
                throw new InvalidDataException("Invalid LZ4 recipe literals");
            Buffer.BlockCopy(plain, offset, block, index, literals);
            index += literals;
            offset += literals;
            if (index == block.Length) break;
            if (block.Length - index < 2) throw new InvalidDataException("Invalid LZ4 recipe offset");
            int distance = block[index] | (block[index + 1] << 8);
            index += 2;
            if (distance == 0 || distance > offset) throw new InvalidDataException("Invalid LZ4 recipe match");
            offset = checked(offset + ReadLength(block, ref index, token & 15) + 4);
            if (offset > plain.Length) throw new InvalidDataException("Invalid LZ4 recipe length");
        }
        if (offset != plain.Length) throw new InvalidDataException("Incomplete LZ4 recipe output");
        return block;
    }

    public static void Assemble(string prefix, string raw, string archive, string libraryPath, string tailRecipe) {
        OpenNative(libraryPath);
        byte[] header = File.ReadAllBytes(prefix);
        using (var table = new BinaryReader(new MemoryStream(header, false)))
        using (var input = new BinaryReader(File.OpenRead(raw)))
        using (var output = new FileStream(archive, FileMode.CreateNew, FileAccess.Write)) {
            Block[] rows = ReadTable(table);
            if (table.BaseStream.ReadByte() != -1) throw new InvalidDataException("Invalid release prefix");
            output.Write(header, 0, header.Length);
            for (int i = 0; i < rows.Length; i++) {
                Block row = rows[i];
                byte[] plain = Read(input, row.Plain);
                if (row.Codec == 0) {
                    output.Write(plain, 0, plain.Length);
                } else {
                    if (row.Codec != 2) throw new InvalidDataException("Unsupported release block codec");
                    if (i == rows.Length - 1 && !String.IsNullOrEmpty(tailRecipe)) {
                        byte[] tail = RestoreTail(tailRecipe, plain, row.Packed);
                        output.Write(tail, 0, tail.Length);
                        continue;
                    }
                    var compressed = new byte[plain.Length + plain.Length / 255 + 16];
                    int size = LZ4_compress_fast(plain, compressed, plain.Length, compressed.Length, 1);
                    if (size != row.Packed) throw new InvalidDataException("LZ4 block differs from release");
                    output.Write(compressed, 0, size);
                }
            }
            if (input.BaseStream.ReadByte() != -1) throw new InvalidDataException("Trailing reconstructed bytes");
        }
    }
}
