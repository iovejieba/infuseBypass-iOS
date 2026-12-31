#!/usr/bin/env python3
"""本地（无 macOS）端到端 patch 流程 —— Windows/Linux 上也能跑完。

和 infuseBypass/scripts/ipa.py 的区别：
  * 用纯 Python 的 insert_dylib.py 注入，不依赖 xcrun / clang
  * 用纯 Python 剥掉 LC_CODE_SIGNATURE，不依赖 codesign
  * 其余校验逻辑直接复用 ipa.py，保证口径一致

产物仍是不签名 IPA，最终要在 Mac 上用 Sideloadly / ldid 重签。

用法：
  python local_patch.py --ipa <input.ipa> --framework <dir> --output <out.ipa> [--work <dir>]
"""
import argparse
import pathlib
import shutil
import struct
import sys
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ipa as P                      # noqa: E402  复用 fork 的校验逻辑
import insert_dylib as ID            # noqa: E402

LC_CODE_SIGNATURE = 0x1D


def strip_signature(binary: pathlib.Path) -> bool:
    """删掉 LC_CODE_SIGNATURE，并把文件截断到签名 blob 之前。

    关键：重建 load commands 之后必须把 (32+sizeofcmds .. sigoff) 的
    section 数据原样接回去。只拼 header+commands 会把整个 __TEXT 丢掉。
    """
    data = bytes(binary.read_bytes())
    info = ID.parse(data)
    sig = None
    for cmd, size, pos in info['cmds']:
        if cmd == LC_CODE_SIGNATURE:
            off, sz = struct.unpack_from('<II', data, pos + 8)
            sig = (pos, size, off, sz)
            break
    if sig is None:
        return False
    pos, size, off, sz = sig
    if off < 32 + info['sizeofcmds'] or off > len(data):
        raise ValueError(f'{binary.name}: bad LC_CODE_SIGNATURE dataoff {off}')

    kept = bytearray()
    for cmd, csize, cpos in info['cmds']:
        if cmd == LC_CODE_SIGNATURE:
            continue
        kept += data[cpos:cpos + csize]

    out = bytearray(data[:32])
    out += kept
    out += b'\0' * (info['sizeofcmds'] - len(kept))
    struct.pack_into('<II', out, 16, info['ncmds'] - 1, len(kept))
    out += data[32 + info['sizeofcmds']:off]      # <-- section 数据
    if len(out) != off:
        raise ValueError(f'{binary.name}: truncated size {len(out)} != {off}')

    # __LINKEDIT 的文件区间原本含签名 blob，截断后要把 filesize 收到新文件末尾
    verify = ID.parse(bytes(out))
    for cmd, csize, cpos in verify['cmds']:
        if cmd != 0x19:
            continue
        segname = out[cpos + 8:cpos + 24].rstrip(b'\0').decode()
        fileoff, filesize = struct.unpack_from('<QQ', out, cpos + 40)
        if fileoff and fileoff + filesize > len(out):
            if segname != '__LINKEDIT':
                raise ValueError(
                    f'{binary.name}: segment {segname} at {fileoff:#x}+{filesize:#x} '
                    f'exceeds file size {len(out):#x}')
            struct.pack_into('<Q', out, cpos + 48, len(out) - fileoff)

    binary.write_bytes(bytes(out))
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--ipa', required=True, type=pathlib.Path)
    ap.add_argument('--framework', required=True, type=pathlib.Path)
    ap.add_argument('--output', required=True, type=pathlib.Path)
    ap.add_argument('--work', type=pathlib.Path)
    ap.add_argument('--keep-extensions', action='store_true')
    args = ap.parse_args()

    work = args.work or args.output.with_suffix('').with_name(args.output.stem + '-work')
    if work.exists():
        shutil.rmtree(work)

    print(f'[1/6] 解包 {args.ipa.name}')
    P.extract(args.ipa, work)
    app, binary, info, binaries = P.inspect_app(work, allow_legacy_cleanup=True)
    print(f'      bundle={info["CFBundleIdentifier"]} ver={info.get("CFBundleShortVersionString")} '
          f'minOS={info["MinimumOSVersion"]} binaries={len(binaries)}')

    if not args.keep_extensions:
        for name in ('PlugIns', 'Watch'):
            p = app / name
            if p.exists():
                shutil.rmtree(p)
                print(f'[2/6] 移除扩展 {name}/')

    print('[3/6] 安装 framework')
    fw_dst = app / 'Frameworks/InfuseBypass.framework'
    if fw_dst.exists():
        shutil.rmtree(fw_dst)
    shutil.copytree(args.framework, fw_dst)
    print(f'      {fw_dst.relative_to(app)}')

    print('[4/6] 剥签名')
    stripped = 0
    for path in [binary] + [p for p in binaries if p != binary]:
        if not path.exists():
            continue          # 扩展已被移除
        if strip_signature(path):
            stripped += 1
    print(f'      stripped {stripped} signature command(s)')

    print('[5/6] 注入 load command')
    data = binary.read_bytes()
    if P.LOAD_PATH in [l for l in P.macho(data)[0]['loads']]:
        print('      已存在，跳过')
    else:
        out, rep = ID.insert(data, P.LOAD_PATH)
        binary.write_bytes(out)
        print(f'      padding {rep["padding_before"]} -> {rep["padding_after"]}, '
              f'cmd {rep["command_size"]}B')

    for path in app.rglob('*'):
        if path.is_dir() and path.name in ('_CodeSignature', 'SC_Info'):
            shutil.rmtree(path)
        elif path.is_file() and path.name in ('embedded.mobileprovision', 'embedded.provisionprofile'):
            path.unlink()

    print('[6/6] 复检 + 打包')
    P.inspect_app(work, patched=True)
    P.pack(work, args.output)

    verify = work.with_name(work.name + '-verify')
    P.extract(args.output, verify)
    _, vb, _, _ = P.inspect_app(verify, patched=True)
    print(f'      OK  {args.output}  ({args.output.stat().st_size/1e6:.1f} MB)')
    print(f'      输出二进制 {vb.name}')
    shutil.rmtree(verify, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
