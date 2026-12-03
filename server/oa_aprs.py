#!/usr/bin/env python3
"""APRSNETCN OA 后端：APRS-IS 报文的解析与接收。

APRS-IS 推来的一行是 SRC>DEST,PATH:info。这里把它拆成呼号、路径、位置、网格和文字，
再从文字里认出 CQ CNNET 与 U CNNET，页面写的不发 CQ 的 CNNET 同样算喊到。
只用标准库，不装任何东西。

接收用 pass -1，只收不发。要发 ACK 得另给 OA_TX_PASSCODE，默认不发。
"""
import re

import oa_province
import select
import socket
import threading
import time
from datetime import datetime, timezone

UTC = timezone.utc

_LINE = re.compile(r"^([^>]{1,32})>([^,:]{1,32})(?:,([^:]*))?:(.*)$", re.S)
# 喊到可以带 CQ，也可以直接发 CNNET；U CNNET 是确认
_CNNET = re.compile(r"^\s*(?:(CQ|U)\s+)?CNNET\b", re.I)
_ACK = re.compile(r"^ACK", re.I)
# 消息编号确认：APRS 的 `ack12` / `rej12` —— 引的是对方那条报文的编号，
# 不是一句「ACK」文字。编号本身最多 5 位字母数字。
_ACK_ID = re.compile(r"^(ack|rej)\s*([A-Za-z0-9]{1,5})$", re.I)
_MSG_ID = re.compile(r"^[A-Za-z0-9]{1,5}$")
# 登录回的那句 `# logresp CALL verified, server X`；`unverified` 里也含 verified，
# 按整词认，不然口令错了也当成登进去了。
_VERIFIED = re.compile(r"\bverified\b")
_LAT = re.compile(r"^[0-9]{4}\.[0-9]{2}[NS]$")
_LON = re.compile(r"^[0-9]{5}\.[0-9]{2}[EW]$")
_ALIAS = re.compile(r"^(WIDE|RELAY|TRACE|GATE|SGATE|RFONLY|NOGATE)\d*", re.I)
# 模式标记（DMR 之类的中转软件写在路径上）：说明走过空中，但不是中继台呼号
_MARK = re.compile(r"^(DMR|DSTAR|DPRS|FUSION|YSF|NXDN|P25|M17)\d*$", re.I)
# 网关从射频转上来的两个 q 构造：qAR/qAr（双向与远程网关）、qAO/qAo（网关收-发）；
# 其余（qAC/qAX/qAU/qAS/qAZ/qAI）是客户端或服务器直传。见 path_parts()。
_FIELD = "ABCDEFGHIJKLMNOPQR"
# 签到那行报的那句话里的梅登黑德网格：OL62 或 OL62aa，前后不能再接着字母数字
_GRID_TEXT = re.compile(r"(?<![A-Za-z0-9])([A-Ra-r]{2}[0-9]{2}(?:[A-Xa-x]{2})?)(?![A-Za-z0-9])")


def now_iso():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def grid_text(text):
    """报文里报的网格（签到那行后面那句里的），没读到就是空串。"""
    hit = _GRID_TEXT.search(str(text or ""))
    return hit.group(1).upper() if hit else ""


def grid_of(lat, lon):
    """经纬度换 4 位梅登黑德网格，越界给空串。"""
    if lat is None or lon is None:
        return ""
    lon = lon + 180.0
    lat = lat + 90.0
    if not (0.0 <= lon < 360.0 and 0.0 <= lat < 180.0):
        return ""
    return "%s%s%d%d" % (_FIELD[int(lon // 20)], _FIELD[int(lat // 10)],
                         int((lon % 20) // 2), int(lat % 10))


def _b91(text):
    value = 0
    for ch in text:
        value = value * 91 + (ord(ch) - 33)
    return value


def _uncompressed(a, b):
    """4903.50N / 07201.75W 这两段。"""
    if not (_LAT.match(a) and _LON.match(b)):
        return None
    try:
        lat = int(a[0:2]) + float(a[2:7]) / 60.0
        lon = int(b[0:3]) + float(b[3:8]) / 60.0
    except ValueError:
        return None
    if a[7] == "S":
        lat = -lat
    if b[8] == "W":
        lon = -lon
    return (round(lat, 5), round(lon, 5))


def _compressed(a, b):
    """压缩位置的两段 4 位 base-91。"""
    if len(a) != 4 or len(b) != 4:
        return None
    for ch in a + b:
        if not 33 <= ord(ch) <= 123:
            return None
    return (round(90.0 - _b91(a) / 380926.0, 5),
            round(-180.0 + _b91(b) / 190463.0, 5))


def _position(rest):
    """类型符后面的那串 → (经纬度, 剩下的文字)。认不出位置就把整串当文字。

    不带压缩时：纬度 8 位、符号表 1 位、经度 9 位、符号码 1 位，后面才是文字。
    压缩时：符号表 1 位、纬度 4 位、经度 4 位、符号码 1 位、航向速度 2 位，后面才是文字。
    """
    if len(rest) >= 19 and rest[8] in "/\\":
        pos = _uncompressed(rest[0:8], rest[9:18])
        if pos:
            return pos, rest[19:]
    if len(rest) >= 12 and rest[0] in "/\\":
        pos = _compressed(rest[1:5], rest[5:9])
        if pos:
            return pos, rest[12:]
    return None, rest


def path_parts(path, src=""):
    """路径拆成 (走射频还是走网络, 经过的中继呼号)。

    看三处证据：路径里有没有真的中继台或 WIDE 这类别名（有就是走过空中）；
    有没有 TCPIP* / TCPXX*（网口直上来的）；q 构造是哪一个。
    qAR / qAr 是网关从射频转上来的，算射频；qAO / qAo 是网关收-发，只在没带
    TCPIP* 且后面不跟本台呼号时算射频（带着的那两种是发送口直上来的，算网络）；
    其余 q 构造（qAC / qAX / qAU / qAS / qAZ / qAI）都是客户端或服务器直接上传的。
    """
    items = [x.strip() for x in (path or "").split(",") if x.strip()]
    on_air = False                       # 路径里有真的中继或别名
    tcp = False                          # 网口直上来的 TCPIP* / TCPXX*
    q = ""                               # 第一个 q 构造（大写前三位）
    q_next = ""                          # 它后面跟的那个呼号
    digi = []
    for i, item in enumerate(items):
        core = item.rstrip("*").strip()
        upper = core.upper()
        if upper.startswith("TCPIP") or upper.startswith("TCPXX"):
            tcp = True
            continue
        if len(core) >= 2 and core[0] in "qQ" and core[1] in "aAiIxXzZ":
            if not q:
                q = upper[:3]
                if i + 1 < len(items):
                    q_next = items[i + 1].rstrip("*").strip().upper()
            continue
        if q:
            continue                     # q 构造后面是网关与服务器，不算中继
        if _ALIAS.match(core) or _MARK.match(core):
            on_air = True
            continue
        on_air = True
        digi.append(core)
    if on_air:
        return "rf", digi
    if q == "QAR":
        return "rf", digi
    if q == "QAO" and not tcp and q_next != (src or "").strip().upper():
        return "rf", digi
    return "is", digi


def parse_info(src, info):
    """报文体 → (kind, 文字, 收件人, 经纬度, 消息编号)。

    消息编号是文字末尾的 `{12` 那一段：1 到 5 位字母数字。对方的 ACK 引的
    就是这个编号（`ack12`），客户端收到它才算「送到了」。
    """
    kind = "other"
    text = info
    msgto = ""
    msgid = ""
    lat = lon = None
    if info[:1] in ("!", "=", "/", "@"):
        cut = 8 if info[0] in ("/", "@") else 1
        pos, tail = _position(info[cut:])
        if pos:
            lat, lon = pos
        text = tail
    elif info[:1] == ":" and len(info) >= 11:
        msgto = info[1:10].strip()
        tail = info[11:]
        body, sep, tail_id = tail.rpartition("{")
        tail_id = tail_id.strip()
        # `{12_` 结尾那个下划线是「不用回确认」，编号本身照样记下来 ——
        # 不清掉它，整个编号都认不出，回出去的确认就只剩一句没有编号的 ACK。
        if tail_id.endswith("_"):
            tail_id = tail_id[:-1]
        if sep and _MSG_ID.match(tail_id):
            msgid = tail_id
            tail = body
        text = tail.split("{", 1)[0]
    text = text.strip()
    hit = _CNNET.search(text)
    ack_hit = _ACK_ID.match(text)
    if hit:
        head = (hit.group(1) or "CQ").upper()
        kind = "cq" if head == "CQ" else "u"
    elif ack_hit:
        kind = "rej" if ack_hit.group(1).lower() == "rej" else "ack"
    elif _ACK.match(text):
        kind = "ack"
    return kind, text, msgto, lat, lon, msgid


def parse_line(line, ts=None):
    """一行 APRS-IS 报文 → 记录；不是报文（服务器横幅、空行）给 None。"""
    raw = (line or "").rstrip("\r\n")
    if not raw or raw.startswith("#"):
        return None
    hit = _LINE.match(raw)
    if not hit:
        return None
    src, dst, path, info = hit.group(1).strip(), hit.group(2).strip(), (hit.group(3) or ""), hit.group(4)
    kind, text, msgto, lat, lon, msgid = parse_info(src, info)
    ack_id = ""
    if kind in ("ack", "rej"):
        ack_hit = _ACK_ID.match(text)
        if ack_hit:
            ack_id = ack_hit.group(2)
    via, digi = path_parts(path, src)
    return {
        "ts": ts or now_iso(),
        "src": src.upper(),
        "dst": dst.upper(),
        "msgto": msgto.upper(),
        "path": path.strip(),
        "kind": kind,
        "text": text,
        "msgid": msgid,
        "ack_id": ack_id,
        "lat": lat,
        "lon": lon,
        "grid": grid_of(lat, lon),
        # 省份写在网格前面时，CN44 的形状像个网格，先摘掉再认
        "msg_grid": grid_text(oa_province.strip_token(text)) if kind in ("cq", "u") else "",
        "via": via,
        "digi": digi,
        "raw": raw,
    }


def _connect(host, port, timeout=30):
    """连服务器：优先 IPv4。这台机器没有公网 v6 路由，拿到 AAAA 只会白等。"""
    try:
        addrs = socket.getaddrinfo(host, int(port), socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        addrs = []
    if not addrs:
        return socket.create_connection((host, int(port)), timeout=timeout)
    last = None
    for info in addrs:
        try:
            return socket.create_connection(info[4], timeout=timeout)
        except OSError as exc:
            last = exc
    raise last if last else OSError("连不上 %s" % host)


class AprsIsLink(threading.Thread):
    """一条只收的 APRS-IS 连接，断了按 5 秒起的退避重连。

    状态挂在 self.status：state（online/waiting/off）、since、lines、last、error。
    on_line(记录) 在接收线程里跑，里面别做慢活。
    """

    def __init__(self, host, port=14580, login="", passcode="-1", filter_text="",
                 on_line=None, retry_min=5, retry_max=60):
        threading.Thread.__init__(self, name="oa-aprs")
        self.daemon = True
        self.host = host
        self.port = int(port)
        self.login = login
        self.passcode = passcode or "-1"
        self.filter_text = (filter_text or "").strip()
        self.on_line = on_line
        self.retry_min = retry_min
        self.retry_max = retry_max
        self.status = {"state": "off", "since": "", "lines": 0, "last": "", "error": ""}
        self._stop = threading.Event()
        self._sock = None

    def stop(self):
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        self.status["state"] = "off"

    def run(self):
        backoff = self.retry_min
        while not self._stop.is_set():
            self.status["state"] = "connecting"
            self.status["error"] = ""
            try:
                self._session()
                backoff = self.retry_min
            except Exception as exc:                      # 网络、DNS、服务器踢人
                self.status["state"] = "waiting"
                self.status["error"] = str(exc)[:200]
            if self._stop.is_set():
                break
            self._stop.wait(backoff)
            backoff = min(self.retry_max, backoff * 2)
        self.status["state"] = "off"

    def _session(self):
        sock = _connect(self.host, self.port, timeout=30)
        self._sock = sock
        sock.settimeout(180)
        login = "user %s pass %s vers aprsnetcn-oa 0.1" % (self.login, self.passcode)
        if self.filter_text:
            login = login + " filter " + self.filter_text
        sock.sendall((login + "\r\n").encode("utf-8"))
        self.status["state"] = "online"
        self.status["since"] = now_iso()
        buf = b""
        while not self._stop.is_set():
            chunk = sock.recv(8192)
            if not chunk:
                raise IOError("服务器断开")
            buf = buf + chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("utf-8", "replace").rstrip("\r")
                if not text:
                    continue
                if text.startswith("#"):
                    continue
                self.status["lines"] = self.status["lines"] + 1
                self.status["last"] = now_iso()
                if self.on_line is None:
                    continue
                try:
                    record = parse_line(text)
                except Exception:
                    record = None
                if record:
                    self.on_line(record)


def send_once(host, port, login, passcode, line, timeout=12):
    """发一条报文：连上去、登录、等 logresp、发、走。返回服务器那句 logresp。

    服务端已经改成 SenderLink 那条长连接了（一条一条连太慢），这里留着给单条手发。
    """
    if not passcode:
        raise RuntimeError("没有报文口令（OA_TX_PASSCODE 空着），不发")
    sock = _connect(host, port, timeout=timeout)
    try:
        sock.settimeout(timeout)
        sock.sendall(("user %s pass %s vers aprsnetcn-oa 0.1\r\n" % (login, passcode)).encode("utf-8"))
        banner = ""
        buf = b""
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            buf = buf + chunk
            while b"\n" in buf:
                head, buf = buf.split(b"\n", 1)
                head = head.decode("utf-8", "replace").strip()
                if head.startswith("# logresp"):
                    banner = head
            if banner:
                break
        if not _VERIFIED.search(banner):
            raise RuntimeError("登录没被认：%s" % (banner or "（没回话）"))
        sock.sendall((line.rstrip("\r\n") + "\r\n").encode("utf-8"))
        time.sleep(0.6)
        return banner
    finally:
        try:
            sock.close()
        except OSError:
            pass


class SenderLink(object):
    """一条只发的 APRS-IS 连接：登录一次，之后每条就一次 write。

    以前每发一条都走 send_once，连上、登录、等 logresp、再睡 0.6 秒；
    报文连着进来时 ACK 只能一条一条往外挤。连接留着，发一条就是一次 write，
    对端掉了就在这条上重连一次再发。

    login 换了呼号（换了一轮的轮值台）就整个换一条，不要在旧连接上冒名发。
    """

    def __init__(self, host, port=14580, login="", passcode="", timeout=12):
        self.host = host
        self.port = int(port)
        self.login = login
        self.passcode = passcode or ""
        self.timeout = timeout
        self.banner = ""
        self._sock = None

    def close(self):
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _alive(self):
        """对端还挂着吗。读到空字节就是 FIN，这条不能再发了。

        服务器会定时推 `#` 开头的保活，顺手把它们从缓冲区读掉，免得越堆越多。
        """
        sock = self._sock
        if sock is None:
            return False
        try:
            while True:
                ready, _, _ = select.select([sock], [], [], 0)
                if not ready:
                    return True
                if not sock.recv(4096):
                    return False
        except (OSError, ValueError):
            return False

    def _login(self):
        if not self.passcode:
            raise RuntimeError("没有报文口令（OA_TX_PASSCODE 空着），不发")
        sock = _connect(self.host, self.port, timeout=self.timeout)
        sock.settimeout(self.timeout)
        sock.sendall(("user %s pass %s vers aprsnetcn-oa 0.1\r\n"
                      % (self.login, self.passcode)).encode("utf-8"))
        buf = b""
        banner = ""
        deadline = time.time() + 6
        while time.time() < deadline and not banner:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                break
            buf = buf + chunk
            while b"\n" in buf:
                head, buf = buf.split(b"\n", 1)
                head = head.decode("utf-8", "replace").strip()
                if head.startswith("# logresp"):
                    banner = head
        if not _VERIFIED.search(banner):
            try:
                sock.close()
            except OSError:
                pass
            raise RuntimeError("登录没被认：%s" % (banner or "（没回话）"))
        self._sock = sock
        self.banner = banner
        return banner

    def warm(self):
        """先把连接登好：第一条报文就不用等握手。"""
        if not self._alive():
            self.close()
            self._login()
        return self.banner

    def send(self, line):
        """发一行，返回服务器那句 logresp。连接不在或已经断了，重连一次再发。"""
        try:
            return self._write(line)
        except (OSError, IOError):
            self.close()
            return self._write(line)

    def _write(self, line):
        if not self._alive():
            self.close()
            self._login()
        self._sock.sendall((line.rstrip("\r\n") + "\r\n").encode("utf-8"))
        return self.banner
