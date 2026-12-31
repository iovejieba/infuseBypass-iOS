#!/usr/bin/env python3
"""生成一个最小合法的 arm64 iOS dylib，用于本地跑通注入链路。

注意：这是 **占位桩**，没有任何 hook 逻辑。真机必须用 Xcode 编译
wildcard/InfuseBypass/InfuseBypass.mm 得到的 framework 替换它。

它的作用是让 local_patch.py 的「注入 → 复检 → 打包」在 Windows 上可验证，
因为那条链路只关心 Mach-O 元数据（arm64 / MH_DYLIB / platform=iOS）。
"""
import argparse
import pathlib
import struct

LC_SEGMENT_64 = 0x19
LC_BUILD_VERSION = 0x32
LC_ID_DYLIB = 0xD
LC_LOAD_DYLIB = 0xC
CPU_ARM64 = 0x0100000C
MH_DYLIB = 6
PLATFORM_IOS = 2


def align(n, a=8):
    return (n + a - 1) & ~(a - 1)


def build(install_name: str) -> bytes:
    # --- 段布局：一个 __TEXT，包含 header + 一条 ret 指令 ---
    text = struct.pack('<I', 0xD65F03C0)          # arm64: ret
    nsects = 1
    seg_cmd_size = 72 + 80 * nsects
    build_ver_size = 24
    id_size = align(24 + len(install_name) + 1)
    libsystem_size = align(24 + len('/usr/lib/libSystem.B.dylib') + 1)

    sizeofcmds = seg_cmd_size + build_ver_size + id_size + libsystem_size
    header_size = 32
    text_fileoff = align(header_size + sizeofcmds, 0x10)
    text_vmaddr = 0x100000000 + text_fileoff
    total = text_fileoff + len(text)

    out = bytearray(total)
    struct.pack_into('<8I', out, 0, 0xFEEDFACF, CPU_ARM64, 0, MH_DYLIB,
                     4, sizeofcmds, 0x00100085, 0)
    pos = header_size

    # LC_SEGMENT_64 __TEXT
    struct.pack_into('<II', out, pos, LC_SEGMENT_64, seg_cmd_size)
    out[pos + 8:pos + 24] = b'__TEXT'.ljust(16, b'\0')
    struct.pack_into('<QQQQ', out, pos + 24, 0x100000000, total, 0, total)
    struct.pack_into('<iiII', out, pos + 56, 5, 5, nsects, 0)
    so = pos + 72
    out[so:so + 16] = b'__text'.ljust(16, b'\0')
    out[so + 16:so + 32] = b'__TEXT'.ljust(16, b'\0')
    struct.pack_into('<QQI', out, so + 32, text_vmaddr, len(text), text_fileoff)
    struct.pack_into('<IIIIIIIII', out, so + 52, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    pos += seg_cmd_size

    # LC_BUILD_VERSION: platform iOS, minos 15.0, sdk 15.0
    struct.pack_into('<IIIIII', out, pos, LC_BUILD_VERSION, build_ver_size,
                     PLATFORM_IOS, 15 << 16, 15 << 16, 0)
    pos += build_ver_size

    # LC_ID_DYLIB
    name = install_name.encode() + b'\0'
    struct.pack_into('<IIIIII', out, pos, LC_ID_DYLIB, id_size, 24, 2, 0x10000, 0x10000)
    out[pos + 24:pos + 24 + len(name)] = name
    pos += id_size

    # LC_LOAD_DYLIB libSystem
    lib = b'/usr/lib/libSystem.B.dylib\0'
    struct.pack_into('<IIIIII', out, pos, LC_LOAD_DYLIB, libsystem_size, 24, 2, 0x10000, 0x10000)
    out[pos + 24:pos + 24 + len(lib)] = lib

    out[text_fileoff:text_fileoff + len(text)] = text
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True, type=pathlib.Path,
                    help='输出 dylib 路径（例如 build/InfuseBypass.framework/InfuseBypass）')
    ap.add_argument('--install-name', default='@rpath/InfuseBypass.framework/InfuseBypass')
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(build(args.install_name))
    print(f'wrote {args.out} ({args.out.stat().st_size} bytes)')


if __name__ == '__main__':
    main()
