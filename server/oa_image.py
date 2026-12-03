#!/usr/bin/env python3
"""把当轮的签到表、网格表与每台的奖状画成 PNG。

数据面板上那两个下载按钮点到的就是这里：`/api/board.png` 是签到表，一台一行，
最后多一列「消息」放这一台自己写的那句话（一台都没写就还是原来那六列）；
`/api/grid.png` 是网格表，一个网格一行，后面跟着这一格里的呼号。
名单里每一台自己那份奖状是 `/api/cert.png`，参数是 `?call=呼号`。
三张都可以用 `?date=2026-10-17` 指定哪一轮，`?lang=en` 要英文。

画图用 Pillow（装了才画得动；没装时服务器回 503）。中文字体先找系统里常见的几款黑体，
找不到就退回 Pillow 自带的位图字，那时候中文会变成方块 —— 正式机器上请装上
fonts-wqy-zenhei 之类的中文字体。

配色照站点：纸白 #f2f0ea、墨 #15181c、灰 #6f7680、那一点红 #b3141f。
"""
import io
import os
import re
from datetime import datetime, date, timezone, timedelta

import oa_province
import oa_region

PAPER = (242, 240, 234)
INK = (21, 24, 28)
GREY = (111, 118, 128)
LINE = (206, 202, 194)
HOT = (179, 20, 31)

BJ = timezone(timedelta(hours=8))
PAD = 72
WIDTH = 1080

# 编号用的两套字母：B36 拼呼号与网格，B32（Crockford，去掉 I L O U）写最终那串
B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# 编号是几段定长 32 进制拼起来的：呼号 7、SSID 1、天数 3、分钟 3、四位网格 3、后两位 2、长度 1
SERIAL_SPAN = (7, 1, 3, 3, 3, 2, 1)
SERIAL_LEN = sum(SERIAL_SPAN)
SERIAL_EPOCH = date(2020, 1, 1)

FONT_PATHS = (
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
    "/usr/share/fonts/truetype/unifont/unifont.ttf",
)

TEXT = {
    "zh": {
        "board": "APRSNETCN OA 签到表",
        "grid": "APRSNETCN OA 网格表",
        "grid_ea": "APRSNETCN OA 网格表 · 亚洲东部",
        "map_note": "底图为陆地大致轮廓，不作地图依据。",
        "cert": "参与证书",
        "cert_line": "%s 在 %s 这一轮的 APRSNETCN OA 活动里签到。",
        "cert_cols": ("国家地区", "网格", "路径", "时间"),
        "serial": "编号",
        "duty": "轮值呼号",
        "cols": ("呼号", "国家", "网格", "路径", "状态", "时间"),
        "col_msg": "消息",
        "rf": "射频",
        "is": "网络",
        "status": {"called": "只喊到", "acked": "已回 ACK", "confirmed": "已确认"},
        "empty": "这一轮还没有台站",
        "gridless": "（没有格子）",
        "lit": "有签到的格子",
        "count": "共 %d 台",
        "foot": "数据取自轮值台收到的报文",
        "gen": "生成",
    },
    "en": {
        "board": "APRSNETCN OA check-in table",
        "grid": "APRSNETCN OA grid table",
        "grid_ea": "APRSNETCN OA grid table · East Asia",
        "map_note": "The base map is a rough outline of land, not an official map.",
        "cert": "Certificate of participation",
        "cert_line": "%s checked in on %s during the APRSNETCN OA activity.",
        "cert_cols": ("Country / Region", "Grid", "Path", "Time"),
        "serial": "Serial",
        "duty": "Duty callsign",
        "cols": ("Call", "Country", "Grid", "Path", "Status", "Time"),
        "col_msg": "Message",
        "rf": "RF",
        "is": "Network",
        "status": {"called": "Called", "acked": "ACKed", "confirmed": "Confirmed"},
        "empty": "No station in this round yet",
        "gridless": "(no grid)",
        "lit": "Squares with a check-in",
        "count": "%d station(s)",
        "foot": "The figures come from the messages the duty station received",
        "gen": "Generated",
    },
}

_fonts = {}


def font(size):
    """按字号取字体，取不到就退回 Pillow 自带的那款。"""
    if size in _fonts:
        return _fonts[size]
    from PIL import ImageFont
    picked = None
    for path in FONT_PATHS:
        try:
            picked = ImageFont.truetype(path, size)
            break
        except (IOError, OSError):
            continue
    if picked is None:
        picked = ImageFont.load_default()
    _fonts[size] = picked
    return picked


def _path_text(station, words):
    """那一行的路径：走射频就把中继按顺序写上，走网络就写网络。"""
    digi = [d for d in (station.get("digi") or []) if d]
    if (station.get("via") or "") == "rf":
        return " · ".join([words["rf"]] + [" -> ".join(digi)] if digi else [words["rf"]])
    return words["is"]


def _country(call, lang):
    """这一台的国家：前缀表里查，认不出来给短横。"""
    zh, en = oa_region.region_of(call)
    name = en if str(lang).startswith("en") else zh
    return name or "—"


def _region(call, station, lang):
    """国家地区：呼号前缀认出的国家，接上这一台自己报的省份。

    「中国 · 广东」。省份没报就只写国家；省份名跟国家名撞车（香港 / 澳门 / 台湾）
    就不重复写第二遍。
    """
    country = _country(call, lang)
    prov = oa_province.name_of(str(station.get("province") or "").strip(), lang)
    # 香港 / 澳门 / 台湾的省份名本来就含在「中国香港」这类国家名里，不再写第二遍
    if not prov or prov == country or prov in country:
        return country
    return "%s \u00b7 %s" % (country, prov)


def _subtitle(row, note, words):
    parts = [row.get("date") or ""]
    duty = (row.get("call") or "").strip()
    if duty:
        parts.append("%s %s" % (words["duty"], duty))
    if note:
        parts.append(note)
    return " · ".join([p for p in parts if p])


HEAD_TOP = 164


def _heads(meta, note):
    """图上抬头那两行：副标题（主控台上改的那句）与解释标题。

    副标题没填就退回配置里那句红字（老样子），两行都空就只剩标题与日期那行。
    """
    meta = meta or {}
    subtitle = str(meta.get("subtitle") or "").strip()
    explain = str(meta.get("explain") or "").strip()
    return subtitle or str(note or "").strip(), explain


def _head_plan(draw, head, explain, room):
    """抬头那两行排成什么样：量一次，算高度与画上去用的是同一份。"""
    plan = []
    y = HEAD_TOP
    if head:
        face = font(30)
        plan.append((face, _clip(draw, head, face, room), HOT, y))
        y += 48
    if explain:
        face = font(23)
        for line in _wrap_tight(draw, explain, face, room, 2):
            plan.append((face, line, GREY, y))
            y += 33
    return plan, y + 12


def _clip(draw, text, face, width):
    """太长就切到装得下，末尾留个点。"""
    if not text or draw.textlength(text, font=face) <= width:
        return text
    while text and draw.textlength(text + "…", font=face) > width:
        text = text[:-1]
    return text + "…"


def _fit_lines(draw, text, face, width, limit=2):
    """一行装不下就在空格处断开，最多 limit 行；真装不下才切尾巴留点。"""
    text = str(text or "")
    if not text or draw.textlength(text, font=face) <= width:
        return [text]
    lines = []
    cur = ""
    for word in text.split(" "):
        probe = (cur + " " + word).strip()
        if cur and draw.textlength(probe, font=face) > width:
            lines.append(cur)
            cur = word
        else:
            cur = probe
    if cur:
        lines.append(cur)
    while len(lines) > limit:
        tail = " ".join(lines[limit - 1:])
        lines = lines[:limit - 1] + [_clip(draw, tail, face, width)]
    return [_clip(draw, line, face, width) for line in lines if line]


def _wrap(draw, text, face, width, limit=2):
    """一格里呼号多的时候折行：按空格断，最多 limit 行，放不下最后一行留个省略号。"""
    lines = []
    cur = ""
    for word in str(text or "").split():
        probe = (cur + " " + word).strip()
        if cur and draw.textlength(probe, font=face) > width:
            lines.append(cur)
            cur = word
        else:
            cur = probe
    if cur:
        lines.append(cur)
    while lines and lines[-1] in ("\u00b7", ""):
        lines.pop()
    if len(lines) > limit:
        lines = lines[:limit]
        lines[-1] = _clip(draw, lines[-1] + " ", face, width).rstrip() + "\u2026"
    return [line.rstrip(" \u00b7") for line in lines]


def _wrap_tight(draw, text, face, width, limit=2):
    """解释标题写长了没有空格可断，就挨个字断，最多 limit 行，还装不下才切尾巴。"""
    text = str(text or "")
    if not text or draw.textlength(text, font=face) <= width:
        return [text] if text else []
    lines, cur = [], ""
    for ch in text:
        if cur and draw.textlength(cur + ch, font=face) > width:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    if len(lines) > limit:
        lines = lines[:limit - 1] + ["".join(lines[limit - 1:])]
        lines[-1] = _clip(draw, lines[-1], face, width)
    return lines


def _note_of(station):
    """这一台自己那句话：名单里叫 msg，直接读库那份行时叫 note。

    GBK 解出来的句子前面常带一个 U+FEFF，那是编码标记，不是字，印出来只会多个方框。
    """
    text = str(station.get("msg") or station.get("note") or "")
    return text.replace("\ufeff", "").replace("\u200b", "").strip()


def _note_lines(draw, text, face, width, limit=2):
    """把一句话排进那么宽：有空格就在空格处断，连成一片汉字就挨个字断。

    跟路径一样最多 limit 行，还装不下最后一行尾巴留个省略号。
    """
    text = str(text or "").strip()
    if not text:
        return []
    if " " in text:
        return _fit_lines(draw, text, face, width, limit)
    return _wrap_tight(draw, text, face, width, limit)


def _text_lines(draw, text, face, width, limit=4):
    """奖状上那句自己写的话：先往空格上落，汉字连成一片就挨个字断。

    跟签到表的「消息」那列不同：句子中间的字一个不跳，超过 limit 行只在尾巴收个省略号。
    """
    text = str(text or "").strip()
    if not text:
        return []
    if draw.textlength(text, font=face) <= width:
        return [text]
    lines, cur = [], ""
    for ch in text:
        if cur and draw.textlength(cur + ch, font=face) > width:
            cut = cur.rfind(" ")
            if cut > 0 and draw.textlength(cur[:cut], font=face) > width * 0.4:
                lines.append(cur[:cut])
                cur = cur[cut + 1:] + ch
            else:
                lines.append(cur.rstrip())
                cur = "" if ch == " " else ch
        else:
            cur += ch
    if cur.strip():
        lines.append(cur.rstrip())
    if len(lines) > limit:
        last = _clip(draw, lines[limit - 1], face, width).rstrip("\u2026") + "\u2026"
        lines = lines[:limit - 1] + [last]
    return lines


def _footer_left(words, extra=""):
    """脚注左边那段：出处、生成时间，后面还能挂一句 extra。"""
    left = "%s · %s %s（北京时间）" % (words["foot"], words["gen"],
                                  datetime.now(BJ).strftime("%Y-%m-%d %H:%M"))
    return (left + " · " + extra) if extra else left


def _footer_mark(code=""):
    """脚注右边那段：站名加活动编号。"""
    return "aprsnet.cn/oa" + ((" · #%s" % code) if code else "")


def _footer_room(draw, code="", width=WIDTH):
    """左边那段能用的宽度：右边「站名 · #编号」先占住自己的位置。"""
    mark_w = draw.textlength(_footer_mark(code), font=font(22))
    return width - PAD * 2 - mark_w - 28


def _footer_lines(draw, words, extra="", code="", width=WIDTH):
    """脚注左边要折几行：奖状靠这个先给脚注留够位置，字不会压上那句留言。"""
    return _fit_lines(draw, _footer_left(words, extra), font(22),
                      _footer_room(draw, code, width), 2)


def _footer(draw, height, words, extra="", code="", lift=0, width=WIDTH):
    """脚注：左边是出处与生成时间，右边是站名加活动编号。

    一行装不下就折成两行，右边那段始终贴着最后一行的右端，两段文字都留着。
    编号跟着图走：纸上只剩这一张图的时候，靠「#261017」就能找回这一场。
    width 是这张图的宽：签到表有消息那一列时会比 WIDTH 宽一点。
    """
    small = font(22)
    left = _footer_left(words, extra)
    mark = _footer_mark(code)
    mark_w = draw.textlength(mark, font=small)
    y = height - 62 - lift
    room = width - PAD * 2 - mark_w - 28
    lines = _fit_lines(draw, left, small, room, 2)
    y0 = y - 34 * (len(lines) - 1)
    for i, line in enumerate(lines):
        draw.text((PAD, y0 + i * 34), line, font=small, fill=GREY)
    draw.text((width - PAD - mark_w, y0 + 34 * (len(lines) - 1)), mark, font=small, fill=GREY)


def _head(draw, title, plan, style="accent", width=WIDTH):
    """标题、标下那条线，再把排好的那两行画上去。

    style="accent" 是那截红杠（签到表、网格表）；"rule" 是一条通栏细线，
    红色留给奖状上的这一场与呼号，两张图不至于顶着一堆红。
    """
    draw.text((PAD, 58), title, font=font(46), fill=INK)
    if style == "rule":
        draw.line([PAD, 139, width - PAD, 139], fill=LINE, width=1)
    else:
        draw.rectangle([PAD, 138, PAD + 120, 143], fill=HOT)
    for face, text, fill, y in plan:
        draw.text((PAD, y), text, font=face, fill=fill)


def _ascent(face):
    """字体的上沿高度，用来把两行字对齐到同一条基线。取不到就按字号估。"""
    try:
        return face.getmetrics()[0]
    except Exception:
        return int(getattr(face, "size", 20) * 0.8)


def serial_of(call, date=None, at="", grid=""):
    """编号：把呼号、场次、时间、网格算成几段定长的 32 进制，直接拼成 20 位。

    每段的位置与进制都是固定的（见 SERIAL_SPAN），拆回去只要读数字，
    不用名单、不用问服务器、不用任何文件。
    """
    head, ssid = _split_call(call)
    call_val = 0
    for ch in head[:6]:                                # 呼号按 36 进制当数看，不补齐
        call_val = call_val * 36 + B36.index(ch)
    clock = re.search(r"(\d{1,2}):(\d{1,2})", str(at or ""))
    minutes = (int(clock.group(1)) * 60 + int(clock.group(2))) if clock else 0
    g4, g6, glen = _grid_code(grid)
    return "".join([
        _b32(call_val, SERIAL_SPAN[0]),
        _b32(ssid, SERIAL_SPAN[1]),
        _b32(_days_of(date), SERIAL_SPAN[2]),
        _b32(minutes, SERIAL_SPAN[3]),
        _b32(g4, SERIAL_SPAN[4]),
        _b32(g6, SERIAL_SPAN[5]),
        _b32(glen, SERIAL_SPAN[6]),
    ])


def read_serial(code):
    """把编号拆回去：呼号、场次、时间、网格。只用算术，任何文件都不需要。"""
    text = "".join(ch for ch in str(code or "").upper() if ch in B32 or ch in "OIL")
    if len(text) != SERIAL_LEN:
        return None
    vals = []
    pos = 0
    for width in SERIAL_SPAN:
        val = 0
        for ch in text[pos:pos + width]:
            v = B32.find(ch)
            if v < 0:
                v = {"O": 0, "I": 1, "L": 1}.get(ch, -1)
            if v < 0:
                return None
            val = val * 32 + v
        vals.append(val)
        pos += width
    call_val, ssid, days, minutes, g4, g6, glen = vals
    letters = ""
    for i in range(6):
        letters = B36[call_val % 36] + letters
        call_val //= 36
    call = letters.lstrip("0") or "0"
    if ssid:
        call = "%s-%d" % (call, ssid)
    grid = ""
    if glen == 1:
        grid = _grid_text(g4, None)
    elif glen == 2:
        grid = _grid_text(g4, g6)
    return {"call": call, "date": _date_of(days),
            "at": "%02d:%02d" % (minutes // 60, minutes % 60), "grid": grid}


def _split_call(call):
    """呼号拆成「字母部分」和 SSID；没有 SSID 就是 0。"""
    text = str(call or "").strip().upper()
    head, _, tail = text.partition("-")
    head = "".join(ch for ch in head if ch in B36)
    ssid = int(tail) if tail.isdigit() and 0 <= int(tail) <= 15 else 0
    return head, ssid


def _days_of(day, epoch=SERIAL_EPOCH):
    """场次离 2020-01-01 多少天，收到 0..4095 里。"""
    text = str(day or "").strip()
    try:
        y, m, d = (int(part) for part in text.split("-"))
        return min(4095, max(0, (date(y, m, d) - epoch).days))
    except (ValueError, TypeError):
        return 0


def _date_of(days, epoch=SERIAL_EPOCH):
    try:
        day = epoch + timedelta(days=int(days))
    except (ValueError, OverflowError):
        return ""
    return day.isoformat()


def _grid_code(grid):
    """网格写成两个整数：四位那一格、后面两位，以及长度标记。"""
    text = "".join(ch for ch in str(grid or "").strip().upper() if ch in B36)
    if len(text) >= 4 and re.match(r"^[A-R]{2}[0-9]{2}$", text[:4]):
        a, b, d1, d2 = text[0], text[1], text[2], text[3]
        g4 = (((ord(a) - 65) * 18 + (ord(b) - 65)) * 10 + int(d1)) * 10 + int(d2)
        if len(text) >= 6 and "A" <= text[4] <= "X" and "A" <= text[5] <= "X":
            return g4, (ord(text[4]) - 65) * 24 + (ord(text[5]) - 65), 2
        return g4, 0, 1
    return 0, 0, 0


def _grid_text(g4, g6):
    d2 = g4 % 10
    g4 //= 10
    d1 = g4 % 10
    g4 //= 10
    b = g4 % 18
    a = g4 // 18
    text = "%s%s%d%d" % (chr(65 + a), chr(65 + b), d1, d2)
    if g6 is not None:
        text += "%s%s" % (chr(65 + g6 // 24), chr(65 + g6 % 24))
    return text


def _b32(value, width):
    """一段定长的 32 进制：不够宽的左边补 0。"""
    value = max(0, int(value))
    out = ""
    while value:
        out = B32[value % 32] + out
        value //= 32
    return out.rjust(width, "0")[-width:]


def _png(image):
    """出 PNG。以前开 optimize，每张要一两秒；压到 3 级快一倍多，文件大几十 KB，画出来一模一样。"""
    buf = io.BytesIO()
    image.save(buf, format="PNG", compress_level=3)
    return buf.getvalue()


COL_GAP = 26          # 列与列之间的空
ROW_H = 62            # 一行的常规高度
ROW_TALL = 88         # 有一格写了两行的那一行自己长高，不挤到下一行
MSG_MAX = 420         # 「消息」那一列最宽到这里，再宽就折成几行
MSG_MIN = 200
MSG_LINES = 3         # 一句话最多铺三行，写长一点也看得见
BOARD_WIDE = 1460     # 有「消息」那一列时整张表宽一点，不然路径和那句话都只剩省略号


def board_columns(draw, names, cells, faces, name_face, msg_col=None, width=WIDTH):
    """签到表的列宽与每列起点：先按内容量，富余都给路径，挤不下就按顺序压。

    msg_col 是「消息」那一列的下标；给了它就把它收进 MSG_MAX（那句话只会折行，不会把整张表撑宽），
    真挤不下时也能一路收到 MSG_MIN。width 是整张表的宽。返回 (want, xs)。
    """
    want = [0] * len(names)
    for line in cells:
        for i, cell in enumerate(line):
            want[i] = max(want[i], draw.textlength(cell, font=faces[i]))
    for i, name in enumerate(names):
        want[i] = max(want[i], draw.textlength(name, font=name_face))
    if msg_col is not None:
        want[msg_col] = min(want[msg_col], MSG_MAX)
    room = width - PAD * 2 - COL_GAP * (len(names) - 1)
    need = sum(want)
    if need <= room:                                 # 富余的都给路径那一列
        want[3] += room - need
    else:                                            # 真挤不下：先压路径，再压消息，再压国家、状态、时间
        over = need - room
        floors = [(3, 240), (1, 90), (4, 100), (5, 140), (3, 120)]
        if msg_col is not None:
            floors.insert(1, (msg_col, MSG_MIN))
        for i, floor in floors:
            take = min(over, max(0.0, want[i] - floor))
            want[i] -= take
            over -= take
            if over <= 0:
                break
    xs = []
    x = PAD
    for width in want:
        xs.append(int(round(x)))
        x += width + COL_GAP
    return want, xs


def render_board(row, note="", lang="zh", meta=None):
    """签到表：一台一行，列是呼号 / 国家 / 网格 / 路径 / 状态 / 时间，有人写了话再多一列消息。

    meta 里是页面上那两行字（subtitle / explain），主控台填过的就印在抬头。
    """
    from PIL import Image, ImageDraw
    words = TEXT.get(lang, TEXT["zh"])
    stations = row.get("stations") or []
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8), PAPER))
    head, explain = _heads(meta, note)
    cols = list(words["cols"])
    heads = font(23)
    body = font(27)
    small = font(24)
    faces = [body, small, small, small, small, small]
    cells = []
    for station in stations:
        cells.append([
            str(station.get("call") or ""),
            _country(station.get("call"), lang),
            str(station.get("grid") or "\u2014"),
            _path_text(station, words),
            str(words["status"].get(station.get("status") or "", "")),
            str(station.get("at") or ""),
        ])
    # 每台签到那行后面写的那句话：真有人写了才多一列，一台都没写就还是原来那六列
    notes = [_note_of(station) for station in stations]
    msg_col = None
    if any(notes):
        cols.append(words["col_msg"])
        faces.append(small)
        for line, said in zip(cells, notes):
            line.append(said)
        msg_col = len(cols) - 1
    width = BOARD_WIDE if msg_col is not None else WIDTH
    plan, y_end = _head_plan(probe, head, explain, width - PAD * 2)
    facts = _subtitle(row, "", words)
    top = y_end + 42
    want, xs = board_columns(probe, cols, cells, faces, heads, msg_col, width)
    # 先把每一行的格排出来：写了两行的行自己长高，第二行不会挤到下一行里
    row_parts = []
    for line in cells:
        parts = []
        for j, content in enumerate(line):
            if j == 3:                                  # 路径最长：一行装不下就在本行里折成两行
                parts.append(_fit_lines(probe, content, faces[j], want[j], 2))
            elif j == msg_col:                          # 那句话也一样，最多 MSG_LINES 行，空着就不画
                parts.append(_note_lines(probe, content, faces[j], want[j], MSG_LINES))
            else:
                parts.append([_clip(probe, content, faces[j], want[j])])
        row_parts.append(parts)
    heights = []                                    # 折了几行就给几行的高度，第三行不会压到下一行
    for parts in row_parts:
        lines = max(len(part) for part in parts)
        heights.append(ROW_H if lines <= 1 else ROW_TALL + (lines - 2) * 32)
    body_h = sum(heights) if heights else ROW_H
    height = max(560, top + 76 + body_h + 110)
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)
    _head(draw, words["board"], plan)
    draw.text((PAD, y_end), facts, font=font(22), fill=GREY)

    for x, name in zip(xs, cols):
        draw.text((x, top), name, font=heads, fill=GREY)
    draw.line([PAD, top + 40, width - PAD, top + 40], fill=INK, width=2)

    if not stations:
        draw.text((PAD, top + 78), words["empty"], font=body, fill=GREY)
    y = top + 66
    for i, parts in enumerate(row_parts):
        row_h = heights[i]
        if i % 2 == 1:                                  # 隔一行铺一层极淡的底，读起来不串行
            draw.rectangle([PAD - 12, y - 12, width - PAD + 12, y + row_h - 16],
                           fill=(238, 235, 228))
        for j, parts_ in enumerate(parts):
            face = faces[j]
            fill = INK if j in (0, 2, 3) else GREY
            for k, part in enumerate(parts_):
                draw.text((xs[j], y + k * 29), part, font=face, fill=fill)
        y += row_h
    _footer(draw, height, words, words["count"] % len(stations),
            str((meta or {}).get("code") or "").strip(), width=width)
    return _png(image)


GRID4 = re.compile(r"^([A-R]{2}[0-9]{2})")

WIDE = 1944                                    # 世界地图那张比别的图宽，一格 9×5
CELL_W = 10
CELL_H = 5
MAP_W = CELL_W * 180
MAP_H = CELL_H * 180
FAINT = (228, 225, 218)

# 亚洲东部视图：经度序号 125..163 是东经 70..146，纬度序号 93..145 是北纬 3..55
# （含海南与南海诸岛）。这张按度数等比画，经纬每度一样宽，陆地才不走形：
# 一个 4 位网格是 2°×1°，于是画成 36×18 像素，整块 1368×936。
# 网页那幅小的同口径，两边改范围要一起改（oa/roster.js 里 EAST_BOX）。
EA_VIEW = (125, 163, 93, 145)
EA_CW = 36
EA_CH = 18
EA_W = (EA_VIEW[1] - EA_VIEW[0]) * EA_CW
EA_H = (EA_VIEW[3] - EA_VIEW[2]) * EA_CH
EA_SHEET = EA_W + PAD * 2


def grid_cell(grid):
    """把报出来的网格收成 4 位那一格：OL62AA 与 ol62cq 都是 OL62。认不出的原样留着。"""
    text = str(grid or "").strip().upper()
    if not text:
        return ""
    hit = GRID4.match(text)
    return hit.group(1) if hit else text


def grid_square(code):
    """4 位网格在世界网格上的位置：(经度序号, 纬度序号)，都是 0..179。认不出返回 None。"""
    text = grid_cell(code)                      # 6 位的也认：先收成 4 位那一格
    if len(text) != 4 or not text[2:].isdigit():
        return None
    field = text[:2]
    if len(field) != 2 or not ("A" <= field[0] <= "R" and "A" <= field[1] <= "R"):
        return None
    lon = (ord(field[0]) - 65) * 10 + int(text[2])
    lat = (ord(field[1]) - 65) * 10 + int(text[3])
    return (lon, lat)


def grid_groups(row):
    """按 4 位那一格归拢：[(网格, [呼号…]), …]，格子按字母序，没写网格的收在最后。"""
    groups = {}
    for station in row.get("stations") or []:
        call = (station.get("call") or "").strip()
        if call:
            key = grid_cell(station.get("grid")) or "—"
            groups.setdefault(key, []).append(call)
    return sorted(groups.items(), key=lambda item: (item[0] == "—", item[0]))


BASE_CACHE = []


def _world_base():
    """世界底图：仓库里 oa/world.png 那一张（与数据面板 canvas 用的是同一份）。

    缺了就只画网格，不影响出图。"""
    if BASE_CACHE:
        return BASE_CACHE[0]
    from PIL import Image
    base = None
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "oa", "world.png")
        raw = Image.open(path).convert("RGBA")
        base = raw if raw.size == (MAP_W, MAP_H) else raw.resize((MAP_W, MAP_H))
    except (IOError, OSError):
        base = None
    BASE_CACHE.append(base)
    return base


def _world_map(draw, x, y, lit):
    """世界网格地图：180×180 个 4 位格子全画出来，有签到的填红。返回地图底边。"""
    label = font(20)
    for i in range(0, 181):                     # 细的格子线
        gx = x + i * CELL_W
        gy = y + i * CELL_H
        line = LINE if i % 10 == 0 else FAINT   # 每 10 格是 field 的界，画深一点
        draw.line([gx, y, gx, y + MAP_H], fill=line, width=1)
        draw.line([x, gy, x + MAP_W, gy], fill=line, width=1)
    for i in range(0, 18):                      # 上下左右标上 field 的字母
        text = chr(65 + i)
        cx = x + i * CELL_W * 10 + (CELL_W * 10 - draw.textlength(text, font=label)) / 2.0
        draw.text((cx, y - 28), text, font=label, fill=GREY)
        draw.text((x - 12 - draw.textlength(text, font=label),
                   y + i * CELL_H * 10 + CELL_H * 5 - 12), text, font=label, fill=GREY)
    for square in lit:                           # 有签到的格子：点亮的范围画大一点，缩到页面上也看得见
        lon, lat = square
        x0 = max(x, x + (lon - 1) * CELL_W)
        x1 = min(x + MAP_W - 1, x + (lon + 2) * CELL_W - 1)
        y0 = max(y, y + (179 - lat - 1) * CELL_H)
        y1 = min(y + MAP_H - 1, y + (179 - lat + 2) * CELL_H - 1)
        draw.rectangle([x0, y0, x1, y1], fill=HOT)
    draw.rectangle([x, y, x + MAP_W, y + MAP_H], outline=INK, width=2)
    return y + MAP_H


EA_BASE = []


def _ea_base():
    """亚洲东部视图的底图：仓库里 oa/ea.png（与 world.png 同一套画法，范围收到东亚）。

    只是陆地的大致轮廓，界上的小岛没画全，图上也这么写着。
    缺了就只画网格，不影响出图。"""
    if EA_BASE:
        return EA_BASE[0]
    from PIL import Image
    base = None
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "oa", "ea.png")
        raw = Image.open(path).convert("RGBA")
        base = raw if raw.size == (EA_W, EA_H) else raw.resize((EA_W, EA_H))
    except (IOError, OSError):
        base = None
    EA_BASE.append(base)
    return base


def _ea_map(draw, x, y, lit):
    """亚洲东部那块网格地图：画法跟世界那张一样，只是范围收到东亚、格子画得大。

    这一张按度数等比（36×18），陆地跟真实形状对得上；落在范围外面的格子不画，
    下面的呼号表照样会列着它。返回地图底边。"""
    label = font(20)
    x0, x1, y0, y1 = EA_VIEW
    cols, rows = x1 - x0, y1 - y0
    for i in range(0, cols + 1):
        gx = x + i * EA_CW
        draw.line([gx, y, gx, y + EA_H], fill=LINE if (x0 + i) % 10 == 0 else FAINT, width=1)
    for j in range(0, rows + 1):
        gy = y + j * EA_CH
        draw.line([x, gy, x + EA_W, gy], fill=LINE if (y0 + j) % 10 == 0 else FAINT, width=1)
    for i in range((10 - x0 % 10) % 10, cols, 10):      # 每 10 格是一个 field，标那一个字母
        text = chr(65 + (x0 + i) // 10)
        band = min(cols - i, 10)
        cx = x + (i + band / 2.0) * EA_CW - draw.textlength(text, font=label) / 2.0
        draw.text((cx, y - 28), text, font=label, fill=GREY)
    for j in range((10 - y0 % 10) % 10, rows, 10):
        text = chr(65 + (y0 + j) // 10)
        band = min(rows - j, 10)
        draw.text((x - 12 - draw.textlength(text, font=label),
                   y + (j + band / 2.0) * EA_CH - 12), text, font=label, fill=GREY)
    for square in lit:
        lon, lat = square
        if not (x0 <= lon < x1 and y0 <= lat < y1):
            continue
        left = x + (lon - x0) * EA_CW
        top = y + (y1 - 1 - lat) * EA_CH
        draw.rectangle([left, top, left + EA_CW - 1, top + EA_CH - 1], fill=HOT)
    draw.rectangle([x, y, x + EA_W, y + EA_H], outline=INK, width=2)
    return y + EA_H


def render_grid(row, note="", lang="zh", meta=None, view="world"):
    """网格图：一张网格地图，有签到的格子点红，下面跟着呼号。

    view="ea" 只画亚洲东部那一块，格子画得大一点、纸也窄一点，图下面写明
    底图只是陆地的大致轮廓；默认还是整个世界那 180×180 格。"""
    from PIL import Image, ImageDraw
    east = str(view or "").strip().lower() in ("ea", "east", "eastasia")
    wide = EA_SHEET if east else WIDE
    map_w, map_h = (EA_W, EA_H) if east else (MAP_W, MAP_H)
    words = TEXT.get(lang, TEXT["zh"])
    groups = grid_groups(row)
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    small = font(24)
    legend = []
    lit = []
    for grid, calls in groups:
        lines = _wrap(probe, " · ".join(calls), small, wide - PAD * 2 - 150) or [""]
        legend.append((grid, lines))
        square = grid_square(grid)
        if square is not None:
            lit.append(square)

    head, explain = _heads(meta, note)
    plan, y_end = _head_plan(probe, head, explain, wide - PAD * 2)
    facts = _subtitle(row, "", words)
    top = y_end + 42
    map_top = top + 30
    gap = 60 if east else 46                    # 东亚那张地图底下多一行说明
    legend_h = 46 + sum(44 + 34 * (len(lines) - 1) for _, lines in legend) if legend else 0
    height = max(560, map_top + map_h + gap + legend_h + 110)
    image = Image.new("RGB", (wide, height), PAPER)
    draw = ImageDraw.Draw(image)
    _head(draw, words["grid_ea" if east else "grid"], plan, width=wide)
    draw.text((PAD, y_end), facts, font=font(22), fill=GREY)
    base = _ea_base() if east else _world_base()
    if base is not None:                         # 陆地压在网格线底下
        image.paste(base, (PAD, map_top), base)
    if east:
        _ea_map(draw, PAD, map_top, lit)
        draw.text((PAD, map_top + map_h + 14), words["map_note"], font=font(20), fill=GREY)
    else:
        _world_map(draw, PAD, map_top, lit)

    y = map_top + map_h + gap
    if not legend:
        draw.text((PAD, y), words["empty"], font=font(27), fill=GREY)
    else:
        draw.text((PAD, y), words["lit"], font=font(24), fill=GREY)
        y += 46
        for grid, lines in legend:
            draw.text((PAD, y), grid, font=font(27), fill=INK)
            for i, line in enumerate(lines):
                draw.text((PAD + 150, y + i * 34), line, font=small, fill=GREY)
            y += 44 + 34 * (len(lines) - 1)

    _footer(draw, height, words, words["count"] % len(row.get("stations") or []),
            str((meta or {}).get("code") or "").strip(), width=wide)
    return _png(image)


# 底图上压一层纸白：字压得住，图还看得出来。要改深浅就改这一个数
BG_VEIL = 0.80


def _cover(image, bg):
    """底图先铺满整张纸再居中裁：给的比例跟纸不一样也不拉变形。"""
    from PIL import Image as _Image
    w, h = image.size
    bw, bh = bg.size
    if bw <= 0 or bh <= 0:
        return image
    scale = max(float(w) / bw, float(h) / bh)
    size = (max(1, int(round(bw * scale))), max(1, int(round(bh * scale))))
    scaled = bg.convert("RGB").resize(size, _Image.LANCZOS)
    left = max(0, (size[0] - w) // 2)
    top = max(0, (size[1] - h) // 2)
    return scaled.crop((left, top, left + w, top + h))


def render_cert(row, station, note="", lang="zh", meta=None, bg=None):
    """一台一张的参与证书：细边框里，呼号压着左边那根红线，右上是编号，下面三个字段、一条路径，
    最后是这一台报名时自己写的那句话（没人写就不出这一块）。
    """
    from PIL import Image, ImageDraw
    words = TEXT.get(lang, TEXT["zh"])
    call = (station.get("call") or "").strip() or "\u2014"
    date = (row.get("date") or "").strip()
    facts = (_region(call, station, lang), station.get("grid") or "\u2014",
             _path_text(station, words), station.get("at") or "")
    cols = words["cert_cols"]
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8), PAPER))
    head, explain = _heads(meta, note)
    plan, y_end = _head_plan(probe, head, explain, WIDTH - PAD * 2)
    top = y_end + 42                                  # 抬头下沿，下面从这里开始

    # 呼号是主角：左边立一条 8 px 的红线，字号按这一行收，收到 64 还装不下才切
    room = WIDTH - PAD * 2 - 44
    size = 120
    while size > 64 and probe.textlength(call, font=font(size)) > room:
        size -= 4
    big = font(size)
    ink = probe.textbbox((PAD + 44, top + 6), call, font=big)

    # 一句话说明：日期空着就不写这句
    face = font(26)
    sentence = _fit_lines(probe, words["cert_line"] % (call, date), face,
                          WIDTH - PAD * 2, 2) if date else []
    s_y = ink[3] + 40
    after = s_y + 37 * (len(sentence) - 1) + (28 if sentence else 0)
    rule_y = after + 44

    # 字段：国家 / 网格 / 时间 三格排一行，路径单占一行，这一台自己那句话排在最后
    label = font(20)
    value = font(30)
    cell = (WIDTH - PAD * 2 - 40) / 3.0
    f_y = rule_y + 40
    p_y = f_y + 100
    path = _fit_lines(probe, facts[2], value, WIDTH - PAD * 2, 2) or [""]
    said = _text_lines(probe, _note_of(station), value, WIDTH - PAD * 2)
    p_end = p_y + 34 + 32 + 37 * (len(path) - 1)
    m_y = p_end + 44
    # 那句话是整段字，最后一行下面还压着一截笔画，收尾多留 30 px
    content_end = m_y + 34 + 37 * (len(said) - 1) + 30 if said else p_end
    # 脚注自己折成两行时也要占地方，纸张先留够，字不会压上那句留言
    code = str((meta or {}).get("code") or "").strip()
    foot = len(_footer_lines(probe, words, code=code))
    height = max(760, content_end + 132 + 34 * (foot - 1))

    image = Image.new("RGB", (WIDTH, height), PAPER)
    if bg is not None:                                  # 征集来的底图：铺满，再压一层纸白
        image = Image.blend(_cover(image, bg),
                            Image.new("RGB", (WIDTH, height), PAPER), BG_VEIL)
    draw = ImageDraw.Draw(image)
    _head(draw, words["cert"], plan, style="rule")
    draw.text((PAD, y_end), _subtitle(row, "", words), font=font(22), fill=GREY)

    # 编号贴右上，和标题落在同一条基线上
    serial = "%s %s" % (words["serial"], serial_of(call, date, station.get("at"),
                                                  station.get("grid")))
    title_w = probe.textlength(words["cert"], font=font(46))
    room = WIDTH - PAD - (PAD + title_w + 40)
    plate = font(21)
    while plate.size > 13 and probe.textlength(serial, font=plate) > room:
        plate = font(plate.size - 1)                  # 编号放不下就收小字，别压到标题
    plate_w = probe.textlength(serial, font=plate)
    draw.text((WIDTH - PAD - plate_w, 58 + _ascent(font(46)) - _ascent(plate)),
              serial, font=plate, fill=GREY)

    draw.text((PAD + 44, top + 6), call, font=big, fill=INK)
    draw.rectangle([PAD, ink[1] + 4, PAD + 8, ink[3] - 4], fill=HOT)
    for i, part in enumerate(sentence):
        draw.text((PAD, s_y + i * 37), part, font=face, fill=INK)

    draw.line([PAD, rule_y, WIDTH - PAD, rule_y], fill=INK, width=2)
    for rank, idx in enumerate((0, 1, 3)):
        x = PAD + rank * (cell + 20)
        draw.text((x, f_y), cols[idx], font=label, fill=GREY)
        draw.text((x, f_y + 34), _clip(draw, facts[idx], value, cell), font=value, fill=INK)
    draw.text((PAD, p_y), cols[2], font=label, fill=GREY)
    for i, part in enumerate(path):
        draw.text((PAD, p_y + 34 + i * 37), part, font=value, fill=INK)
    if said:                                            # 报名时自己写的那句话，最多四行
        draw.text((PAD, m_y), words["col_msg"], font=label, fill=GREY)
        for i, part in enumerate(said):
            draw.text((PAD, m_y + 34 + i * 37), part, font=value, fill=INK)

    draw.rectangle([36, 36, WIDTH - 38, height - 38], outline=LINE, width=1)
    _footer(draw, height, words, code=code, lift=30)
    return _png(image)


if __name__ == "__main__":                              # 手边看一眼：python3 oa_image.py 存几张样图
    import sys
    demo = {"date": "2026-10-17", "call": "BG7LZQ-3", "stations": [
        {"call": "BG7LZQ-2", "grid": "OL62AA", "via": "is", "digi": [], "at": "10-17 01:08",
         "status": "confirmed"},
        {"call": "BG6TA", "grid": "ON80", "via": "rf", "digi": ["WIDE1-1", "BG7LZQ-10"],
         "at": "10-17 07:01", "status": "acked"},
        {"call": "BH4HGA-9", "grid": "", "via": "is", "digi": [], "at": "10-17 09:26",
         "status": "called"},
    ]}
    meta = {"code": "261017", "subtitle": "#261017 测试轮次",
            "explain": "北京时间周六整天的空中签到"}
    shots = [("board", render_board(demo, note="测试轮次", meta=meta)),
             ("grid", render_grid(demo, note="测试轮次", meta=meta)),
             ("cert", render_cert(demo, demo["stations"][0], note="测试轮次", meta=meta))]
    for name, body in shots:
        with open("/root/.nanobot/workspace/.scratch/oa_%s.png" % name, "wb") as fh:
            fh.write(body)
        sys.stderr.write("%s %d 字节\n" % (name, len(body)))
