# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
readers — get G-code text out of whatever a slicer saved.

    plain text   .gcode .gco .g .gc              (Cura, PrusaSlicer, OrcaSlicer, Bambu Studio, Simplify3D, ideaMaker...)
    zip          .gcode.3mf / .3mf               (Bambu Studio / OrcaSlicer "export plate sliced file": Metadata/plate_N.gcode)
                 .ufp                            (UltiMaker Cura package: /3D/model.gcode)
    binary       .bgcode                         (PrusaSlicer 2.7+ binary G-code; EXPERIMENTAL decoder, see decode_bgcode)

Everything here is the standard library. Every reader yields text lines, so a 300 MB file is never
held in memory twice.
"""
from __future__ import annotations

import io
import os
import re
import struct
import zipfile
import zlib


class ReadError(ValueError):
    """The file is not something we can get G-code out of. The message is a sentence for the user."""


TEXT_EXT = (".gcode", ".gco", ".g", ".gc")
ZIP_EXT = (".3mf", ".ufp")
BIN_EXT = (".bgcode",)
ALL_EXT = TEXT_EXT + ZIP_EXT + BIN_EXT


def open_lines(path, plate=0, log=lambda s: None):
    """An iterator of text lines (without line ends) plus a short description of where they came from."""
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as fh:
        head = fh.read(8)
    if head[:4] == b"GCDE":
        log("Prusa binary G-code (.bgcode): decoding (experimental reader)")
        with open(path, "rb") as fh:
            data = decode_bgcode(fh.read())
        return _text_lines(io.BytesIO(data)), "binary G-code"
    if head[:2] == b"PK":
        return _zip_lines(path, plate, log)
    if ext in ZIP_EXT:
        raise ReadError("This %s file is not a zip archive, so it holds no G-code we can read" % ext)
    if b"\x00" in head:
        raise ReadError("This does not look like a G-code text file")
    return _text_lines(open(path, "rb")), "G-code text"


def _text_lines(fh):
    with fh:
        for raw in fh:
            yield raw.decode("utf-8", "replace").rstrip("\r\n")


def _zip_lines(path, plate, log):
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        raise ReadError("The file is a damaged zip archive (%s)" % e)
    names = [n for n in z.namelist() if n.lower().endswith((".gcode", ".gco"))]
    if not names:
        z.close()
        raise ReadError("This archive holds no G-code: it is a project or model file, not a sliced one. "
                        "Slice it and use 'Export plate sliced file' (Bambu/Orca), or convert the mesh on the "
                        "STL → STEP tab instead.")

    def plate_no(n):
        m = re.search(r"plate_(\d+)\.gcode$", n, re.I)
        return int(m.group(1)) if m else 0
    names.sort(key=lambda n: (plate_no(n), n))
    if len(names) > 1:
        log("Sliced plates in the archive: " + ", ".join(names))
    pick = names[0]
    if plate:
        want = [n for n in names if plate_no(n) == int(plate)]
        if not want:
            z.close()
            raise ReadError("There is no plate %d in this file (it has: %s)" % (plate, ", ".join(names)))
        pick = want[0]
    log("Reading %s from the archive" % pick)

    def gen():
        with z, z.open(pick) as fh:
            for raw in fh:
                yield raw.decode("utf-8", "replace").rstrip("\r\n")
    return gen(), "%s inside %s" % (pick, os.path.basename(path))


# ----------------------------------------------------------------- binary G-code (.bgcode) --
# Layout (libbgcode specification, github.com/prusa3d/libbgcode, doc/specifications.md):
#   file header  : magic "GCDE", u32 version (1), u16 checksum type (0 none, 1 CRC32)
#   every block  : u16 type, u16 compression, u32 uncompressed size, [u32 compressed size if compressed]
#                  then parameters (u16 encoding; thumbnails: u16 format, u16 width, u16 height)
#                  then the data, then a u32 CRC32 when the checksum type is 1
#   block types  : 0 file metadata, 1 G-code, 2 slicer metadata, 3 printer metadata, 4 print metadata, 5 thumbnail
#   compression  : 0 none, 1 deflate, 2 heatshrink (window 11, lookahead 4), 3 heatshrink (12, 4)
#   G-code encoding: 0 none, 1 MeatPack, 2 MeatPack keeping comments
# NOTE: written from the specification and checked only against files this module's own test encoder made;
# it has not yet read a .bgcode written by PrusaSlicer. A wrong guess here shows up as a ReadError, never as
# a wrong part: the decoded text must parse as G-code.

def decode_bgcode(data):
    if data[:4] != b"GCDE":
        raise ReadError("Not a binary G-code file")
    if len(data) < 10:
        raise ReadError("The binary G-code file is cut short")
    _ver, cks = struct.unpack_from("<IH", data, 4)
    pos, out = 10, []
    while pos < len(data):
        if pos + 8 > len(data):
            raise ReadError("The binary G-code file is cut short")
        btype, comp, usize = struct.unpack_from("<HHI", data, pos)
        pos += 8
        csize = usize
        if comp:
            csize, = struct.unpack_from("<I", data, pos)
            pos += 4
        nparam = 6 if btype == 5 else 2
        param = data[pos:pos + nparam]
        pos += nparam
        payload = data[pos:pos + csize]
        pos += csize + (4 if cks == 1 else 0)
        if len(payload) != csize:
            raise ReadError("The binary G-code file is cut short")
        if btype != 1:
            continue
        raw = _decompress(payload, comp, usize)
        enc, = struct.unpack("<H", param)
        out.append(meatpack_decode(raw) if enc in (1, 2) else raw)
    if not out:
        raise ReadError("The binary G-code file holds no G-code blocks")
    return b"".join(out)


def _decompress(payload, comp, usize):
    if comp == 0:
        return payload
    if comp == 1:
        return zlib.decompress(payload)
    if comp in (2, 3):
        return heatshrink_decode(payload, 11 if comp == 2 else 12, 4, usize)
    raise ReadError("This binary G-code uses a compression we do not know (%d)" % comp)


def heatshrink_decode(buf, window_bits, lookahead_bits, expected=None):
    """heatshrink LZSS: a 1 bit is followed by an 8-bit literal; a 0 bit by a back-reference of
    window_bits (offset-1) and lookahead_bits (count-1). Bits are read most significant first."""
    out = bytearray()
    nbits = len(buf) * 8
    bitpos = 0

    def bits(n):
        nonlocal bitpos
        if bitpos + n > nbits:
            return None
        v = 0
        for _ in range(n):
            byte = buf[bitpos >> 3]
            v = (v << 1) | ((byte >> (7 - (bitpos & 7))) & 1)
            bitpos += 1
        return v
    while True:
        tag = bits(1)
        if tag is None:
            break
        if tag:
            lit = bits(8)
            if lit is None:
                break
            out.append(lit)
        else:
            idx = bits(window_bits)
            cnt = bits(lookahead_bits)
            if idx is None or cnt is None:
                break
            off, cnt = idx + 1, cnt + 1
            if off > len(out):
                raise ReadError("The binary G-code's compressed data is damaged")
            for _ in range(cnt):
                out.append(out[-off])
        if expected is not None and len(out) >= expected:
            break
    return bytes(out[:expected] if expected is not None else out)


_MP = "0123456789. \nGX"          # MeatPack's 4-bit table; code 15 means "a full byte follows"
_SIGNAL = 0xFF


def meatpack_decode(raw):
    """MeatPack (github.com/scottmudge/OctoPrint-MeatPack): two characters per byte, low nibble first.
    0xFF 0xFF <cmd> switches modes: 251 packing on, 250 off, 247 'no spaces' on (then code 11 is 'E'), 246 off."""
    out = bytearray()
    packing, nospace = False, False
    i, n = 0, len(raw)
    while i < n:
        b = raw[i]
        if b == _SIGNAL and i + 2 < n and raw[i + 1] == _SIGNAL:
            cmd = raw[i + 2]
            i += 3
            if cmd == 251:
                packing = True
            elif cmd == 250:
                packing = False
            elif cmd == 247:
                nospace = True
            elif cmd == 246:
                nospace = False
            elif cmd == 249:
                packing, nospace = False, False
            continue
        i += 1
        if not packing:
            out.append(b)
            continue
        lo, hi = b & 0xF, b >> 4
        full_lo, full_hi = lo == 15, hi == 15
        chars = []
        if full_lo and full_hi:
            chars = [raw[i], raw[i + 1]] if i + 1 < n else []
            i += 2
        elif full_lo:
            chars = [raw[i] if i < n else 32, None]
            i += 1
            chars[1] = _mp_char(hi, nospace)
        elif full_hi:
            chars = [_mp_char(lo, nospace), raw[i] if i < n else 32]
            i += 1
        else:
            chars = [_mp_char(lo, nospace), _mp_char(hi, nospace)]
        for c in chars:
            out.append(c)
            # after a packed newline the other nibble may be padding: libbgcode pads with a space
    return bytes(out)


def _mp_char(code, nospace):
    c = _MP[code]
    if c == " " and nospace:
        c = "E"
    return ord(c)
