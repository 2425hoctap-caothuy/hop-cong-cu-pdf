"""Tất cả công cụ. Mỗi hàm: (files, o, dst, prog) -> (danh sách tệp kết quả, ghi chú). Không bao giờ ghi đè tệp gốc."""
import base64, difflib, io, os, re, shutil, subprocess, sys, tempfile, threading, time
import numpy as np
import pymupdf
from PIL import Image, ImageOps

R = pymupdf.Rect
WIN = os.environ.get('WINDIR', r'C:\Windows')
FONTS = {'Times New Roman': ('times.ttf', 'timesbd.ttf', 'timesi.ttf', 'timesbi.ttf'), 'Arial': ('arial.ttf', 'arialbd.ttf', 'ariali.ttf', 'arialbi.ttf')}


class Loi(Exception):
    """Lỗi có lời giải thích dễ hiểu cho người dùng"""


class F:
    def __init__(s, path, name):
        s.path, s.name = path, name
        s.stem, s.ext = os.path.splitext(name); s.ext = s.ext.lower()


def font(name='Times New Roman', b=False, i=False):
    return os.path.join(WIN, 'Fonts', FONTS.get(name, FONTS['Times New Roman'])[int(b) + 2 * int(i)])


def uniq(dst, name):
    dst = os.path.abspath(dst)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .') or 'ket-qua'
    stem, ext = os.path.splitext(name); stem = stem[:120]; p = os.path.join(dst, stem + ext); k = 2
    while os.path.exists(p):
        p = os.path.join(dst, f'{stem} ({k}){ext}'); k += 1
    return p


def sub(dst, name):
    p = uniq(dst, name); os.makedirs(p)
    return p


def opn(f, pw=None):
    try:
        d = pymupdf.open(f.path)
    except Exception:
        raise Loi(f'Không mở được "{f.name}". File có thể bị hỏng, bạn thử công cụ "Sửa file PDF hỏng".')
    if d.needs_pass and not (pw and d.authenticate(pw)):
        raise Loi(f'"{f.name}" có mật khẩu. Bạn dùng "Mở khoá PDF" trước nhé.')
    return d


def spaces(d):
    """Phông Times/Arial làm dấu cách thành "cách cứng", khiến Ctrl+F không ra. Sửa lại bảng mã."""
    done = set()
    for pg in d:
        for ft in pg.get_fonts():
            x = ft[0]
            if x in done or ft[2] != 'Type0':
                continue
            done.add(x); k = d.xref_get_key(x, 'ToUnicode')
            if k[0] == 'xref':
                u = int(k[1].split()[0]); b = d.xref_stream(u)
                if b and b'<00a0>' in b.lower():
                    d.update_stream(u, re.sub(rb'<00[aA]0>', b'<0020>', b))


def save(d, path, **k):
    try:
        spaces(d)
    except Exception:
        pass
    d.save(path, garbage=3, deflate=True, **k); d.close()
    return path


def rgb(h):
    h = (h or '#000000').lstrip('#')
    return tuple(int(h[k:k+2], 16) / 255 for k in (0, 2, 4))


def ranges(t, n):
    """'1-3, 5' -> [[0,1,2],[4]]"""
    out = []
    for part in re.split(r'[,;]+', t or ''):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r'(\d+)\s*(?:[-–]\s*(\d+))?', part)
        if not m:
            raise Loi(f'Chưa hiểu "{part}". Bạn ghi số trang kiểu: 1-3, 5, 8-10')
        a = int(m[1]); b = int(m[2] or a)
        if not (1 <= a <= n and 1 <= b <= n):
            raise Loi(f'File chỉ có {n} trang, không có trang {max(a, b)}.')
        out.append(list(range(a - 1, b)) if a <= b else list(range(a - 1, b - 2, -1)))
    if not out:
        raise Loi('Bạn chưa ghi số trang cần chọn.')
    return out


# ---------- đổi từ PDF, ảnh ----------
def _read(f, o, prog, k, n, **kw):
    import docread
    try:
        return docread.read_file(f.path, lambda a, b: prog((k + a / max(1, b)) / n, f'Đang đọc {f.name}: trang {a}/{b}'), force_ocr=o.get('ocr') == 'yes', **kw)
    except ValueError as e:
        raise Loi(str(e))
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, OSError):
        raise Loi(f'Không mở được "{f.name}". File có thể bị hỏng hoặc không đúng loại.')


def _note(pages):
    ocr = sum(p.ocr for p in pages); low = sum(p.low for p in pages)
    if not ocr:
        return ''
    return f'{ocr} trang là ảnh nên máy phải tự đọc chữ. ' + (f'Có {low} chỗ chưa chắc, đã tô vàng: bạn xem lại những chỗ đó, nhất là con số.' if low else 'Bạn vẫn nên xem lướt lại, nhất là con số.')


def _conv(ext, writer, **kw):
    def run(files, o, dst, prog):
        res = []; allp = []
        for k, f in enumerate(files):
            pages = _read(f, o, prog, k, len(files), **kw); p = uniq(dst, f.stem + ext)
            writer(pages, p, o, f); res.append(p); allp += pages
        return res, _note(allp)
    return run


def _mark(o):
    return o.get('mark', 'yes') == 'yes'


def _docx(pages, p, o, f):
    import docwrite
    docwrite.to_docx(pages, p, _mark(o))


def _xlsx(pages, p, o, f):
    import docwrite
    docwrite.to_xlsx(pages, p, _mark(o))


def _md(pages, p, o, f):
    import docwrite
    docwrite.to_md(pages, p)


def _pptx(pages, p, o, f):
    import docwrite
    bgs = []; doc = pymupdf.open(f.path) if f.ext == '.pdf' else None
    for n, pg in enumerate(pages):
        b = io.BytesIO()
        if pg.bg is not None:
            im = pg.bg.copy(); S = pg.S
            for x in pg.blocks:
                if x.kind == 'i':
                    a, c, d, e = [int(max(0, v * S)) for v in x.bbox]; im[c:e, a:d] = 255
            Image.fromarray(im).resize((int(im.shape[1] * .6), int(im.shape[0] * .6)), Image.LANCZOS).save(b, 'JPEG', quality=85)
        else:
            page = doc[n]
            if page.rotation:
                page.remove_rotation()
            for x in pg.blocks:
                if x.kind == 'i':
                    page.add_redact_annot(R(x.bbox), fill=False)
            for blk in page.get_text('dict')['blocks']:
                for ln in blk.get('lines', []):
                    page.add_redact_annot(R(ln['bbox']), fill=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            # phân số sẽ thành chữ "3/4" nên bỏ vạch cũ; hình đã tách riêng thì xoá khỏi nền
            px = page.get_pixmap(dpi=150, alpha=False); im = np.frombuffer(px.samples, np.uint8).reshape(px.h, px.w, 3).copy(); S = 150 / 72
            for x in pg.blocks:
                if x.kind == 'i':
                    a, c, d, e = [int(max(0, v * S)) for v in x.bbox]; im[c:e+1, a:d+1] = 255
            for d in page.get_drawings():
                r = d['rect']
                if r.height <= 1.8 and 3 < r.width < 60 and _is_frac(pg, r):
                    im[int(r.y0 * S) - 2:int(r.y1 * S) + 3, int(r.x0 * S) - 1:int(r.x1 * S) + 2] = 255
            Image.fromarray(im).save(b, 'PNG', optimize=True)
        bgs.append(b.getvalue())
    docwrite.to_pptx(pages, bgs, p, _mark(o))


def _is_frac(pg, r):
    def it(bl):
        for b in bl:
            if b.kind == 'p':
                yield b
            elif b.kind == 't':
                for c in b.cells:
                    yield from c.paras
            elif b.kind == 'c':
                for c in b.cols:
                    yield from it(c)
    y = (r.y0 + r.y1) / 2
    return any(any(q.frac for q in p.runs) and p.bbox[1] <= y <= p.bbox[3] and p.bbox[0] - 2 <= r.x0 and r.x1 <= p.bbox[2] + 2 for p in it(pg.blocks))


def pdf_jpg(files, o, dst, prog):
    res = []; dpi = int(o.get('dpi', 150)); n = len(files); cnt = 0
    for k, f in enumerate(files):
        d = opn(f); out = sub(dst, f.stem + ' - ảnh')
        if o.get('mode') == 'extract':
            seen = set()
            for pg in d:
                for im in pg.get_images(full=True):
                    if im[0] in seen:
                        continue
                    seen.add(im[0]); x = d.extract_image(im[0])
                    if x and x['width'] > 20 and x['height'] > 20:
                        cnt += 1; open(os.path.join(out, f'hinh {len(seen):03d}.{x["ext"]}'), 'wb').write(x['image'])
        else:
            for pg in d:
                pg.get_pixmap(dpi=dpi, alpha=False).save(os.path.join(out, f'trang {pg.number+1:03d}.jpg'), jpg_quality=92); cnt += 1
                prog((k + (pg.number + 1) / len(d)) / n, f'Trang {pg.number+1}/{len(d)}')
        if not os.listdir(out):
            os.rmdir(out); raise Loi(f'"{f.name}" không có hình rời nào bên trong. Bạn chọn "Mỗi trang thành một ảnh" nhé.')
        res.append(out)
    return res, f'Đã tạo {cnt} ảnh.'


# ---------- đổi sang PDF ----------
def _pids(exe):
    t = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {exe}', '/FO', 'CSV', '/NH'], capture_output=True, text=True, errors='ignore', creationflags=0x08000000).stdout
    return set(re.findall(r'","(\d+)"', t))


def office(kind, files, o, dst, prog):
    prog_id, exe = {'word': ('Word.Application', 'WINWORD.EXE'), 'excel': ('Excel.Application', 'EXCEL.EXE'), 'ppt': ('PowerPoint.Application', 'POWERPNT.EXE')}[kind]
    res = []; err = []; before = _pids(exe); state = {'t': time.time(), 'name': ''}

    def work():
        import pythoncom
        import win32com.client as w
        pythoncom.CoInitialize(); app = None
        try:
            try:
                app = w.DispatchEx(prog_id)
            except Exception:
                raise Loi(f'Không mở được {prog_id.split(".")[0]} trên máy này. Công cụ này cần có Microsoft Office.')
            if kind != 'ppt':
                app.Visible = False
                app.DisplayAlerts = 0
            else:
                app.DisplayAlerts = 1
            try:
                app.AutomationSecurity = 3      # không cho macro chạy
            except Exception:
                pass
            for k, f in enumerate(files):
                state['t'] = time.time(); state['name'] = f.name; prog(k / len(files), f'Đang đổi {f.name}')
                out = uniq(dst, f.stem + '.pdf'); src = os.path.abspath(f.path)
                try:
                    if kind == 'word':
                        d = app.Documents.Open(src, ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False, PasswordDocument='?')
                        d.ExportAsFixedFormat(out, 17, OptimizeFor=0, CreateBookmarks=1, UseISO19005_1=o.get('pdfa') == 'yes'); d.Close(0)
                    elif kind == 'excel':
                        d = app.Workbooks.Open(src, UpdateLinks=0, ReadOnly=True, Password='?')
                        if o.get('fit', 'yes') == 'yes':
                            for ws in d.Worksheets:
                                try:
                                    ws.PageSetup.Zoom = False; ws.PageSetup.FitToPagesWide = 1; ws.PageSetup.FitToPagesTall = False
                                    if o.get('land') == 'yes':
                                        ws.PageSetup.Orientation = 2
                                except Exception:
                                    pass
                        d.ExportAsFixedFormat(0, out); d.Close(False)
                    else:
                        d = app.Presentations.Open(src, ReadOnly=True, Untitled=False, WithWindow=False); d.SaveAs(out, 32); d.Close()
                except Exception:
                    raise Loi(f'Không đổi được "{f.name}". File có thể đang có mật khẩu, bị hỏng hoặc đang ở chế độ chặn.')
                res.append(out)
        except Exception as e:
            err.append(e)
        finally:
            try:
                if app is not None and (kind != 'ppt' or app.Presentations.Count == 0):
                    app.Quit()
            except Exception:
                pass
            app = None; pythoncom.CoUninitialize()
    t = threading.Thread(target=work, daemon=True); t.start()
    while t.is_alive():
        t.join(1)
        if time.time() - state['t'] > 240:
            for p in _pids(exe) - before:      # chỉ tắt đúng tiến trình do app này mở
                subprocess.run(['taskkill', '/PID', p, '/F'], capture_output=True, creationflags=0x08000000)
            raise Loi(f'Đổi "{state["name"]}" quá lâu nên đã dừng. Bạn mở file đó lên xem có hộp thoại nào hiện ra không.')
    if err:
        raise err[0]
    return res, ''


def _img(path):
    return ImageOps.exif_transpose(Image.open(path)).convert('RGB')


def jpg_pdf(files, o, dst, prog):
    mg = {'none': 0, 'small': 20, 'big': 50}[o.get('margin', 'small')]; res = []; one = o.get('one', 'yes') == 'yes'; d = pymupdf.open()
    for k, f in enumerate(files):
        prog(k / len(files), f.name)
        try:
            im = _img(f.path)
        except Exception:
            raise Loi(f'"{f.name}" không phải ảnh đọc được.')
        w, h = im.size; s = min(1, 3000 / max(w, h)); im = im.resize((int(w * s), int(h * s)), Image.LANCZOS) if s < 1 else im
        b = io.BytesIO(); im.save(b, 'JPEG', quality=90); ori = o.get('ori', 'auto')
        if o.get('size', 'a4') == 'a4':
            land = ori == 'land' or (ori == 'auto' and w > h); pw, ph = (842, 595) if land else (595, 842)
        else:
            z = 595 / w; pw, ph = 595 + 2 * mg, h * z + 2 * mg
        pg = d.new_page(width=pw, height=ph); pg.insert_image(R(mg, mg, pw - mg, ph - mg), stream=b.getvalue())
        if not one:
            res.append(save(d, uniq(dst, f.stem + '.pdf'))); d = pymupdf.open()
    if one:
        res.append(save(d, uniq(dst, (files[0].stem if len(files) == 1 else f'{files[0].stem} và {len(files)-1} ảnh khác') + '.pdf')))
    return res, ''


def _add_ocr_page(d, P, fnt, text=True):
    """Trang mới: ảnh đã làm sạch + lớp chữ ẩn để tìm kiếm, bôi chọn."""
    b = io.BytesIO(); im = Image.fromarray(P.img); s = min(1, 1754 / min(im.size))
    if s < 1:
        im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
    im.save(b, 'JPEG', quality=82); h = P.img.shape[0] / P.S; w = P.img.shape[1] / P.S
    pg = d.new_page(width=w, height=h); pg.insert_image(pg.rect, stream=b.getvalue())
    if text:
        for x in P.words:
            L = fnt.text_length(x.t, 1)
            if x.t and L > 0 and x.x1 > x.x0:
                pg.insert_text((x.x0, x.base), x.t + ' ', fontsize=max(2, min(80, (x.x1 - x.x0) / L)), fontname='VN', fontfile=font(), render_mode=3)


def scan_pdf(files, o, dst, prog):
    import docread
    d = pymupdf.open(); fnt = pymupdf.Font(fontfile=font())
    for k, f in enumerate(files):
        prog(k / len(files), f'Đang làm sạch {f.name}')
        try:
            im = docread.load_img(f.path)
        except Exception:
            raise Loi(f'"{f.name}" không phải ảnh đọc được.')
        if o.get('text', 'yes') == 'yes':
            P = docread.read_image(im)
        else:
            class P: pass
            P.img = docread.clean(im)[0]; P.S = P.img.shape[1] / (595.3 if P.img.shape[0] >= P.img.shape[1] else 841.9); P.words = []
        if o.get('gray') == 'yes':
            g = np.asarray(Image.fromarray(P.img).convert('L')); P.img = np.dstack([g] * 3)
        _add_ocr_page(d, P, fnt)
    d.subset_fonts()
    return [save(d, uniq(dst, files[0].stem + ' - bản quét.pdf'))], 'Đã nắn thẳng, xoá bóng và làm nền trắng.'


def ocr_pdf(files, o, dst, prog):
    import docread
    res = []; fnt = pymupdf.Font(fontfile=font()); tot = 0
    for k, f in enumerate(files):
        src = opn(f); d = pymupdf.open(); n = len(src)
        for pg in src:
            prog((k + pg.number / n) / len(files), f'{f.name}: trang {pg.number+1}/{n}')
            ws, bad = docread.pdf_words(pg)
            if o.get('all') == 'yes' or docread.is_scan(pg, ws, bad):
                _add_ocr_page(d, docread.read_image(docread.page_img(pg), pg.rect.width, pg.rect.height), fnt); tot += 1
            else:
                d.insert_pdf(src, from_page=pg.number, to_page=pg.number)
        d.subset_fonts(); res.append(save(d, uniq(dst, f.stem + ' - có chữ.pdf')))
    return res, f'Đã đọc chữ {tot} trang. Giờ bạn tìm kiếm (Ctrl+F) và bôi chọn chữ được.' if tot else 'File này vốn đã có chữ thật, không cần đọc lại.'


def _edge():
    for b in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        for p in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
            q = os.path.join(os.environ.get(b, ''), p)
            if os.path.exists(q):
                return q
    raise Loi('Không tìm thấy trình duyệt Edge hoặc Chrome trên máy.')


def html_pdf(files, o, dst, prog):
    jobs = [(f.stem, 'file:///' + os.path.abspath(f.path).replace('\\', '/').replace('#', '%23')) for f in files]; u = (o.get('url') or '').strip()
    if u:
        if not re.match(r'https?://', u):
            u = 'https://' + u
        if not re.match(r'https?://[^\s"<>]+$', u):
            raise Loi('Địa chỉ trang web chưa đúng.')
        jobs.append((re.sub(r'^https?://(www\.)?', '', u).strip('/').replace('/', ' ')[:60], u))
    if not jobs:
        raise Loi('Bạn dán địa chỉ trang web hoặc chọn file HTML nhé.')
    res = []
    for k, (n, u) in enumerate(jobs):
        prog(k / len(jobs), 'Đang mở trang'); out = uniq(dst, n + '.pdf'); prof = tempfile.mkdtemp(prefix='edge_')
        try:
            subprocess.run([_edge(), '--headless=new', '--disable-gpu', '--no-first-run', '--disable-extensions', f'--user-data-dir={prof}', '--no-pdf-header-footer',
                            '--virtual-time-budget=12000', f'--print-to-pdf={out}', u], timeout=90, capture_output=True, creationflags=0x08000000)
        except subprocess.TimeoutExpired:
            pass
        shutil.rmtree(prof, ignore_errors=True)
        if not os.path.exists(out) or os.path.getsize(out) < 800:
            raise Loi('Không tải được trang này. Bạn kiểm tra lại địa chỉ và mạng. Trang cần đăng nhập thì không đổi được.')
        res.append(out)
    return res, ''


# ---------- sắp xếp ----------
def merge(files, o, dst, prog):
    if len(files) < 2:
        raise Loi('Bạn chọn ít nhất 2 file để ghép nhé.')
    d = pymupdf.open(); toc = []
    for k, f in enumerate(files):
        prog(k / len(files), f.name); s = opn(f); toc.append([1, f.stem, len(d) + 1]); d.insert_pdf(s); s.close()
    d.set_toc(toc)
    return [save(d, uniq(dst, files[0].stem + ' - đã ghép.pdf'))], f'Đã ghép {len(files)} file.'


def split(files, o, dst, prog):
    f = files[0]; s = opn(f); n = len(s); m = o.get('mode', 'each')
    if m == 'each':
        g = [[k] for k in range(n)]
    elif m == 'every':
        e = max(1, int(o.get('every') or 1)); g = [list(range(k, min(n, k + e))) for k in range(0, n, e)]
    else:
        g = ranges(o.get('pages'), n)
        if o.get('one') == 'yes':
            g = [[p for q in g for p in q]]
    res = []; out = sub(dst, f.stem + ' - đã tách') if len(g) > 1 else dst
    for k, q in enumerate(g):
        prog(k / len(g), f'Phần {k+1}/{len(g)}'); d = pymupdf.open()
        for p in q:
            d.insert_pdf(s, from_page=p, to_page=p)
        lab = f'trang {q[0]+1}' + ('' if len(q) == 1 else f'-{q[-1]+1}' if q == list(range(q[0], q[-1] + 1)) else ', ' + ', '.join(str(p + 1) for p in q[1:])[:60])
        res.append(save(d, uniq(out, f'{f.stem} - {lab}.pdf')))
    return ([out] if len(g) > 1 else res), f'Đã tách thành {len(g)} file.'


def arrange(files, o, dst, prog):
    f = files[0]; s = opn(f); d = pymupdf.open(); seq = o.get('seq') or []
    if not seq:
        raise Loi('Bạn đã xoá hết trang rồi, cần giữ lại ít nhất một trang.')
    for k, q in enumerate(seq):
        prog(k / len(seq), '')
        if q['p'] < 0:
            r = s[0].rect; d.new_page(width=r.width, height=r.height)
        else:
            d.insert_pdf(s, from_page=q['p'], to_page=q['p'])
        if q.get('r'):
            d[-1].set_rotation((d[-1].rotation + q['r']) % 360)
    return [save(d, uniq(dst, f.stem + ' - đã sắp xếp.pdf'))], ''


def rotate(files, o, dst, prog):
    res = []
    for f in files:
        d = opn(f); q = {p for g in ranges(o['pages'], len(d)) for p in g} if o.get('pages', '').strip() else range(len(d))
        for p in q:
            d[p].set_rotation((d[p].rotation + int(o.get('deg', 90))) % 360)
        res.append(save(d, uniq(dst, f.stem + ' - đã xoay.pdf')))
    return res, ''


def compress(files, o, dst, prog):
    res = []; note = []; lv = {'light': (200, 150, 82), 'mid': (150, 110, 70), 'strong': (110, 80, 50)}[o.get('level', 'mid')]
    for k, f in enumerate(files):
        prog(k / len(files), f.name); d = opn(f); a = os.path.getsize(f.path); p = uniq(dst, f.stem + ' - đã nén.pdf')
        try:
            d.rewrite_images(dpi_threshold=lv[0], dpi_target=lv[1], quality=lv[2])
        except Exception:
            pass
        try:
            d.subset_fonts()
        except Exception:
            pass
        d.save(p, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1); d.close(); b = os.path.getsize(p)
        mb = lambda v: f'{v/1048576:.1f} MB'.replace('.', ',') if v > 1e6 else f'{v//1024} KB'
        if b >= a * .98:
            shutil.copyfile(f.path, p); note.append(f'"{f.name}" vốn đã gọn ({mb(a)}), không nén thêm được.')
        else:
            note.append(f'{f.name}: {mb(a)} còn {mb(b)}, giảm {100-100*b//a}%.')
        res.append(p)
    return res, ' '.join(note)


# ---------- thêm lên trang ----------
def put(pg, xy, t, size, color, fn='Times New Roman', b=False, i=False, opacity=1, morph=None):
    tag = 'T' + ''.join(c for c in fn if c.isupper()) + str(int(b) + 2 * int(i))
    pg.insert_text(xy, t, fontsize=size, fontname=tag, fontfile=font(fn, b, i), color=color, fill_opacity=opacity, stroke_opacity=opacity, morph=morph, overlay=True)


def flat(d):
    for pg in d:
        if pg.rotation:
            pg.remove_rotation()
        pg.wrap_contents()
    return d


def numbers(files, o, dst, prog):
    res = []; sz = float(o.get('size', 12)); pos = o.get('pos', 'bc'); st = int(o.get('start') or 1); skip = int(o.get('skip') or 0); fnt = pymupdf.Font(fontfile=font())
    for f in files:
        d = flat(opn(f)); N = len(d) - skip + st - 1
        for pg in d:
            if pg.number < skip:
                continue
            n = pg.number - skip + st; t = {'n': f'{n}', 'trang': f'Trang {n}', 'nN': f'{n}/{N}', 'trangN': f'Trang {n}/{N}'}[o.get('fmt', 'n')]
            w = fnt.text_length(t, sz); W, H = pg.rect.width, pg.rect.height
            x = {'l': 36, 'c': (W - w) / 2, 'r': W - 36 - w}[pos[1]]; y = H - 24 if pos[0] == 'b' else 24 + sz * .7
            put(pg, (x, y), t, sz, rgb(o.get('color')))
        d.subset_fonts(); res.append(save(d, uniq(dst, f.stem + ' - có số trang.pdf')))
    return res, ''


def watermark(files, o, dst, prog):
    res = []; op = float(o.get('opacity', 25)) / 100; img = o.get('image'); t = (o.get('text') or '').strip(); fnt = pymupdf.Font(fontfile=font('Arial', True))
    if not img and not t:
        raise Loi('Bạn gõ chữ hoặc chọn ảnh làm hình mờ nhé.')
    if img:
        im = Image.open(io.BytesIO(base64.b64decode(img.split(',')[1]))).convert('RGBA'); im.thumbnail((1200, 1200))
        im.putalpha(im.getchannel('A').point(lambda v: int(v * op))); b = io.BytesIO(); im.save(b, 'PNG'); data = b.getvalue(); ar = im.height / im.width
    for f in files:
        d = flat(opn(f))
        for pg in d:
            W, H = pg.rect.width, pg.rect.height; sp = [(W / 2, H / 2)]; k = float(o.get('scale', 60)) / 100
            if o.get('tile') == 'yes':
                sp = [(W * a, H * b) for a in (.22, .72) for b in (.15, .4, .65, .9)]; k *= .5
            if img:
                for x, y in sp:
                    w = W * k; pg.insert_image(R(x - w / 2, y - w * ar / 2, x + w / 2, y + w * ar / 2), stream=data)
            else:
                sz = min(160, W * k / fnt.text_length(t, 1)); ang = float(o.get('angle', 45))
                for x, y in sp:
                    c = pymupdf.Point(x, y); put(pg, (x - fnt.text_length(t, sz) / 2, y + sz * .35), t, sz, rgb(o.get('color', '#c0392b')), 'Arial', True, opacity=op, morph=(c, pymupdf.Matrix(ang)))
        d.subset_fonts(); res.append(save(d, uniq(dst, f.stem + ' - có hình mờ.pdf')))
    return res, ''


def edit(files, o, dst, prog):
    """Một hàm cho: sửa, ký, che thông tin, cắt, biểu mẫu."""
    f = files[0]; d = flat(opn(f)); ops = o.get('ops') or []; kind = o.get('kind', 'edit')
    if not ops:
        raise Loi('Bạn chưa thêm gì lên trang cả.')
    # xoá/che trước, rồi mới thêm nội dung mới, để chữ viết đè lên không bị xoá theo
    red = set(); nf = 0
    for q in ops:
        if q['t'] in ('white', 'redact'):
            d[q['p']].add_redact_annot(R(q['x'], q['y'], q['x'] + q['w'], q['y'] + q['h']), fill=(1, 1, 1) if q['t'] == 'white' else (0, 0, 0)); red.add(q['p'])
    for p in red:
        d[p].apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if kind == 'redact' else pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)
    crops = [q for q in ops if q['t'] == 'crop']
    for q in ops:
        if q['t'] == 'fill':
            for pg in d:
                for w in pg.widgets() or []:
                    if w.field_name == q['name']:
                        if w.field_type == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
                            w.field_value = bool(q['v'])
                        else:
                            w.field_value = str(q['v'])
                        w.update()
            continue
        pg = d[q['p']]; r = R(q.get('x', 0), q.get('y', 0), q.get('x', 0) + q.get('w', 0), q.get('y', 0) + q.get('h', 0)); c = rgb(q.get('c')); lw = float(q.get('lw', 2))
        t = q['t']
        if t == 'text':
            sz = float(q['size'])
            for k, line in enumerate(q['v'].split('\n')):
                if line.strip():
                    put(pg, (r.x0, r.y0 + sz * .93 + k * sz * 1.25), line, sz, c, q.get('f', 'Times New Roman'), bool(q.get('b')), bool(q.get('i')))
        elif t == 'img':
            pg.insert_image(r, stream=base64.b64decode(q['v'].split(',')[1]), keep_proportion=False)
        elif t == 'draw':
            if len(q['pts']) > 1:
                s = pg.new_shape(); s.draw_polyline([pymupdf.Point(*a) for a in q['pts']]); s.finish(color=c, width=lw, lineCap=1, lineJoin=1, closePath=False); s.commit()
        elif t == 'rect':
            pg.draw_rect(r, color=c, width=lw)
        elif t == 'oval':
            pg.draw_oval(r, color=c, width=lw)
        elif t == 'line':
            pg.draw_line((q['x1'], q['y1']), (q['x2'], q['y2']), color=c, width=lw)
        elif t == 'hl':
            pg.draw_rect(r, color=None, fill=c, fill_opacity=.35)
        elif t in ('ftext', 'fcheck'):
            nf += 1; w = pymupdf.Widget(); w.rect = r; w.field_name = f'{"o_chu" if t == "ftext" else "o_chon"}_{nf}_{q["p"]+1}'; w.border_color = (.5, .5, .5); w.border_width = .7
            if t == 'ftext':
                w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT; w.text_fontsize = min(14, max(8, r.height * .6))
                if r.height > 45:
                    w.field_flags = pymupdf.PDF_TX_FIELD_IS_MULTILINE; w.text_fontsize = 12
            else:
                w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX; w.field_value = False
            pg.add_widget(w)
    for q in crops:
        for pg in (d if q.get('all') else [d[q['p']]]):
            r = R(q['x'], q['y'], q['x'] + q['w'], q['y'] + q['h']) & pg.rect
            if r.width > 20 and r.height > 20:
                o0 = pg.cropbox.tl; pg.set_cropbox(R(r.x0 + o0.x, r.y0 + o0.y, r.x1 + o0.x, r.y1 + o0.y))
    if kind == 'redact':
        d.scrub(metadata=True, redactions=False, hidden_text=False) if hasattr(d, 'scrub') else d.set_metadata({})
    try:
        d.subset_fonts()
    except Exception:
        pass
    lab = {'sign': 'đã ký', 'redact': 'đã che', 'crop': 'đã cắt', 'form': 'biểu mẫu'}.get(kind, 'đã sửa')
    return [save(d, uniq(dst, f'{f.stem} - {lab}.pdf'))], 'Phần bị che đã được xoá hẳn khỏi file, không ai bôi đen để xem lại được.' if kind == 'redact' else ''


# ---------- bảo mật, sửa, so sánh ----------
def unlock(files, o, dst, prog):
    res = []
    for f in files:
        d = pymupdf.open(f.path)
        if d.needs_pass and not d.authenticate(o.get('pw') or ''):
            raise Loi(f'Mật khẩu chưa đúng với "{f.name}".')
        res.append(save(d, uniq(dst, f.stem + ' - đã mở khoá.pdf'), encryption=pymupdf.PDF_ENCRYPT_NONE))
    return res, ''


def protect(files, o, dst, prog):
    pw = o.get('pw') or ''
    if len(pw) < 4:
        raise Loi('Mật khẩu cần ít nhất 4 ký tự.')
    if pw != o.get('pw2'):
        raise Loi('Hai lần gõ mật khẩu chưa giống nhau.')
    return [save(opn(f), uniq(dst, f.stem + ' - có mật khẩu.pdf'), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw=pw, user_pw=pw) for f in files], 'Bạn nhớ ghi lại mật khẩu. Quên là không mở lại được file này.'


def repair(files, o, dst, prog):
    res = []; note = []
    for f in files:
        d = None
        try:
            d = pymupdf.open(stream=open(f.path, 'rb').read(), filetype='pdf')
        except Exception:
            pass
        out = pymupdf.open(); bad = 0
        for k in range(len(d) if d else 0):
            try:
                d[k].get_pixmap(dpi=20); out.insert_pdf(d, from_page=k, to_page=k)
            except Exception:
                bad += 1
        if not len(out):
            raise Loi(f'"{f.name}" hỏng quá nặng, không cứu được trang nào.')
        note.append(f'{f.name}: cứu được {len(out)} trang' + (f', mất {bad} trang.' if bad else '.')); res.append(save(out, uniq(dst, f.stem + ' - đã sửa lỗi.pdf')))
    return res, ' '.join(note)


def compare(files, o, dst, prog):
    if len(files) != 2:
        raise Loi('Bạn chọn đúng 2 file: bản cũ trước, bản mới sau.')
    import docread
    D = [flat(opn(f)) for f in files]; W = [[], []]; scan = False
    for s in (0, 1):
        for pg in D[s]:
            ws, bad = docread.pdf_words(pg); ws.sort(key=lambda w: (round(w.base / 4), w.x0))
            scan |= docread.is_scan(pg, ws, bad); W[s] += [(w.t, pg.number, (w.x0, w.y0, w.x1, w.y1)) for w in ws if w.t.strip()]
    if scan:
        raise Loi('Một trong hai file là bản quét (ảnh). Bạn dùng "Nhận chữ bản quét" cho file đó trước, rồi so sánh lại.')
    prog(.4, 'Đang so từng chữ'); n = 0
    for op, a, b, c, e in difflib.SequenceMatcher(None, [w[0] for w in W[0]], [w[0] for w in W[1]], False).get_opcodes():
        if op != 'equal':
            n += 1
            for s, lo, hi, col in ((0, a, b, (1, .45, .45)), (1, c, e, (.4, .85, .45))):
                for _, p, r in W[s][lo:hi]:
                    D[s][p].draw_rect(R(r) + (-1, -1, 1, 1), color=None, fill=col, fill_opacity=.4)
    out = pymupdf.open()
    for k in range(max(len(D[0]), len(D[1]))):
        r = [D[s][k].rect if k < len(D[s]) else R(0, 0, 595, 842) for s in (0, 1)]; pg = out.new_page(width=r[0].width + r[1].width + 12, height=max(r[0].height, r[1].height) + 26)
        for s, x in ((0, 0), (1, r[0].width + 12)):
            put(pg, (x + 20, 17), ('Bản cũ: ' if s == 0 else 'Bản mới: ') + files[s].name[:60], 11, (.3, .3, .3), 'Arial', True)
            if k < len(D[s]):
                pg.show_pdf_page(R(x, 26, x + r[s].width, 26 + r[s].height), D[s], k)
        pg.draw_line((r[0].width + 6, 0), (r[0].width + 6, pg.rect.height), color=(.6, .6, .6))
    out.subset_fonts(); p = save(out, uniq(dst, f'So sánh - {files[0].stem}.pdf'))
    return [p], f'Có {n} chỗ khác nhau. Đỏ là chữ bản cũ bị bỏ, xanh là chữ bản mới thêm vào.' if n else 'Chữ trong hai file giống hệt nhau.'


RUN = {
    'pdf_word': _conv('.docx', _docx), 'pdf_excel': _conv('.xlsx', _xlsx), 'pdf_ppt': _conv('.pptx', _pptx, want_bg=True), 'pdf_md': _conv('.md', _md),
    'pdf_jpg': pdf_jpg, 'word_pdf': lambda *a: office('word', *a), 'excel_pdf': lambda *a: office('excel', *a), 'ppt_pdf': lambda *a: office('ppt', *a),
    'jpg_pdf': jpg_pdf, 'scan_pdf': scan_pdf, 'ocr_pdf': ocr_pdf, 'html_pdf': html_pdf, 'merge': merge, 'split': split, 'arrange': arrange, 'rotate': rotate,
    'compress': compress, 'numbers': numbers, 'watermark': watermark, 'edit': edit, 'sign': edit, 'redact': edit, 'crop': edit, 'form': edit,
    'unlock': unlock, 'protect': protect, 'repair': repair, 'compare': compare,
}
