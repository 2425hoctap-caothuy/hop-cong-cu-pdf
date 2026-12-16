"""Đọc lại từng cụm chữ bằng VietOCR rồi đối chiếu với Tesseract."""
import math, os, re, sys, threading, unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
import cv2
import numpy as np
from PIL import Image

HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(HERE, 'tessdata')
_lock = threading.Lock(); _run = threading.Lock(); _s = {}


def load():
    with _lock:
        if not _s:
            import onnxruntime as ort
            o = ort.SessionOptions(); o.intra_op_num_threads = 4; o.log_severity_level = 3; o.add_session_config_entry('session.intra_op.allow_spinning', '0')
            mk = lambda n: ort.InferenceSession(os.path.join(D, n), o, providers=['CPUExecutionProvider'])
            _s['v'] = open(os.path.join(D, 'vi_vocab.txt'), encoding='utf-8').read()
            _s['d'] = mk('vi_dec.onnx'); _s['e'] = mk('vi_enc.onnx')
    return _s


def recognize(crops):
    """[ảnh xám] -> [(chữ, [độ chắc từng ký tự])]"""
    s = load(); bk = defaultdict(list); out = [('', [])] * len(crops)
    for i, c in enumerate(crops):
        h, w = c.shape[:2]
        if h < 4 or w < 4:
            continue
        nw = min(512, max(32, math.ceil(int(32 * w / h) / 10) * 10))
        a = np.asarray(Image.fromarray(np.ascontiguousarray(c)).convert('RGB').resize((nw, 32), Image.LANCZOS), np.float32).transpose(2, 0, 1) / 255
        bk[nw].append((i, a))
    with _run:
        return _go(s, bk, out)


def _go(s, bk, out):
    jobs = [(q[k:k+16]) for q in bk.values() for k in range(0, len(q), 16)]
    for q in jobs:
        hid, enc = s['e'].run(None, {'img': np.stack([a for _, a in q])})
        n = len(q); tok = np.ones(n, np.int64); done = np.zeros(n, bool); txt = [[] for _ in q]; pr = [[] for _ in q]
        for _ in range(110):
            p, hid = s['d'].run(None, {'tok': tok, 'hid0': hid, 'enc': enc})
            tok = p.argmax(1).astype(np.int64)
            for k in range(n):
                if not done[k]:
                    if tok[k] == 2:
                        done[k] = True
                    elif tok[k] > 3:
                        txt[k].append(s['v'][tok[k] - 4]); pr[k].append(float(p[k, tok[k]]))
            if done.all():
                break
        for k, (i, _) in enumerate(q):
            out[i] = (''.join(txt[k]), pr[k])
    return out


def plain(t):
    t = unicodedata.normalize('NFD', t.lower().replace('đ', 'd'))
    return ''.join(c for c in t if c.isalnum())


def words_of(txt, pr):
    """-> [(từ, độ chắc 0..100)]"""
    res = []; cur = ''; ps = []
    for c, p in zip(txt + ' ', pr + [1]):
        if c == ' ':
            if cur:
                res.append((unicodedata.normalize('NFC', cur), 100 * (min(ps) * .5 + sum(ps) / len(ps) * .5)))
            cur = ''; ps = []
        else:
            cur += c; ps.append(p)
    return res


def sim(a, b):
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, False).ratio()


def align(T, V):
    """Ghép chuỗi từ của hai bộ đọc, cho phép 1-nhiều và nhiều-1."""
    n, m = len(T), len(V); pt = [plain(t) for t in T]; pv = [plain(v) for v in V]
    S = [[-1e9] * (m + 1) for _ in range(n + 1)]; B = [[None] * (m + 1) for _ in range(n + 1)]; S[0][0] = 0
    for i in range(n + 1):
        for j in range(m + 1):
            if S[i][j] < -1e8:
                continue
            for a, b in ((1, 1), (1, 0), (0, 1), (1, 2), (1, 3), (1, 4), (2, 1), (3, 1), (2, 2)):
                if i + a > n or j + b > m:
                    continue
                if a and b:
                    x, y = ''.join(pt[i:i+a]), ''.join(pv[j:j+b])
                    g = (2 * sim(x, y) - .7) * max(1, min(len(x), len(y), 4) / 2) - .12 * (a + b - 2) if x and y else (.1 if not x and not y else -.4)
                else:
                    g = -.25 if (a and not pt[i]) or (b and not pv[j]) else -.5
                if S[i][j] + g > S[i+a][j+b]:
                    S[i+a][j+b] = S[i][j] + g; B[i+a][j+b] = (a, b)
    res = []; i, j = n, m
    while i or j:
        a, b = B[i][j]; res.append((i - a, i, j - b, j)); i -= a; j -= b
    return res[::-1]


MATH = re.compile(r'[\u2061=<>×÷≤≥≠∈∉⊂|{}\[\]^*/]|\d\s*[+]|[+]\s*\d|^[+:]$')
DASH = '-–—¬~_'


def merge_group(tw, vw):
    """tw: từ Tesseract [text, conf, x0,y0,x1,y1,base]; vw: [(từ, chắc)] -> danh sách từ mới"""
    for w in tw:
        w[0] = re.sub(r'[~¬_]+(?=[-–—]\d)', '', w[0]); w[0] = re.sub(r'(?<!\w)[¬~](?=\d)', '–', w[0])
    t = ' '.join(w[0] for w in tw); tc = min(w[1] for w in tw); v = ' '.join(x[0] for x in vw); vc = min((x[1] for x in vw), default=0)
    if not vw:
        if re.search(r'\w', t) and tc < 80:
            return [] if tc < 30 and not re.search(r'\d', t) else [w[:1] + [min(w[1], 60)] + w[2:] for w in tw]
        return tw
    if MATH.search(t) or (not plain(t) and not plain(v)):
        return tw
    if len(re.findall(r'[-–—]\d', t)) > len(re.findall(r'[-–—]\d', v)) and re.search(r'[A-D]\.', t):
        return tw
    a, b = plain(t), plain(v); dt = re.sub(r'\D', '', t); dv = re.sub(r'\D', '', v)
    if '?' in v and '?' not in t:
        v = v.replace('?', ''); vw = [(x[0].replace('?', ''), min(x[1], 85)) for x in vw if x[0].replace('?', '')]
        if not vw:
            return tw
    low = False
    if a == b or (a.isalpha() and b.isalpha() and len(b) > 2 and vc > 80):
        conf = max(vc, 75) if a == b else vc
        low = a != b and sim(a, b) < .6
        if a == b and t.lower().strip('.,:;') != v.lower().strip('.,:;') and vc < 78:
            low = True      # hai bộ đọc khác dấu nhau và không chắc
    elif dt and dv and dt == dv:
        conf = min(95, max(vc, tc))
        if len(vw) > len(tw) == 1 and re.fullmatch(r'[(]?[-–—]\d[\d.,]*[)]?[.,;:?]?', t):
            vw = [(re.sub('^([(]?)[-—]', r'\1–', ''.join(x[0] for x in vw)), vc)]
    elif dt and dv and dt != dv:
        # hai bộ đọc ra số khác nhau: chọn bên chắc hơn và luôn đánh dấu để kiểm tra
        if tc >= vc - 5 and re.fullmatch(r'[\d.,/%()–—\-]+', t):
            return [w[:1] + [min(w[1], 60)] + w[2:] for w in tw]
        conf = vc; low = re.sub('[lI|O]', '', t) == t
    else:
        if tc > 90 and vc < 85:
            return tw
        conf = vc; low = sim(a, b) < .5 and vc < 92
    # giữ dấu âm và dấu gạch mà VietOCR hay làm rơi
    m = re.match(r'^([(]?)[-–—]+(?=\d)', t)
    if m and not re.match(r'^[(]?[-–—]', vw[0][0]):
        vw = [(m.group(1) + '–' + vw[0][0].lstrip('('), vw[0][1])] + list(vw[1:])
    # giữ dấu câu cuối mà bộ kia thấy rõ
    if t[-1:] in '.:;)?!,' and vw[-1][0][-1:].isalnum() and tw[-1][1] > 80:
        vw = list(vw[:-1]) + [(vw[-1][0] + t[-1], vw[-1][1])]
    if low:
        conf = min(conf, 60)
    if len(vw) == len(tw):
        return [[x[0], min(conf, max(x[1], 75) if a == b and not low else x[1])] + w[2:] for w, x in zip(tw, vw)]
    x0, x1 = min(w[2] for w in tw), max(w[4] for w in tw); y0, y1 = min(w[3] for w in tw), max(w[5] for w in tw); base = tw[0][6]
    L = [len(x[0]) for x in vw]; tot = sum(L) + .6 * (len(L) - 1); pos = 0; res = []
    for x, n in zip(vw, L):
        res.append([x[0], min(conf, x[1]), x0 + (x1 - x0) * pos / tot, y0, x0 + (x1 - x0) * (pos + n) / tot, y1, base]); pos += n + .6
    return res


def refine(gray, groups):
    """groups: danh sách dòng, mỗi dòng là các từ Tesseract. Trả về cùng cấu trúc, chữ đã đối chiếu."""
    chunks = []
    for gi, g in enumerate(groups):
        g = sorted(g, key=lambda w: w[2]); cur = []
        hh = sorted(w[5] - w[3] for w in g)[len(g) // 2]
        for w in g:
            if cur:
                h = max(z[5] for z in cur + [w]) - min(z[3] for z in cur + [w])
                if (w[4] - cur[0][2]) / max(h, 24) > 12 or w[2] - cur[-1][4] > 1.6 * max(hh, 24):
                    chunks.append((gi, cur)); cur = []
            cur.append(w)
        chunks.append((gi, cur))
    todo = [k for k, (_, c) in enumerate(chunks) if any(ch.isalnum() for w in c for ch in w[0])]
    crops = []
    for k in todo:
        c = chunks[k][1]
        x0, x1 = int(min(w[2] for w in c)) - 6, int(max(w[4] for w in c)) + 6; y0, y1 = int(min(w[3] for w in c)) - 4, int(max(w[5] for w in c)) + 5
        crops.append(gray[max(0, y0):y1, max(0, x0):x1])
    got = dict(zip(todo, recognize(crops))); out = [[] for _ in groups]
    for k, (gi, c) in enumerate(chunks):
        if k in got and got[k][0]:
            V = words_of(*got[k]); res = []
            for i0, i1, j0, j1 in align([w[0] for w in c], [v[0] for v in V]):
                if i1 == i0:
                    continue      # chữ chỉ VietOCR thấy: thường là chữ thừa
                res += merge_group(c[i0:i1], V[j0:j1])
            c = res
        out[gi] += c
    return out
