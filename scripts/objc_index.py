import struct

FAST_DATA_MASK = 0x00007FFFFFFFFFF8

class MachO:
    def __init__(self, path_or_bytes):
        # 接受路径或原始字节；后者用于直接从 IPA 的 zip 里读，无需解包
        if isinstance(path_or_bytes, (bytes, bytearray)):
            self.data = bytes(path_or_bytes)
        else:
            self.data = open(path_or_bytes, 'rb').read()
        d = self.data
        ncmds = struct.unpack('<I', d[16:20])[0]
        off = 32; self.segs = {}; self.base = None; self.chained = None
        for _ in range(ncmds):
            cmd, cs = struct.unpack('<II', d[off:off+8])
            if cmd == 0x19:
                segname = d[off+8:off+24].rstrip(b'\0').decode()
                vmaddr, vmsize, fileoff, filesize = struct.unpack('<QQQQ', d[off+24:off+56])
                nsects = struct.unpack('<I', d[off+64:off+68])[0]
                so = off + 72
                if segname == '__TEXT': self.base = vmaddr - fileoff
                for _ in range(nsects):
                    sname = d[so:so+16].rstrip(b'\0').decode()
                    sseg = d[so+16:so+32].rstrip(b'\0').decode()
                    addr, sz, fo = struct.unpack('<QQI', d[so+32:so+52])
                    self.segs[(sseg, sname)] = (addr, sz, fo)
                    so += 80
            if cmd == 0x80000034: self.chained = struct.unpack('<II', d[off+8:off+16])
            off += cs

    def sec(self, seg, name): return self.segs[(seg, name)]
    def fo(self, a): return a - self.base
    def read(self, a, n):
        f = self.fo(a)
        if f < 0 or f + n > len(self.data): raise ValueError('oob')
        return self.data[f:f+n]
    def u32(self, a): return struct.unpack('<I', self.read(a, 4))[0]
    def i32(self, a): return struct.unpack('<i', self.read(a, 4))[0]
    def q(self, a): return struct.unpack('<Q', self.read(a, 8))[0]
    def cstr(self, a, limit=400):
        f = self.fo(a)
        if f < 0 or f >= len(self.data): raise ValueError('oob')
        e = self.data.find(b'\0', f, f + limit)
        if e < 0: raise ValueError('unterminated')
        return self.data[f:e].decode('utf-8', 'replace')

    def deref(self, a):
        """chained-fixup rebase: target = base + (v & 0xFFFFFFFFF); None when it is a bind"""
        v = self.q(a)
        if v >> 63: return None
        return self.base + (v & 0xFFFFFFFFF)

    def objc_ptr(self, a):
        """class/ro pointer slot, low 3 bits are flags"""
        p = self.deref(a)
        return None if p is None else (p & FAST_DATA_MASK)


def sel_at(m, addr):
    """addr is a selref slot -> double deref to the selector string"""
    try:
        t = m.deref(addr)
        if t is not None:
            s = m.cstr(t)
            if s and all(32 <= ord(c) < 127 for c in s): return s
    except Exception:
        pass
    try:
        s = m.cstr(addr)
        return s if s and all(32 <= ord(c) < 127 for c in s) else None
    except Exception:
        return None


def selname(m, e):
    """method_t entry in a relative method list: name is int32 rel to &name (== e)"""
    try:
        return sel_at(m, e + m.i32(e))
    except Exception:
        return None


def imp_of(m, e):
    """small method_t: imp is int32 rel to &imp (== e+8)"""
    try:
        off = m.i32(e + 8)
        return None if off == 0 else (e + 8 + off)
    except Exception:
        return None


def types_of(m, e):
    try:
        off = m.i32(e + 4)
        return None if off == 0 else m.cstr(e + 4 + off)
    except Exception:
        return None


def all_classes(m):
    """name -> (class_va, ro_va, baseMethods_va, superclass_name)"""
    out = {}
    for segname in ('__DATA_CONST', '__DATA'):
        try: ca, csz, _ = m.sec(segname, '__objc_classlist')
        except KeyError: continue
        for i in range(csz // 8):
            try:
                c = m.objc_ptr(ca + i*8)
                if c is None: continue
                ro = m.objc_ptr(c + 32)
                if ro is None: continue
                name = m.cstr(m.deref(ro + 24))
                base = m.objc_ptr(ro + 32)
                super_name = None
                sc = m.objc_ptr(c + 8)
                if sc:
                    sro = m.objc_ptr(sc + 32)
                    if sro:
                        try: super_name = m.cstr(m.deref(sro + 24))
                        except Exception: pass
                out[name] = (c, ro, base, super_name)
            except Exception:
                continue
    return out


def class_methods(m, base):
    """relative method list at `base` -> [(sel, entry_va, imp_va)]"""
    if not base: return []
    try:
        flags = m.u32(base); count = m.u32(base + 4)
    except Exception:
        return []
    if not (flags & 0x80000000) or count > 8000:
        return []
    out = []
    for j in range(count):
        e = base + 8 + j*12
        try:
            out.append((selname(m, e), e, imp_of(m, e)))
        except Exception:
            continue
    return out
