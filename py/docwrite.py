"""Ghi cấu trúc tài liệu ra Word, Excel, PowerPoint, Markdown."""
import datetime, io, os, re
from xml.sax.saxutils import escape
from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT as VA, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH as A, WD_BREAK, WD_COLOR_INDEX
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, RGBColor
from layout import Pic, ftext

AL = {'left': A.LEFT, 'center': A.CENTER, 'right': A.RIGHT, 'justify': A.JUSTIFY}
M = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
BAD = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]')


def clean(t):
    return BAD.sub('', t)


def omml(fr, size, low):
    hl = '<w:highlight w:val="yellow"/>' if low else ''
    r = lambda t: f'<m:r><m:rPr><m:sty m:val="p"/></m:rPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>{hl}<w:sz w:val="{int(size*2)}"/></w:rPr><m:t>{escape(clean(t))}</m:t></m:r>'
    return parse_xml(f'<m:oMath {M}><m:f><m:num>{r(fr[0])}</m:num><m:den>{r(fr[1])}</m:den></m:f></m:oMath>')


def put_para(p, para, mark, incell=False, before=0):
    f = p.paragraph_format
    p.alignment = AL[para.align]
    f.space_before = Pt(min(60, max(0, round(before, 1)))); f.space_after = Pt(0)
    ratio = para.pitch / (para.size * 1.15) if para.pitch else 1
    f.line_spacing = round(min(2.0, ratio), 2) if ratio > 1.06 else 1.0
    if para.align in ('left', 'justify') and not incell:
        if para.indent:
            f.left_indent = Pt(para.indent)
        if para.first:
            f.first_line_indent = Pt(para.first)
    for t in para.tabs:
        if t > 0:
            f.tab_stops.add_tab_stop(Pt(t))
    for r in para.runs:
        low = r.low and mark
        if isinstance(r.frac, Pic):
            p.add_run().add_picture(io.BytesIO(r.frac[0]), width=Pt(r.frac[1]), height=Pt(r.frac[2]))
            continue
        if r.frac:
            p._p.append(omml(r.frac, r.size, low))
            continue
        q = p.add_run(clean(r.t)); g = q.font
        g.name = r.font; rf = q._r.get_or_add_rPr().get_or_add_rFonts()
        for k in ('w:eastAsia', 'w:cs', 'w:hAnsi'):
            rf.set(qn(k), r.font)
        g.size = Pt(max(1, round(r.size * 2) / 2)); q.bold = r.b or None; q.italic = r.i or None; q.underline = r.u or None
        if r.sup == 1:
            g.superscript = True
        elif r.sup == -1:
            g.subscript = True
        if r.color and r.color != 0xFFFFFF:
            g.color.rgb = RGBColor((r.color >> 16) & 255, (r.color >> 8) & 255, r.color & 255)
        if low:
            g.highlight_color = WD_COLOR_INDEX.YELLOW


def float_pic(p, data, w, h, x, y):
    """Đặt hình nổi đúng vị trí, chữ chạy quanh."""
    inl = p.add_run().add_picture(io.BytesIO(data), width=Pt(w), height=Pt(h))._inline
    e = lambda v: int(v * 12700)
    an = parse_xml('<wp:anchor xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="90000" distR="90000" '
                   'simplePos="0" relativeHeight="2" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="0"><wp:simplePos x="0" y="0"/>'
                   f'<wp:positionH relativeFrom="page"><wp:posOffset>{e(x)}</wp:posOffset></wp:positionH>'
                   f'<wp:positionV relativeFrom="paragraph"><wp:posOffset>{e(y)}</wp:posOffset></wp:positionV></wp:anchor>')
    kids = list(inl); an.append(kids[0])
    an.append(parse_xml('<wp:wrapSquare xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" wrapText="bothSides"/>'))
    for k in kids[1:]:
        an.append(k)
    inl.getparent().replace(inl, an)


def put_table(doc, T, mark, rx0, maxw, body=None):
    tb = doc.add_table(T.nr, T.nc); tb.autofit = False
    if T.border:
        tb.style = 'Table Grid'
    k = min(1, maxw / max(1, sum(T.widths))); W = [w * k for w in T.widths]
    pr = tb._tbl.tblPr
    ly = OxmlElement('w:tblLayout'); ly.set(qn('w:type'), 'fixed')
    for old in pr.findall(qn('w:tblLayout')):
        pr.remove(old)
    pr.append(ly)
    mar = parse_xml('<w:tblCellMar xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:left w:w="70" w:type="dxa"/><w:right w:w="70" w:type="dxa"/></w:tblCellMar>')
    pr.append(mar)
    ind = T.bbox[0] - rx0
    if T.border and ind > 4:
        e = OxmlElement('w:tblInd'); e.set(qn('w:w'), str(int(ind * 20))); e.set(qn('w:type'), 'dxa'); pr.append(e)
    # thứ tự thẻ trong tblPr phải đúng chuẩn thì Word mới không báo lỗi
    order = ['tblStyle', 'tblpPr', 'tblOverlap', 'bidiVisual', 'tblStyleRowBandSize', 'tblStyleColBandSize', 'tblW', 'jc', 'tblCellSpacing', 'tblInd', 'tblBorders', 'shd', 'tblLayout', 'tblCellMar', 'tblLook']
    for e in sorted(list(pr), key=lambda e: order.index(e.tag.split('}')[1]) if e.tag.split('}')[1] in order else 99):
        pr.append(e)
    for g, w in zip(tb._tbl.tblGrid.findall(qn('w:gridCol')), W):
        g.set(qn('w:w'), str(int(w * 20)))
    grid = [[tb.cell(r, c) for c in range(T.nc)] for r in range(T.nr)] if T.nr * T.nc < 4000 else None
    for r, row in enumerate(tb.rows):
        tp = row._tr.get_or_add_trPr(); cs = OxmlElement('w:cantSplit'); tp.append(cs)
        if T.border and T.heights and T.heights[r] > 8:
            h = OxmlElement('w:trHeight'); h.set(qn('w:val'), str(int(min(T.heights[r], 600) * 20 * .97))); h.set(qn('w:hRule'), 'atLeast'); tp.append(h)
        for c, ce in enumerate(row.cells):
            ce.width = Pt(W[c])
    for c in T.cells:
        ce = grid[c.r][c.c] if grid else tb.cell(c.r, c.c)
        if c.rs > 1 or c.cs > 1:
            ce = ce.merge(tb.cell(c.r + c.rs - 1, c.c + c.cs - 1))
            for extra in ce.paragraphs[1:]:
                extra._p.getparent().remove(extra._p)
        if T.border and c.bbox and c.paras:
            top = min(p.bbox[1] for p in c.paras) - c.bbox[1]; bot = c.bbox[3] - max(p.bbox[3] for p in c.paras)
            if top > 6 and abs(top - bot) < max(6, .4 * (top + bot)):
                ce.vertical_alignment = VA.CENTER
        ps = c.paras
        for k2, para in enumerate(ps):
            p = ce.paragraphs[0] if k2 == 0 else ce.add_paragraph()
            put_para(p, para, mark, incell=True)
        if not ps:
            ce.paragraphs[0].paragraph_format.space_after = Pt(0)
    return tb


def to_docx(pages, out, mark=True):
    doc = Document(); st = doc.styles['Normal']; st.font.name = 'Times New Roman'; st.font.size = Pt(13)
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), 'Times New Roman')
    st.paragraph_format.space_after = Pt(0)
    body = doc.element.body
    for old in body.findall(qn('w:p')):
        body.remove(old)

    def setup(s, pg):
        rx0, rx1 = pg.region
        s.page_width = Pt(pg.w); s.page_height = Pt(pg.h); s.orientation = WD_ORIENT.LANDSCAPE if pg.w > pg.h else WD_ORIENT.PORTRAIT
        s.left_margin = Pt(max(18, min(rx0, .3 * pg.w))); s.right_margin = Pt(max(18, min(pg.w - rx1 - 1, .3 * pg.w)))
        tops = [b.bbox[1] for b in pg.blocks] or [56]; ends = [b.bbox[3] for b in pg.blocks] or [pg.h - 56]
        s.top_margin = Pt(max(20, min(min(tops), 110))); s.bottom_margin = Pt(max(20, min(pg.h - max(ends) - 24, 50)))
        s.header_distance = s.footer_distance = Pt(14)

    def emit(blocks, rx0, rx1, top):
        prev = top; pend = None
        for b in blocks:
            gap = b.bbox[1] - prev
            if b.kind == 'p':
                p = doc.add_paragraph(); put_para(p, b, mark, before=gap - .15 * b.size if gap > 1.5 else 0)
                if pend is not None:
                    float_pic(p, pend.data, pend.bbox[2] - pend.bbox[0], pend.bbox[3] - pend.bbox[1], pend.bbox[0], max(0, pend.bbox[1] - b.bbox[1])); pend = None
                prev = b.bbox[3]
            elif b.kind == 't':
                if gap > 4 or (len(body) > 1 and body[-2].tag == qn('w:tbl')):
                    p = doc.add_paragraph(); p.paragraph_format.line_spacing = Pt(max(1, min(gap, 40))); p.paragraph_format.space_after = Pt(0)
                put_table(doc, b, mark, rx0, rx1 - rx0 + 12); prev = b.bbox[3]
            elif b.kind == 'i':
                if b.float_ and pend is None:
                    pend = b
                    continue
                w, h = b.bbox[2] - b.bbox[0], b.bbox[3] - b.bbox[1]; k = min(1, (rx1 - rx0) / w)
                p = doc.add_paragraph(); p.paragraph_format.space_before = Pt(max(0, min(40, gap))); p.paragraph_format.space_after = Pt(0)
                p.add_run().add_picture(io.BytesIO(b.data), width=Pt(w * k), height=Pt(h * k))
                c = (b.bbox[0] + b.bbox[2]) / 2
                if abs(c - (rx0 + rx1) / 2) < .08 * (rx1 - rx0):
                    p.alignment = A.CENTER
                elif b.bbox[0] - rx0 > 6:
                    p.paragraph_format.left_indent = Pt(min(b.bbox[0] - rx0, rx1 - rx0 - w * k))
                prev = b.bbox[3]
            elif b.kind == 'c':
                s0 = doc.sections[-1]; geo = [getattr(s0, n) for n in ('page_width', 'page_height', 'orientation', 'left_margin', 'right_margin', 'top_margin', 'bottom_margin')]

                def sec(n):
                    s = doc.add_section(WD_SECTION.CONTINUOUS)
                    for nme, v in zip(('page_width', 'page_height', 'orientation', 'left_margin', 'right_margin', 'top_margin', 'bottom_margin'), geo):
                        setattr(s, nme, v)
                    cols = s._sectPr.find(qn('w:cols'))
                    if cols is None:
                        cols = OxmlElement('w:cols'); s._sectPr.append(cols)
                    cols.set(qn('w:num'), str(n)); cols.set(qn('w:space'), '400')
                if len(body) > 1:
                    sec(2)
                else:
                    doc.add_paragraph().paragraph_format.line_spacing = Pt(1); sec(2)
                for k, col in enumerate(b.cols):
                    if k:
                        doc.add_paragraph().add_run().add_break(WD_BREAK.COLUMN)
                    if col:
                        x0 = min(q.bbox[0] for q in col); x1 = max(q.bbox[2] for q in col)
                        emit(col, x0, x1, b.bbox[1] if k else min(prev, b.bbox[1]))
                sec(1); prev = b.bbox[3]
        if pend is not None:
            float_pic(doc.add_paragraph(), pend.data, pend.bbox[2] - pend.bbox[0], pend.bbox[3] - pend.bbox[1], pend.bbox[0], 0)

    last = None
    for n, pg in enumerate(pages):
        if n == 0:
            setup(doc.sections[0], pg)
        else:
            s = doc.add_section(WD_SECTION.NEW_PAGE); setup(s, pg)
            cols = s._sectPr.find(qn('w:cols'))
            if cols is not None:
                cols.set(qn('w:num'), '1')
        rx0, rx1 = pg.region
        emit(pg.blocks, rx0, rx1, min([b.bbox[1] for b in pg.blocks] or [0]))
        if not pg.blocks:
            doc.add_paragraph()
    if len(body) > 1 and body[-2].tag == qn('w:tbl'):
        doc.add_paragraph().paragraph_format.line_spacing = Pt(1)
    doc.save(out)


# ------------------ Excel ------------------
def value(t):
    """Đổi chữ thành số / ngày kiểu Việt Nam. -> (giá trị, định dạng)"""
    s = re.sub(r'\s+', ' ', t.strip()); neg = re.match(r'^[-–—−]\s?(?=\d)', s); q = s[neg.end():] if neg else s
    k = -1 if neg else 1
    m = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})', s)
    if m:
        try:
            return datetime.date(int(m[3]), int(m[2]), int(m[1])), 'dd/mm/yyyy'
        except ValueError:
            return t, None
    pc = q.endswith('%'); q2 = q[:-1].strip() if pc else q
    v = f = None
    if re.fullmatch(r'\d{1,3}(\.\d{3})+(,\d+)?', q2):
        a, _, d = q2.replace('.', '').partition(','); v = float(a + '.' + d) if d else int(a); f = '#,##0' + ('.' + '0' * len(d) if d else '')
    elif re.fullmatch(r'\d{1,3}(,\d{3}){2,}(\.\d+)?', q2) or re.fullmatch(r'\d{1,3}(,\d{3})+\.\d+', q2):
        a, _, d = q2.replace(',', '').partition('.'); v = float(a + '.' + d) if d else int(a); f = '#,##0' + ('.' + '0' * len(d) if d else '')
    elif re.fullmatch(r'\d{1,3}( \d{3})+', q2):
        v = int(q2.replace(' ', '')); f = '#,##0'
    elif re.fullmatch(r'(0|[1-9]\d{0,10})', q2):
        v = int(q2); f = '0'
    elif re.fullmatch(r'(0|[1-9]\d{0,10})[.,]\d{1,6}', q2):
        d = re.split('[.,]', q2)[1]; v = float(q2.replace(',', '.')); f = '0.' + '0' * len(d)
    if v is None:
        return t, None
    if pc:
        dec = len(f.split('.')[1]) if '.' in f else 0
        return round(k * v / 100, 10), '0' + ('.' + '0' * dec if dec else '') + '%'
    return k * v, f


def to_xlsx(pages, out, mark=True):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter as L
    wb = Workbook(); wb.remove(wb.active); sd = Side(style='thin', color='808080'); yl = PatternFill('solid', fgColor='FFFF00'); count = 0
    groups = []; texts = []

    def walk(bl, n):
        prev = None
        for b in bl:
            if b.kind == 'c':
                for c in b.cols:
                    walk(c, n)
            elif b.kind == 't' and (b.border or (b.nc >= 3 and b.nr >= 3)):
                g = groups[-1] if groups else None
                same = g and g['nc'] == b.nc and b.border and g['border'] and all(abs(x - y) < 6 for x, y in zip(g['w'], b.widths))
                if same and (g['page'] == n - 1 and prev is None):      # bảng kéo dài sang trang sau
                    g['t'].append(b); g['page'] = n
                else:
                    title = prev.text if prev is not None and prev.kind == 'p' and len(prev.text) < 120 else ''
                    groups.append({'t': [b], 'nc': b.nc, 'w': b.widths, 'page': n, 'border': b.border, 'title': title})
                prev = b
            else:
                if b.kind == 'p':
                    texts.append((n, [b.text], any(r.low for r in b.runs)))
                elif b.kind == 't':
                    for r in range(b.nr):
                        texts.append((n, [c.text for c in b.cells if c.r == r], any(c.low for c in b.cells if c.r == r)))
                if b.kind != 'i':
                    prev = b
    for n, p in enumerate(pages):
        walk(p.blocks, n)
    for gi, g in enumerate(groups):
        ws = wb.create_sheet(f'Bảng {gi+1}' if len(groups) > 1 else 'Bảng'); r0 = 1
        if g['title']:
            ws.cell(1, 1, clean(g['title'])).font = Font(name='Times New Roman', size=13, bold=True); r0 = 3
        for c, w in enumerate(g['w']):
            ws.column_dimensions[L(c + 1)].width = max(6, min(70, w / 5.6))
        first = [c.text for c in g['t'][0].cells if c.r == 0]
        for ti, T in enumerate(g['t']):
            skip = 1 if ti and T.nr > 1 and [c.text for c in T.cells if c.r == 0] == first else 0      # tiêu đề lặp lại ở trang sau
            for c in T.cells:
                if c.r < skip:
                    continue
                r = r0 + c.r - skip; txt = clean(c.text); head = ti == 0 and c.r == 0
                val, fmt = (txt, None) if head else value(txt)
                ce = ws.cell(r, c.c + 1); ce.value = val if val != '' else None
                if isinstance(val, str) and val[:1] in '=+-@' and val:
                    ce.data_type = 's'
                if fmt:
                    ce.number_format = fmt
                rr = [x for p in c.paras for x in p.runs]; al = c.paras[0].align if c.paras else 'left'
                ce.font = Font(name='Times New Roman', size=12, bold=bool(rr) and all(x.b for x in rr if x.t.strip()), italic=bool(rr) and all(x.i for x in rr if x.t.strip()))
                ce.alignment = Alignment(wrap_text=True, vertical='center', horizontal={'center': 'center', 'right': 'right'}.get(al, 'left' if not fmt else None))
                if c.low and mark:
                    ce.fill = yl
                if c.rs > 1 or c.cs > 1:
                    ws.merge_cells(start_row=r, start_column=c.c + 1, end_row=r + c.rs - 1, end_column=c.c + c.cs)
                if T.border:
                    for a in range(r, r + c.rs):
                        for b in range(c.c + 1, c.c + c.cs + 1):
                            ws.cell(a, b).border = Border(left=sd, right=sd, top=sd, bottom=sd)
            for r in range(skip, T.nr):
                need = 1
                for c in T.cells:
                    if c.r == r and c.rs == 1 and c.text:
                        w = sum(g['w'][c.c:c.c + c.cs]) / 6.2; need = max(need, sum(-(-len(x) // max(1, int(w))) for x in c.text.split('\n')))
                ws.row_dimensions[r0 + r - skip].height = 17 * min(need, 20) + 2
            r0 += T.nr - skip
        ws.sheet_view.showGridLines = not g['border']
        ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0; ws.sheet_properties.pageSetUpPr.fitToPage = True
    if texts:
        ws = wb.create_sheet('Nội dung khác' if groups else 'Nội dung'); ws.column_dimensions['A'].width = 100
        for c in 'BCDEF':
            ws.column_dimensions[c].width = 40
        r = 1; pn = None
        for n, row, low in texts:
            if pn is not None and n != pn:
                r += 1
            pn = n
            for c, t in enumerate(row):
                for k, part in enumerate(clean(t).split('\t') if len(row) == 1 else [clean(t)]):
                    ce = ws.cell(r, c + k + 1, part); ce.data_type = 's'; ce.alignment = Alignment(wrap_text=True, vertical='top'); ce.font = Font(name='Times New Roman', size=12)
                    if low and mark:
                        ce.fill = yl
            r += 1
    if not wb.sheetnames:
        wb.create_sheet('Trang trống')
    wb.save(out)
    return len(groups)


# ------------------ Markdown ------------------
def to_md(pages, out):
    res = []; sizes = sorted(b.size for p in pages for b in p.blocks if b.kind == 'p' for _ in b.text); main = sizes[len(sizes) // 2] if sizes else 13
    d = os.path.splitext(out)[0] + '_hinh'; ni = [0]

    def inl(p):
        o = ''
        for r in p.runs:
            t = '[hình]' if isinstance(r.frac, Pic) else f'$\\frac{{{r.frac[0]}}}{{{r.frac[1]}}}$' if r.frac else r.t.replace('\t', '    ')
            if not r.frac and r.sup and t.strip():
                t = f'<sup>{t}</sup>' if r.sup > 0 else f'<sub>{t}</sub>'
            if not r.frac and t.strip():
                a, b, c = re.match(r'(\s*)(.*?)(\s*)$', t, re.S).groups()
                mk = ('**' if r.b else '') + ('*' if r.i else ''); t = a + mk + b + mk[::-1] + c
            o += t
        return o.replace('****', '').strip()

    def walk(bl):
        for b in bl:
            if b.kind == 'p':
                bold = all(r.b for r in b.runs if r.t.strip()) and b.text.strip()
                if len(b.text) < 120 and (b.size > main * 1.15 or (bold and (b.align == 'center' or b.text.isupper()))):
                    res.append(('# ' if b.size > main * 1.4 else '## ') + b.text.strip())
                else:
                    res.append(inl(b))
            elif b.kind == 't':
                g = [[''] * b.nc for _ in range(b.nr)]
                for c in b.cells:
                    g[c.r][c.c] = '<br>'.join(inl(p) for p in c.paras).replace('|', '\\|')
                if b.border or b.nr > 1:
                    res.append('\n'.join('| ' + ' | '.join(r) + ' |' + ('\n|' + '---|' * b.nc if k == 0 else '') for k, r in enumerate(g)))
                else:
                    res.extend(x.replace('<br>', '  \n') for x in g[0])
            elif b.kind == 'i':
                os.makedirs(d, exist_ok=True); ni[0] += 1; fn = f'hinh_{ni[0]}.png'; open(os.path.join(d, fn), 'wb').write(b.data)
                res.append(f'![Hình {ni[0]}](<{os.path.basename(d)}/{fn}>)')
            else:
                for c in b.cols:
                    walk(c)
    for p in pages:
        walk(p.blocks)
    open(out, 'w', encoding='utf-8').write('\n\n'.join(x for x in res if x) + '\n')


# ------------------ PowerPoint ------------------
def to_pptx(pages, bgs, out, mark=True):
    """bgs: ảnh nền từng trang (đã bỏ chữ, còn hình và khung bảng)."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor as C
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt as P_
    pr = Presentation(); w0, h0 = pages[0].w, pages[0].h
    pr.slide_width = P_(w0); pr.slide_height = P_(h0)
    PA = {'left': PP_ALIGN.LEFT, 'center': PP_ALIGN.CENTER, 'right': PP_ALIGN.RIGHT, 'justify': PP_ALIGN.JUSTIFY}
    for pg, bg in zip(pages, bgs):
        sl = pr.slides.add_slide(pr.slide_layouts[6]); k = min(w0 / pg.w, h0 / pg.h); ox = (w0 - pg.w * k) / 2; oy = (h0 - pg.h * k) / 2
        if bg:
            sl.shapes.add_picture(io.BytesIO(bg), P_(ox), P_(oy), P_(pg.w * k), P_(pg.h * k))

        def box(p, lim=None):
            x0, y0, x1, y1 = p.bbox; pad = .04 * (x1 - x0) + 3
            if lim:
                x0, x1 = lim[0] + 2, lim[1] - 2
            elif p.align == 'center':
                x0 -= pad; x1 += pad
            elif p.align == 'right':
                x0 -= 2 * pad
            else:
                x1 += 2 * pad
            tb = sl.shapes.add_textbox(P_(ox + x0 * k), P_(oy + y0 * k), P_(max(10, (x1 - x0) * k)), P_(max(8, (y1 - y0) * k))); tf = tb.text_frame
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0; tf.word_wrap = True; tf.vertical_anchor = MSO_ANCHOR.TOP
            q = tf.paragraphs[0]; q.alignment = PA[p.align]
            if p.pitch:
                q.line_spacing = P_(p.pitch * k)
            if p.first > 0 and p.align in ('left', 'justify'):
                q._p.get_or_add_pPr().set('indent', str(int(p.first * k * 12700)))
            for r in p.runs:
                if isinstance(r.frac, Pic):
                    t = ' ' * int(r.frac[1] / (.25 * r.size))      # hình đã có sẵn ở nền
                else:
                    t = ftext(r.frac) if r.frac else r.t
                u = q.add_run(); u.text = clean(t); u.font.size = P_(max(1, round(r.size * k * 2) / 2)); u.font.name = r.font
                u.font.bold = r.b; u.font.italic = r.i; u.font.underline = r.u
                u.font.color.rgb = C((r.color >> 16) & 255, (r.color >> 8) & 255, r.color & 255)
                if r.sup:
                    u._r.get_or_add_rPr().set('baseline', '30000' if r.sup > 0 else '-25000')
                if r.low and mark:
                    u.font.color.rgb = C(0xC0, 0x39, 0x2B)

        def walk(bl):
            for b in bl:
                if b.kind == 'p':
                    box(b)
                elif b.kind == 't':
                    for c in b.cells:
                        for p in c.paras:
                            box(p, (c.bbox[0], c.bbox[2]) if c.bbox else None)
                elif b.kind == 'i':
                    x0, y0, x1, y1 = b.bbox; sl.shapes.add_picture(io.BytesIO(b.data), P_(ox + x0 * k), P_(oy + y0 * k), P_((x1 - x0) * k), P_((y1 - y0) * k))
                else:
                    for c in b.cols:
                        walk(c)
        walk(pg.blocks)
    pr.save(out)
