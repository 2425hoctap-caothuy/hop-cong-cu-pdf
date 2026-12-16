# Đổi phông chữ cũ (TCVN3 / .VnTime và VNI) sang Unicode
B = {0xA1:'Ă',0xA2:'Â',0xA3:'Ê',0xA4:'Ô',0xA5:'Ơ',0xA6:'Ư',0xA7:'Đ',0xA8:'ă',0xA9:'â',0xAA:'ê',0xAB:'ô',0xAC:'ơ',0xAD:'ư',0xAE:'đ',
0xB5:'à',0xB6:'ả',0xB7:'ã',0xB8:'á',0xB9:'ạ',0xBB:'ằ',0xBC:'ẳ',0xBD:'ẵ',0xBE:'ắ',0xC6:'ặ',0xC7:'ầ',0xC8:'ẩ',0xC9:'ẫ',0xCA:'ấ',0xCB:'ậ',
0xCC:'è',0xCE:'ẻ',0xCF:'ẽ',0xD0:'é',0xD1:'ẹ',0xD2:'ề',0xD3:'ể',0xD4:'ễ',0xD5:'ế',0xD6:'ệ',0xD7:'ì',0xD8:'ỉ',0xDC:'ĩ',0xDD:'í',0xDE:'ị',
0xDF:'ò',0xE1:'ỏ',0xE2:'õ',0xE3:'ó',0xE4:'ọ',0xE5:'ồ',0xE6:'ổ',0xE7:'ỗ',0xE8:'ố',0xE9:'ộ',0xEA:'ờ',0xEB:'ở',0xEC:'ỡ',0xED:'ớ',0xEE:'ợ',
0xEF:'ù',0xF1:'ủ',0xF2:'ũ',0xF3:'ú',0xF4:'ụ',0xF5:'ừ',0xF6:'ử',0xF7:'ữ',0xF8:'ứ',0xF9:'ự',0xFA:'ỳ',0xFB:'ỷ',0xFC:'ỹ',0xFD:'ý',0xFE:'ỵ'}
DEC = {chr(k): v for k, v in B.items()}
VNI = {}


def _add(base, marks, res):
    for m, r in zip(marks, res):
        VNI[base + m] = r
        VNI[base.upper() + m.upper()] = r.upper()
        VNI[base.upper() + m] = r.upper()


_add('a', 'ùøûõïâáàåãäêéèúüë', 'áàảãạâấầẩẫậăắằẳẵặ')
_add('e', 'ùøûõïâáàåãä', 'éèẻẽẹêếềểễệ')
_add('o', 'ùøûõïâáàåãä', 'óòỏõọôốồổỗộ')
_add('ô', 'ùøûõï', 'ớờởỡợ')
_add('u', 'ùøûõï', 'úùủũụ')
_add('ö', 'ùøûõï', 'ứừửữự')
_add('y', 'ùøûõ', 'ýỳỷỹ')
VNI1 = {'ô':'ơ','ö':'ư','ñ':'đ','æ':'ỉ','ó':'ĩ','ò':'ị','î':'ỵ','Ô':'Ơ','Ö':'Ư','Ñ':'Đ','Æ':'Ỉ','Ó':'Ĩ','Ò':'Ị','Î':'Ỵ'}


def dec_vni(s):
    o = ''
    k = 0
    while k < len(s):
        if s[k:k+2] in VNI:
            o += VNI[s[k:k+2]]
            k += 2
        else:
            o += VNI1.get(s[k], s[k])
            k += 1
    return o


def dec_tcvn(s):
    # chữ "ư" (mã 0xAD) thường bị đọc thành dấu gạch nối: trả lại khi nó dính với chữ cái
    s = list(s)
    for k, c in enumerate(s):
        if c in '-­‐':
            left = k > 0 and (s[k-1].isalpha() or s[k-1] in DEC)
            right = k + 1 < len(s) and (s[k+1].isalpha() or s[k+1] in DEC)
            if c == '­' or left or right:
                s[k] = '­'
    return ''.join(DEC.get(c, c) for c in s)


def fix(text, font):
    f = font.split('+')[-1].lstrip('.')
    if f.lower().startswith('vni'):
        return dec_vni(text)
    if f.startswith(('Vn', 'VN')):
        t = dec_tcvn(text)
        name = f.split('-')[0].split(',')[0]
        return t.upper() if name.endswith('H') else t
    return text
