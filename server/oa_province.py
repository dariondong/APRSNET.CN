#!/usr/bin/env python3
"""省份代码：GB/T 2260 的省级前两位，跟身份证前两位是同一套。

报文里写成 `CN44`（CN + 两位数字），44 是广东。全国 34 个省级单位，
两位数一张表，全国统一，不会重号。

表以外的代码一概不认：认不出来就把那一串当留言原样留着，不悄悄吃掉。
和 oa/roster.js 里那张 PROVINCES 是同一份，改一边要改另一边。
"""
import re

# 华北 / 东北 / 华东 / 中南 / 西南 / 西北 / 港澳台
PROVINCES = (
    ('11', '北京', 'Beijing'),
    ('12', '天津', 'Tianjin'),
    ('13', '河北', 'Hebei'),
    ('14', '山西', 'Shanxi'),
    ('15', '内蒙古', 'Inner Mongolia'),
    ('21', '辽宁', 'Liaoning'),
    ('22', '吉林', 'Jilin'),
    ('23', '黑龙江', 'Heilongjiang'),
    ('31', '上海', 'Shanghai'),
    ('32', '江苏', 'Jiangsu'),
    ('33', '浙江', 'Zhejiang'),
    ('34', '安徽', 'Anhui'),
    ('35', '福建', 'Fujian'),
    ('36', '江西', 'Jiangxi'),
    ('37', '山东', 'Shandong'),
    ('41', '河南', 'Henan'),
    ('42', '湖北', 'Hubei'),
    ('43', '湖南', 'Hunan'),
    ('44', '广东', 'Guangdong'),
    ('45', '广西', 'Guangxi'),
    ('46', '海南', 'Hainan'),
    ('50', '重庆', 'Chongqing'),
    ('51', '四川', 'Sichuan'),
    ('52', '贵州', 'Guizhou'),
    ('53', '云南', 'Yunnan'),
    ('54', '西藏', 'Tibet'),
    ('61', '陕西', 'Shaanxi'),
    ('62', '甘肃', 'Gansu'),
    ('63', '青海', 'Qinghai'),
    ('64', '宁夏', 'Ningxia'),
    ('65', '新疆', 'Xinjiang'),
    ('71', '台湾', 'Taiwan, China'),
    ('81', '香港', 'Hong Kong'),
    ('82', '澳门', 'Macao'),
)

_BY_CODE = dict((code, (zh, en)) for code, zh, en in PROVINCES)

# 只认 CN + 两位数字，中间允许一个连字符。CN44 / cn44 / CN-44 都算。
# 不认裸的「44」：留言里出现一个两位数太容易了，宁可让人多打两个字母。
_TOKEN = re.compile(r"^CN-?(\d{2})$", re.I)


def province_of(code):
    """代码 → (中文名, 英文名)；认不出来给两个空串。"""
    return _BY_CODE.get(str(code or "").strip(), ('', ''))


def name_of(code, lang='zh'):
    """代码 → 一个名字，按语言挑。认不出来给空串。"""
    zh, en = province_of(code)
    return en if str(lang).lower().startswith('en') else zh


def strip_token(text):
    """把 CNnn 这种串从一句话里摘掉，认不认识都摘。

    认网格时用：`CN44` 的形状跟四字符网格一样（C、N 都在 A-R 里，后面两位是数字），
    省份写在网格前面就会被当成网格。省份是不是表里的，都先摘掉再说。
    """
    words = str(text or '').split()
    kept = [w for w in words if not _TOKEN.match(w.strip(',.;:\uff0c\u3002\u3001'))]
    return ' '.join(kept) if len(kept) != len(words) else str(text or '')


def extract(text):
    """从一句话里把省份摘出来 → (代码, 剩下的那句话)。

    认不出来就是 ('', 原句)。只摘第一个，摘完就停：一条报文里写两个省份
    没有意义，第二个留在句子里当留言。
    """
    src = str(text or '')
    words = src.split()
    for i, word in enumerate(words):
        hit = _TOKEN.match(word.strip(',.;:\uff0c\u3002\u3001'))
        if not hit:
            continue
        code = hit.group(1)
        if code not in _BY_CODE:
            continue
        del words[i]
        return code, ' '.join(words).strip()
    return '', src.strip()
