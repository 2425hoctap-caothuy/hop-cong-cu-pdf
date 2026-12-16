"""Phần nối giữa trang web và bộ mã của app. Chạy trong trình duyệt bằng Pyodide, không có máy chủ."""
import io, json, os, re, shutil, sys, traceback, types, uuid, zipfile
import js
from pyodide.ffi import to_js

os.environ['WINDIR'] = '/win'; os.makedirs('/win/Fonts', exist_ok=True); os.makedirs('/in', exist_ok=True)
OUT = '/out'; FILES = {}

# ---- tesserocr giả: chỉ để docread.mark_sup duyệt từng ký tự
_t = types.ModuleType('tesserocr'); _t.RIL = types.SimpleNamespace(WORD=3, SYMBOL=4); _t.iterate_level = lambda it, lv: it
sys.modules['tesserocr'] = _t

import numpy as np
import pymupdf


def need_font(n):
    p = '/win/Fonts/' + n
    if not os.path.exists(p):
        js.fetchInto('font:' + n, p)
    return p


class _Sym:
    def __init__(s, v): s.v = v
    def GetUTF8Text(s, lv): return s.v[0]
    def BoundingBox(s, lv): return s.v[1:5]


class _Api:
    def GetIterator(s): return [_Sym(v) for v in json.loads(js.tessSymbols())]


class _Pool:
    """Trình duyệt không chia luồng cho Python: làm lần lượt."""
    def __init__(s, *a): pass
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def map(s, f, it): return map(f, it)


def _ocr(gray, psm=3, wl='', ox=0, oy=0, sc=1.0):
    import docread as d
    g = np.ascontiguousarray(gray); h, w = g.shape[:2]; out = []
    for t, c, x0, y0, x1, y1, by in json.loads(js.tessWords(to_js(g.ravel()), w, h, int(psm), wl)):
        if t and t.strip():
            out.append([d.unicodedata.normalize('NFC', t.strip()), c, x0 / sc + ox, y0 / sc + oy, x1 / sc + ox, y1 / sc + oy, by / sc + oy])
    if any(d.SUP.search(x[0]) for x in out):
        d.mark_sup(_Api(), out, ox, oy, sc)
    return out


def _go(s, bk, out):
    for q in [q[k:k+16] for q in bk.values() for k in range(0, len(q), 16)]:
        a = np.stack([a for _, a in q]).astype(np.float32); n = len(q)
        r = js.vietocr(to_js(a.ravel()), n, a.shape[3]).to_py(); tok = np.asarray(r[0]).reshape(-1, n); pr = np.asarray(r[1]).reshape(-1, n)
        for k, (i, _) in enumerate(q):
            txt = []; ps = []
            for j in range(len(tok)):
                if tok[j, k] == 2:
                    break
                if tok[j, k] > 3:
                    txt.append(s['v'][tok[j, k] - 4]); ps.append(float(pr[j, k]))
            out[i] = (''.join(txt), ps)
    return out


def _load():
    import viocr
    if not viocr._s:
        js.fetchInto('vocab', '/tmp/vocab.txt'); viocr._s['v'] = open('/tmp/vocab.txt', encoding='utf-8').read()
    return viocr._s


_ready = False


def mods():
    global _ready
    import tools, docread, docwrite, viocr
    if not _ready:
        _ready = True; docread.ocr = _ocr; docread.ThreadPoolExecutor = _Pool; viocr._go = _go; viocr.load = _load
        f0 = tools.font; tw = docread.textw

        def font(*a, **k):
            p = f0(*a, **k); need_font(os.path.basename(p)); return p

        def textw(t, b):
            need_font('timesbd.ttf' if b else 'times.ttf'); return tw(t, b)
        tools.font = font; docread.textw = textw
    return tools


def up(name, data):
    name = os.path.basename(name.replace('\\', '/')) or 'file'; ext = os.path.splitext(name)[1].lower(); i = uuid.uuid4().hex
    p = '/in/' + i + (ext if ext[1:].isalnum() else '.bin')
    with open(p, 'wb') as f:
        f.write(data.to_memoryview() if hasattr(data, 'to_memoryview') else data)
    FILES[i] = {'path': p, 'name': name, 'ext': ext}; d = {'pages': 1, 'locked': False}
    if ext == '.pdf':
        try:
            x = pymupdf.open(p); d['locked'] = bool(x.needs_pass); d['pages'] = 0 if d['locked'] else len(x); x.close()
        except Exception:
            d['pages'] = 0; d['bad'] = True
    return json.dumps({'id': i, 'name': name, 'ext': ext, 'size': os.path.getsize(p), **d})


def drop(i):
    f = FILES.pop(i, None)
    if f and os.path.exists(f['path']):
        os.remove(f['path'])


def page(i, p, w):
    f = FILES[i]; w = max(40, min(w, 2200))
    if f['ext'] != '.pdf':
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(f['path'])).convert('RGB'); im.thumbnail((w, w * 3)); b = io.BytesIO(); im.save(b, 'JPEG', quality=85)
        return to_js(b.getvalue())
    d = pymupdf.open(f['path']); pg = d[p]; z = w / pg.rect.width; b = pg.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False).tobytes('jpg', jpg_quality=88); d.close()
    return to_js(b)


def pages(i):
    d = pymupdf.open(FILES[i]['path']); out = []; fields = []
    for pg in d:
        if pg.rotation:
            pg.remove_rotation()
        out.append([pg.rect.width, pg.rect.height])
        for w in pg.widgets() or []:
            k = {pymupdf.PDF_WIDGET_TYPE_TEXT: 'text', pymupdf.PDF_WIDGET_TYPE_CHECKBOX: 'check', pymupdf.PDF_WIDGET_TYPE_COMBOBOX: 'combo'}.get(w.field_type)
            if k:
                r = w.rect; fields.append({'p': pg.number, 'name': w.field_name, 'k': k, 'x': r.x0, 'y': r.y0, 'w': r.width, 'h': r.height,
                                           'v': w.field_value not in ('Off', '', None, False) if k == 'check' else (w.field_value or ''), 'opts': w.choice_values or []})
    d.close()
    return json.dumps({'pages': out, 'fields': fields})


def needs_ocr(tool, ids, o):
    """Có trang nào phải đọc chữ từ hình không? Có thì mới tải bộ đọc chữ."""
    o = json.loads(o); ids = list(ids)
    if tool == 'scan_pdf':
        return o.get('text', 'yes') == 'yes'
    if tool not in ('pdf_word', 'pdf_excel', 'pdf_ppt', 'pdf_md', 'ocr_pdf'):
        return False
    if o.get('ocr') == 'yes' or o.get('all') == 'yes':
        return True
    mods(); import docread
    for i in ids:
        if FILES[i]['ext'] != '.pdf':
            return True
        try:
            d = pymupdf.open(FILES[i]['path'])
            for pg in ([] if d.needs_pass else d):
                if docread.is_scan(pg, *docread.pdf_words(pg)):
                    return True
        except Exception:
            pass
    return False


def run(tool, ids, o, slow=False):
    tools = mods(); shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT)
    try:
        files = [tools.F(FILES[i]['path'], FILES[i]['name']) for i in ids]
        res, note = tools.RUN[tool](files, json.loads(o), OUT, lambda p, m='': js.progress(float(max(0, min(1, p))), m + ('. Trang ảnh có thể mất tới 1 phút.' if slow else ''))); out = []
        for r in res:
            if os.path.isdir(r):
                z = r + '.zip'
                with zipfile.ZipFile(z, 'w', zipfile.ZIP_STORED) as a:
                    for n in sorted(os.listdir(r)):
                        a.write(os.path.join(r, n), n)
                out.append({'path': z, 'name': os.path.basename(z), 'n': len(os.listdir(r))})
            else:
                out.append({'path': r, 'name': os.path.basename(r)})
        return json.dumps({'note': note, 'files': out})
    except tools.Loi as e:
        return json.dumps({'err': str(e)})
    except MemoryError:
        return json.dumps({'err': 'File quá lớn so với bộ nhớ trình duyệt. Bạn tách nhỏ file ra rồi thử lại.'})
    except Exception:
        print(tool + '\n' + traceback.format_exc())
        return json.dumps({'err': 'Có lỗi lạ, chưa xử lý được file này. Bạn thử "Sửa file PDF hỏng" trước.'})
