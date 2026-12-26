"""Build src/agent_quota/fonts/AgentQuotaLogos.ttf from assets/logos. Needs fontTools; only for whoever changes the logos.

Every logo is two cells wide on a one-cell character, so the footer always puts two spaces after it.
A plan without a file in assets/logos has no glyph, and the footer writes its name instead.
"""
import os
import re
import struct
import sys
import zlib

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.svgLib.path import parse_path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from agent_quota.plans import PLANS  # noqa: E402

LOGOS, OUT = os.path.join(ROOT, "assets", "logos"), os.path.join(ROOT, "src", "agent_quota", "fonts", "AgentQuotaLogos.ttf")
CELL, SIZE, MID = 600, 1120, 365  # cell width of the usual coding fonts; logo size; middle of a capital letter


def svg(path):
    rec = RecordingPen()
    for d in re.findall(r'<path[^>]*\sd="([^"]+)"', open(path).read()):
        parse_path(d, rec)
    return rec, -1


def png(path):
    """Trace what is not white in a PNG along the 50% line (marching squares) into polygons."""
    b = open(path, 'rb').read(); i, idat = 8, b''
    while i < len(b):
        n, t = struct.unpack('>I4s', b[i:i+8]); c = b[i+8:i+8+n]; i += 12 + n
        if t == b'IHDR': w, h, depth, kind = struct.unpack('>IIBB', c[:10])
        if t == b'IDAT': idat += c
    assert kind == 6, kind
    size = depth // 8; bpp, raw, prev, rows = 4 * size, zlib.decompress(idat), None, []
    for y in range(h):
        f, line = raw[y*(w*bpp+1)], bytearray(raw[y*(w*bpp+1)+1:(y+1)*(w*bpp+1)])
        for x in range(w*bpp):
            a = line[x-bpp] if x >= bpp else 0; u = prev[x] if prev else 0; ul = prev[x-bpp] if prev and x >= bpp else 0
            p = a+u-ul; pa, pb, pc = abs(p-a), abs(p-u), abs(p-ul)
            line[x] = (line[x] + (0, a, u, (a+u)//2, a if pa <= pb and pa <= pc else u if pb <= pc else ul)[f]) & 255
        prev = line; rows.append([line[x*bpp+3*size] / 255 * min(1, 2 * (1 - min(line[x*bpp], line[x*bpp+size], line[x*bpp+2*size]) / 255)) for x in range(w)])  # the white plate does not count
    seg, at = {}, lambda x, y: rows[y][x] if 0 <= x < w and 0 <= y < h else 0
    def cut(p, q):
        a, c = at(*p), at(*q); t = (.5-a)/(c-a); return (round(p[0]+(q[0]-p[0])*t, 4), round(p[1]+(q[1]-p[1])*t, 4))
    for y in range(-1, h):
        for x in range(-1, w):
            c = [(x, y), (x+1, y), (x+1, y+1), (x, y+1)]; on = [at(*p) >= .5 for p in c]
            ins = [cut(c[k], c[(k+1) % 4]) for k in range(4) if not on[k] and on[(k+1) % 4]]; outs = [cut(c[k], c[(k+1) % 4]) for k in range(4) if on[k] and not on[(k+1) % 4]]
            for p, q in zip(ins, outs): seg[p] = q
    rec, loops = RecordingPen(), []
    while seg:
        p, q = seg.popitem(); loop = [p]
        while q != p: loop.append(q); q = seg.pop(q)
        loops.append(loop)
    for loop in loops:
        if len(loop) < 40: continue
        pts = loop[::3]; rec.moveTo(pts[0]); [rec.lineTo(p) for p in pts[1:]]; rec.closePath()
    return rec, -1


def glyph(rec, flip):
    bp = BoundsPen(None)
    rec.replay(bp)
    x0, y0, x1, y1 = bp.bounds
    k = SIZE / max(x1 - x0, y1 - y0)
    pen = TTGlyphPen(None)
    rec.replay(TransformPen(Cu2QuPen(pen, 1.0), (k, 0, 0, flip * k, CELL - k * (x0 + x1) / 2, MID - flip * k * (y0 + y1) / 2)))
    return pen.glyph()


found = {}
for plan, (_, code, _, _) in PLANS.items():
    for ext, read in ((".svg", svg), (".png", png)):
        path = os.path.join(LOGOS, plan + ext)
        if code and os.path.exists(path):
            found[plan] = (code, glyph(*read(path)))
order = [".notdef", *found]
fb = FontBuilder(1000, isTTF=True)
fb.setupGlyphOrder(order)
fb.setupCharacterMap({code: plan for plan, (code, _) in found.items()})
fb.setupGlyf({".notdef": TTGlyphPen(None).glyph(), **{plan: g for plan, (_, g) in found.items()}})
g = fb.font["glyf"]
fb.setupHorizontalMetrics({n: (CELL if n == ".notdef" else 2 * CELL, getattr(g[n], "xMin", 0) or 0) for n in order})
fb.setupHorizontalHeader(ascent=1020, descent=-300)
fb.setupOS2(sTypoAscender=1020, sTypoDescender=-300, usWinAscent=1020, usWinDescent=300)
fb.setupNameTable({"familyName": "Agent Quota Logos", "styleName": "Regular", "uniqueFontIdentifier": "AgentQuotaLogos-1",
                   "fullName": "Agent Quota Logos", "psName": "AgentQuotaLogos-Regular", "version": "Version 1.0"})  # macOS ignores a font without psName
fb.setupPost()
fb.save(OUT)
with open(os.path.join(ROOT, "src", "agent_quota", "logos.py"), "w") as f:
    f.write('"""Written by tools/build-logos.py: the plans that have a glyph in the font."""\nDRAWN = ' + repr(tuple(p for p, (_, code, _, _) in PLANS.items() if code in {c for c, _ in found.values()})) + "\n")
print(OUT, os.path.getsize(OUT), ", ".join(found))
