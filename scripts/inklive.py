"""필기 실시간 중계 — 쓰는 기기(폰·탭)의 펜 점을 같은 PC 의 옵시디언 화면으로 바로 넘긴다(LLM 0 · 볼트 파일 안 건드림 · 내용은 기록에 안 남김).

길 = GET /v1/ink/live 를 웹소켓(RFC 6455)으로 올림. 말의 뜻은 필기 플러그인(brain-source src/ink/wire.ts)이 알고, 여기는 글 그대로 넘기기만 한다.
  쓰는 쪽 pen    = 서버 열쇠가 맞아야 함. 브라우저 웹소켓은 머리(Authorization)를 못 붙여 하위 규약 칸(Sec-WebSocket-Protocol «k.<열쇠>»)에 싣는다 — 주소에 안 실으니 기록에 안 남는다.
  보는 쪽 screen = 이 PC 안(127.0.0.1 · 앞에 선 중계 없음)의 옵시디언(Origin app://obsidian.md)만. 웹 쪽은 Origin 을 못 속인다.
피드백(inkcoach.py) = 쓰는 쪽이 켜면(«c») 그 말을 같이 듣고 표시(«f»)를 양쪽에 보낸다 — 여기서는 갈래만 나눈다.
기억하는 것 = 마지막 «노트 열림(o)»·«보이는 곳(v)» 한 마디씩(나중에 붙은 화면에 바로 알림) — 쓰는 쪽이 끊기면 지운다.
"""
import base64
import hashlib
import json
import socket
import struct
import threading

PROTO = 'brain-ink'
ORIGIN = 'app://obsidian.md'
GUID = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
MAX = 8 << 20          # 한 마디 상한(획 수천 개 노트의 줄 이름 묶음이 수백 KB)
SILENT = 65            # 이만큼 아무 말이 없으면 끊긴 것(양쪽이 20초마다 살아 있음을 알림)

_lock = threading.Lock()
_peers = {'pen': [], 'screen': []}
_last = {}             # 'o' · 'v' → 마지막 한 마디(바이트)
coach = None           # 필기 피드백(inkcoach.Coach) — server.py 가 단다 · 없으면 중계만


class Refused(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


def role_of(headers, client_ip, key_ok):
    """이 물음이 들어올 수 있나 → 'pen' · 'screen' (아니면 Refused)"""
    if (headers.get('Upgrade') or '').lower() != 'websocket' or not headers.get('Sec-WebSocket-Key'):
        raise Refused(400, '웹소켓 아님')
    offered = [x.strip() for x in (headers.get('Sec-WebSocket-Protocol') or '').split(',')]
    if PROTO not in offered:
        raise Refused(400, '규약이 다름')
    key = next((x[2:] for x in offered if x.startswith('k.')), None)
    if key is not None:
        if not key_ok(key):
            raise Refused(401, '열쇠가 틀림')
        return 'pen'
    if client_ip in ('127.0.0.1', '::1') and not headers.get('X-Forwarded-For') and headers.get('Origin') == ORIGIN:
        return 'screen'
    raise Refused(401, '열쇠가 없음')


class Peer:
    def __init__(self, sock):
        self.sock, self.lock = sock, threading.Lock()

    def send(self, data, op=1):
        n = len(data)
        head = bytes([0x80 | op]) + (bytes([n]) if n < 126 else struct.pack('>BH', 126, n) if n < 65536 else struct.pack('>BQ', 127, n))
        try:
            with self.lock:
                self.sock.sendall(head + data)
        except OSError:
            self.close()            # 읽고 있던 스레드가 깨어 정리한다

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def messages(rfile, peer):
    """받은 글 마디(bytes)를 차례로 — 닫힘·깨짐·조용함이면 끝"""
    def need(n):
        b = rfile.read(n)
        if b is None or len(b) < n:
            raise EOFError
        return b
    part = b''
    while True:
        try:
            a, b = need(2)
            n = b & 127
            if n == 126:
                n = struct.unpack('>H', need(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', need(8))[0]
            if not b & 128 or n + len(part) > MAX:     # 브라우저가 보낸 것은 늘 가려져 있다
                return
            mask, data = need(4), need(n)
        except (EOFError, OSError, ValueError):
            return
        if n:
            m = (mask * (n // 4 + 1))[:n]
            data = (int.from_bytes(data, 'big') ^ int.from_bytes(m, 'big')).to_bytes(n, 'big')
        op = a & 15
        if op == 8:
            return
        if op == 9:
            peer.send(data, 10)
        elif op in (0, 1):
            part += data
            if a & 128:
                yield part
                part = b''


def _to(role):
    with _lock:
        return list(_peers[role])


def say(obj, roles=('pen', 'screen')):
    """여기서 난 한 마디(피드백 표시)를 붙어 있는 기기들에"""
    d = json.dumps(obj, ensure_ascii=False).encode()
    for r in roles:
        for p in _to(r):
            p.send(d)


def _count():
    n = json.dumps(['n', len(_to('screen')), int(bool(coach and coach.on))]).encode()      # 셋째 = 피드백이 듣는 중(보는 화면이 없어도 획을 보내게)
    for p in _to('pen'):
        p.send(n)


def run(h, role):
    """처리기 h(http.server)의 연결을 웹소켓으로 바꿔 끊길 때까지 중계 — 돌려줌 = 넘긴 마디 수"""
    sock = h.connection
    h.close_connection = True
    ok = base64.b64encode(hashlib.sha1(h.headers['Sec-WebSocket-Key'].strip().encode() + GUID).digest()).decode()
    h.wfile.write(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                   f'Sec-WebSocket-Accept: {ok}\r\nSec-WebSocket-Protocol: {PROTO}\r\n\r\n').encode())
    h.wfile.flush()
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)      # 작은 마디를 모으지 않고 바로
    sock.settimeout(SILENT)
    me, other, n = Peer(sock), 'screen' if role == 'pen' else 'pen', 0
    with _lock:
        _peers[role].append(me)
        hello = [_last[k] for k in ('o', 'v') if k in _last] if role == 'screen' else []
    for m in hello:
        me.send(m)
    _count()
    try:
        for m in messages(h.rfile, me):
            if m == b'["p"]':
                continue
            if role == 'pen' and m[:4] == b'["c"':
                if coach:
                    coach.switch(json.loads(m)[1] == 1)
                else:
                    me.send(json.dumps(['fs', 'err', 'PC 에 피드백이 없음'], ensure_ascii=False).encode())
                _count()
                continue
            if role == 'pen' and m[:4] in (b'["o"', b'["v"'):
                with _lock:
                    _last[m[2:3].decode()] = m
            if coach:
                if role == 'pen':
                    coach.feed(m)
                elif m[:7] == b'["have"':
                    coach.late()
            for p in _to(other):
                p.send(m)
            n += 1
    finally:
        with _lock:
            _peers[role].remove(me)
            gone = role == 'pen' and not _peers['pen']
            if gone:
                _last.clear()
        if gone:
            if coach:
                coach.switch(False)
            for p in _to('screen'):
                p.send(b'["x"]')
        _count()
        me.close()
    return n
