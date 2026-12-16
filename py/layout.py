"""Cấu trúc chung của tài liệu và cách gộp chữ thành dòng, đoạn, cột."""
import re
from dataclasses import dataclass, field
from statistics import median


class Pic(tuple):
    """Mảnh hình nằm trong dòng chữ (công thức không đọc chắc): (dữ liệu, rộng, cao)"""


def ftext(f):
    return '[hình]' if isinstance(f, Pic) else f'{f[0]}/{f[1]}'


@dataclass
class W:
    t: str; x0: float; y0: float; x1: float; y1: float; base: float; size: float
    b: bool = False; i: bool = False; u: bool = False; color: int = 0; font: str = 'Times New Roman'
    sup: int = 0; conf: float = 100; frac: tuple = None; ws: bool = True


@dataclass
class Run:
    t: str; b: bool = False; i: bool = False; u: bool = False; size: float = 13; color: int = 0
    font: str = 'Times New Roman'; sup: int = 0; low: bool = False; frac: tuple = None


@dataclass
class Para:
    runs: list; bbox: tuple; align: str = 'left'; indent: float = 0; first: float = 0
    tabs: list = field(default_factory=list); pitch: float = 0; size: float = 13; kind: str = 'p'

    @property
    def text(self):
        return ''.join(ftext(r.frac) if r.frac else r.t for r in self.runs)


@dataclass
class Cell:
    r: int; c: int; rs: int; cs: int; paras: list; bbox: tuple = None

    @property
    def text(self):
        return '\n'.join(p.text for p in self.paras).strip()

    @property
    def low(self):
        return any(r.low for p in self.paras for r in p.runs)


@dataclass
class Table:
    bbox: tuple; nr: int; nc: int; cells: list; widths: list; heights: list = None
    border: bool = True; kind: str = 't'; float_: bool = False


@dataclass
class Img:
    bbox: tuple; data: bytes; float_: bool = False; kind: str = 'i'


@dataclass
class Cols:
    cols: list; bbox: tuple; kind: str = 'c'


@dataclass
class Page:
    w: float; h: float; blocks: list; region: tuple; ocr: bool = False
    bg: object = None; low: int = 0; words: list = None


class Line:
    def __init__(s, ws):
        s.ws = sorted(ws, key=lambda w: w.x0)
        n = {}
        for w in s.ws:
            if not w.frac:
                k = round(w.size * 2) / 2
                n[k] = n.get(k, 0) + len(w.t)
        s.size = max(n, key=lambda k: (n[k], k)) if n else s.ws[0].size
        bs = [w.base for w in s.ws if abs(w.size - s.size) < 1.1 and not w.frac]
        s.base = median(bs) if bs else s.ws[0].base
        s.x0 = min(w.x0 for w in s.ws); s.x1 = max(w.x1 for w in s.ws)
        s.y0 = min(w.y0 for w in s.ws); s.y1 = max(w.y1 for w in s.ws)

    @property
    def text(s):
        return ' '.join(ftext(w.frac) if w.frac else w.t for w in s.ws)

    def segs(s, k=2.2):
        out = [[s.ws[0]]]
        for a, b in zip(s.ws, s.ws[1:]):
            if b.x0 - a.x1 > max(k * s.size, 16):
                out.append([b])
            else:
                out[-1].append(b)
        return out


def mklines(words):
    lines = []
    for w in sorted([w for w in words if not w.frac], key=lambda w: (-round(w.size), w.base, w.x0)):
        best = None
        for L in lines:
            d = abs(w.base - L['b'])
            if d < (0.32 if w.size > .8 * L['s'] else 0.55) * L['s'] and (best is None or d < best[0]):
                best = (d, L)
        if best:
            best[1]['w'].append(w)
        else:
            lines.append({'b': w.base, 's': w.size, 'w': [w]})
    for w in [w for w in words if w.frac]:
        mid = (w.y0 + w.y1) / 2
        best = None
        for L in lines:
            d = abs(mid - (L['b'] - .3 * L['s']))
            if d < .8 * L['s'] and (best is None or d < best[0]):
                best = (d, L)
        if best:
            best[1]['w'].append(w)
        else:
            lines.append({'b': mid + .3 * w.size, 's': w.size, 'w': [w]})
    out = [Line(L['w']) for L in lines]
    for L in out:
        for w in L.ws:
            if not w.frac and not w.sup and w.size < .8 * L.size:
                d = L.base - w.base
                if d > .15 * L.size:
                    w.sup = 1
                elif d < -.06 * L.size:
                    w.sup = -1
                if w.sup:
                    w.size = L.size
            elif w.frac:
                w.size = L.size
    return sorted(out, key=lambda L: L.base)


BUL = re.compile(r'^([•▪●○◦➢✓❖+*\-–—]\s|[-–—•▪●➢✓❖]$|\(?\d{1,3}[.)]|[a-zđA-ZĐ][.)]|[IVXLC]{1,5}[.)]|'
                 r'(Câu|Bài|Phần|Chương|Mục|Điều|Ví dụ|Hoạt động|Dạng|Đề)\s*\d+)', re.I)
OPT = re.compile(r'^([A-DĐa-d]\s*[.)]|Câu\s|Bài\s)')


def runs_of(lines, tabs):
    runs = []

    def add(w, t):
        low = w.conf < 70
        if w.frac:
            if t:
                runs.append(Run(t, size=w.size))
            runs.append(Run('', size=w.size, color=w.color, frac=w.frac, low=low))
            return
        if runs and not runs[-1].frac:
            r = runs[-1]
            if (r.b, r.i, r.u, r.color, r.font, r.sup, r.low) == (w.b, w.i, w.u, w.color, w.font, w.sup, low) and abs(r.size - w.size) < .6:
                r.t += t + w.t
                return
        if t and (low or w.u or w.sup):
            runs.append(Run(t, size=w.size, font=w.font))
            t = ''
        runs.append(Run(t + w.t, w.b, w.i, w.u, w.size, w.color, w.font, w.sup, low))

    for k, L in enumerate(lines):
        gaps = [b.x0 - a.x1 for a, b in zip(L.ws, L.ws[1:])]
        mg = median(gaps) if gaps else 0
        for j, w in enumerate(L.ws):
            if j == 0:
                t = ' ' if k else ''
            else:
                g = gaps[j-1]; a = L.ws[j-1]
                if len(lines) == 1 and g > .9 * L.size and g > 2 * max(min(mg, .5 * L.size), .2 * L.size):
                    t = '\t'
                    tabs.append(w.x0)
                elif (not w.ws and g < .18 * L.size) or ((w.sup or a.sup) and g < .2 * L.size):
                    t = ''
                else:
                    t = ' '
            add(w, t)
    return runs


def _bold(L):
    return sum(len(w.t) for w in L.ws if w.b) > .8 * sum(len(w.t) for w in L.ws)


def flow(lines, rx0, rx1, right_at=None, joinc=False):
    """Gộp các dòng liền nhau thành đoạn văn."""
    paras = []; cur = []
    wd = rx1 - rx0

    def flush():
        if not cur:
            return
        L0 = cur[0]; n = len(cur)
        x0 = min(L.x0 for L in (cur[1:] or cur))
        tabs = []
        runs = runs_of(cur, tabs)
        al = 'left'; ind = max(0, x0 - rx0); first = L0.x0 - x0
        rr = right_at(L0) if right_at else rx1
        mid = (rx0 + rr) / 2
        if (not tabs and all(abs((L.x0 + L.x1) / 2 - mid) < max(5, .02 * wd) for L in cur)
                and max(L.x1 - L.x0 for L in cur) < .93 * wd and L0.x0 - rx0 > .04 * wd + 3
                and not (n == 1 and BUL.match(L0.text) and L0.x0 - rx0 < .15 * wd)):
            al = 'center'; ind = first = 0
        elif n == 1 and not tabs and rr - L0.x1 < max(3, .02 * wd) and L0.x0 - rx0 > .3 * wd:
            al = 'right'; ind = first = 0
        elif n > 1 and all(rr - L.x1 < 3.5 for L in cur[:-1]):
            al = 'justify'
        if abs(first) < 3:
            first = 0
        if ind < 3:
            ind = 0
        pit = median([b.base - a.base for a, b in zip(cur, cur[1:])]) if n > 1 else 0
        bb = (min(L.x0 for L in cur), min(L.y0 for L in cur), max(L.x1 for L in cur), max(L.y1 for L in cur))
        paras.append(Para(runs, bb, al, ind, first, [t - rx0 for t in tabs], pit, L0.size))
        cur.clear()

    for L in lines:
        if cur:
            P = cur[-1]
            rr = right_at(P) if right_at else rx1
            fw = L.ws[0]
            need = fw.x1 - fw.x0 + .25 * P.size
            gap = L.base - P.base
            pit = cur[-1].base - cur[-2].base if len(cur) > 1 else None
            okgap = gap < 2.05 * P.size and (pit is None or gap < pit * 1.25 + 1)
            fits = P.x1 + need < rr - 1.5
            bul = BUL.match(L.text) and not (fw.t[:1].islower() and len(fw.t) > 2)
            center = abs((P.x0 + P.x1) / 2 - (L.x0 + L.x1) / 2) < 4 and P.x0 - rx0 > 10 and L.x0 - rx0 > 10
            left = min(M.x0 for M in cur[1:]) if len(cur) > 1 else None
            okx = center or (left is None and (L.x0 <= P.x0 + 3 or BUL.match(P.text))) or (left is not None and abs(L.x0 - left) < 4)
            if not (abs(L.size - P.size) < 1.2 and okgap and not fits and not bul and okx
                    and len(P.segs(4)) == 1 and _bold(P) >= _bold(L) and (joinc or not center)):
                flush()
        cur.append(L)
    flush()
    return paras


def linegroups(lines, rx0, rx1):
    """Cụm dòng chia cột không kẻ khung (như phần Quốc hiệu) -> bảng ẩn viền."""
    out = []; k = 0
    while k < len(lines):
        L = lines[k]; sg = L.segs()
        if len(sg) >= 2 and not OPT.match(L.text):
            cols = [[s[0].x0, s[-1].x1] for s in sg]
            grp = [(L, sg)]; j = k + 1
            while j < len(lines):
                M = lines[j]; ms = M.segs()
                if M.base - lines[j-1].base > 2.6 * M.size or OPT.match(M.text):
                    break
                hit = []
                for s in ms:
                    h = [c for c, (a, b) in enumerate(cols) if s[0].x0 < b + 4 and s[-1].x1 > a - 4]
                    if len(h) != 1:
                        hit = None
                        break
                    hit.append(h[0])
                if not hit or len(set(hit)) != len(hit):
                    break
                if len(ms) == 1 and M.x1 - M.x0 > .7 * (rx1 - rx0):
                    break
                new = [list(c) for c in cols]
                for s, c in zip(ms, hit):
                    new[c][0] = min(new[c][0], s[0].x0); new[c][1] = max(new[c][1], s[-1].x1)
                if any(new[c][1] > new[c+1][0] for c in range(len(new) - 1)):
                    break
                cols = new
                grp.append((M, ms)); j += 1
            if len(grp) >= 2:
                n = len(cols)
                full = sum(len(s) == n for _, s in grp)
                multi = len(grp) >= 3 and full >= .5 * len(grp) and n >= 3
                edges = [min(rx0, cols[0][0])] + [(cols[c][1] + cols[c+1][0]) / 2 for c in range(n-1)] + [max(rx1, cols[-1][1])]
                rows = []
                for M, ms in grp:
                    if not rows or (multi and len(ms) == n):
                        rows.append([[] for _ in cols])
                    for s in ms:
                        cx = (s[0].x0 + s[-1].x1) / 2
                        c = max(q for q in range(n) if q == 0 or edges[q] <= cx)
                        rows[-1][c].append(Line(s))
                cells = [Cell(r, c, 1, 1, cellflow(ls, edges[c], edges[c+1], False)) for r, row in enumerate(rows) for c, ls in enumerate(row)]
                bb = (min(g[0].x0 for g in grp), min(g[0].y0 for g in grp), max(g[0].x1 for g in grp), max(g[0].y1 for g in grp))
                out.append(Table(bb, len(rows), n, cells, [edges[c+1] - edges[c] for c in range(n)], border=False))
                k = j
                continue
        out.append(L); k += 1
    return out


def cellflow(ls, x0, x1, joinc=True):
    """Đoạn văn trong ô: nhận biết canh giữa theo chính các dòng trong ô."""
    if not ls:
        return []
    ls = sorted(ls, key=lambda L: L.base)
    mids = [(L.x0 + L.x1) / 2 for L in ls]
    cen = len(ls) > 1 and max(mids) - min(mids) < 5 and max(L.x0 for L in ls) - min(L.x0 for L in ls) > 5
    ps = [p for L in ls for p in flow([L], x0 + 4, x1 - 4)] if cen and not joinc else flow(ls, x0 + 4, x1 - 4, joinc=joinc)
    if cen:
        for p in ps:
            p.align = 'center'; p.indent = p.first = 0
    return ps


def inside(w, b, m=0):
    cx = (w.x0 + w.x1) / 2; cy = (w.y0 + w.y1) / 2
    return b[0] - m <= cx <= b[2] + m and b[1] - m <= cy <= b[3] + m


def cellparas(ws, bb):
    return cellflow(mklines(ws), bb[0], bb[2]) if ws else []


def find_band(lines, objs, rx0, rx1):
    """Tìm phần trang chia hai cột báo."""
    band = None
    if len(lines) < 10 or rx1 - rx0 < 300:
        return None
    gx = rx0 + .38 * (rx1 - rx0)
    while gx < rx0 + .62 * (rx1 - rx0):
        run = []; best = []
        for L in lines + [None]:
            cr = L is None or any(w.x0 < gx + 5 and w.x1 > gx - 5 for w in L.ws) or any(
                o.bbox[0] < gx - 5 and o.bbox[2] > gx + 5 and o.bbox[1] < L.base < o.bbox[3] for o in objs)
            if cr:
                if len(run) > len(best):
                    best = run
                run = []
            else:
                run.append(L)
        l = [L for L in best if L.x0 < gx]; r = [L for L in best if L.x1 > gx]
        if len(l) >= 8 and len(r) >= 8:
            fl = median([max(w.x1 for w in L.ws if w.x0 < gx) - L.x0 for L in l]) / (gx - rx0)
            fr = median([L.x1 - min(w.x0 for w in L.ws if w.x0 > gx) for L in r]) / (rx1 - gx)
            if fl > .6 and fr > .6 and (band is None or len(best) > len(band[1])):
                band = (gx, best)
        gx += 3
    return band


def arrange(words, objs, pw, ph):
    """Chữ + (bảng, hình) -> các khối theo thứ tự đọc."""
    lines = mklines(words)
    tb = [o for o in objs if o.kind == 't']
    xs = [L.x0 for L in lines] + [o.bbox[0] for o in tb]; xe = [L.x1 for L in lines] + [o.bbox[2] for o in tb]
    if not xs:
        xs = [.12 * pw]; xe = [.9 * pw]
    rx0, rx1 = min(xs), max(xe)
    if rx1 - rx0 < .55 * pw:
        rx0 = min(rx0, .14 * pw); rx1 = max(rx1, pw - max(min(rx0, .14 * pw), .08 * pw))
    rx1 = max(rx1, rx0 + 80)
    band = find_band(lines, objs, rx0, rx1)
    if not band:
        return blocks(lines, objs, rx0, rx1), (rx0, rx1)
    gx, bl = band
    ya = min(L.y0 for L in bl); yb = max(L.y1 for L in bl)
    mid = lambda o: ((o.bbox[0] + o.bbox[2]) / 2, (o.bbox[1] + o.bbox[3]) / 2)
    inb = [o for o in objs if ya - 2 <= mid(o)[1] <= yb + 2]
    lo = [o for o in inb if mid(o)[0] < gx]; ro = [o for o in inb if mid(o)[0] >= gx]
    ids = {id(o) for o in inb}; rest = [o for o in objs if id(o) not in ids]
    lw = [w for L in bl for w in L.ws if w.x0 < gx]; rw = [w for L in bl for w in L.ws if w.x0 >= gx]
    up = [L for L in lines if L.base < ya]; dn = [L for L in lines if L.base > yb]
    res = blocks(up, [o for o in rest if o.bbox[1] < ya], rx0, rx1)
    res.append(Cols([blocks(mklines(q), o, min(w.x0 for w in q), max(w.x1 for w in q)) for q, o in ((lw, lo), (rw, ro))], (rx0, ya, rx1, yb)))
    res += blocks(dn, [o for o in rest if o.bbox[1] >= ya], rx0, rx1)
    return res, (rx0, rx1)


def blocks(lines, objs, rx0, rx1):
    imgs = [o for o in objs if o.kind == 'i']
    for o in imgs:
        near = [L for L in lines if o.bbox[1] + 2 < L.base - .3 * L.size < o.bbox[3] - 2 and (L.x1 <= o.bbox[0] + 4 or L.x0 >= o.bbox[2] - 4)]
        o.float_ = len(near) >= 2

    def right_at(L):
        r = rx1
        for o in imgs:
            if o.bbox[1] - 2 < L.base - .3 * L.size < o.bbox[3] + 2 and o.bbox[0] > L.x1 - 4:
                r = min(r, o.bbox[0] - 4)
        return r

    items = [(x.y0 if isinstance(x, Line) else x.bbox[1], x) for x in linegroups(lines, rx0, rx1)] if lines else []
    items += [(o.bbox[1] - (2 if o.float_ else 0), o) for o in objs]
    items.sort(key=lambda t: t[0])
    out = []; buf = []
    for _, x in items:
        if isinstance(x, Line):
            buf.append(x)
        else:
            out += flow(buf, rx0, rx1, right_at)
            buf = []
            out.append(x)
    return out + flow(buf, rx0, rx1, right_at)


def uniq(v, tol):
    out = []
    for x in sorted(v):
        if out and x - out[-1][-1] <= tol:
            out[-1].append(x)
        else:
            out.append([x])
    return [sum(g) / len(g) for g in out]


def grid_table(cells, bb, tol=3):
    xs = uniq([c[0] for c in cells] + [c[2] for c in cells], tol)
    ys = uniq([c[1] for c in cells] + [c[3] for c in cells], tol)
    ix = lambda v, x: min(range(len(v)), key=lambda k: abs(v[k] - x))
    occ = set(); res = []
    for c in sorted(cells, key=lambda c: (c[1], c[0])):
        a, b, c2, d = ix(xs, c[0]), ix(ys, c[1]), ix(xs, c[2]), ix(ys, c[3])
        sl = {(r, q) for r in range(b, d) for q in range(a, c2)}
        if not sl or sl & occ:
            continue
        occ |= sl
        res.append(Cell(b, a, d - b, c2 - a, [], tuple(c)))
    for r in range(len(ys) - 1):
        for q in range(len(xs) - 1):
            if (r, q) not in occ:
                res.append(Cell(r, q, 1, 1, [], (xs[q], ys[r], xs[q+1], ys[r+1])))
    return Table(tuple(bb), len(ys) - 1, len(xs) - 1, sorted(res, key=lambda c: (c.r, c.c)),
                 [b - a for a, b in zip(xs, xs[1:])], [b - a for a, b in zip(ys, ys[1:])])
