# -*- coding: utf-8 -*-
"""'연 19% 방식' 가상 2억 계좌 (규칙: STRATEGY19.md). live.py 아침 실행(전날 KRX 자료 반영 뒤)이 부른다.
아침마다: ① 어제 매수 예정이던 종목을 어제 시가로 체결 ② 20거래일째가 된 종목을 그날 종가로 정산
③ KODEX 200 평가·교체 ④ 오늘 할 일(매수·매도·ETF) 계산 → 텔레그램 메시지 줄 반환"""
import os, json, math, datetime as dt
import numpy as np, pandas as pd, requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "paper", "acct19.json")
START = 200_000_000
SLOTS, HOLD, COST, ETF_COST = 10, 20, 0.0035, 0.0005
ETF = "069500"


def load():
    try: return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"cash": START, "etf_units": 0.0, "pos": [], "pending": None, "closed": [], "hist": [], "peak": START,
                "started": None, "halt": False, "last": None}


def etf_days():
    """KODEX 200 최근 10일 (시가, 종가). 다음금융 실패 시 3번 재시도, 그래도 안 되면 빈 값
    → 그날은 ETF 매매·평가만 건너뛰고 나머지 계좌 계산은 진행(2026-12-18 수정)."""
    import time
    H = {"Referer": "https://finance.daum.net/", "User-Agent": "Mozilla/5.0"}
    for i in range(3):
        try:
            d = requests.get(f"https://finance.daum.net/api/quote/A{ETF}/days?symbolCode=A{ETF}&page=1&perPage=10&pagination=true",
                             headers=H, timeout=20).json()["data"]
            return {x["date"][:10].replace("-", ""): (x["openingPrice"], x["tradePrice"]) for x in d}
        except Exception as e:
            print("KODEX 200 시세 실패", e); time.sleep(3 * (i + 1))
    return {}


def run(df, last_date):
    """df: panel.build() 결과(전날까지), last_date: 전날(신호일) Timestamp. 반환: 메시지 줄 목록"""
    st = load(); msg = []
    ld = pd.Timestamp(last_date); lds = ld.strftime("%Y%m%d")
    if st["last"] == lds: return []
    days = np.sort(df["date"].unique()); dpos = {pd.Timestamp(d).strftime("%Y%m%d"): i for i, d in enumerate(days)}
    px = df[df["date"] == ld].set_index("code")
    raw_open = lambda r: float(r["aopen"] * r["raw_close"] / r["aclose"])
    etf = etf_days()
    etf_close = etf.get(lds, (None, None))[1]
    if not etf: msg.append("KODEX 200 시세를 받지 못해 오늘은 ETF 매매·평가를 건너뜀")
    first = st["started"] is None
    if first: st["started"] = lds

    # ① 어제(=ld) 시가 체결 대기분
    p = st.get("pending")
    if p and p["signal"] < lds:          # 신호 다음 거래일 = 이번 실행의 기준일(휴장 넘김 포함)
        p["entry"] = lds
        if p["code"] in px.index:
            r = px.loc[p["code"]]; o = raw_open(r)
            if o >= p["signal_close"] * 1.25:
                msg.append(f"미체결: {p['name']} 시가 {o:,.0f}원이 신호일 종가 +25% 이상 → 규칙상 매수 안 함")
            else:
                amt = min(p["amt"], st["cash"] + st["etf_units"] * (etf.get(lds, (o, o))[0] or 0))
                need = amt - st["cash"]
                if need > 0 and st["etf_units"] > 0:                    # KODEX 200 시가로 팔아 마련
                    eo = etf.get(lds, (None, None))[0]
                    if eo:
                        u = min(st["etf_units"], need / eo); st["etf_units"] -= u; st["cash"] += u * eo * (1 - ETF_COST)
                amt = min(amt, st["cash"])
                st["cash"] -= amt
                st["pos"].append({"code": p["code"], "name": p["name"], "signal": p["signal"], "entry": lds, "px": o,
                                  "amt": amt, "shares": amt / o, "why": p["why"]})
        st["pending"] = None

    # ② 20거래일째 종가 청산(진입일 포함). ld가 20번째 날이면 ld 종가로 정산
    keep = []
    for q in st["pos"]:
        n = dpos.get(lds, 0) - dpos.get(q["entry"], dpos.get(lds, 0)) + 1
        q["held"] = n
        cp = float(px.loc[q["code"], "raw_close"]) if q["code"] in px.index else q.get("last_px", q["px"])
        q["last_px"] = cp
        if n >= HOLD:
            val = q["shares"] * cp * (1 - COST); st["cash"] += val
            ret = val / q["amt"] - 1
            st["closed"].append({**{k: q[k] for k in ("code", "name", "signal", "entry", "px")}, "exit": lds, "exit_px": cp, "ret": ret})
            msg.append(f"정산: {q['name']} 20거래일째 종가 {cp:,.0f}원 매도 → {ret*100:+.1f}% (진입 {q['entry'][4:6]}/{q['entry'][6:]} {q['px']:,.0f}원)")
        else:
            keep.append(q)
    st["pos"] = keep

    # ③ 평가액
    pos_val = sum(q["shares"] * q["last_px"] for q in st["pos"])
    etf_val = st["etf_units"] * (etf_close or 0)
    eq = st["cash"] + pos_val + etf_val
    st["peak"] = max(st["peak"], eq)
    dd = eq / st["peak"] - 1
    if dd <= -0.25 and not st["halt"]:
        st["halt"] = True; msg.append(f"⛔ 계좌 고점 대비 {dd*100:.1f}% — 규칙상 신규 종목 매수 중단, 원인 점검")
    st["hist"].append([lds, round(eq), round(pos_val), round(etf_val)])
    st["hist"] = st["hist"][-400:]

    head = (f"💼 가상 2억 계좌(연 19% 방식) {ld:%m/%d} 종가 기준 평가 {eq/1e8:.3f}억({(eq/START-1)*100:+.1f}%) · "
            f"종목 {len(st['pos'])}개 {pos_val/1e4:,.0f}만 · KODEX 200 {etf_val/1e4:,.0f}만 · 현금 {st['cash']/1e4:,.0f}만")
    # ④ 지수 추세 → KODEX 200 보유/현금 (전날 종가 기준, 오늘 매매)
    k = df[(df["date"] == ld) & (df["market"] == "KOSPI")]["m_d60"]
    trend = bool(len(k) and float(k.iloc[0]) > 0)
    act = []
    if trend and st["cash"] > eq * 0.02 and etf_close:
        act.append(f"KODEX 200 매수: 남는 현금 {st['cash']/1e4:,.0f}만 원어치(코스피 60일선 위)")
        st["etf_units"] += st["cash"] * (1 - ETF_COST) / etf_close; st["cash"] = 0.0      # 가상 체결은 전날 종가 근사
    elif not trend and st["etf_units"] > 0 and etf_close:
        act.append(f"KODEX 200 전량 매도({st['etf_units']*etf_close/1e4:,.0f}만 원) → 현금(코스피 60일선 아래)")
        st["cash"] += st["etf_units"] * etf_close * (1 - ETF_COST); st["etf_units"] = 0.0

    # ⑤ 오늘(ld 다음 거래일) 시가 매수 신호 — 하루 1종목
    if not st["halt"] and len(st["pos"]) < SLOTS:
        T = df[(df["date"] == ld) & df["univ"]]
        c = T[(T["r3"] <= -0.20) & (T["rsi14"] < 25) & (T["op_yoy"] >= 0.2) & (T["op"] > 0)
              & ~T["code"].isin([q["code"] for q in st["pos"]])].sort_values("r3")
        if len(c):
            r = c.iloc[0]; amt = eq / SLOTS
            nxt = (ld + pd.offsets.BDay(1)).strftime("%Y%m%d")
            st["pending"] = {"code": r["code"], "name": r["name"], "signal": lds, "entry": nxt, "amt": amt,
                             "signal_close": float(r["raw_close"]),
                             "why": f"3일 {r['r3']*100:.0f}%, RSI {r['rsi14']:.0f}, 영업이익 YoY {r['op_yoy']*100:+.0f}%"}
            sh = math.floor(amt / r["raw_close"])
            act.insert(0, f"🟢 매수: {r['name']}({r['code']}) 오늘 시가, {amt/1e4:,.0f}만 원(어제 종가 {r['raw_close']:,.0f}원 기준 약 {sh:,}주)\n"
                          f"   근거: {st['pending']['why']} · 20거래일째 종가에 매도, 손절 없음"
                          + (f"\n   (다른 신호 {len(c)-1}개는 하루 1종목 규칙으로 건너뜀)" if len(c) > 1 else ""))
    # 오늘이 20거래일째인 보유 종목 → 오늘 종가 매도 예고
    for q in st["pos"]:
        if q["held"] + 1 >= HOLD:
            act.append(f"🔴 오늘 종가 매도: {q['name']} (20거래일째, 진입 {q['px']:,.0f}원 → 어제 {q['last_px']:,.0f}원 {(q['last_px']/q['px']-1)*100:+.1f}%)")
    st["last"] = lds
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if first:
        act.append("운용 시작(규칙: model/STRATEGY19.md) — 코스피 " + ("60일선 위: 남는 돈 KODEX 200" if trend else "60일선 아래: 남는 돈 현금")
                   + (" · 오늘 종목 매수 신호 없음" if not st.get("pending") else ""))
    if act or msg:
        return [head] + act + msg
    return []
