"""Đọc PDF (có chữ hoặc bản quét) và ảnh thành cấu trúc chung trong layout.py"""
import io, os, re, sys, threading, unicodedata
os.environ.setdefault('OMP_THREAD_LIMIT', '1')
from concurrent.futures import ThreadPoolExecutor
from statistics import median
import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageFont, ImageOps
import viocr
import vnfont
from layout import W, Img, Pic, Page, arrange, cellparas, grid_table, inside, uniq

Image.MAX_IMAGE_PIXELS = None
HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
TESS = os.path.join(HERE, 'tessdata') + os.sep
IMG = ('.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff', '.webp', '.gif', '.jfif')
R_ = pymupdf.Rect

# ---------------- PDF có chữ thật ----------------
SYM = {0xB7:'•',0xA7:'▪',0xD8:'➢',0xFC:'✓',0x76:'❖',0x2D:'-',0xCE:'∈',0xCF:'∉',0xCC:'⊂',0xC7:'∩',0xC8:'∪',0xB3:'≥',0xA3:'≤',0xB9:'≠',
       0xB4:'×',0xD7:'⋅',0xB8:'÷',0xB0:'°',0xA5:'∞',0xDE:'⇒',0xDB:'⇔',0xAE:'→',0xD0:'∠',0x5E:'⊥',0x44:'Δ',0x70:'π',0x61:'α',0x62:'β',
       0xBB:'≈',0xD6:'√',0xC6:'∅',0xB1:'±'}


def fixch(c):
    o = ord(c)
    if 0xF020 <= o <= 0xF0FF:
        o -= 0xF000
        return SYM.get(o, chr(o) if 0x28 <= o < 0x7F else '•')
    if 0x1D400 <= o <= 0x1D7FF or 0xFB00 <= o <= 0xFB06 or o == 0x210E:
        return unicodedata.normalize('NFKC', c)
    return {'\u2212': '–', '\u00a0': ' ', '\u200b': ''}.get(c, c)


def fontname(f):
    g = f.split('+')[-1].lstrip('.').lower()
    if 'cambriamath' in g or 'cambria math' in g:
        return 'Times New Roman'
    for k, v in (('mono', 'Courier New'), ('courier', 'Courier New'), ('consol', 'Courier New'), ('calibri', 'Calibri'), ('tahoma', 'Tahoma'),
                 ('verdana', 'Verdana'), ('segoe', 'Segoe UI'), ('cambria', 'Cambria'), ('arial', 'Arial'), ('helve', 'Arial'),
                 ('roboto', 'Arial'), ('sans', 'Arial')):
        if k in g:
            return v
    return 'Times New Roman'


def pdf_words(page):
    out = []; bad = n = 0
    for b in page.get_text('rawdict', flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP)['blocks']:
        for ln in b.get('lines', []):
            if abs(ln['dir'][1]) > .3:
                continue
            cur = None; ws = True
            for s in ln['spans']:
                f = s['font']; fl = s['flags']; lf = f.lower(); first = True
                bold = bool(fl & 16) or 'bold' in lf; ital = bool(fl & 2) or 'italic' in lf or 'oblique' in lf
                for c in s['chars']:
                    raw = c['c']; ch = fixch(raw); n += 1; o = ord(raw)
                    if o == 0xFFFD or (o < 32 and raw not in '\t\n\r') or 0xE000 <= o < 0xF000:
                        bad += 1
                    x0, y0, x1, y1 = c['bbox']
                    if not ch.strip():
                        cur = None; ws = True
                        continue
                    if cur is None or first or x0 - cur.x1 > .22 * s['size'] or x0 < cur.x0 - 1:
                        adj = cur is not None and -1 < x0 - cur.x1 <= .22 * s['size']
                        cur = W('', x0, y0, x1, y1, c['origin'][1], s['size'], bold, ital, color=s['color'], font=f, ws=ws or not adj)
                        out.append(cur)
                    first = False; ws = False
                    cur.t += ch; cur.x1 = max(cur.x1, x1)
    seen = set(); res = []
    for w in out:
        kx, ky = round(w.x0), round(w.base)
        if any((w.t, kx + a, ky + c) in seen for a in (-1, 0, 1) for c in (-1, 0, 1)):
            continue   # chữ in đè hai lần để giả đậm
        seen.add((w.t, kx, ky))
        w.t = unicodedata.normalize('NFC', vnfont.fix(w.t, w.font)); w.font = fontname(w.font)
        w.y0 = w.base - .78 * w.size; w.y1 = w.base + .22 * w.size
        res.append(w)
    return res, (bad / n if n else 0)


def balance(f):
    """Cho khung phân số đối xứng quanh vạch để xếp đúng dòng chữ."""
    mid = f.base - .3 * f.size; h = max(mid - f.y0, f.y1 - mid)
    f.y0, f.y1 = mid - h, mid + h


def find_frac(bars, words):
    fr = []; used = set(); ub = []
    for x0, y, x1 in bars:
        up = []; dn = []; near = False
        for w in words:
            if id(w) in used:
                continue
            above = 0 <= y - w.base < .75 * w.size + 1
            if x0 - 1.5 <= w.x0 and w.x1 <= x1 + 1.5:
                if above:
                    up.append(w)
                elif 0 < w.base - y < 1.45 * w.size:
                    dn.append(w)
            elif 0 <= y - w.base < .45 * w.size and (abs(w.x1 - x0) < .35 * w.size or abs(w.x0 - x1) < .35 * w.size or (w.x0 < x1 and w.x1 > x0)):
                near = True
        if up and dn and not near and x1 - x0 < 160:
            join = lambda q: ' '.join(w.t for w in sorted(q, key=lambda w: w.x0))
            s = max(w.size for w in up + dn)
            f = W('', x0, min(w.base - .75 * w.size for w in up), x1, max(w.base + .1 * w.size for w in dn), y + .3 * s, s,
                  frac=(join(up), join(dn)), conf=min(w.conf for w in up + dn), color=up[0].color)
            balance(f); fr.append(f); ub.append((x0, y, x1))
            used |= {id(w) for w in up + dn}
    return fr, used, ub


def cluster(rs, g):
    rs = [R_(r) for r in rs]; ch = True
    while ch:
        ch = False; out = []
        for r in rs:
            for k, o in enumerate(out):
                if (o + (-g, -g, g, g)).intersects(r):
                    out[k] = o | r; ch = True
                    break
            else:
                out.append(r)
        rs = out
    return rs


def digital(page, words):
    pw, ph = page.rect.width, page.rect.height
    dr = page.get_drawings()
    bars = [(d['rect'].x0, (d['rect'].y0 + d['rect'].y1) / 2, d['rect'].x1) for d in dr if d['rect'].height <= 1.8 and 3 < d['rect'].width < 200]
    tabs = []
    try:
        found = page.find_tables(use_layout=False).tables
    except Exception:
        found = []
    edges = [c for t in found for c in t.cells if c]
    bars = [b for b in bars if not any((abs(b[1] - c[1]) < 2 or abs(b[1] - c[3]) < 2) and b[0] < c[2] - 2 and b[2] > c[0] + 2 for c in edges)]
    fr, used, ub = find_frac(bars, words)
    words = [w for w in words if id(w) not in used]
    for t in found:
        bb = tuple(t.bbox); cells = [tuple(c) for c in t.cells if c]
        if len(cells) < 2 or bb[2] - bb[0] < 40:
            continue
        T = grid_table(cells, bb)
        inn = [w for w in words + fr if inside(w, bb, 1)]
        if not inn or len(T.cells) < 2:
            continue
        for c in T.cells:
            c.paras = cellparas([w for w in inn if inside(w, c.bbox)], c.bbox)
        tabs.append(T); ids = {id(w) for w in inn}
        words = [w for w in words if id(w) not in ids]; fr = [w for w in fr if id(w) not in ids]
    objs = list(tabs); tb = [R_(t.bbox) + (-2, -2, 2, 2) for t in tabs]
    under = set()
    for k, (x0, y, x1) in enumerate(bars):
        if (x0, y, x1) in ub:
            continue
        for w in words:
            if w.x0 >= x0 - 2 and w.x1 <= x1 + 2 and -1 <= y - w.base < .3 * w.size:
                w.u = True; under.add((x0, y, x1))
    skip = set(ub) | under
    pics = [R_(im['bbox']) & page.rect for im in page.get_image_info()]
    pics = [r for r in pics if r.width >= 8 and r.height >= 8 and r.get_area() < .85 * page.rect.get_area()]
    keep = []
    for d in dr:
        r = d['rect']
        if (r.x0, (r.y0 + r.y1) / 2, r.x1) in skip or any((t & r).get_area() > .6 * r.get_area() or t.contains(r) for t in tb):
            continue
        if r.width > .9 * pw and r.height > .85 * ph:
            continue
        if d['type'] == 'f' and d.get('fill') and min(d['fill']) > .97:
            continue
        keep.append(R_(r) + (-1, -1, 1, 1))
    rects = cluster(pics + [r for r in cluster(keep, 6) if r.width > 22 and r.height > 22], 4)
    for r in rects:
        if r.width > 60 and r.height > 40:    # kéo theo tên điểm A, B, M... nằm sát hình
            near = r + (-7, -7, 7, 7)
            for w in words + fr:
                wr = R_(w.x0, w.y0, w.x1, w.y1)
                if len(w.t) <= 4 and near.intersects(wr) and not any(
                        v is not w and abs(v.base - w.base) < 2 and not near.contains(R_(v.x0, v.y0, v.x1, v.y1)) for v in words):
                    r |= wr
        r &= page.rect
        inn = [w for w in words + fr if inside(w, r)]
        if sum(len(w.t) for w in inn) > 140 and not any((i & r).get_area() > .5 * r.get_area() for i in pics):
            continue      # khung viền quanh đoạn văn: giữ chữ, không biến thành hình
        ids = {id(w) for w in inn}
        words = [w for w in words if id(w) not in ids]; fr = [w for w in fr if id(w) not in ids]
        objs.append(Img(tuple(r), page.get_pixmap(dpi=220, clip=r).tobytes('png')))
    bl, reg = arrange(words + fr, objs, pw, ph)
    return Page(pw, ph, bl, reg)


# ---------------- Ảnh / bản quét ----------------
_tl = threading.local()


def ocr(gray, psm=3, wl='', ox=0, oy=0, sc=1.0):
    """-> [[chữ, độ chắc, x0, y0, x1, y1, chân chữ]] theo toạ độ ảnh gốc"""
    import tesserocr
    if not hasattr(_tl, 'a'):
        _tl.a = tesserocr.PyTessBaseAPI(path=TESS, lang='vie', psm=3)
        _tl.a.SetVariable('debug_file', 'nul')
    a = _tl.a; lv = tesserocr.RIL.WORD; out = []
    a.SetPageSegMode(psm); a.SetVariable('tessedit_char_whitelist', wl)
    a.SetImage(Image.fromarray(np.ascontiguousarray(gray))); a.SetSourceResolution(300); a.Recognize()
    it = a.GetIterator()
    if it is None:
        return out
    for x in tesserocr.iterate_level(it, lv):
        try:
            t = x.GetUTF8Text(lv)
        except RuntimeError:
            continue
        bb = x.BoundingBox(lv) if t and t.strip() else None
        if not bb:
            continue
        bl = x.Baseline(lv); by = (bl[0][1] + bl[1][1]) / 2 if bl else bb[3]
        out.append([unicodedata.normalize('NFC', t.strip()), x.Confidence(lv), bb[0] / sc + ox, bb[1] / sc + oy, bb[2] / sc + ox, bb[3] / sc + oy, by / sc + oy])
    if any(SUP.search(w[0]) for w in out):
        mark_sup(a, out, ox, oy, sc)
    return out


SUP = re.compile(r'[a-zA-Z0-9)][0-9]')


def mark_sup(a, out, ox, oy, sc):
    """Tìm số mũ: chữ số nhỏ và nằm cao hơn chân chữ. Đánh dấu bằng ký tự ẩn U+2061."""
    import tesserocr
    lv = tesserocr.RIL.SYMBOL; sy = []
    for x in tesserocr.iterate_level(a.GetIterator(), lv):
        try:
            t = x.GetUTF8Text(lv)
        except RuntimeError:
            continue
        bb = x.BoundingBox(lv)
        if t and bb:
            sy.append((t, bb[0] / sc + ox, bb[1] / sc + oy, bb[2] / sc + ox, bb[3] / sc + oy))
    for w in out:
        if not SUP.search(w[0]):
            continue
        q = [s for s in sy if w[2] - 1 <= (s[1] + s[3]) / 2 <= w[4] + 1 and w[3] - 1 <= (s[2] + s[4]) / 2 <= w[5] + 1]
        if ''.join(s[0] for s in q) != w[0] or len(q) < 2:
            continue
        full = max([s[4] - s[2] for s in q if s[0].isdigit()] + [w[6] - w[3]]); t = ''
        for k, s in enumerate(q):
            up = s[0].isdigit() and k and s[4] < w[6] - .22 * full and s[4] - s[2] < .85 * full
            t += ('\u2061' if up else '') + s[0]
        w[0] = t


def find_sheet(img):
    """Tìm tờ giấy trong ảnh chụp và nắn cho vuông."""
    h, w = img.shape[:2]; s = 700 / max(h, w)
    g = cv2.GaussianBlur(cv2.cvtColor(cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY), (7, 7), 0)
    best = None
    m1 = cv2.threshold(g, 0, 255, cv2.THRESH_OTSU)[1]; e = cv2.dilate(cv2.Canny(g, 40, 120), np.ones((3, 3)))
    for m in (cv2.morphologyEx(m1, cv2.MORPH_CLOSE, np.ones((15, 15))), cv2.morphologyEx(e, cv2.MORPH_CLOSE, np.ones((5, 5)))):
        for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            if cv2.contourArea(c) < .35 * g.size:
                continue
            hull = cv2.convexHull(c)
            for eps in (.02, .03, .05):
                q = cv2.approxPolyDP(hull, eps * cv2.arcLength(hull, True), True)
                if len(q) == 4 and cv2.contourArea(q) > .35 * g.size:
                    if best is None or cv2.contourArea(q) > cv2.contourArea(best):
                        best = q
                    break
    if best is None or cv2.contourArea(best) > .985 * g.size:
        return img, False
    q = best.reshape(4, 2).astype(np.float32) / s
    su = q.sum(1); d = q[:, 0] - q[:, 1]
    q = np.array([q[su.argmin()], q[d.argmax()], q[su.argmax()], q[d.argmin()]], np.float32)
    mask = np.zeros(g.shape, np.uint8); cv2.fillConvexPoly(mask, (q * s).astype(np.int32), 255)
    if (mask == 0).sum() > 50 and np.median(g[mask > 0]) - np.median(g[mask == 0]) < 25:
        return img, False      # bên ngoài không khác giấy: đừng cắt
    nw = int(max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3]))); nh = int(max(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1])))
    k = max(4, int(.004 * nw))
    M = cv2.getPerspectiveTransform(q, np.array([[-k, -k], [nw + k, -k], [nw + k, nh + k], [-k, nh + k]], np.float32))
    return cv2.warpPerspective(img, M, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255)), True


def flatten(img):
    """Xoá bóng, đưa nền giấy về trắng, giữ màu mực."""
    out = []; s = max(1, max(img.shape[:2]) // 900)
    for c in cv2.split(img):
        sm = cv2.resize(c, (max(1, c.shape[1] // s), max(1, c.shape[0] // s)), interpolation=cv2.INTER_AREA)
        bg = cv2.resize(cv2.medianBlur(cv2.dilate(sm, np.ones((9, 9))), 31), (c.shape[1], c.shape[0]))
        out.append(np.clip(c.astype(np.float32) / np.maximum(bg, 40) * 255, 0, 255))
    return np.clip((cv2.merge(out) - 60) * 255 / (238 - 60), 0, 255).astype(np.uint8)


def deskew(img):
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY); s = min(1, 1000 / max(g.shape))
    g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    b = 255 - cv2.threshold(g, 0, 255, cv2.THRESH_OTSU)[1]; h, w = b.shape

    def score(a):
        p = cv2.warpAffine(b, cv2.getRotationMatrix2D((w / 2, h / 2), float(a), 1), (w, h), flags=cv2.INTER_NEAREST).sum(1, dtype=np.float64)
        return ((p[1:] - p[:-1]) ** 2).sum()
    best = max(np.arange(-6, 6.1, .5), key=score); best = max(np.arange(best - .4, best + .41, .1), key=score)
    if abs(best) < .12 or score(best) < 1.03 * score(0):
        return img
    H, Wd = img.shape[:2]
    return cv2.warpAffine(img, cv2.getRotationMatrix2D((Wd / 2, H / 2), float(best), 1), (Wd, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def orient(img):
    """Ảnh bị xoay 90/180 độ: thử các chiều, chọn chiều đọc được nhiều chữ nhất."""
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY); s = min(1, 1400 / max(g.shape))
    g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    conf = lambda a: sum(x[1] * len(x[0]) for x in ocr(a) if x[1] > 50 and len(x[0]) > 1)
    c0 = conf(g)
    if c0 > 9000:
        return img
    best = (c0 * 1.25 + 200, 0)
    for k in (1, 2, 3):
        c = conf(np.rot90(g, k))
        if c > best[0]:
            best = (c, k)
    return np.rot90(img, best[1]).copy() if best[1] else img


def clean(img, photo=True):
    was = False
    if photo:
        img, was = find_sheet(img)
    if cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).mean() < 100:
        img = 255 - img      # chữ trắng nền đen
    return deskew(flatten(img)), was


def find_grids(bw, S):
    """Tìm các bảng có kẻ khung. S = số điểm ảnh mỗi pt."""
    sq = max(3, int(2 * S))
    H = cv2.morphologyEx(cv2.morphologyEx(bw, cv2.MORPH_CLOSE, np.ones((1, sq))), cv2.MORPH_OPEN, np.ones((1, int(22 * S))))
    V = cv2.morphologyEx(cv2.morphologyEx(bw, cv2.MORPH_CLOSE, np.ones((3, 1))), cv2.MORPH_OPEN, np.ones((int(12 * S), 1)))

    def thin(M, horiz):
        n, lb, st, _ = cv2.connectedComponentsWithStats(M); ok = np.zeros(n, np.uint8)
        for k in range(1, n):
            if st[k][4] / max(st[k][2] if horiz else st[k][3], 1) <= 4 * S:
                ok[k] = 255
        return ok[lb]
    H = thin(H, True); V = thin(V, False); k = max(3, int(1.5 * S))
    V = cv2.morphologyEx(V, cv2.MORPH_CLOSE, np.ones((int(4 * S), 1)))
    Hd = cv2.dilate(H, np.ones((int(5 * S), int(5 * S)))); n, lb, st, _ = cv2.connectedComponentsWithStats(V); ok = np.zeros(n, np.uint8)
    for q in range(1, n):
        x, y, a, b = [int(v) for v in st[q][:4]]
        ends = [Hd[y, x:x+a].any(), Hd[y + b - 1, x:x+a].any()]
        ok[q] = 255 if all(ends) or (any(ends) and b > 40 * S) or b > 120 * S else 0
    V = ok[lb]
    # đường ngang không gặp đường dọc nào (gạch chân, vạch phân số) không phải khung bảng
    Vd = cv2.dilate(V, np.ones((int(5 * S), int(5 * S)))); n, lb, st, _ = cv2.connectedComponentsWithStats(H); ok = np.zeros(n, np.uint8)
    ok[np.unique(lb[(Vd > 0) & (lb > 0)])] = 255; H = ok[lb]
    n, lb, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(H | V, np.ones((k, k)))); grids = []
    for q in range(1, n):
        x, y, a, b = [int(v) for v in st[q][:4]]
        if a < 60 * S or b < 14 * S:
            continue
        m = lb[y:y+b, x:x+a] == q; hh = (H[y:y+b, x:x+a] > 0) & m; vv = (V[y:y+b, x:x+a] > 0) & m
        if not vv.any() or not hh.any():
            continue

        def pos(M, horiz):
            s2 = cv2.connectedComponentsWithStats(M.astype(np.uint8))[2][1:]
            return uniq([float(s[1] + s[3] / 2) if horiz else float(s[0] + s[2] / 2) for s in s2], 5 * S)
        ys = pos(hh, True); xs = pos(vv, False); nr = len(ys) - 1; nc = len(xs) - 1
        if nr < 1 or nc < 1 or nr * nc < 2:
            continue
        par = {(r, c): (r, c) for r in range(nr) for c in range(nc)}

        def f(z):
            while par[z] != z:
                z = par[z]
            return z
        t = int(4 * S)

        def wall(M, x0, y0, x1, y1, vertical):
            sub = M[int(max(0, y0)):int(max(0, y1)), int(max(0, x0)):int(max(0, x1))]
            return sub.size > 0 and sub.any(axis=1 if vertical else 0).mean() > .5
        for r in range(nr):
            for c in range(nc):
                if c + 1 < nc and not wall(vv, xs[c+1] - t, ys[r] + t / 2, xs[c+1] + t, ys[r+1] - t / 2, True):
                    par[f((r, c+1))] = f((r, c))
                if r + 1 < nr and not wall(hh, xs[c] + t / 2, ys[r+1] - t, xs[c+1] - t / 2, ys[r+1] + t, False):
                    par[f((r+1, c))] = f((r, c))
        gr = {}
        for z in par:
            gr.setdefault(f(z), []).append(z)
        cells = []
        for g in gr.values():
            r0 = min(z[0] for z in g); r1 = max(z[0] for z in g); c0 = min(z[1] for z in g); c1 = max(z[1] for z in g)
            if len(g) != (r1 - r0 + 1) * (c1 - c0 + 1):
                cells += [(xs[c] + x, ys[r] + y, xs[c+1] + x, ys[r+1] + y) for r, c in g]
            else:
                cells.append((xs[c0] + x, ys[r0] + y, xs[c1+1] + x, ys[r1+1] + y))
        if len(cells) >= 2:
            grids.append(((x + xs[0], y + ys[0], x + xs[-1], y + ys[-1]), cells))
    grids.sort(key=lambda g: -(g[0][2] - g[0][0]) * (g[0][3] - g[0][1])); res = []
    for g in grids:
        if not any(o[0][0] - 3 <= g[0][0] and o[0][1] - 3 <= g[0][1] and o[0][2] + 3 >= g[0][2] and o[0][3] + 3 >= g[0][3] for o in res):
            res.append(g)
    return res, cv2.dilate(H | V, np.ones((3, 3)))


def fix_comma(w, ink):
    """Dấu phẩy thập phân hay bị đọc sót (8,5 -> 85): soi lại từng nét mực của con số."""
    t = w[0]
    if not re.fullmatch(r'[-–—]?\d{2,}', t):
        return
    x0, y0, x1, y1 = [int(v) for v in w[2:6]]; p = max(2, (y1 - y0) // 4)
    st = cv2.connectedComponentsWithStats(ink[max(0, y0):y1 + p, max(0, x0 - 1):x1 + 1])[2][1:]
    cs = [tuple(int(v) for v in s) for s in st if s[4] >= 6]
    if not cs:
        return
    hm = max(c[3] for c in cs); big = sorted([c for c in cs if c[3] > .65 * hm], key=lambda c: c[0]); nd = len(t.lstrip('-–—'))
    if len(big) != nd:
        return
    for s in cs:
        if .08 * hm < s[3] < .5 * hm and s[2] < .45 * hm and s[1] + s[3] / 2 > big[0][1] + .72 * hm:
            k = sum(b[0] + b[2] / 2 < s[0] + s[2] / 2 for b in big)
            if 0 < k < nd:
                q = len(t) - nd + k
                w[0] = t[:q] + (',' if s[3] > 1.35 * s[2] or s[1] + s[3] > big[0][1] + hm * 1.06 else '.') + t[q:]
                return


_F = {}


def textw(t, b):
    if b not in _F:
        _F[b] = ImageFont.truetype(os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', 'timesbd.ttf' if b else 'times.ttf'), 100)
    q = _F[b].getbbox(t)
    return q[2] - q[0]


def rows_of(ws):
    L = []
    for w in sorted(ws, key=lambda w: w.x0):
        for l in L:
            p = l[-1]; hh = max(p.y1 - p.y0, w.y1 - w.y0)
            if abs(p.base - w.base) < .35 * hh and w.x0 - p.x1 < 3 * hh:
                l.append(w)
                break
        else:
            L.append([w])
    return L


class _B:
    def __init__(s, v): s.v = v; s.x0, s.y0, s.x1, s.y1, s.base = v[2:7]


LAB = re.compile(r'(?<![A-Za-zÀ-ỹ])([A-D])\.(?=[^\s.])')


def split_word(v):
    """'B.-12C.42' -> 'B.' '-12' 'C.' '42'"""
    v[0] = re.sub(r'(\d[.:])\(', r'\1 (', v[0])
    parts = LAB.sub(r' \1. ', re.sub(r'(?<=\d)([A-D])\.', r' \1.', v[0])).split()
    if len(parts) < 2:
        return [v]
    tot = sum(len(p) for p in parts); pos = 0; out = []
    for p in parts:
        out.append([p, v[1], v[2] + (v[4] - v[2]) * pos / tot, v[3], v[2] + (v[4] - v[2]) * (pos + len(p) - .3) / tot, v[5], v[6]]); pos += len(p)
    return out


def reread(gray, lm, raw):
    g = gray.copy(); g[lm > 0] = 255; by = {}
    for v, cid in raw:
        if v[5] - v[3] > 4 and v[4] - v[2] > 2:
            by.setdefault(cid, []).append(_B(v))
    groups = []; ids = []
    for cid, q in by.items():
        for l in rows_of(q):
            groups.append([b.v for b in l]); ids.append(cid)
    return [(x, cid) for res, cid in zip(viocr.refine(g, groups), ids) for v in res for x in split_word(v)]


NUM = '0123456789+-–.,()'


def image_fracs(gray, bw, S):
    """Phân số trong ảnh: một vạch ngang ngắn, có số sát trên và sát dưới, hai bên trống."""
    res = []; H, Wd = bw.shape; m = int(1.5 * S); gp = int(16 * S); side = int(2.2 * S)
    for s in cv2.connectedComponentsWithStats(bw)[2][1:]:
        x, y, a, b = [int(v) for v in s[:4]]
        if not (3.5 * S < a < 60 * S and b < 2.2 * S and a > 2.5 * b):
            continue

        def part(y0, y1):
            y0 = max(0, y0); x_ = max(0, x - m); sub = bw[y0:min(H, y1), x_:x + a + m]
            if sub.size == 0:
                return []
            return [(int(q[0]) + x_, int(q[1]) + y0, int(q[2]), int(q[3])) for q in cv2.connectedComponentsWithStats(sub)[2][1:] if q[4] > 5]
        u = [c for c in part(y - gp, y - 1) if c[3] > 3 * S and y - (c[1] + c[3]) < 3.4 * S and c[1] > y - gp + 1]
        d = [c for c in part(y + b + 1, y + b + gp) if c[3] > 3 * S and c[1] - (y + b) < 4.4 * S and c[1] + c[3] < y + b + gp - 1]
        if not u or not d:
            continue
        uy, ub = min(c[1] for c in u), max(c[1] + c[3] for c in u); dy, db = min(c[1] for c in d), max(c[1] + c[3] for c in d)
        sides = [bw[p:q, l:r] for p, q in ((uy, ub), (dy, db)) for l, r in ((max(0, x - side - m), max(0, x - m)), (x + a + m, x + a + m + side))]
        if any((q > 0).mean() > .04 for q in sides if q.size):
            continue
        ow = max(max(c[0] + c[2] for c in q) - min(c[0] for c in q) for q in (u, d))
        if ow < .35 * a:
            continue
        got = []
        for (y0, y1), cs in (((uy, ub), u), ((dy, db), d)):
            hm = max(c[3] for c in cs); cs = sorted(cs); neg = ''; x0_ = max(0, x - m)
            fl = part(y0, y1); fl = sorted(c for c in fl if c[2] > 1.6 * c[3] and c[3] < .3 * hm and y0 + .3 * hm < c[1] < y0 + .8 * hm)
            if fl and fl[0][0] + fl[0][2] <= cs[0][0] + 2:
                neg = '–'; x0_ = fl[0][0] + fl[0][2] + 1
            z = 44 / max(8, y1 - y0); cr = cv2.resize(gray[max(0, y0 - 2):y1 + 2, x0_:x + a + m], None, fx=z, fy=z, interpolation=cv2.INTER_CUBIC)
            cr = cv2.copyMakeBorder(cr, 30, 30, 40, 40, cv2.BORDER_CONSTANT, value=255); opts = []
            for psm, wl in ((7, NUM), (8, NUM), (10, NUM), (7, NUM + 'xyzabmnk')):
                o = ocr(cr, psm, wl)
                if o:
                    opts.append((min(v[1] for v in o) - (0 if wl == NUM else 12), neg + ''.join(v[0] for v in o)))
                if opts and opts[-1][0] > 80:
                    break
            got.append(max(opts) if opts else (0, ''))
        if not got[0][1] or not got[1][1]:
            continue
        sz = max(8, min((ub - uy) / S / .67, 30))
        f = W('', x / S, uy / S, (x + a) / S, db / S, (y + b / 2) / S + .3 * sz, sz, frac=tuple(re.sub('[-—]', '–', g[1]) for g in got), conf=min(g[0] for g in got))
        res.append((f, (max(0, x - m), max(0, uy - 2), x + a + m, db + 3)))
    return res


def operators(ink, frs, S):
    """Dấu +, –, = đứng cạnh phân số: nhận bằng hình dạng nét, vì bộ đọc chữ hay làm rơi."""
    out = []
    for f in frs:
        mid = f.base - .3 * f.size; R = 5 * S
        for left in (False, True):
            x0 = int((f.x0 - 13) * S) if left else int((f.x1 + 1) * S); x1 = int((f.x0 - 1) * S) if left else int((f.x1 + 13) * S)
            y0 = int(mid * S - R); x0 = max(0, x0); y0 = max(0, y0); sub = ink[y0:int(mid * S + R), x0:x1]
            if sub.size == 0:
                continue
            cs = [tuple(int(v) for v in c) for c in cv2.connectedComponentsWithStats(sub)[2][1:] if c[4] > S * S * .5]
            if not cs or any(c[0] <= 0 or c[0] + c[2] >= sub.shape[1] or c[1] <= 0 or c[1] + c[3] >= sub.shape[0] for c in cs):
                cs = [c for c in cs if c[0] > 0 and c[0] + c[2] < sub.shape[1] and c[1] > 0 and c[1] + c[3] < sub.shape[0]]
            cs.sort(key=lambda c: -c[0] if left else c[0])
            if not cs:
                continue
            c = cs[0]; flat = lambda c: c[2] > 2.2 * c[3] and 2.5 * S < c[2] < 12 * S; t = ''; box = c
            if flat(c):
                tw_ = [d for d in cs[1:] if flat(d) and abs(d[0] - c[0]) < 2 * S and abs(d[2] - c[2]) < 2 * S]
                t = '=' if tw_ else '–'
                if tw_:
                    d = tw_[0]; box = (min(c[0], d[0]), min(c[1], d[1]), max(c[2], d[2]), abs(c[1] - d[1]) + max(c[3], d[3]))
            elif .75 < c[2] / c[3] < 1.33 and 3 * S < c[2] < 11 * S:
                q = sub[c[1]:c[1]+c[3], c[0]:c[0]+c[2]] > 0; k = max(1, c[3] // 4); kk = max(1, c[2] // 4)
                if q[c[3]//2-1:c[3]//2+2].mean() > .8 and q[:, c[2]//2-1:c[2]//2+2].mean() > .8 and q[:k, :kk].mean() < .1 and q[-k:, -kk:].mean() < .1 and q[:k, -kk:].mean() < .1 and q[-k:, :kk].mean() < .1:
                    t = '+'
            if t:
                w = W(t, (x0 + box[0]) / S, (y0 + box[1]) / S, (x0 + box[0] + box[2]) / S, (y0 + box[1] + box[3]) / S, f.base, f.size); w.st = 0
                if not any(abs(o.x0 - w.x0) < 2 and abs(o.y0 - w.y0) < 4 for o in out):
                    out.append(w)
    return out


def count_low(bl):
    n = 0
    for b in bl:
        ps = [b] if b.kind == 'p' else [p for c in b.cells for p in c.paras] if b.kind == 't' else []
        n += sum(r.low for p in ps for r in p.runs) + (sum(count_low(c) for c in b.cols) if b.kind == 'c' else 0)
    return n


def dashes(ink, ws, S):
    """Dấu gạch ngang giữa hai từ mà bộ đọc chữ bỏ sót (2026 – 2027)."""
    out = []
    for g in rows_of([w for w in ws if not w.frac]):
        for a, b in zip(g, g[1:]):
            if not .7 * a.size < b.x0 - a.x1 < 3 * a.size:
                continue
            y0 = int((a.base - .62 * a.size) * S); x0 = int((a.x1 + .4) * S); sub = ink[max(0, y0):int(a.base * S) + 2, x0:int((b.x0 - .4) * S)]
            cs = [c for c in cv2.connectedComponentsWithStats(sub)[2][1:] if c[4] > S * S * .4] if sub.size else []
            if len(cs) == 1 and cs[0][2] > 2.5 * cs[0][3] and .25 * a.size * S < cs[0][2] < 1.3 * a.size * S:
                c = cs[0]; w = W('–', (x0 + c[0]) / S, a.y0, (x0 + c[0] + c[2]) / S, a.y1, a.base, a.size, a.b); w.st = 0; out.append(w)
    return out


def read_image(img, pt_w=None, pt_h=None, photo=True, want_bg=False):
    """Ảnh RGB -> Page"""
    img, was = clean(orient(img), photo)
    h, w = img.shape[:2]; ar = h / w
    pagelike = bool(pt_w) or was or 1.2 < ar < 1.62 or (.62 < ar < .83 and w > 1000)
    f = (2480 if h >= w else 3300) / w if pagelike else min(3.0, max(1.0, 2200 / w))
    f = min(max(f, .4), 4)
    if abs(f - 1) > .03:
        img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA)
    h, w = img.shape[:2]; gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    if pt_w and (pt_w > pt_h) != (w > h):
        pt_w, pt_h = pt_h, pt_w
    S = w / (pt_w or (595.3 if h >= w else 841.9)) if pagelike else 300 / 72
    bw = cv2.threshold(gray, 170, 255, cv2.THRESH_BINARY_INV)[1]
    grids, lm = find_grids(bw, S)
    work = gray.copy(); work[lm > 0] = 255; ink = bw.copy(); ink[lm > 0] = 0
    frs = []
    for fr, (a, b, c, d) in image_fracs(gray, ink, S):
        balance(fr); frs.append(fr); work[b:d, a:c] = 255; ink[b:d, a:c] = 0
    ops = operators(ink, frs, S)
    for o in ops:
        b = [int(v * S) for v in (o.x0, o.y0, o.x1, o.y1)]; work[b[1] - 2:b[3] + 3, b[0] - 2:b[2] + 3] = 255; ink[b[1] - 2:b[3] + 3, b[0] - 2:b[2] + 3] = 0
    body = work.copy()
    for bb, _ in grids:
        a, b, c, d = [int(v) for v in bb]; body[max(0, b - 3):d + 3, max(0, a - 3):c + 3] = 255
    raw = [(v, 0) for v in ocr(body, 3)]; tabs = []
    for bb, cells in grids:
        T = grid_table(cells, bb, 3 * S)
        for c in T.cells:
            p = int(.8 * S); x0, y0, x1, y1 = [int(v) + q for v, q in zip(c.bbox, (p, p, -p, -p))]
            if x1 - x0 < 6 or y1 - y0 < 6:
                continue
            st = cv2.connectedComponentsWithStats(ink[y0:y1, x0:x1])[2][1:]
            good = [s for s in st if s[3] > 2 * S or s[4] > 2.5 * S * S]
            if not good:
                continue
            gx0 = max(0, min(s[0] for s in good) - 12); gx1 = max(s[0] + s[2] for s in good) + 12
            gy0 = max(0, min(s[1] for s in good) - 14); gy1 = max(s[1] + s[3] for s in good) + 14
            cr = cv2.copyMakeBorder(work[y0+gy0:min(y1, y0+gy1), x0+gx0:min(x1, x0+gx1)], 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=255)
            psm = 7 if cr.shape[0] - 48 < 22 * S else 6; off = dict(ox=x0 + gx0 - 24, oy=y0 + gy0 - 24); o = ocr(cr, psm, **off)
            avg = lambda q: sum(v[1] for v in q) / len(q) if q else 0
            if not o or min(v[1] for v in o) < 75:
                for z, ps in ((1.6, psm), (.75, psm), (1.0, 8)):
                    o2 = ocr(cv2.resize(cr, None, fx=z, fy=z, interpolation=cv2.INTER_CUBIC), ps, sc=z, **off)
                    if avg(o2) > avg(o) + 3:
                        o = o2
            raw += [(v, id(c)) for v in o]; c.key = id(c)
        tabs.append(T)
    raw = reread(gray, lm, raw)
    ws = []; bycell = {}
    for v, cid in raw:
        if v[0] in ('-', '–', '—', '--', '—-', '––', '-—') and v[4] - v[2] > 1.2 * (v[5] - v[3]):
            v[0] = '–'; v[1] = max(v[1], 72)
        elif (not re.search(r'\w', v[0]) and v[1] < (25 if v[0] == '?' else 45)) or (re.fullmatch(r"[|¦_'`´~.,:;¡ˆ^]+", v[0]) and v[1] < 80):
            continue
        fix_comma(v, ink)
        x0, y0, x1, y1 = [int(q) for q in v[2:6]]; sub = ink[max(0, y0):y1, max(0, x0):x1]; stroke = 0
        if sub.size and sub.any():
            dt = cv2.distanceTransform(sub, cv2.DIST_L2, 3); rd = dt[(dt >= cv2.dilate(dt, np.ones((3, 3)))) & (dt > 0)]
            stroke = 2 * float(rd.mean()) / S if rd.size else 0
        ps = re.findall(r'\u2061\d+|[^\u2061]+', re.sub(r'(?<=\d)\u2061', '', v[0]) if re.search(r'\u2061\d\u2061', v[0]) else v[0]); tot = sum(len(p) for p in ps); at = 0
        for k, p in enumerate(ps):
            sup = p.startswith('\u2061'); L = v[4] - v[2]
            x = W(p.strip('\u2061'), (v[2] + L * at / tot) / S, v[3] / S, (v[2] + L * (at + len(p)) / tot) / S, v[5] / S, v[6] / S, 12, conf=v[1], ws=k == 0, sup=int(sup)); x.st = stroke; at += len(p)
            (ws if cid == 0 else bycell.setdefault(cid, [])).append(x)
    allws = ws + [x for q in bycell.values() for x in q] + ops
    # cỡ chữ suy từ bề rộng, chữ đậm suy từ độ dày nét
    groups = rows_of(ws) + [l for q in bycell.values() for l in rows_of(q)]

    def est(q, b):
        m = sum(textw(x.t, b) for x in q)
        return 100 * sum(x.x1 - x.x0 for x in q) / m if m else 12
    sts = []
    for g in groups:
        s = est(g, False)
        for x in g:
            x.size = s
        big = [x.st for x in g if len(x.t) > 1]
        if big and 6 < s < 40:
            sts += [median(big) / s] * sum(len(x.t) for x in g)
    ref = float(np.percentile(sts, 35)) if sts else 1
    z0 = sorted(x.size for x in allws for _ in x.t); main0 = median(z0) if z0 else 12
    for g in groups:
        big = [x.st for x in g if len(x.t) > 1] or [x.st for x in g]; s = g[0].size; nl = sum(c.isalpha() for x in g for c in x.t)
        isb = nl >= 2 and median(big) / max(s, 1) > 1.25 * ref or nl >= 8 and s > 1.06 * main0 and median(big) / max(est(g, True), 1) > 1.25 * ref
        if isb:
            s = est(g, True)
        for x in g:
            x.b = isb or (len(x.t) > 3 and x.st / max(s, 1) > 1.38 * ref); x.size = s
    sz = sorted(x.size for x in allws for _ in x.t); main = median(sz) if sz else 12
    if not pagelike and sz:        # ảnh cắt một góc: quy về cỡ chữ 13 cho dễ đọc
        k = 13 / main; S /= k; main = 13
        for x in allws + frs:
            for at in ('x0', 'x1', 'y0', 'y1', 'base', 'size'):
                setattr(x, at, getattr(x, at) * k)
    for g in groups:
        s = median([x.size for x in g]); s = main if abs(s - main) < .11 * main or len(''.join(x.t for x in g)) < 4 else s
        s = min(48, max(7, round(s * 2) / 2))
        for x in g:
            x.size = s; x.y0 = min(x.y0, x.base - .7 * s); x.y1 = max(x.y1, x.base + .1 * s)
    for x in frs + ops:
        x.size = round(main)
    for o in ops:
        o.base = next((f.base for f in frs if abs((f.y0 + f.y1) / 2 - (o.y0 + o.y1) / 2) < 6), o.base)
    ws += [o for o in ops if not any(inside(o, T.bbox) for T in tabs)] if pagelike or not tabs else []
    nfr = list(frs)
    for T in tabs:
        T.bbox = tuple(v / S for v in T.bbox); T.widths = [v / S for v in T.widths]; T.heights = [v / S for v in T.heights]
        for c in T.cells:
            c.bbox = tuple(v / S for v in c.bbox)
            c.paras = cellparas(bycell.get(getattr(c, 'key', -1), []) + [x for x in frs if inside(x, c.bbox)], c.bbox)
        frs = [x for x in frs if not inside(x, T.bbox)]
    tabs = [T for T in tabs if sum(bool(c.paras) for c in T.cells) >= 2]
    objs = list(tabs)
    # phần mực còn lại không phải chữ -> hình vẽ, con dấu, chữ ký
    rem = bw.copy(); e = int(6 * S)

    def wipe(r, m):
        rem[max(0, int(r[1] * S) - m):int(r[3] * S) + m, max(0, int(r[0] * S) - m):int(r[2] * S) + m] = 0
    for T in tabs:
        wipe(T.bbox, 8)
    for x in ws:
        if x.frac or (x.conf > 55 and (len(x.t) > 1 or x.conf > 80)):
            wipe((x.x0, x.y0, x.x1, x.y1), 4)
    for x in frs:
        wipe((x.x0, x.y0, x.x1, x.y1), 4)
    rem[:e] = 0; rem[-e:] = 0; rem[:, :e] = 0; rem[:, -e:] = 0
    small = (cv2.resize(rem, (w // 4, h // 4), interpolation=cv2.INTER_AREA) > 40).astype(np.uint8); k = max(3, int(7 * S / 4))
    for q in cv2.connectedComponentsWithStats(cv2.dilate(small, np.ones((k, k))))[2][1:]:
        a, b, c, d = [int(v) * 4 for v in q[:4]]
        if c < 34 * S or d < 14 * S or (c < 60 * S and d < 30 * S) or (rem[b:b+d, a:a+c] > 0).sum() < 26 * S * S:
            continue
        r = [a / S, b / S, (a + c) / S, (b + d) / S]
        if d < 2.6 * main * S:
            a0, b0, a1, b1 = max(0, a - 4), max(0, b - 4), a + c + 4, b + d + 4
            wk = work[b0:b1, a0:a1].copy()
            for s in cv2.connectedComponentsWithStats(ink[b0:b1, a0:a1])[2][1:]:
                if s[2] > 8 * S and s[3] < 2 * S:
                    wk[s[1]:s[1] + s[3], s[0]:s[0] + s[2]] = 255      # gạch trang trí
            got = ocr(cv2.copyMakeBorder(wk, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255), 7, ox=a0 - 20, oy=b0 - 20)
            if got and sum(v[1] * len(v[0]) for v in got) / sum(len(v[0]) for v in got) > 68 and sum(len(v[0]) for v in got) > 3:
                ws = [x for x in ws if not inside(x, r)]
                for v, _ in reread(gray, lm, [(v, 0) for v in got]):
                    v[0] = v[0].replace('\u2061', '')
                    fix_comma(v, ink)
                    x = W(v[0], v[2] / S, v[3] / S, v[4] / S, v[5] / S, v[6] / S, round(main * 2) / 2, conf=min(v[1], 90)); x.st = 0; ws.append(x); allws.append(x)
                continue
            mate = [x for x in ws if r[1] < x.base - .3 * x.size < r[3] and not inside(x, r) and (abs(x.x1 - r[0]) < 60 or abs(x.x0 - r[2]) < 60)]
            if mate:      # công thức không đọc chắc: giữ nguyên hình ngay trong dòng chữ
                ws = [x for x in ws if not inside(x, r)]; bf = io.BytesIO(); Image.fromarray(img[b0:b1, a0:a1]).save(bf, 'PNG')
                x = W('', r[0], mate[0].y0, r[2], mate[0].y1, mate[0].base, mate[0].size, frac=Pic((bf.getvalue(), (a1 - a0) / S, (b1 - b0) / S))); x.st = 0; ws.append(x)
                continue
        for x in ws:
            if len(x.t) <= 3 and x.x0 < r[2] + 6 and x.x1 > r[0] - 6 and x.y0 < r[3] + 8 and x.y1 > r[1] - 8 and not any(
                    y is not x and abs(y.base - x.base) < 4 and (y.x1 < r[0] - 8 or y.x0 > r[2] + 8) for y in ws):
                r = [min(r[0], x.x0 - 1), min(r[1], x.y0 - 1), max(r[2], x.x1 + 1), max(r[3], x.y1 + 1)]
        inn = [x for x in ws if inside(x, r)]
        if sum(len(x.t) for x in inn if x.conf > 70) > 80:
            continue
        ids = {id(x) for x in inn}; ws = [x for x in ws if id(x) not in ids]; frs = [x for x in frs if not inside(x, r)]
        a, b, c, d = [int(max(0, v * S)) for v in r]; bf = io.BytesIO(); Image.fromarray(img[b:d, a:c]).save(bf, 'PNG')
        objs.append(Img(tuple(r), bf.getvalue()))
    ws = [x for x in ws if x.conf > 25]; ws += dashes(ink, ws, S)
    bl, reg = arrange(ws + frs, objs, w / S, h / S)
    P = Page(pt_w or w / S, pt_h or h / S, bl, reg, True)
    P.words = allws; P.fracs = nfr; P.low = count_low(bl); P.img = img; P.S = S
    if want_bg:
        P.bg = img.copy()
        for x in allws + nfr:
            P.bg[max(0, int(x.y0 * S) - 4):int(x.y1 * S) + 4, max(0, int(x.x0 * S) - 4):int(x.x1 * S) + 4] = 255
    return P


# ---------------- mở tệp ----------------
def load_img(path):
    im = ImageOps.exif_transpose(Image.open(path))
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA'); bg = Image.new('RGBA', im.size, 'white'); bg.alpha_composite(im); im = bg
    return np.array(im.convert('RGB'))


def is_scan(page, words, bad):
    if bad > .06:
        return True
    n = sum(len(w.t) for w in words)
    if n >= 40:
        return False
    ar = sum((R_(i['bbox']) & page.rect).get_area() for i in page.get_image_info()) / page.rect.get_area()
    return ar > .45 or (n == 0 and (ar > .05 or len(page.get_drawings()) > 30))


def page_img(page, dpi=300):
    dpi = min(dpi, int(3500 * 72 / max(page.rect.width, page.rect.height)))
    p = page.get_pixmap(dpi=dpi, alpha=False)
    return np.frombuffer(p.samples, np.uint8).reshape(p.h, p.w, p.n)[:, :, :3].copy()


def read_file(path, prog=lambda a, b: None, want_bg=False, force_ocr=False):
    if path.lower().endswith(IMG):
        prog(0, 1); p = read_image(load_img(path), want_bg=want_bg); prog(1, 1)
        return [p]
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError('File này có mật khẩu. Bạn dùng "Mở khoá PDF" trước, rồi đổi file đã mở khoá.')
    n = len(doc); out = [None] * n; todo = []
    for k in range(n):
        page = doc[k]
        if page.rotation:
            page.remove_rotation()
        ws, bad = pdf_words(page)
        if force_ocr or is_scan(page, ws, bad):
            todo.append((k, page_img(page), page.rect.width, page.rect.height))
        else:
            out[k] = digital(page, ws); out[k].words = ws
        if len(todo) >= 8 or (todo and k == n - 1):
            with ThreadPoolExecutor(min(4, os.cpu_count() or 2)) as ex:
                for (q, *_), p in zip(todo, ex.map(lambda a: read_image(a[1], a[2], a[3], want_bg=want_bg), todo)):
                    out[q] = p; prog(sum(o is not None for o in out), n)
            todo = []
        prog(sum(o is not None for o in out), n)
    return out
