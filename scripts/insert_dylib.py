#!/usr/bin/env python3
"""insert_dylib 的纯 Python 等价实现 —— 不需要 Xcode / clang。

用途：在没有 macOS 的机器上把 LC_LOAD_DYLIB 插进 arm64 Mach-O，
从而让整条 patch 流程（注入 → 重打包 → 复检）可以本地跑完。

只处理 thin 64-bit little-endian Mach-O（Infuse 的 infuse 就是这种）。
优先使用文件头里的 header padding；padding 不够就拒绝，绝不搬动任何 section。

用法：
    python insert_dylib.py --inplace @executable_path/Frameworks/X.framework/X infuse
    python insert_dylib.py --output out.bin @rpath/X.dylib in.bin
"""
import argparse
import struct
import sys

LC_LOAD_DYLIB = 0xC
LC_LOAD_WEAK_DYLIB = 0x80000018
LC_REEXPORT_DYLIB = 0x8000001F
LC_LAZY_LOAD_DYLIB = 0x20
LC_LOAD_UPWARD_DYLIB = 0x80000023
DYLIB_COMMANDS = (LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB,
                  LC_LAZY_LOAD_DYLIB, LC_LOAD_UPWARD_DYLIB)
MH_MAGIC_64 = 0xFEEDFACF
MH_DYLIB = 6


class InsertError(RuntimeError):
    pass


def parse(data):
    magic, cpu, subtype, filetype, ncmds, sizeofcmds, flags, _ = struct.unpack_from('<8I', data, 0)
    if magic != MH_MAGIC_64:
        raise InsertError(f'not a thin 64-bit little-endian Mach-O (magic={magic:#x})')
    cmds = []
    pos = 32
    end = 32 + sizeofcmds
    for _ in range(ncmds):
        if pos + 8 > end:
            raise InsertError('truncated load command')
        cmd, size = struct.unpack_from('<II', data, pos)
        if size < 8 or size % 8 or pos + size > end:
            raise InsertError(f'invalid load command size {size} at {pos}')
        cmds.append((cmd, size, pos))
        pos += size
    if pos != end:
        raise InsertError('ncmds/sizeofcmds mismatch')
    return dict(cpu=cpu, subtype=subtype, filetype=filetype, ncmds=ncmds,
                sizeofcmds=sizeofcmds, flags=flags, cmds=cmds, end=end)


def dylib_name(data, pos, size):
    off = struct.unpack_from('<I', data, pos + 8)[0]
    if not (24 <= off < size):
        raise InsertError('bad dylib name offset')
    raw = data[pos + off:pos + size]
    return raw.split(b'\0', 1)[0].decode('utf-8', 'replace')


def build_command(path):
    name = path.encode('utf-8') + b'\0'
    size = 24 + len(name)
    size = (size + 7) & ~7
    name = name.ljust(size - 24, b'\0')
    # version fields: current_version / compatibility_version
    return struct.pack('<IIIIII', LC_LOAD_DYLIB, size, 24, 2, 0x10000, 0x10000) + name


def first_section_offset(data, info):
    """__TEXT 段里第一个 section 的 file offset —— load command 区不能越过它"""
    for cmd, size, pos in info['cmds']:
        if cmd != 0x19:
            continue
        nsects = struct.unpack_from('<I', data, pos + 64)[0]
        so = pos + 72
        if nsects == 0:
            continue
        return struct.unpack_from('<I', data, so + 48)[0]
    raise InsertError('no __TEXT section found')


def insert(data, path, allow_duplicate=False):
    info = parse(data)
    if info['filetype'] != 2:
        raise InsertError(f'expected MH_EXECUTE, got filetype={info["filetype"]}')

    existing = [dylib_name(data, p, s) for c, s, p in info['cmds'] if c in DYLIB_COMMANDS]
    if path in existing and not allow_duplicate:
        raise InsertError(f'already present: {path}')

    command = build_command(path)
    limit = first_section_offset(data, info)
    padding = limit - info['end']
    if padding < len(command):
        raise InsertError(
            f'not enough header padding: need {len(command)}, have {padding}. '
            'Refusing to relocate sections.')

    out = bytearray(data)
    out[info['end']:info['end'] + len(command)] = command
    struct.pack_into('<II', out, 16, info['ncmds'] + 1, info['sizeofcmds'] + len(command))

    verify = parse(bytes(out))
    names = [dylib_name(out, p, s) for c, s, p in verify['cmds'] if c in DYLIB_COMMANDS]
    if names.count(path) != (existing.count(path) + 1):
        raise InsertError('post-insert verification failed')
    return bytes(out), dict(padding_before=padding, padding_after=padding - len(command),
                            command_size=len(command), loads=names)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('dylib', help='install name to add, e.g. @executable_path/Frameworks/X.framework/X')
    ap.add_argument('binary')
    ap.add_argument('--inplace', action='store_true')
    ap.add_argument('--output')
    ap.add_argument('--allow-duplicate', action='store_true')
    args = ap.parse_args()

    data = open(args.binary, 'rb').read()
    try:
        out, report = insert(data, args.dylib, args.allow_duplicate)
    except InsertError as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 1

    target = args.binary if args.inplace else (args.output or args.binary + '.patched')
    with open(target, 'wb') as f:
        f.write(out)
    print(f'inserted {args.dylib}')
    print(f'  command size     {report["command_size"]}')
    print(f'  padding before   {report["padding_before"]}')
    print(f'  padding after    {report["padding_after"]}')
    print(f'  dylib loads      {len(report["loads"])}')
    print(f'  written          {target}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
