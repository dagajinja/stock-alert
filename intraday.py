# 장중 감시 루프 (2026-12-17 릴레이 방식으로 변경)
#   ① 매수 검토가 알림(price_alert.py)  ② 섹터 급등 초기 알림(sector_surge.py)
# 문제: GitHub 예약(cron)이 3~20시간씩 늦게 도착(12/15 08:40 예약이 12/16 02:02에 시작 등)해서
#       "제시간에 깨우는" 방식으로는 장중 감시가 비거나 장 시작 전에 시간 제한으로 끝났다.
# 해결: 실행이 끝나기 전에 다음 실행을 직접 예약(workflow_dispatch)하는 릴레이.
#       한 번 살아나면 장 밖 시간에는 기다리고, 5시간 30분마다 다음 주자에게 넘긴다 → 예약 지연과 무관하게
#       평일 09:00~15:40 내내 5분마다 감시. cron은 사슬이 끊겼을 때 되살리는 예비용으로만 쓴다.
import os, json, time, subprocess, urllib.request, datetime as dt
import price_alert, sector_surge
from price_alert import KST

START = time.time()
LIMIT = 5 * 3600 + 30 * 60        # 워크플로 timeout(355분)보다 먼저 넘긴다
STEP = 300


def now(): return dt.datetime.now(KST)


def in_session(t):
    return t.weekday() < 5 and 900 <= t.hour * 100 + t.minute <= 1540


def git(*a): return subprocess.run(['git', *a], capture_output=True, text=True)


def commit(msg):
    if git('status', '--porcelain', 'price_state.json', 'sector_state.json').stdout.strip():
        git('add', 'price_state.json', 'sector_state.json'); git('commit', '-qm', msg)
        for _ in range(3):
            if git('pull', '--rebase', '-q').returncode == 0 and git('push', '-q').returncode == 0:
                break
            time.sleep(5)


def relay():
    """다음 실행을 예약. GITHUB_TOKEN으로 만든 workflow_dispatch는 GitHub가 허용하는 예외라 바로 대기열에 들어간다."""
    repo, tok = os.environ.get('GITHUB_REPOSITORY'), os.environ.get('GH_TOKEN')
    if not (repo and tok): print('릴레이 정보 없음'); return False
    req = urllib.request.Request(
        f'https://api.github.com/repos/{repo}/actions/workflows/price_alert.yml/dispatches',
        data=json.dumps({'ref': 'main', 'inputs': {'mode': 'run'}}).encode(), method='POST',
        headers={'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github+json'})
    for _ in range(3):
        try:
            urllib.request.urlopen(req, timeout=30); print('다음 주자 예약 완료', now()); return True
        except Exception as e:
            print('릴레이 실패', e); time.sleep(10)
    return False


MORNING = {'next': 0, 'tries': 0, 'day': None, 'alerted': None}
PAPER_STATUS = 'model/paper/run_status.json'


def morning_model(t):
    """평일 08:10~12:00 하루 한 번 성공할 때까지: 예측모델 12주 모의 운용(model/live.py). 실패해도 감시는 계속.
    2026-12-18 수정: 12/18 아침 08:10~08:55 창 안에서 매번 실패해 첫 실행이 통째로 빠졌다.
    → 창을 12:00까지 넓히고 10분 간격으로 재시도, 매 시도 결과를 model/paper/run_status.json에 남겨 커밋,
      마지막(11:40 이후) 시도는 PAPER_FINAL=1(직전 평일 자료가 비어 있으면 휴장으로 보고 진행),
      그래도 실패하면 텔레그램으로 한 번 알린다."""
    hm = t.hour * 100 + t.minute; today = str(t.date())
    if t.weekday() >= 5 or not (810 <= hm <= 1200): return
    try:
        _s = json.load(open('model/paper/state.json', encoding='utf-8'))
        if _s.get('last_run') == today and not _s.get('acct_error'): return
    except Exception: pass
    if MORNING['day'] != today: MORNING.update(day=today, tries=0, next=0)
    if time.time() < MORNING['next']: return
    MORNING['tries'] += 1; MORNING['next'] = time.time() + 600
    final = hm >= 1140
    git('pull', '--rebase', '-q')
    t0 = time.time()
    try:
        r = subprocess.run(['python', 'model/live.py'], capture_output=True, text=True, timeout=1200,
                           env={**os.environ, 'PAPER_FINAL': '1' if final else '0', 'PYTHONUNBUFFERED': '1'})
        code, out, err = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        code, out, err = -9, str(e.stdout or '')[-2000:], '시간 초과(20분)'
    print('모의 운용 시도', MORNING['tries'], code, f'{time.time()-t0:.0f}s', out[-3000:], err[-2000:])
    ok = False
    try:
        _s = json.load(open('model/paper/state.json', encoding='utf-8'))
        ok = _s.get('last_run') == today and not _s.get('acct_error')
    except Exception: pass
    lines = [x for x in (out + '\n' + err).splitlines() if x.strip() and 'Warning' not in x and 'for c in s.columns' not in x and 'df["nscene"]' not in x]
    msg = '정상 완료' if ok else ((lines[-1][:300] if lines else f'종료 코드 {code}'))
    os.makedirs('model/paper', exist_ok=True)
    json.dump({'date': today, 'ok': ok, 'tries': MORNING['tries'], 'last_try': t.strftime('%Y-%m-%d %H:%M'),
               'code': code, 'message': msg}, open(PAPER_STATUS, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if not ok and (final or hm >= 1150) and MORNING['alerted'] != today:
        MORNING['alerted'] = today
        try: price_alert.tg(f"⚠️ 예측모델 모의 운용 {t:%m/%d} 실행 실패({MORNING['tries']}회 시도)\n원인: {msg}\n내일 아침 다시 시도합니다.")
        except Exception as e: print('텔레그램 오류', e)
    if git('status', '--porcelain', 'model/paper').stdout.strip():
        git('add', 'model/paper'); git('commit', '-qm', f"예측모델 모의 운용 {t:%m/%d %H:%M} {'완료' if ok else '재시도 대기'}")
        for _ in range(3):
            if git('pull', '--rebase', '-q').returncode == 0 and git('push', '-q').returncode == 0: break
            time.sleep(5)

DART_DONE = {}

# ── 예약 지연으로 들쭉날쭉하던 다른 알림들도 이 릴레이에서 제시간에 돌린다(2026-12-17) ──
#   GitHub 예약 실측(12/13~12/17): 뉴스·공시 30분 예약이 하루 1~3회만 실행, 급락 반등 14:50 예약이 01:20~15:57에 도착,
#   시장 자금흐름은 날짜 오류까지 겹쳐 8/31 이후 발송 0건. 해당 워크플로의 cron은 끄고(수동 실행만 남김) 여기서 실행한다.
JOBS_FILE = 'jobs_state.json'
COMMIT_PATHS = ['exit_state.json', 'price_state.json', 'sector_state.json', 'state.json', 'sure_state.json', 'data', 'model/paper', JOBS_FILE]


def jstate():
    try: return json.load(open(JOBS_FILE, encoding='utf-8'))
    except Exception: return {}


def jsave(s):
    json.dump(s, open(JOBS_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def run(cmd, timeout, env=None):
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})})
        print(' '.join(cmd), f'{time.time()-t0:.0f}s', r.returncode, r.stdout[-400:], r.stderr[-400:])
        return r.returncode
    except Exception as e:
        print(' '.join(cmd), '오류', e); return -1


def commit_all(msg):
    paths = [p for p in COMMIT_PATHS if os.path.exists(p)]
    if git('status', '--porcelain', *paths).stdout.strip():
        git('add', *paths); git('commit', '-qm', msg)
        for _ in range(3):
            if git('pull', '--rebase', '-q').returncode == 0 and git('push', '-q').returncode == 0: break
            time.sleep(5)


def other_jobs(t):
    s = jstate(); today = str(t.date()); hm = t.hour * 100 + t.minute; wd = t.weekday() < 5
    s['heartbeat'] = t.strftime('%Y-%m-%d %H:%M')
    ran = []
    # ① 뉴스·공시 알림: 평일 07~22시 10분마다, 그 밖 60분마다
    gap = 600 if (wd and 700 <= hm <= 2200) else 3600
    if time.time() - s.get('news_ts', 0) >= gap:
        git('pull', '--rebase', '-q')
        run(['python', 'stock_alert.py'], 420, env={'GITHUB_EVENT_NAME': 'schedule'})   # 'schedule'로 넘겨 수동 진단 메시지 방지
        s['news_ts'] = time.time(); ran.append('news')
    # ② 급락 반등 '확실' 신호: 14:50~15:20 사전 후보, 15:36~16:30 확정(스크립트가 중복 발송을 막음)
    if wd and (1450 <= hm <= 1520 or 1536 <= hm <= 1630) and time.time() - s.get('sure_ts', 0) >= 240:
        run(['python', 'sure_signal.py', 'auto'], 900); s['sure_ts'] = time.time(); ran.append('sure')
    # ③ 시장 자금흐름 일일 리포트(+스크리너·순위표): 평일 08:05~11:30, 하루 한 번(직전 거래일 자료)
    if wd and 805 <= hm <= 1130 and s.get('flow_day') != today and time.time() - s.get('flow_ts', 0) >= 600:
        import market_flow
        bas = market_flow.last_trading_day(t); s['flow_ts'] = time.time()
        if not os.path.exists(f'data/close/{bas}.csv'):
            run(['python', 'market_flow.py'], 900)
        if os.path.exists(f'data/close/{bas}.csv'):
            run(['python', 'screener.py'], 900); run(['python', 'ranking.py'], 1200)
            s['flow_day'] = today; ran.append('flow')
    # ④ 보유 종목 DART 분기 실적: 평일 15:35~17:00 하루 한 번
    if wd and 1535 <= hm <= 1700 and s.get('hold_day') != today and time.time() - s.get('hold_ts', 0) >= 900:
        s['hold_ts'] = time.time()
        if run(['python', 'holdings/dart_fin.py'], 1500) == 0: s['hold_day'] = today
        ran.append('holdings')
    # ⑥ 보유 종목 매도 감시(손실은 짧게, 이익은 길게): 평일 08:35부터 손절선 재계산, 장중 5분마다 점검
    if wd and 835 <= hm <= 1540:
        import exit_watch
        es = exit_watch.load(exit_watch.STATE, {})
        ch = exit_watch.morning(t, es)
        if 900 <= hm <= 1530: ch = exit_watch.check(t, es) or ch
        if ch:
            json.dump(es, open(exit_watch.STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1); ran.append('exit')
    # ⑤ 예측모델 예비 신호: 평일 18:05~19:30 하루 한 번(오늘 정규장 종가 기준, 다음 날 아침 KRX로 확정)
    if wd and 1805 <= hm <= 1930 and s.get('pv_day') != today and os.path.exists('model/models/final.txt'):
        s['pv_day'] = today
        run(['python', 'model/live.py', 'preview'], 1800); ran.append('preview')
    jsave(s)
    if ran: commit_all(f"정시 작업 {t:%m/%d %H:%M}: {', '.join(ran)}")


def evening_dart(t):
    """평일 16:00~17:00 하루 한 번: 예측모델 실적 캐시 갱신(아침 신호 계산을 늦추지 않도록 미리)"""
    hm = t.hour * 100 + t.minute
    if t.weekday() >= 5 or not (1600 <= hm <= 1700) or DART_DONE.get(str(t.date())): return
    DART_DONE[str(t.date())] = True
    if not os.path.exists('model/models/final.txt'): return
    r = subprocess.run(['python', 'model/live.py', 'dart'], capture_output=True, text=True, timeout=3000)
    print('DART 갱신', r.stdout[-500:], r.stderr[-500:])


def main():
    print('시작', now())
    try: sst = json.load(open('sector_state.json', encoding='utf-8'))
    except Exception: sst = {}
    ctx, was_in = {}, False
    while time.time() - START < LIMIT:
        t = now(); hm = t.hour * 100 + t.minute
        try: morning_model(t)
        except Exception as e: print('모의 운용 오류', e)
        try: evening_dart(t)
        except Exception as e: print('DART 갱신 오류', e)
        try: other_jobs(t)
        except Exception as e: print('정시 작업 오류', e)
        if in_session(t):
            git('pull', '--rebase', '-q')              # 매 회차 최신 검토가(price_levels.json) 반영
            was_in = True
            price_alert.NOW = t
            try: price_alert.main()
            except Exception as e: print('price_alert 오류', e)
            if 905 <= hm <= 1520:
                try:
                    if sector_surge.check(sst, ctx):
                        json.dump(sst, open('sector_state.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                except Exception as e: print('sector 오류', e)
            commit(f'intraday state {t:%m/%d %H:%M}')
        else:
            if was_in: ctx = {}; was_in = False    # 장 끝 → 다음 장까지 대기
        time.sleep(STEP if in_session(now()) else 60)
    relay()


if __name__ == '__main__':
    main()
