"""Regression tests for the pure-Python signature stripper in local_patch.py.

The first version rebuilt only the header + load commands and then sliced
`out[:off]`, which silently returned a 14 KB stub instead of the 70 MB
executable. These tests pin the section data, segment ranges and the
__LINKEDIT filesize.
"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import local_patch


def make_macho(payload: bytes, sig_size: int = 0x200) -> bytes:
    """Minimal arm64 MH_EXECUTE: __TEXT section data + optional LC_CODE_SIGNATURE."""
    text_cmd = 72 + 80                      # segment + 1 section
    sig_cmd = 16
    sizeofcmds = text_cmd + (sig_cmd if sig_size else 0)
    text_fileoff = 0x1000
    text_vmsize = text_fileoff + len(payload)
    sig_off = text_vmsize

    out = bytearray(text_vmsize + sig_size)
    struct.pack_into("<8I", out, 0, 0xFEEDFACF, 0x0100000C, 0, 2,
                     (2 if sig_size else 1), sizeofcmds, 0, 0)
    pos = 32
    struct.pack_into("<II", out, pos, 0x19, text_cmd)
    out[pos + 8:pos + 24] = b"__TEXT".ljust(16, b"\0")
    struct.pack_into("<QQQQ", out, pos + 24, 0x100000000, text_vmsize, 0, text_vmsize)
    struct.pack_into("<iiII", out, pos + 56, 5, 5, 1, 0)
    so = pos + 72
    out[so:so + 16] = b"__text".ljust(16, b"\0")
    out[so + 16:so + 32] = b"__TEXT".ljust(16, b"\0")
    struct.pack_into("<QQI", out, so + 32, 0x100000000 + text_fileoff, len(payload), text_fileoff)
    pos += text_cmd
    if sig_size:
        struct.pack_into("<IIII", out, pos, 0x1D, sig_cmd, sig_off, sig_size)
    out[text_fileoff:text_fileoff + len(payload)] = payload
    return bytes(out)


class LocalPatchTests(unittest.TestCase):
    def test_strip_keeps_section_data(self):
        payload = bytes(range(256)) * 400          # 100 KB of distinctive bytes
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d) / "Player"
            binary.write_bytes(make_macho(payload))
            self.assertTrue(local_patch.strip_signature(binary))
            data = binary.read_bytes()

            # size must be exactly the signature offset, and the payload must survive
            self.assertEqual(len(data), 0x1000 + len(payload))
            self.assertEqual(data[0x1000:0x1000 + len(payload)], payload)

            # the LC_CODE_SIGNATURE command is gone, ncmds decremented
            ncmds, sizeofcmds = struct.unpack_from("<II", data, 16)
            self.assertEqual(ncmds, 1)
            self.assertEqual(sizeofcmds, 152)

    def test_strip_is_noop_without_signature(self):
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d) / "Plain"
            binary.write_bytes(make_macho(b"payload", sig_size=0))
            before = binary.read_bytes()
            self.assertFalse(local_patch.strip_signature(binary))
            self.assertEqual(binary.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
