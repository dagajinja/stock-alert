# 매수 검토 가격 텔레그램 알림
#   price_levels.json 의 가격 이하로 내려오면(장중 현재가 또는 장 마감 뒤 KRX 정규장 종가) 한 번 알린다.
#   한 번 알린 가격은 3% 넘게 다시 올라간 뒤 또 내려와야 다시 알린다(오르내릴 때 알림이 반복되지 않게).
#   python price_alert.py        → 예약 실행
#   python price_alert.py test   → 지금 가격 위치만 텔레그램으로 보내 연결 확인
import os, sys, json, time, datetime as dt, urllib.request, urllib.parse

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(KST)
TEST = len(sys.argv) > 1 and sys.argv[1] == 'test'
STATE = 'price_state.json'
NOTE = 'https://claude.ai/artifact/78CfvJrkPZUWkWCiTqTMRk'
H = {'Referer': 'https://finance.daum.net/', 'User-Agent': 'Mozilla/5.0'}


def get(u):
    err = None
    for i in range(4):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=30).read())
        except Exception as e:
            err = e; time.sleep(1 + i)
    raise err


def tg(text):
    tok, chat = os.environ.get('TELEGRAM_BOT_TOKEN'), os.environ.get('TELEGRAM_CHAT_ID')
    if not tok or not chat:
        print(text); return
    for part in [text[i:i + 3800] for i in range(0, len(text), 3800)]:
        data = urllib.parse.urlencode({'chat_id': chat, 'text': part, 'disable_web_page_preview': 'true'}).encode()
        urllib.request.urlopen(urllib.request.Request(f'https://api.telegram.org/bot{tok}/sendMessage', data=data), timeout=30)


def won(x): return f'{int(round(x)):,}원'


def quote(code):
    q = get(f'https://finance.daum.net/api/quotes/A{code}?summary=false')
    days = get(f'https://finance.daum.net/api/quote/A{code}/days?symbolCode=A{code}&page=1&perPage=30&pagination=true')['data']
    closes = [d['tradePrice'] for d in days if d.get('accTradeVolume')]
    return q, closes


def main():
    hm = NOW.hour * 100 + NOW.minute
    if not TEST and (NOW.weekday() >= 5 or not (900 <= hm <= 1600)):
        print('장 시간 아님'); return
    cfg = json.load(open('price_levels.json', encoding='utf-8'))
    try: st = json.load(open(STATE, encoding='utf-8'))
    except Exception: st = {}
    out, lines = [], []
    cache = {}
    for lv in cfg['levels']:
        code, below = lv['code'], lv['below']
        key = f"{code}@{below}"
        try:
            if code not in cache: cache[code] = quote(code)
            q, closes = cache[code]
        except Exception as e:
            print('조회 실패', code, e); continue
        after = hm >= 1530
        px = q.get('regularTradePrice') if after else (q.get('tradePrice') or q.get('regularTradePrice'))
        if not px: continue
        tag = '정규장 종가' if after else '장중 현재가'
        chg = q.get('changeRate') or 0
        ma20 = sum(closes[:20]) / 20 if len(closes) >= 20 else None
        s = st.get(key, {'in': False})
        gap = (px / below - 1) * 100 if below else 0  # below=0 이면 손절선만 감시(보유 종목)
        if TEST:
            lines.append(f"{lv['name']} {won(px)} · " + (f"검토가 {won(below)} 대비 {gap:+.1f}%" if below else f"손절선 {won(lv.get('stop', 0))} 감시"))
            continue
        if below and px <= below and not s.get('in'):
            m = [f"[매수 검토가 도달] {lv['name']} {won(px)} ({tag}, {chg*100:+.2f}%)",
                 f"검토가 {won(below)} 이하 · {gap:+.1f}%"]
            if ma20:
                ok = px >= ma20
                m.append(f"20일선 {won(ma20)} {'위' if ok else '아래'}" + (" → 조건 충족" if lv.get('need_ma20') and ok else (" → 20일선 위 조건 미충족, 대기" if lv.get('need_ma20') else "")))
            if lv.get('stop'): m.append(f"손절선 {won(lv['stop'])} ({(lv['stop']/px-1)*100:+.1f}%)")
            if lv.get('cond'): m.append(f"조건: {lv['cond']}")
            m.append("행동: " + lv.get('act', "1차 1/3만 매수, 나머지는 조건 확인 뒤"))
            m.append(f"근거: {lv.get('src','')} · {NOTE}")
            out.append('\n'.join(m))
            s = {'in': True, 'at': NOW.strftime('%m/%d %H:%M'), 'px': px}
        elif s.get('in') and px > below * 1.03:
            s = {'in': False}
        if lv.get('stop') and px < lv['stop'] and not s.get('stop'):
            out.append(f"[손절선 이탈] {lv['name']} {won(px)} ({tag}) < 손절 {won(lv['stop'])}\n근거: {lv.get('src','')}")
            s['stop'] = True
        st[key] = s
    if TEST:
        tg('가격 알림 연결 확인 (' + NOW.strftime('%m/%d %H:%M') + ')\n' + '\n'.join(lines)); return
    if out:
        tg('\n\n'.join(out))
    json.dump(st, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{len(out)}건 발송')


if __name__ == '__main__':
    main()
