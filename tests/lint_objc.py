#!/usr/bin/env python3
"""对 ObjC 源码做轻量静态检查（没有 clang 时用）：
  * 括号平衡
  * 每个 (IMP)NAME 引用的函数是否真的定义了
  * 是否还在用 method_exchangeImplementations（上游 bug 来源）
  * 通配三件套（objc_getClassList / class_copyMethodList / class_addMethod）是否齐备
"""
import pathlib
import re
import sys

PATH = pathlib.Path(__file__).resolve().parents[1] / "InfuseBypass" / "InfuseBypass.mm"


def strip_comments_and_strings(src: str) -> str:
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                i += 1
        elif c == "/" and i + 1 < n and src[i + 1] == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                i += 1
            i += 2
        elif c == '"':
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == '"':
                    i += 1
                    break
                i += 1
            out.append('""')
        elif c == "'":
            i += 1
            while i < n:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == "'":
                    i += 1
                    break
                i += 1
            out.append("''")
        else:
            out.append(c)
            i += 1
    return "".join(out)


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    stripped = strip_comments_and_strings(src)
    ok = True

    print("== 括号平衡")
    for opener, closer in (("{", "}"), ("(", ")"), ("[", "]")):
        a, b = stripped.count(opener), stripped.count(closer)
        if a != b:
            ok = False
        print(f"  {opener}{closer}: {a} / {b}   {'OK' if a == b else 'MISMATCH'}")

    print("\n== IMP 引用")
    defined_funcs = set(re.findall(r"^static\s+[\w\s\*]*?\b(\w+)\s*\(", src, flags=re.M))
    defined_methods = set(re.findall(r"^\s*[-+]\s*\([^)]*\)\s*(\w+)", src, flags=re.M))
    imp_refs = sorted(set(re.findall(r"\(IMP\)\s*(\w+)", src)))
    for name in imp_refs:
        found = name in defined_funcs or name in defined_methods
        if not found:
            ok = False
        print(f"  (IMP){name:24s} {'OK' if found else 'MISSING'}")

    print("\n== 禁用写法")
    if "method_exchangeImplementations" in stripped:
        ok = False
        print("  !! method_exchangeImplementations 仍在用（两个类共用替换实现会互相抵消）")
    else:
        print("  未使用 method_exchangeImplementations   OK")

    print("\n== 通配三件套")
    for api in ("objc_getClassList", "class_copyMethodList", "class_addMethod",
                "method_setImplementation"):
        present = api in stripped
        if not present:
            ok = False
        print(f"  {api:28s} {'OK' if present else 'MISSING'}")

    print("\n== 家族关键字")
    for key in ("inapppurchase", "iapservice"):
        present = key in src
        if not present:
            ok = False
        print(f"  {key:28s} {'OK' if present else 'MISSING'}")

    print("\nRESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
