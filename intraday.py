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


def morning_model(t):
    """평일 08:10~08:55 하루 한 번: 예측모델 12주 모의 운용(model/live.py). 실패해도 감시는 계속."""
    hm = t.hour * 100 + t.minute
    if t.weekday() >= 5 or not (810 <= hm <= 855): return
    try:
        st = json.load(open('model/paper/state.json', encoding='utf-8'))
        if st.get('last_run') == str(t.date()): return
    except Exception: pass
    git('pull', '--rebase', '-q')
    r = subprocess.run(['python', 'model/live.py'], capture_output=True, text=True, timeout=2400)
    print(r.stdout[-3000:], r.stderr[-2000:])
    if git('status', '--porcelain', 'model/paper').stdout.strip():
        git('add', 'model/paper'); git('commit', '-qm', f'예측모델 모의 운용 {t:%m/%d}')
        for _ in range(3):
            if git('pull', '--rebase', '-q').returncode == 0 and git('push', '-q').returncode == 0: break
            time.sleep(5)


DART_DONE = {}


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
