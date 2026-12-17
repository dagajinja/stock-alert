# -*- coding: utf-8 -*-
"""보유 종목 매도 감시 — "손실은 짧게, 이익은 길게" (2026-12-17)
규칙(검증 결과: 대부분의 매매는 중앙값이 마이너스, 수익은 크게 오르는 소수에서 나온다 → 목표가에서 끊지 않는다)
 ① 추적 손절선 = 최근 고점 종가 − 3×ATR(14일 평균 등락폭). 오르면 따라 올라가고, 내려가지는 않는다.
 ② 매수가를 알면(holdings/positions.json): 첫 손절 = 매수가 − 2×ATR, 이익이 손절 폭의 2배(+2R)에 닿으면
    절반 익절 + 나머지 손절선을 본전 이상으로. 그 뒤엔 ①만 따른다. 목표가 매도는 없다.
 ③ 손절선 아래로 내려가면 장중 즉시 알림. 반등해도 손절을 취소하지 않는다(재진입은 손절선 종가 회복 + 수급 확인 뒤).
 ④ 15:15~15:25 현재가가 20일선 아래면 '종가 20일선 이탈 예상' 경고(절반 매도 검토).
장중 감시 릴레이(intraday.py)가 아침 08:40쯤 손절선을 다시 계산하고, 장중 5분마다 점검한다. 시세는 다음금융 정규장 값."""
import os, json, datetime as dt
from price_alert import get, tg, won, KST

STATE = 'exit_state.json'
POS = 'holdings/positions.json'      # {"코드": {"buy": 매수가, "date": "YYYY-MM-DD"}} — 선택


def load(p, d):
    try: return json.load(open(p, encoding='utf-8'))
    except Exception: return d


def holdings():
    h = load('holdings/holdings.json', {}).get('stocks', [])
    return [(s['code'], s['name']) for s in h]


def daily(code, n=80):
    d = get(f'https://finance.daum.net/api/quote/A{code}/days?symbolCode=A{code}&page=1&perPage={n}&pagination=true')['data'][::-1]
    return [x for x in d if x.get('accTradeVolume') and x.get('highPrice')]


def levels(today):
    pos = load(POS, {})
    out = {}
    for code, name in holdings():
        try: d = daily(code)
        except Exception as e:
            print('시세 실패', code, e); continue
        d = [x for x in d if x['date'][:10] < str(today)]          # 어제까지 확정 일봉만
        if len(d) < 30: continue
        tr = []
        for i in range(1, len(d)):
            h, l, pc = d[i]['highPrice'], d[i]['lowPrice'], d[i - 1]['tradePrice']
            tr.append(max(h - l, abs(h - pc), abs(l - pc)))
        atr = sum(tr[-14:]) / 14
        closes = [x['tradePrice'] for x in d]
        ma20 = sum(closes[-20:]) / 20
        p = pos.get(code) or {}
        buy, bdate = p.get('buy'), p.get('date')
        since = [x['tradePrice'] for x in d if not bdate or x['date'][:10] >= bdate] or closes[-1:]
        hi = max(since[-60:]) if bdate else max(closes[-22:])
        trail = hi - 3 * atr
        lv = {'name': name, 'atr': round(atr), 'hi': hi, 'ma20': round(ma20), 'close': closes[-1], 'trail': round(trail)}
        if buy:
            first = buy - 2 * atr; R = buy - first
            lv.update({'buy': buy, 'first_stop': round(first), 'two_r': round(buy + 2 * R)})
            reached = max(since) >= buy + 2 * R
            lv['two_r_hit'] = reached
            lv['stop'] = round(max(trail, buy if reached else first))
        else:
            lv['stop'] = round(trail)
        out[code] = lv
    return out


def morning(t, st):
    """하루 한 번 손절선 재계산. 월요일엔 전체 표를 텔레그램으로."""
    if st.get('day') == str(t.date()): return False
    lv = levels(t.date())
    if not lv: return False
    old = st.get('lv', {})
    st.update({'day': str(t.date()), 'lv': lv, 'sent': {}})
    raised = [f"{v['name']} {won(old[c]['stop'])}→{won(v['stop'])}" for c, v in lv.items()
              if c in old and v['stop'] > old[c]['stop'] * 1.02]
    if t.weekday() == 0 or not old:
        rows = [f"• {v['name']}: 손절선 {won(v['stop'])} (어제 종가 대비 {(v['stop']/v['close']-1)*100:+.1f}%)"
                + (f" · 매수가 {won(v['buy'])}, +2R {won(v['two_r'])}{' 도달→본전 보호 중' if v.get('two_r_hit') else ''}" if v.get('buy') else '')
                for v in sorted(lv.values(), key=lambda v: v['stop'] / v['close'], reverse=True)]
        tg("📋 보유 종목 손절선(추적형, 오르면 따라 올라감)\n" + "\n".join(rows) +
           "\n규칙: 손절선 아래면 매도, 반등해도 취소하지 않음. 목표가 매도 없음 — 이익은 손절선이 따라오며 지킵니다."
           + ("" if load(POS, {}) else "\n※ 매수가를 알려 주시면 첫 손절(매수가−2ATR)과 +2R 절반 익절 알림이 추가됩니다."))
    elif raised:
        tg("⬆️ 손절선 올라감(이익 보호): " + ", ".join(raised))
    return True


def check(t, st):
    """장중 5분마다: 손절선 이탈·+2R 도달·종가 20일선 이탈 예상"""
    lv, sent = st.get('lv', {}), st.setdefault('sent', {})
    hm = t.hour * 100 + t.minute
    changed = False
    for code, v in lv.items():
        try: q = get(f'https://finance.daum.net/api/quotes/A{code}?summary=false')
        except Exception: continue
        px = q.get('tradePrice') or q.get('regularTradePrice')
        if not px: continue
        if px <= v['stop'] and not sent.get(code + ':stop'):
            tg(f"🔴 매도 신호: {v['name']} {won(px)} — 손절선 {won(v['stop'])} 이탈"
               f"(최근 고점 {won(v['hi'])} 대비 {(px/v['hi']-1)*100:+.1f}%)\n규칙대로 매도. 반등해도 손절 취소하지 않음 — "
               f"재진입은 손절선 종가 회복 + 외국인·기관 순매수 확인 뒤.")
            sent[code + ':stop'] = True; changed = True
        if v.get('buy') and not v.get('two_r_hit') and px >= v['two_r'] and not sent.get(code + ':2r'):
            tg(f"🟢 +2R 도달: {v['name']} {won(px)} (매수가 {won(v['buy'])})\n절반 익절, 나머지는 손절선을 본전({won(v['buy'])}) 이상으로 올리고 보유. 목표가 매도 없음.")
            sent[code + ':2r'] = True; changed = True
        if 1515 <= hm <= 1525 and px < v['ma20'] and px > v['stop'] and v['close'] >= v['ma20'] and not sent.get(code + ':ma20'):
            tg(f"🟡 종가 20일선 이탈 예상: {v['name']} {won(px)} < 20일선 {won(v['ma20'])}\n추세 이탈 신호 — 절반 매도 검토(손절선 {won(v['stop'])}은 아직 위).")
            sent[code + ':ma20'] = True; changed = True
    return changed


if __name__ == '__main__':      # 점검용: 지금 손절선 표를 출력
    for c, v in levels(dt.datetime.now(KST).date()).items():
        print(c, v)
