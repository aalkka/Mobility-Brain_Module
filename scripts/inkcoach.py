"""필기 실시간 피드백 — 쓰는 동안 방금 다 쓴 줄만 모델에 보여 틀린 줄을 짚는다(켠 동안만 · 켜기 = 쓰는 기기의 단추).

재료 = 실시간 중계(inklive.py)로 오는 기록 줄. 파일 동기화를 안 기다린다. 볼트 파일은 읽기만 하고 아무것도 안 쓴다.
흐름: 노트 열림(o) → 볼트 파일 + 아직 안 온 줄(have) → 새 획이 줄(L)을 이룸 → 펜이 다음 줄로 갔거나 PAUSE 초 쉬면
      «새 줄 검정 + 앞 줄 회색» 그림 한 장 → 켜 둔 모델(도구 없음) → `L번호|덩이|무엇|힌트` → 쪽 좌표로 바꿔 모든 화면에 알림.
      덩이 = 줄을 가로 틈으로 나눈 조각(그림에 파란 번호) — 줄 안의 틀린 부분. 번호까지 나오면 점부터 알리고 글은 다 온 뒤에.
      짚은 줄을 고치면 그 줄만 다시 본다 — 괜찮으면 표시가 걷힌다. 정답은 안 준다(자세한 까닭·전체 채점은 곁창).
알림(배열 한 마디 · 중계로 나감 · 모르는 판은 무시):
  ["f", 쪽 id, [[표시 id, 줄 x0, y0, y1, 무엇, 힌트, [[x0, y0, x1, y1], …]], …], [[줄 x0, y0, y1], …]]
                                        그 쪽의 표시 전부(끝 칸 = 틀린 부분 네모 · 무엇이 빈 글 = 아직 쓰는 중) · 방금 고쳐진 줄들
  ["fs", "on"|"off"|"look"|"err", 글]                               켜짐 · 꺼짐 · 보는 중 · 멈춤(까닭)
쓰는 기기 → 여기: ["c", 1|0] 켬·끔(중계하지 않음).
사용량 = 켠 동안 새로 쓴 줄마다 한 번(구독 claude -p · 안 쓰면 0). 그림·글은 기록에 안 남긴다(--no-session-persistence).
"""
import base64
import functools
import io
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time

MODEL, EFFORT = 'sonnet', 'low'     # 잰 것(12-24 · 견본 18줄): 틀린 줄 5/5 · 헛짚음 0 · 맞는 줄 1~2초 · 틀린 줄 4~6초
PAUSE = 1.5            # 펜이 이만큼 쉬면 마지막 줄도 다 쓴 것으로 봄(초)
STUCK = 5              # 손 뗌 소식을 잃었어도 이만큼 조용하면 쉰 것으로 봄
LOOK_EVERY = 0.4       # 쓰는 중에 줄을 다시 묶어 보는 간격
GAP = 0.2              # 이만큼(가운데 줄 높이의 배) 떨어지면 다른 덩이
CTX = 5                # 앞 맥락으로 보일 줄 수
MOST = 8               # 한 번에 볼 새 줄 수
TURNS = 40             # 이만큼 물으면 새로 띄움(그림이 쌓여 비싸짐 — 그림마다 맥락이 있어 잃는 것 없음)
FILL = 1.5             # 노트를 연 뒤 아직 파일에 안 온 줄을 이만큼 기다림(그 전에 보면 없는 줄을 지운 줄로 앎)
KEEP = 8               # 본 줄·표시를 기억할 노트 수
IDLE = 300             # 이만큼 안 쓰면 모델 프로세스를 닫음(다시 쓰면 띄움)
WAIT = 60              # 한 번 답을 기다리는 끝
WIDTH = 1240
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
CORE = """너는 사용자가 태블릿에 손으로 쓰는 것을 옆에서 보는 조교다. 그림이 올 때마다 검정 줄(방금 쓴 줄)만 살핀다. 회색 줄은 앞 맥락, 옅은 인쇄 글은 바탕 문서다. 왼쪽 L번호 = 줄. 파란 밑줄과 번호 = 그 줄의 낱덩이.
할 일: 검정 줄에서 답·결론을 틀리게 만드는 잘못(계산·부호·식 옮김·개념·논리·조건 빠짐)을 짚는다. 풀이가 아닌 필기면 사실이나 식이 분명히 틀린 것만 짚는다.
짚지 않는 것: 표기 습관·글씨·군더더기 · 아직 덜 쓴 것(뒤에 이어 쓸 것) · 손글씨가 애매한 것 · «짚어 둔 줄»의 잘못이 그대로 옮겨 온 것. 확실한 것만 짚는다.
출력: 짚을 것마다 한 줄 `L번호|덩이|무엇이 틀렸나(25자 안)|고칠 방향 힌트(35자 안)`. 덩이 = 고쳐야 할 글자가 든 낱덩이의 파란 번호만, 되도록 좁게(예: `4` · `4-6` · 떨어져 있으면 `2,7-8`). 무엇·힌트에 정답과 L번호·덩이 번호를 쓰지 않는다(사용자 화면에는 번호가 없다). 한 줄에 잘못이 여럿이면 가장 큰 것 하나만. 짚을 것이 없으면 `-` 한 글자. 그 밖의 말은 쓰지 않는다.
글에 «문항 목록»이 있고 문제 원문을 봐야만 판단할 수 있으면 `?|문항` 한 줄만 쓴다(그 문항 그림을 받는다)."""


def key_of(r):
    """기록 줄의 이름 — 필기 플러그인 format.ts keyOf 와 같은 규칙"""
    if not isinstance(r, dict):
        return None
    if r.get('note') == 1:
        return 'note'
    return next((f'{k}:{r[k]}' for k in ('page', 's', 'o') if isinstance(r.get(k), str)), None)


class Paper:
    """노트 한 권의 기록 줄 — 쪽마다 나눠 들고 있다가 그 쪽만 풀어 그림(풀이는 inkrender 한 벌)"""

    def __init__(self, ink, path):
        self.ink = ink
        self.head = {'note': 1, 'size': [595, 842]}           # 파일이 아직 안 온 새 노트
        self.frame, self.rows, self.at, self.keys, self.info = [], {}, {}, set(), {}
        if os.path.isfile(path):
            with open(path, encoding='utf-8') as f:
                for ln in f:
                    self.add(ln.rstrip('\r\n'))

    def add(self, ln):
        """→ 바뀐 쪽 id 들"""
        try:
            r = json.loads(ln)
        except ValueError:
            return set()
        k = key_of(r)
        if not k or k in self.keys:
            return set()
        self.keys.add(k)
        if k == 'note':
            self.head = r
        elif isinstance(r.get('page'), str):
            self.info[r['page']] = r
            self.frame.append(ln)
        elif isinstance(r.get('s'), str):
            self.at[r['s']] = r.get('p')
            self.rows.setdefault(r.get('p'), []).append(ln)
            return {r.get('p')}
        else:
            ids = next((r[n] for n in ('del', 'mv', 'rc') if isinstance(r.get(n), list)), None)
            if ids is None:
                self.frame.append(ln)
                return set()
            ps = {self.at[i] for i in ids if i in self.at}
            for p in ps:
                self.rows.setdefault(p, []).append(ln)
            return ps
        return set()

    def strokes(self, pid):
        """그 쪽 (너비, 높이, 산 획들)"""
        rows = self.rows.get(pid)
        if not rows:
            return 0, 0, []
        with tempfile.TemporaryDirectory(prefix='inkcoach-') as d:
            p = os.path.join(d, 'p.note')
            with open(p, 'w', encoding='utf-8') as f:
                f.write('\n'.join([json.dumps(self.head, ensure_ascii=False), *self.frame, *rows]) + '\n')
            pages, _ = self.ink.load_note(p, history=True)
        return next(((w, h, [s for s in ss if not s['dead']]) for w, h, ss in pages if ss), (0, 0, []))

    def back(self, pid):
        """바탕 PDF → (볼트 상대 경로, 쪽 0부터) | None"""
        p, bg = self.info.get(pid) or {}, self.head.get('bg')
        if isinstance(p.get('ib'), int) and isinstance(p.get('ibf'), str):
            return p['ibf'], p['ib']
        return (bg['path'], p['bg']) if isinstance(p.get('bg'), int) and isinstance(bg, dict) and bg.get('path') else None

    def ref(self):
        """짝지은 문제지(마지막에 정한 것) — format.ts applyRef 와 같은 자리"""
        for ln in reversed(self.frame):
            r = json.loads(ln)
            if isinstance(r.get('ref'), str):
                return r['ref']
        return self.head.get('ref')


def lines_of(ink, ss):
    """획 → 줄 [{n, x0, y0, y1, ids, parts}](위에서 아래로) · parts = 낱덩이 [x0, y0, x1, y1](왼쪽에서 오른쪽)"""
    ls = ink._lines(ss)
    for ln in ls:
        ln['ids'] = set()
    for s in ss:
        a, b = min(q[1] for q in s['pts']), max(q[1] for q in s['pts'])
        max(ls, key=lambda ln: min(b, ln['y1']) - max(a, ln['y0']))['ids'].add(s['id'])
    hs = sorted(ln['y1'] - ln['y0'] for ln in ls)
    gap, box = GAP * hs[len(hs) // 2] if hs else 0, {}
    for s in ss:
        xs, ys = [q[0] for q in s['pts']], [q[1] for q in s['pts']]
        box[s['id']] = [min(xs), min(ys), max(xs), max(ys)]
    for ln in ls:
        ln['parts'] = g = []
        for b in sorted(box[i] for i in ln['ids']):
            if g and b[0] - g[-1][2] < gap:
                g[-1] = join(g[-1], b)
            else:
                g.append(b)
        ln['x0'], ln['ids'] = g[0][0] if g else 0, frozenset(ln['ids'])
    return ls


def join(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def boxes_of(ln, text):
    """«2,4-6» → 그 덩이들의 네모(이어진 것은 하나로) · 못 읽으면 줄 전체"""
    out, ps = [], ln['parts']
    for a, b in re.findall(r'(\d+)(?:\s*[-–~]\s*(\d+))?', text):
        hit = ps[int(a) - 1:int(b or a)] if int(a) else []
        if hit:
            out.append(functools.reduce(join, hit))
    return out or ([functools.reduce(join, ps)] if ps else [])


ROW = re.compile(r'^\s*L(\d+)\s*\|\s*([\d,\s~–-]*)\|([^|\n]*)(?:\|([^\n]*))?', re.M)


def rows_of(ans):
    """답 → {줄 번호: (덩이 글, 무엇, 힌트)} — 줄마다 처음 것 하나"""
    out = {}
    for n, p, what, hint in ROW.findall(ans):
        out.setdefault(int(n), (p, what.strip(), hint.strip()))
    return out


def pdf_strip(path, page, y0, y1, w, k):
    """PDF 한 쪽의 세로 토막(쪽 좌표 y0~y1) → 폭 w × 배율 k 그림 | None"""
    try:
        import pypdfium2
        d = pypdfium2.PdfDocument(path)
        try:
            im = d[page].render(scale=w * k / d[page].get_size()[0]).to_pil().convert('RGB')
        finally:
            d.close()
        return im.crop((0, int(y0 * k), im.width, int(y1 * k)))
    except Exception:  # noqa: BLE001 — 바탕을 못 그리면 획만으로 본다
        return None


def png64(img):
    b = io.BytesIO()
    img.save(b, 'PNG')
    return base64.b64encode(b.getvalue()).decode()


def picture(ink, w, ss, ls, new, back=None):
    """새 줄(검정)과 앞 CTX 줄(회색) 그림 · back = 바탕 PDF(실제 경로, 쪽)"""
    from PIL import Image, ImageDraw, ImageFont
    i, j = ls.index(new[0]), ls.index(new[-1])
    show = ls[max(0, i - CTX):j + 1]
    y0, y1 = max(0, show[0]['y0'] - 8), show[-1]['y1'] + 14
    if back:
        y0 = max(0, min(y0, new[0]['y0'] - w * 0.45))       # 바탕 문서의 문제 글이 함께 보이게 더 위까지
        show = [ln for ln in ls[:j + 1] if ln['y1'] >= y0]
    k = WIDTH / w
    img = Image.new('RGB', (WIDTH, max(1, int((y1 - y0) * k))), 'white')
    b = back and pdf_strip(back[0], back[1], y0, y1, w, k)
    if b:
        img.paste(Image.blend(Image.new('RGB', b.size, 'white'), b, 0.55), (0, 0))
    dr = ImageDraw.Draw(img, 'RGBA')
    black, seen = set().union(*(ln['ids'] for ln in new)), set().union(*(ln['ids'] for ln in show))
    for s in ss:
        if s['id'] in seen:
            c = 20 if s['id'] in black else 160
            ink._stroke(dr, s, k, y0, (c, c, c, 90 if s['hl'] else 255))
    font, blue = ImageFont.truetype('C:/Windows/Fonts/malgun.ttf', 17), (40, 90, 230, 255)
    for ln in new:
        for m, p in enumerate(ln['parts'], 1):
            y = (p[3] - y0) * k + 2
            dr.line([(p[0] * k, y), (p[2] * k, y)], fill=blue, width=2)
            dr.text(((p[0] + p[2]) / 2 * k - font.getlength(str(m)) / 2, y), str(m), fill=blue, font=font)
    return ink._gutter(img, [(ln['n'], (ln['y0'] - y0) * k, (ln['y1'] - y0) * k) for ln in show])


class Model:
    """켜 둔 claude 하나 — 물음마다 새로 띄우면 몇 초를 잃는다"""

    def __init__(self, cb, core=CORE):
        self.cb, self.turns, self.cost, self.used = cb, 0, 0.0, time.time()
        env = {k: v for k, v in os.environ.items() if k not in cb.PAID_ENV and k != 'ANTHROPIC_BASE_URL'}
        env['CLAUDE_CODE_DISABLE_AUTO_MEMORY'] = '1'
        self.dir = tempfile.TemporaryDirectory(prefix='inkcoach-', ignore_cleanup_errors=True)      # 볼트 밖 — 볼트 지침·훅을 안 읽음
        self.p = subprocess.Popen([cb.newest(), '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose', '--include-partial-messages',
                                   '--model', MODEL, '--effort', EFFORT, '--strict-mcp-config', '--setting-sources', '', '--disable-slash-commands', '--tools', '',
                                   '--no-session-persistence', '--system-prompt', core],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=self.dir.name, env=env, creationflags=NOWIN)

    @property
    def alive(self):
        return self.p.poll() is None

    def ask(self, text, images, part=lambda s: None):
        """→ 답 글(part = 지금까지 온 글을 그때그때). 실패 = RuntimeError(갈래 또는 까닭)"""
        content = [{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': png64(i)}} for i in images] + [{'type': 'text', 'text': text}]
        late = threading.Timer(WAIT, self.p.kill)
        late.start()
        err, got = None, ''
        try:
            self.p.stdin.write((json.dumps({'type': 'user', 'message': {'role': 'user', 'content': content}}) + '\n').encode())
            self.p.stdin.flush()
            for raw in self.p.stdout:
                try:
                    m = json.loads(raw)
                except ValueError:
                    continue
                d = (m.get('event') or {}).get('delta') or {}
                if d.get('type') == 'text_delta':
                    got += d.get('text') or ''
                    part(got)
                if m.get('type') == 'assistant':
                    err = m.get('error') or err
                if m.get('type') == 'result':
                    self.turns, self.used, self.cost = self.turns + 1, time.time(), m.get('total_cost_usd') or self.cost
                    if m.get('is_error') or err:
                        raise RuntimeError(self.cb.classify(err, str(m.get('result') or ''), m.get('api_error_status')) or '답을 못 받음')
                    return str(m.get('result') or '')
        except (OSError, ValueError):
            pass
        finally:
            late.cancel()
        raise RuntimeError('답을 못 받음')

    def close(self):
        try:
            self.p.kill()
            self.p.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.dir.cleanup()


class Coach:
    """say(obj) = 모든 화면에 한 마디 · pen(obj) = 쓰는 기기에만 · clean(글) → (볼트 상대, 실제 경로) · model = 시험용 대역"""

    def __init__(self, vault, say, pen, clean, log=lambda s: None, model=None):
        self.vault, self.say, self.pen, self.clean, self.log, self.make = vault, say, pen, clean, log, model
        self.on, self.q, self.open = False, queue.Queue(), {}
        self.one = threading.Lock()                   # 끊겼다 바로 다시 붙으면 앞 스레드가 물음을 마칠 때까지 기다림
        self.fill = 0
        self.kept = {}                                # 노트마다 (본 줄 → 표시 또는 None, 지금 표시) — 화면이 꺼졌다 켜져도 같은 줄을 다시 안 봄
        self.llm, self.paper, self.asks, self.spent, self.seq = None, None, 0, 0.0, 0

    # ── 중계 스레드가 부름(바로 돌아감) ──
    def switch(self, on):
        if on and not self.on:
            self.on, self.q = True, queue.Queue()
            threading.Thread(target=self.turn, args=(self.q,), daemon=True).start()
        elif not on and self.on:
            self.on = False
            self.q.put(None)

    def feed(self, raw):
        """쓰는 기기가 보낸 한 마디(글 그대로)"""
        t = raw[2:4]
        if t == b'o"':
            self.open = {'o': raw}
        elif t == b'v"':
            self.open = {**self.open, 'v': raw}
        if self.on and t not in (b'h"', b'r"', b'p"'):
            self.q.put((time.time(), raw))

    def late(self):
        """화면이 새로 붙어 노트를 다 열었음 — 지금 표시를 다시 알림"""
        if self.on:
            self.q.put((0, b'["again"]'))

    # ── 아래는 제 스레드 하나 ──
    def turn(self, q):
        with self.one:
            self.run(q)

    def run(self, q):
        try:
            if os.path.join(self.vault, '3_시스템') not in sys.path:
                sys.path.insert(0, os.path.join(self.vault, '3_시스템'))
            import claude_bin
            import inkrender
            self.cb, self.ink = claude_bin, inkrender
            if not self.make:
                st = claude_bin.check()
                if not st['ok']:
                    raise RuntimeError(st['why'])
            self.paper, self.asks, self.spent = None, 0, 0.0
            self.say(['fs', 'on', ''])
            for k in ('o', 'v'):
                if k in self.open:
                    self.take(self.open[k])
            self.loop(q)
            if self.q is q:
                self.say(['fs', 'off', ''])
        except Exception as e:  # noqa: BLE001 — 피드백이 서버·필기를 멈추지 않는다
            why = str(e) if isinstance(e, RuntimeError) else type(e).__name__
            self.log(f'필기 피드백 멈춤 {why}')
            self.say(['fs', 'err', why])
        finally:
            if self.q is q:
                self.on = False
            self.bye()
            self.log(f'필기 피드백 끝 · 물음 {self.asks} · 달러 상당 {self.spent:.3f}')

    def bye(self):
        m, self.llm = self.llm, None
        if m:
            self.spent += m.cost
            m.close()

    def loop(self, q):
        self.pen_t, self.down, check = 0.0, False, 0.0
        while True:
            try:
                x = q.get(timeout=0.2)
                while True:
                    if x is None:
                        return
                    self.pen_t = x[0] or self.pen_t
                    self.take(x[1])
                    x = q.get_nowait()
            except queue.Empty:
                pass
            now = time.time()
            if self.llm and now - self.llm.used > IDLE:
                self.bye()
            if not self.paper or not self.dirty or now < self.fill:
                continue
            quiet = now - self.pen_t
            rest = quiet >= (STUCK if self.down else PAUSE)
            if rest or now - check >= LOOK_EVERY:
                check = now
                self.look(rest)

    def take(self, raw):
        try:
            m = json.loads(raw)
        except ValueError:
            return
        t = m[0]
        if t == 'o':
            rel, path = self.clean(m[1])
            self.paper = Paper(self.ink, path) if rel.lower().endswith('.note') else None
            self.dirty, self.last, self.base, self.items = set(), None, None, None
            self.done, self.marks = self.kept[rel] = self.kept.pop(rel, ({}, {}))
            while len(self.kept) > KEEP:
                self.kept.pop(next(iter(self.kept)))
            if self.paper:
                self.fill = time.time() + FILL
                self.pen(['have', m[1], sorted(self.paper.keys)])
                self.again()
        elif not self.paper:
            return
        elif t == 'again':
            self.again()
        elif t == 'v':
            if self.base is None:                     # 켤 때 보이는 곳 — 거기 있는 줄부터 봄 · 나머지 옛 줄은 안 봄
                _, _, ss = self.paper.strokes(m[1])
                self.base = set(self.paper.at) - {s['id'] for s in ss if m[2] <= sum(q[1] for q in s['pts']) / len(s['pts']) <= m[3]}
                self.dirty.add(m[1])
        elif t in ('d', 'e', 's'):
            self.down = True
        elif t == 'u':
            self.down = False
        elif t == 'l':
            self.fill = 0
            for ln in m[1:]:
                n = len(self.paper.at)
                self.dirty |= self.paper.add(ln)
                if len(self.paper.at) > n:
                    self.last = next(reversed(self.paper.at))

    def look(self, rest):
        """새 줄을 찾아 봄 — rest = 펜이 쉼(마지막 줄도) · 아니면 지금 쓰는 줄은 남김"""
        for pid in list(self.dirty):
            w, _, ss = self.paper.strokes(pid)
            ls = lines_of(self.ink, ss) if ss else []
            done, base = self.done.setdefault(pid, {}), self.base or set()
            self.settle(pid, ls)
            size = {s['id']: sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(s['pts'], s['pts'][1:])) for s in ss}
            new = [ln for ln in ls if ln['ids'] not in done and ln['ids'] - base and sum(size[i] for i in ln['ids']) > 12]
            if not rest:
                new = [ln for ln in new if self.last not in ln['ids']]
            if not new:
                if rest:
                    self.dirty.discard(pid)
                continue
            first = ls.index(new[0])
            new = [ln for ln in new if ls.index(ln) < first + MOST]   # 멀리 떨어진 줄은 다음 번에
            self.judge(pid, w, ss, ls, new)
            return

    def settle(self, pid, ls):
        """지금 줄들에 맞춰 표시를 다시 셈 — 본 줄은 그 판정(되돌리면 표시도 돌아옴) · 고치는 중인 줄은 옛 표시 그대로 · 지운 줄은 걷음"""
        done, old, now, ok = self.done[pid], self.marks.get(pid, []), [], []
        for ln in ls:
            had = [x for x in old if x['ids'] & ln['ids']]
            if ln['ids'] not in done:
                now += [x for x in had if x not in now]
            elif done[ln['ids']]:
                x = done[ln['ids']]
                dx, dy = ln['x0'] - x['x0'], ln['y0'] - x['y0']
                if abs(dx) + abs(dy) > 0.5:           # 올가미로 옮긴 줄
                    x = done[ln['ids']] = {**x, 'x0': ln['x0'], 'y0': ln['y0'], 'y1': ln['y1'], 'box': [[b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy] for b in x['box']]}
                now.append(x)
            elif had:
                ok.append([round(ln[k], 1) for k in ('x0', 'y0', 'y1')])
        if now != old:
            self.marks[pid] = now
            self.tell(pid, ok)

    def judge(self, pid, w, ss, ls, new):
        self.say(['fs', 'look', ''])
        back = self.paper.back(pid)
        if back:
            try:
                back = (self.clean(back[0])[1], back[1])
            except Exception:  # noqa: BLE001 — 바탕 파일이 없으면 획만으로
                back = None
        by, done = {ln['n']: ln for ln in new}, self.done[pid]

        def put(ans, last=False):
            seen = {n: r for n, r in rows_of(ans).items() if n in by}
            for n, ln in by.items():
                r, x = seen.get(n), done.get(ln['ids'])
                if r and (last or not x):             # 덩이까지 왔으면 점부터 · 글은 다 온 뒤
                    had = x or next((m for m in self.marks.get(pid, []) if m['ids'] & ln['ids']), None)
                    if not had:
                        self.seq += 1
                    done[ln['ids']] = {'id': had['id'] if had else f'f{self.seq}', 'ids': ln['ids'], 'x0': ln['x0'], 'y0': ln['y0'], 'y1': ln['y1'],
                                       'say': r[1:] if last else ('', ''), 'box': boxes_of(ln, r[0])}
                elif last and not r:
                    done[ln['ids']] = None
            if last or seen:
                self.settle(pid, ls)
        img = picture(self.ink, w, ss, ls, new, back)
        ms = self.marks.get(pid, [])
        old = [ln for ln in ls if ln not in new and any(ln['ids'] & x['ids'] for x in ms)]
        name = lambda x: ', '.join(f"L{ln['n']}" for ln in x)
        text = f'새 줄 {name(new)}' + (f' · 짚어 둔 줄 {name(old)}' if old else '')
        items = self.book()
        ans = self.ask(text + (f"\n문항 목록: {' '.join(items)}" if items else ''), [img], put)
        if items and ans.strip().startswith('?|'):
            q = ans.strip().splitlines()[0][2:].strip()
            sheet = self.sheet(q)
            ans = self.ask(f'문항 {q} 원문이다. 이제 {text} 를 판단한다(`?` 는 다시 쓰지 않는다).' if sheet else f'그 문항 그림은 없다. 아는 것만으로 {text} 를 판단한다.', [sheet] if sheet else [], put)
        put(ans, True)
        self.say(['fs', 'on', ''])

    def again(self):
        for pid in self.marks:
            self.tell(pid)

    def tell(self, pid, ok=()):
        ms = sorted(self.marks.get(pid, []), key=lambda x: x['y0'])
        r = lambda v: round(v, 1)
        self.say(['f', pid, [[x['id'], r(x['x0']), r(x['y0']), r(x['y1']), *x['say'], [[*map(r, b)] for b in x['box']]] for x in ms], list(ok)])

    def ask(self, text, images, part):
        for again in (False, True):
            if self.llm and (not self.llm.alive or self.llm.turns >= TURNS):
                self.bye()
            if not self.llm:
                self.llm = self.make() if self.make else Model(self.cb)
            self.asks += 1
            try:
                return self.llm.ask(text, images, part)
            except RuntimeError as e:
                self.bye()
                if again or str(e) in (self.cb.LIMIT, self.cb.LAPSED, self.cb.LOGIN):      # 한도·로그인은 다시 물어도 같음
                    raise

    # ── 짝지은 문제지(있을 때만) ──
    def book(self):
        """문항 표 {이름: 자리} — 짝 문제 PDF 것(만들어 둔 것만 · 없으면 뒤에서 만들기를 시작시킴)"""
        if self.items is None:
            self.items = {}
            try:
                ref = self.paper.ref()
                if isinstance(ref, str) and ref.lower().endswith('.pdf'):
                    path = self.clean(ref)[1]
                    r = subprocess.run([sys.executable, os.path.join(self.vault, '3_시스템', 'ink', 'docitems.py'), path, '--no-wait'], capture_output=True, timeout=20,
                                       cwd=self.vault, creationflags=NOWIN)
                    j = json.loads(r.stdout.decode('utf-8', 'replace').strip().splitlines()[-1])
                    if j.get('pending'):
                        self.items = None                 # 만드는 중 — 다음 물음에서 다시
                    else:
                        self.items = {x['id']: {**x, 'path': path} for x in j.get('items') or [] if x.get('num')}
            except Exception as e:  # noqa: BLE001 — 문제지는 덤
                self.log(f'필기 피드백 문제지 못 읽음 {type(e).__name__}')
        return self.items or {}

    def sheet(self, q):
        x = self.items.get(q) or next((v for v in self.items.values() if v['num'] == q.split('-')[-1]), None)
        return pdf_strip(x['path'], x['page'] - 1, max(0, x['y0'] - 4), x['y1'] + 4, 595, WIDTH / 595) if x else None
