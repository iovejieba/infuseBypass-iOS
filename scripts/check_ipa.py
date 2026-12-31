#!/usr/bin/env python3
"""直接从 IPA 里读主二进制做通配验证 —— 不需要解包 78MB 的包。

用法：
    python scripts/check_ipa.py "Infuse (iOS)_8.5.13.ipa"
    python scripts/check_ipa.py a.ipa b.ipa ...

退出码：0 = 至少命中一个类；1 = 无命中（可能换了判定逻辑）。
"""
import plistlib
import sys
import zipfile

from objc_index import MachO, all_classes, class_methods

FAMILY_KEYS = ("inapppurchase", "iapservice", "purchaseservice")
TARGETS = {
    "iapVersionStatus": "YES",
    "isFeaturePurchased:tillDate:": "YES",
    "isFeaturePurchased:": "YES",
}


def super_chain(name, cls):
    out, seen = [name], {name}
    sup = cls.get(name, (None, None, None, None))[3]
    while sup and sup not in seen:
        out.append(sup)
        seen.add(sup)
        sup = cls.get(sup, (None, None, None, None))[3]
    return out


def is_family(name, cls):
    return any(any(k in c.lower() for k in FAMILY_KEYS) for c in super_chain(name, cls))


def inspect_ipa(path):
    with zipfile.ZipFile(path) as z:
        info_name = next(n for n in z.namelist()
                         if n.count('/') == 2 and n.endswith('.app/Info.plist'))
        info = plistlib.loads(z.read(info_name))
        app_dir = info_name.rsplit('/', 1)[0]
        exe = info['CFBundleExecutable']
        data = z.read(f'{app_dir}/{exe}')

    m = MachO(data)
    cls = all_classes(m)
    hits = []
    for name, (c, ro, base, sup) in cls.items():
        if not is_family(name, cls):
            continue
        matched = [(s, imp) for s, e, imp in class_methods(m, base) if s in TARGETS]
        if matched:
            hits.append((name, sup, matched))

    print(f'\n=== {path}')
    print(f'    {info.get("CFBundleIdentifier")}  {info.get("CFBundleShortVersionString")} '
          f'({info.get("CFBundleVersion")})  minOS={info.get("MinimumOSVersion")}  '
          f'platform={info.get("CFBundleSupportedPlatforms")}')
    print(f'    classes={len(cls)}  swift={sum(1 for k in cls if k.startswith("_TtC"))}')
    print(f'    通配命中 {len(hits)} 个类：')
    for name, sup, matched in sorted(hits):
        print(f'      {name}   (super={sup})')
        for sel, imp in matched:
            print(f'          -{sel}  imp={imp:#x}  -> {TARGETS[sel]}')
    if not hits:
        print('      （无命中：该版本可能改了判定逻辑，或不是 Infuse 包）')
    return hits


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(2)
    rc = 0
    for p in args:
        if not inspect_ipa(p):
            rc = 1
    sys.exit(rc)
