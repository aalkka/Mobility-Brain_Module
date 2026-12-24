"""홈 위젯 둘(마감 · 일정)이 읽는 것 — 일정 줄마다 갈래·확인 전 여부·짧은 이름, 그리고 자료를 언제까지 읽었나.

서버 GET /v1/schedule 이 줄마다 {kind, unsure, short} 를 얹고 옆에 {glance: {read}} 를 싣는다(옛 앱은 모르는 칸이라 무시).
갈래는 파일 이름과 글로만 가른다 — 과목·장소 같은 개인 값은 여기 없다.
  마감(due)   = «…-마감.md» 의 줄 · 글에 마감·제출·시험·고사·퀴즈 · «신청·접수·등록 … 끝» · 단 [공부] 줄과 학사일정의 시험 기간은 일정
  확인 전(unsure) = «(확인 필요)»·«(판정 대기)» 줄 · 판정 층이 없는 목록 출처(조리법 listing.output)의 줄 → 위젯은 확정된 것 뒤에 흐리게 놓는다
"""
import datetime
import glob
import json
import os
import re
import time

import alarms
import roles
import schedule

UNSURE = re.compile(r'\((?:확인 필요|판정 대기)\)')
DUE = re.compile(r'마감|제출|(?:신청|접수|등록|모집)[^·]*끝$')
EXAM = re.compile(r'고사|시험|퀴즈')
STUDY = re.compile(r'\[공부\]')
# 짧은 이름에서 빼는 것: 원문 링크 · 확인 꼬리 · 글자 태그 · 되풀이되는 꼬리말
LINK = re.compile(r'\s*\[[^\]]*\]\(\S*\)?')
TAIL = re.compile(r'\s*(?:\((?:확인 필요|판정 대기|재단지원)\)|#\S+)')
YEAR = re.compile(r'^20\d\d(?:학년도|년도|년)?(?:도)?(?:\s*제?\d학기)?(?:\s*제?\d+(?:회|기))?\s+')
OFF_DAYS = 30
LMS_FILE = re.compile(r'lms-canvas-(\d{8})-(\d{4})\.json$')


def listing_files():
    """판정 없이 목록째 들어오는 일정 파일 이름들(조리법 listing.output)."""
    out = set()
    for p in glob.glob(os.path.join(alarms.HERE, 'collect', '*.json')):
        try:
            with open(p, encoding='utf-8') as f:
                rc = json.load(f)
            name = (rc.get('listing') or {}).get('output')
        except (OSError, ValueError, AttributeError):
            continue
        if name and not rc.get('filter'):
            out.add(name)
    return out


def short(text, due=False):
    """한 줄에 들어갈 이름 — 줄의 열쇠(글 해시)는 원래 글로 내므로 여기서 줄여도 체크·누름은 그대로다."""
    t = TAIL.sub('', LINK.sub('', text)).strip()
    if due:
        t = re.sub(r'^(?:장학|공지|진로|학사일정) · ', '', t)
        t = YEAR.sub('', t)
        t = re.sub(r'(?<=\S)\s+(?:마감|안내)$', '', re.sub(r'\s+안내$', '', t))
    return t or text


def tag(row, listed):
    """schedule_rows 의 줄 하나에 {kind, unsure, short}."""
    name, text = os.path.basename(row['file']), row['text']
    bare = TAIL.sub('', LINK.sub('', text)).strip()
    due = name.endswith('-마감.md') or not STUDY.search(bare) and bool(DUE.search(bare) or EXAM.search(bare) and not bare.startswith('학사일정 · '))
    return {**row, 'kind': 'due' if due else 'event', 'unsure': bool(UNSURE.search(text)) or name in listed, 'short': short(text, due)}


def read_times():
    """[{name, at(ms)}] — 마감이 어디서 왔고 언제까지 읽었나. 로그인이 끊기면 LMS 줄은 멀쩡해 보이면서 낡는다 → 위젯이 이 시각을 보인다."""
    out = []
    names = [m for p in glob.glob(os.path.join(roles.abs('sources'), '_lms', '*.json')) if (m := LMS_FILE.search(p))]
    if names:                                    # LMS 를 안 모으는 볼트는 없음
        d, h = max((m.group(1), m.group(2)) for m in names)
        t = datetime.datetime.strptime(d + h, '%Y%m%d%H%M').replace(tzinfo=schedule.KST)
        out.append({'name': 'LMS', 'at': alarms.ms(t)})
    runs = []
    for p in glob.glob(os.path.join(alarms.HERE, 'collect', '*.json')):
        rid = os.path.basename(p)
        try:
            with open(p, encoding='utf-8') as f:
                rc = json.load(f)
            if not (rc.get('filter') or {}).get('schedule'):
                continue
            with open(os.path.join(alarms.HERE, '_index', 'collect', rid), encoding='utf-8') as f:
                t = json.load(f).get('last_run') or 0
        except (OSError, ValueError, AttributeError):
            continue
        if time.time() - t < OFF_DAYS * 86400:   # 더 오래됐으면 꺼 둔 출처로 본다
            runs.append(t)
    if runs:
        out.append({'name': '공고', 'at': int(min(runs) * 1000)})
    return out


def pack(rows, read=None):
    """GET /v1/schedule 의 답 — {items, glance: {read}}."""
    listed = listing_files()
    return {'items': [tag(r, listed) for r in rows], 'glance': {'read': read_times() if read is None else read}}
