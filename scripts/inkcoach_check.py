"""inkcoach.py 시험.
  py -3 inkcoach_check.py                    대역 모델로 흐름(줄 묶기 · 쉬면 봄 · 고치면 걷힘 · 지우면 사라짐 · 옛 줄은 안 봄)
  py -3 inkcoach_check.py <노트.note> <쪽>   진짜 모델로 — 그 쪽 획을 쓴 차례대로 다시 흘려보냄(줄마다 PACE 초 · 사용량이 듦)"""
import json
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VAULT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path[:0] = [HERE, os.path.join(VAULT, '3_시스템')]
import inkcoach  # noqa: E402

B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'


def enc(pts):
    out, last = bytearray(), [0, 0, 0]
    for q in pts:
        for i, v in enumerate((round(q[0] * 10), round(q[1] * 10), round(q[2] * 255))):
            d, last[i] = v - last[i], v
            n = d * 2 if d >= 0 else -d * 2 - 1
            while n > 127:
                out.append(n & 127 | 128)
                n >>= 7
            out.append(n)
    s = ''
    for i in range(0, len(out), 3):
        c = out[i:i + 3]
        n = int.from_bytes(bytes(c) + b'\0' * (3 - len(c)), 'big')
        s += ''.join(B64[n >> k & 63] for k in (18, 12, 6, 0))[:len(c) + 1]
    return s


class Fake:
    """대역 — 부르는 글을 적고 정해 둔 답을 줌"""
    alive, turns, cost, used = True, 0, 0.0, time.time()

    def __init__(self, answers):
        self.answers, self.got = answers, []

    def ask(self, text, images, part):
        self.got.append(text)
        self.used = time.time()
        a = self.answers.pop(0) if self.answers else '-'
        for i in range(1, len(a) + 1):
            part(a[:i])
        return a

    def close(self):
        pass


def flow():
    bad, says, pens = 0, [], []

    def ok(c, name, more=''):
        nonlocal bad
        bad += not c
        print('✓' if c else '✗', name, '' if c else more)
    with tempfile.TemporaryDirectory() as d:
        note = os.path.join(d, 'a.note')
        st = lambda i, y, dx=0: json.dumps({'s': i, 'p': 'p1', 't': 'pen', 'c': 0, 'w': 1, 'z': enc([(50 + dx + j * 4, y + (j % 2) * 12, 0.5) for j in range(12)])})
        with open(note, 'w', encoding='utf-8') as f:
            f.write('\n'.join(['{"note":1,"id":"n","paper":"plain","size":[595,842],"bg":null}', '{"page":"p1"}', st('old1', 700), st('old2', 100)]) + '\n')
        fake = Fake(['L1|1|부호가 다름|괄호 확인', '-', '-'])
        c = inkcoach.Coach(VAULT, says.append, pens.append, lambda r: (r, note), print, lambda: fake)
        say = lambda *m: c.feed(json.dumps(list(m), ensure_ascii=False, separators=(',', ':')).encode())

        def wrote(ln):                                    # 펜이 쓴 줄 — 알리고, 파일에도 도착함
            with open(note, 'a', encoding='utf-8') as f:
                f.write(ln + '\n')
            say('l', ln)
        say('o', 'a.note')
        say('v', 'p1', 0, 500)
        c.switch(True)

        def until(f, s=6):
            t = time.time()
            while time.time() - t < s and not f():
                time.sleep(0.05)
            return f()
        marks = lambda: [x for x in says if x[0] == 'f']
        ok(until(lambda: marks()), '켤 때 보이는 줄을 봄', says)
        ok(fake.got == ['새 줄 L1'], '화면 밖 옛 줄은 안 봄', fake.got)
        ok(marks() and until(lambda: marks()[-1][2][0][4:6] == ['부호가 다름', '괄호 확인']), '짚은 말', marks())
        ok(marks()[0][2][0][4:6] == ['', ''] and marks()[0][2][0][6] == marks()[-1][2][0][6] == [[50.0, 100.0, 94.0, 112.0]], '글보다 점·틀린 부분이 먼저', marks()[:2])
        ok(pens and pens[0][0] == 'have' and set(pens[0][2]) == {'note', 'page:p1', 's:old1', 's:old2'}, '가진 줄 이름을 알림', pens)
        k = len(fake.got)
        for i, y in (('n1', 150), ('n2', 200)):
            say('d', 'p1')
            wrote(st(i, y))
            say('u')
        ok(until(lambda: len(fake.got) > k, 1.4) and fake.got[k] == '새 줄 L2 · 짚어 둔 줄 L1', '다음 줄로 가면 앞줄을 바로 봄', fake.got)
        ok(until(lambda: len(fake.got) > k + 1) and fake.got[k + 1].startswith('새 줄 L3'), '쉬면 마지막 줄도 봄', fake.got)
        k = len(fake.got)
        wrote(st('fix', 100, 60))
        ok(until(lambda: len(fake.got) > k and marks()[-1][2] == [] and marks()[-1][3]), '고치면 표시가 걷히고 고친 줄을 알림', marks()[-1])
        n = len(marks())
        wrote(json.dumps({'o': 'u1', 'del': ['fix']}))
        ok(until(lambda: len(marks()) > n and marks()[-1][2]) and marks()[-1][2][0][4] == '부호가 다름' and len(fake.got) == k + 1, '되돌리면 안 묻고 표시가 돌아옴', (marks()[-1], fake.got[k:]))
        wrote(st('fix2', 100, 60))
        ok(until(lambda: marks()[-1][2] == []), '다시 고치면 걷힘', marks()[-1])
        fake.answers = ['L2|2|틀림|힌트']
        wrote(st('n1b', 150, 60))
        ok(until(lambda: marks()[-1][2] and marks()[-1][2][0][4] == '틀림') and marks()[-1][2][0][6] == [[110.0, 150.0, 154.0, 162.0]], '덧쓴 줄은 다시 봄 · 둘째 덩이만', marks()[-1])
        n = len(marks())
        wrote(json.dumps({'o': 'm1', 'mv': ['n1', 'n1b'], 'dx': 5, 'dy': 9}))
        ok(until(lambda: len(marks()) > n) and marks()[-1][2][0][6] == [[115.0, 159.0, 159.0, 171.0]], '줄을 옮기면 표시도 따라감', marks()[-1])
        k = len(fake.got)
        wrote(json.dumps({'o': 'x2', 'del': ['n1', 'n1b']}))
        ok(until(lambda: marks()[-1][2] == []) and len(fake.got) == k, '줄을 지우면 묻지 않고 걷음', fake.got[k:])
        time.sleep(2)
        ok(len(fake.got) == k, '안 쓰면 안 물음', fake.got[k:])
        c.switch(False)
        ok(until(lambda: says[-1] == ['fs', 'off', '']), '끄면 멈춤', says[-1])
        fake.answers = ['L2|1|틀림|힌트']
        c.switch(True)
        say('l', st('n4', 150))
        ok(until(lambda: marks()[-1][2] and marks()[-1][2][0][4] == '틀림') and c.asks == 1, '다시 켜면 이어 봄', (marks()[-1], c.asks))
        k, n = len(fake.got), len(marks())
        c.switch(False)
        say('o', 'a.note')
        say('v', 'p1', 0, 500)
        p = len(pens)
        c.switch(True)
        until(lambda: len(pens) > p)
        time.sleep(.6)                                # 느린 망 — 빠진 줄이 늦게 옴
        say('l', st('n4', 150))
        ok(until(lambda: len(marks()) > n and marks()[-1][2] and says[-1] != ['fs', 'off', '']), '끊겼다 붙으면 표시를 다시 알림', says[-3:])
        time.sleep(2)
        n = len(marks())
        c.late()
        ok(until(lambda: len(marks()) > n) and marks()[-1][2], '늦게 붙은 화면에 표시를 다시 알림', marks()[-1])
        ok(fake.got[k:] == [], '이미 본 줄은 다시 안 물음', fake.got[k:])
        c.switch(False)
        time.sleep(.5)
    print('실패', bad)
    return bad


def replay(note, page, pace):
    """진짜 모델 — 줄 하나를 pace 초에 쓰는 셈으로 흘려보내고 줄마다 «다 쓴 때 → 표시» 시간을 잼"""
    import inkrender as ink
    p = inkcoach.Paper(ink, note)
    pid = list(p.info)[page - 1]
    _, _, ss = p.strokes(pid)
    ls = inkcoach.lines_of(ink, ss)
    raw = {json.loads(r)['s']: r for r in p.rows[pid] if '"s"' in r[:6]}
    t0, says, end = time.time(), [], {}
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, 'a.note')
        with open(note, encoding='utf-8') as a, open(f, 'w', encoding='utf-8') as b:
            b.writelines(r for r in a if '"s"' not in r[:6])
        c = inkcoach.Coach(VAULT, lambda o: says.append((time.time(), o)), lambda o: None, lambda r: (r, f), print)
        say = lambda *m: c.feed(json.dumps(list(m), ensure_ascii=False, separators=(',', ':')).encode())
        say('o', 'a.note')
        say('v', pid, 0, 842)
        c.switch(True)
        time.sleep(1.5)
        for ln in ls:
            ids = [s['id'] for s in ss if s['id'] in ln['ids']]
            for i in ids:
                say('d', pid)
                time.sleep(pace / len(ids))
                say('l', raw[i])
                say('u')
            end[ln['n']] = time.time()
        while time.time() - says[-1][0] < 6:
            time.sleep(0.2)
        c.switch(False)
        time.sleep(0.5)
    seen = {}
    for t, o in says:
        if o[0] == 'f':
            for m in o[2]:
                n = min(ls, key=lambda x: abs(x['y0'] - m[2]))['n']
                if (n, m[4]) not in seen:
                    seen[n, m[4]] = 1
                    print(f'L{n} 다 쓴 뒤 {t - end.get(n, t):.1f}초 | {m[4] or "(점)"} | {m[5]} | {m[6]}')
    print(f'모두 {time.time() - t0:.0f}초 · 줄 {len(ls)} · 물음 {c.asks} · 끝에 남은 표시 {[min(ls, key=lambda x: abs(x["y0"] - m[2]))["n"] for m in [o for _, o in says if o[0] == "f"][-1][2]]}')


if __name__ == '__main__':
    sys.exit(replay(sys.argv[1], int(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 3) if len(sys.argv) > 2 else flow())
