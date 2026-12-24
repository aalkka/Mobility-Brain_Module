"""inklive.py 시험 — 진짜 http.server 위에서 웹소켓 두 개(쓰는 쪽·보는 쪽)를 붙여 넘김·들머리 막기·끊김을 본다.  py -3 inklive_check.py"""
import base64
import http.server
import json
import os
import socket
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inklive  # noqa: E402


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def do_GET(self):
        try:
            role = inklive.role_of(self.headers, self.client_address[0], lambda k: k == 'good')
        except inklive.Refused as e:
            self.close_connection = True
            return self.send_error(e.code)
        inklive.run(self, role)


class C:
    """가린 마디를 보내는 가장 작은 웹소켓 손님"""
    def __init__(self, port, proto, **head):
        self.s = socket.create_connection(('127.0.0.1', port), timeout=5)
        self.f = self.s.makefile('rb')
        lines = ['GET /v1/ink/live HTTP/1.1', 'Host: x', 'Upgrade: websocket', 'Connection: Upgrade', 'Sec-WebSocket-Version: 13',
                 'Sec-WebSocket-Key: ' + base64.b64encode(os.urandom(16)).decode(), 'Sec-WebSocket-Protocol: ' + proto]
        lines += [f"{k.replace('_', '-')}: {v}" for k, v in head.items()]
        self.s.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode())
        self.code = int(self.f.readline().split()[1])
        while self.f.readline() not in (b'\r\n', b''):
            pass

    def send(self, obj):
        d, k = json.dumps(obj, ensure_ascii=False).encode(), os.urandom(4)
        n = len(d)
        head = b'\x81' + (bytes([128 | n]) if n < 126 else struct.pack('>BH', 254, n) if n < 65536 else struct.pack('>BQ', 255, n))
        self.s.sendall(head + k + bytes(c ^ k[i % 4] for i, c in enumerate(d)))

    def get(self):
        n = self.f.read(2)[1]
        n = struct.unpack('>H', self.f.read(2))[0] if n == 126 else struct.unpack('>Q', self.f.read(8))[0] if n == 127 else n
        return json.loads(self.f.read(n))


def main():
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
    srv.daemon_threads = True
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    app, bad = {'Origin': inklive.ORIGIN}, 0

    def ok(c, name):
        nonlocal bad
        bad += not c
        print('✓' if c else '✗', name)
    ok(C(port, 'brain-ink, k.bad').code == 401, '틀린 열쇠 = 401')
    ok(C(port, 'brain-ink').code == 401, '열쇠 없는 웹 쪽 = 401')
    ok(C(port, 'brain-ink', Origin='https://example.com').code == 401, '다른 웹 쪽의 Origin = 401')
    ok(C(port, 'brain-ink', X_Forwarded_For='100.64.0.9', **app).code == 401, '다른 기기가 화면인 척 = 401')
    pen = C(port, 'brain-ink, k.good')
    ok(pen.code == 101 and pen.get() == ['n', 0, 0], '쓰는 쪽 붙음 · 보는 쪽 0')
    pen.send(['o', '필기/가.note'])
    pen.send(['v', 'p1', 0, 500])
    time.sleep(0.1)
    pc = C(port, 'brain-ink', **app)
    ok(pc.get() == ['o', '필기/가.note'] and pc.get() == ['v', 'p1', 0, 500], '늦게 붙은 화면에 열린 노트·보이는 곳')
    ok(pen.get() == ['n', 1, 0], '쓰는 쪽이 보는 쪽 수를 앎')
    big = ['have', 'x', [f'k{i}' for i in range(20000)]]
    pc.send(big)
    ok(pen.get() == big, '큰 마디(약 200KB) 되돌려 보내기')
    lag = []
    for i in range(300):
        t = time.perf_counter()
        pen.send(['m', i, 1.5, 0.5])
        assert pc.get()[1] == i
        lag.append((time.perf_counter() - t) * 1000)
    lag.sort()
    ok(lag[150] < 5, f'넘김 가운데 {lag[150]:.2f}ms · 95% {lag[285]:.2f}ms · 최대 {lag[-1]:.2f}ms')
    pen.s.shutdown(socket.SHUT_RDWR)
    ok(pc.get() == ['x'], '쓰는 쪽이 끊기면 화면에 알림')
    pc2 = C(port, 'brain-ink', **app)
    again = C(port, 'brain-ink, k.good')
    ok(again.get() == ['n', 2, 0], '다시 붙음 · 옛 노트는 안 알림')
    del pc2
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
