#!/usr/bin/env python3
"""离线验证通配 hook 的命中集合 —— 不需要 Apple TV，也不需要 macOS。

把 InfuseBypass.mm 的判定逻辑用 Python 重写一遍，然后对 Infuse 主二进制跑：

  1. 枚举所有 ObjC 类（classlist + chained fixup 解码）
  2. 家族判定：类名 / 父类链包含 inapppurchase|iapservice|purchaseservice
  3. 只取「类自身实现的」方法（baseMethods），不含继承
  4. 与 iapVersionStatus / isFeaturePurchased:tillDate: / isFeaturePurchased: 取交集

用法：
    python scripts/validate_wildcard.py <binary> [<binary> ...]
    python scripts/check_ipa.py <ipa>          # 直接从 IPA 读，更方便
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from objc_index import MachO, all_classes, class_methods

FAMILY_KEYS = ("inapppurchase", "iapservice", "purchaseservice")
TARGETS = {
    "iapVersionStatus": "YES (NSInteger/BOOL)",
    "isFeaturePurchased:tillDate:": "YES (BOOL)",
    "isFeaturePurchased:": "YES (BOOL)",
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
    return any(any(k in c.lower() for k in FAMILY_KEYS)
               for c in super_chain(name, cls))


def validate(path, verbose=True):
    m = MachO(path)
    cls = all_classes(m)
    hits = []
    for name, (c, ro, base, sup) in cls.items():
        if not is_family(name, cls):
            continue
        matched = [(s, e, imp) for (s, e, imp) in class_methods(m, base) if s in TARGETS]
        if not matched:
            continue
        hits.append({
            "class": name,
            "superclass": sup,
            "methods": [{"selector": s, "imp": hex(imp) if imp else None,
                         "replaced_with": TARGETS[s]} for s, e, imp in matched],
        })

    if verbose:
        print(f"\n=== {path}")
        print(f"    classes={len(cls)}  swift={sum(1 for k in cls if k.startswith('_TtC'))}")
        print(f"    通配命中 {len(hits)} 个类")
        for h in sorted(hits, key=lambda x: x["class"]):
            print(f"      {h['class']}   (super={h['superclass']})")
            for mm in h["methods"]:
                print(f"          -{mm['selector']}  imp={mm['imp']}  -> {mm['replaced_with']}")
        if not hits:
            print("      （无命中：该版本可能改了判定逻辑，或不是 Infuse 包）")
    return hits


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(2)
    rc = 0
    for p in args:
        if not validate(p):
            rc = 1
    sys.exit(rc)
