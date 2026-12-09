# 섹터 급등 초기 알림 (장중 5분마다)
#   sectors.json 의 바스켓마다 "몇 종목이 +5% 넘게 오르나(폭) · 평균 등락 · 거래대금(평소 대비, 장중 환산)"을 본다.
#   조건을 처음 넘는 순간 그날 한 번 텔레그램으로 알린다.
#   같은 점화라도 직전 20거래일 동안 이미 많이 오른 섹터(과열 재점화)는 결과가 정반대였으므로 다르게 알린다.
#
#   근거(로봇 41종목, 2025-10~2026-12 일별 백테스트, 코스닥 대비 초과수익, 표본 작음):
#     조용하던 섹터의 첫 점화(직전 20일 초과 +10%p 이하): 10일 뒤 바스켓 중앙 +6.2%p·승률 71%, 대장 +7.0%p·71% (n=7)
#       예) 2026-11-18 로봇 점화 → 10일 뒤 +16.7%p, 대장 +19.9%p
#     이미 오른 섹터의 재점화(직전 20일 +10%p 초과): 10일 뒤 바스켓 −4.2%p·승률 38%, 대장 −10.2%p·25% (n=8)
#       예) 2026-01-19 로봇 재점화 → 20일 뒤 −22.9%p
import json, time, datetime as dt, statistics as stt
from price_alert import get, tg, won, KST

STATE = 'sector_state.json'
BR, AV, TVR = 0.20, 2.5, 1.8          # +5%↑ 종목 비율, 평균 등락(%), 거래대금 배수(장중 환산)
QUIET = 10.0                          # 직전 20거래일 바스켓 초과수익 %p 이하 = 조용하던 섹터
BT_Q = '백테스트(로봇, n=7): 10일 뒤 바스켓 +6.2%p·승률 71%, 대장 +7.0%p'
BT_X = '백테스트(로봇, n=8): 10일 뒤 바스켓 −4.2%p·승률 38%, 대장 −10.2%p'
MAPS = {'로봇': 'https://claude.ai/artifact/LTHMjxNENq5TYzqcRGAjUj', '반도체': 'https://claude.ai/artifact/B2tVwEvYawUtmZws32RDdW'}


def now(): return dt.datetime.now(KST)


def frac(t):
    # 정규장 경과 비율(거래대금 장중 환산용). 장 초반 과대평가를 막으려 최소 0.12.
    m = (t.hour * 60 + t.minute) - (9 * 60)
    return min(1.0, max(0.12, m / 390))


def prep(codes):
    """하루 한 번: 종목별 20일 평균 거래대금·20일선·이름, 바스켓 직전 20일 초과수익."""
    kq = get('https://finance.daum.net/api/market_index/days?page=1&perPage=30&market=KOSDAQ&pagination=true')['data']
    kq = {x['date'][:10]: x['tradePrice'] for x in kq}
    info, ex = {}, []
    for c in codes:
        try:
            d = get(f'https://finance.daum.net/api/quote/A{c}/days?symbolCode=A{c}&page=1&perPage=30&pagination=true')['data']
        except Exception:
            continue
        d = [x for x in d if x.get('accTradeVolume')]
        today = now().strftime('%Y-%m-%d')
        d = [x for x in d if x['date'][:10] < today]            # 오늘 행 제외(장중)
        if len(d) < 21: continue
        info[c] = {'tv20': sum(x['accTradePrice'] for x in d[:20]) / 20,
                   'ma20': sum(x['tradePrice'] for x in d[:20]) / 20,
                   'low20': min(x['lowPrice'] for x in d[:20])}
        d0, d20 = d[0]['date'][:10], d[20]['date'][:10]
        if d0 in kq and d20 in kq:
            ex.append((d[0]['tradePrice'] / d[20]['tradePrice'] - 1) * 100 - (kq[d0] / kq[d20] - 1) * 100)
        time.sleep(0.12)
    return info, (stt.mean(ex) if ex else 0.0)


def check(state, ctx):
    t = now(); day = t.strftime('%Y-%m-%d')
    cfg = json.load(open('sectors.json', encoding='utf-8'))['sectors']
    sent = []
    for sec, codes in cfg.items():
        if state.get(sec) == day: continue
        if sec not in ctx: ctx[sec] = prep(codes)
        info, prior = ctx[sec]
        rows = []
        for c in codes:
            if c not in info: continue
            try:
                q = get(f'https://finance.daum.net/api/quotes/A{c}?summary=false')
            except Exception:
                continue
            px, ch, tv = q.get('tradePrice'), (q.get('changeRate') or 0) * 100, q.get('accTradePrice') or 0
            if q.get('change') == 'FALL': ch = -abs(ch)
            rows.append({'c': c, 'n': q.get('name', c), 'px': px, 'ch': ch, 'tv': tv, 'low': q.get('lowPrice') or px,
                         'r': tv / (info[c]['tv20'] * frac(t)) if info[c]['tv20'] else 0, 'ma20': info[c]['ma20']})
            time.sleep(0.08)
        if len(rows) < 10: continue
        br = sum(r['ch'] >= 5 for r in rows) / len(rows); av = stt.mean(r['ch'] for r in rows)
        tvr = sum(r['tv'] for r in rows) / (sum(info[r['c']]['tv20'] for r in rows) * frac(t))
        print(sec, f'폭 {br:.0%} 평균 {av:+.1f}% 거래 {tvr:.1f}배 직전20일 {prior:+.1f}%p')
        if not (br >= BR and av >= AV and tvr >= TVR): continue
        lead = sorted(rows, key=lambda r: -r['ch'])[:3]
        lag = sorted([r for r in rows if 0 <= r['ch'] < 3 and r['r'] >= 1.3 and r['px'] >= r['ma20']], key=lambda r: -r['r'])[:3]
        quiet = prior <= QUIET
        L = []
        if quiet:
            L.append(f"🚨 [공격 신호] {sec} 섹터 점화 — 조용하던 섹터의 첫 급등 ({t.strftime('%m/%d %H:%M')})")
        else:
            L.append(f"⚠️ [추격 금지] {sec} 섹터 재점화 — 이미 20일간 +{prior:.0f}%p 오른 뒤 ({t.strftime('%m/%d %H:%M')})")
        L.append(f"바스켓 {len(rows)}종목 중 +5%↑ {br:.0%}, 평균 {av:+.1f}%, 거래대금 평소 {tvr:.1f}배(장중 환산), 직전 20일 코스닥 대비 {prior:+.1f}%p")
        L.append(BT_Q if quiet else BT_X)
        L.append('대장: ' + ', '.join(f"{r['n']} {r['ch']:+.1f}%(거래 {r['r']:.1f}배)" for r in lead))
        if quiet:
            L.append('행동(공격):')
            if lag:
                for r in lag:
                    stop = min(r['low'] * 0.97, r['px'] * 0.92)
                    L.append(f" · 후발 {r['n']} {won(r['px'])}({r['ch']:+.1f}%, 거래 {r['r']:.1f}배) → 지금 1/3, 종가가 시가 위면 내일 1/3 추가. 손절 {won(stop)}(오늘 저가 −3%·최대 −8%)")
            L.append(f" · 대장은 추격 말고 첫 눌림(시가·전일 종가 근처)에서만 1/3. 손절 오늘 저가 아래")
            L.append(' · 보유 기간 기준 10거래일(백테스트 구간). 10일 안에 +15% 넘으면 절반 차익, 바스켓 폭이 10% 아래로 식으면 정리')
        else:
            L.append('행동(방어): 신규 추격 금지. 보유 중이면 오늘 급등분에서 1/3~1/2 차익. 다시 사는 건 20일선까지 눌린 뒤')
            if lag:
                L.append('덜 오른 쪽(참고만): ' + ', '.join(f"{r['n']} {r['ch']:+.1f}%" for r in lag))
        L.append('표본이 작은 규칙이라 분할·손절을 지킬 때만 유효. 원인 뉴스는 뉴스·컨콜 트래킹 저녁 회차에서 확인')
        if sec in MAPS: L.append(f"섹터 지도: {MAPS[sec]}")
        tg('\n'.join(L)); state[sec] = day; sent.append(sec)
    return sent
