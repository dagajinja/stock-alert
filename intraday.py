# 장중 감시 루프: 한 번 시작하면 15:25까지(또는 5시간 40분) 5분마다
#   ① 매수 검토가 알림(price_alert.py)  ② 섹터 급등 초기 알림(sector_surge.py)
# GitHub 예약(cron)은 고빈도일수록 몇 시간씩 밀리거나 빠져서(11/30~12/7 장중 실행이 사실상 없었음)
# 하루 몇 번만 깨워 두고 실행 안에서 직접 반복한다.
import json, time, subprocess, datetime as dt
import price_alert, sector_surge
from price_alert import KST

START = time.time()
LIMIT = 5 * 3600 + 40 * 60


def now(): return dt.datetime.now(KST)


def commit(msg):
    if subprocess.run(['git', 'status', '--porcelain', 'price_state.json', 'sector_state.json'], capture_output=True, text=True).stdout.strip():
        subprocess.run(['git', 'add', 'price_state.json', 'sector_state.json'])
        subprocess.run(['git', 'commit', '-qm', msg])
        for _ in range(3):
            if subprocess.run(['git', 'pull', '--rebase', '-q']).returncode == 0 and subprocess.run(['git', 'push', '-q']).returncode == 0:
                break
            time.sleep(5)


def main():
    t = now()
    if t.weekday() >= 5: print('주말'); return
    try: sst = json.load(open('sector_state.json', encoding='utf-8'))
    except Exception: sst = {}
    ctx = {}
    while True:
        t = now(); hm = t.hour * 100 + t.minute
        if hm > 1540 or time.time() - START > LIMIT: break
        if hm >= 900:
            price_alert.NOW = t
            try: price_alert.main()
            except Exception as e: print('price_alert 오류', e)
            if 905 <= hm <= 1520:
                try:
                    if sector_surge.check(sst, ctx):
                        json.dump(sst, open('sector_state.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                except Exception as e: print('sector 오류', e)
            commit(f'intraday state {t:%m/%d %H:%M}')
            if hm >= 1535: break           # 장 마감 뒤 정규장 종가로 한 번 더 확인하고 끝
        time.sleep(300)


if __name__ == '__main__':
    main()
