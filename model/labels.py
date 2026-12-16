# -*- coding: utf-8 -*-
"""트리플 배리어 정답(다음 날 시가 진입)과 장면 20개."""
import numpy as np, pandas as pd
from numba import njit

COMBOS = [(u, d, h) for (u, d) in [(.07, .04), (.10, .05), (.10, .07), (.15, .07), (.15, .10), (.20, .10)] for h in (5, 10, 20)]
COST = 0.0035


@njit(cache=True)
def _barrier(code_id, o, h, l, c, prev_close, rows, up, dn, H, max_gap):
    n = rows.shape[0]
    ret = np.full(n, np.nan); hit = np.full(n, -1, np.int8); days = np.zeros(n, np.int16)
    N = o.shape[0]
    for k in range(n):
        i = rows[k]; e = i + 1
        if e >= N or code_id[e] != code_id[i]:
            continue
        if o[e] >= c[i] * (1 + max_gap):        # 상한가 근처 시가 → 못 산다
            continue
        px = o[e]; U = px * (1 + up); D = px * (1 - dn)
        res = np.nan; hh = 0; last = e
        for j in range(e, e + H):
            if j >= N or code_id[j] != code_id[i]:
                break                            # 상장폐지·데이터 끝 → 마지막 종가
            last = j
            if j > e:
                if o[j] >= U: res = o[j] / px - 1; hh = 1; days[k] = j - e + 1; break
                if o[j] <= D: res = o[j] / px - 1; hh = 0; days[k] = j - e + 1; break
            if l[j] <= D: res = -dn; hh = 0; days[k] = j - e + 1; break     # 둘 다 닿으면 손절 먼저
            if h[j] >= U: res = up; hh = 1; days[k] = j - e + 1; break
        if np.isnan(res):
            res = c[last] / px - 1; hh = 0; days[k] = last - e + 1
        ret[k] = res - 0.0035; hit[k] = hh
    return ret, hit, days


def barrier(df, rows, up, dn, H, max_gap=0.25):
    cid = pd.factorize(df["code"])[0].astype(np.int64)
    return _barrier(cid, df["aopen"].values.astype(np.float64), df["ahigh"].values.astype(np.float64),
                    df["alow"].values.astype(np.float64), df["aclose"].values.astype(np.float64),
                    None if False else df["aclose"].values.astype(np.float64), np.asarray(rows, np.int64),
                    up, dn, H, max_gap)


def barrier_slow(df, i, up, dn, H, max_gap=0.25):
    """독립 재계산용: 같은 규칙을 판다스 행 단위로 다시 쓴 것(numba 코드와 공유하는 부분 없음)."""
    code = df.at[i, "code"]
    win = df.iloc[i + 1:i + 1 + H]
    win = win[win["code"] == code]
    if len(win) == 0 or win["code"].iloc[0] != code: return np.nan, -1
    first_open = win["aopen"].iloc[0]
    if first_open >= df.at[i, "aclose"] * (1 + max_gap): return np.nan, -1
    U, D = first_open * (1 + up), first_open * (1 - dn)
    for n, (_, r) in enumerate(win.iterrows()):
        if n > 0 and r.aopen >= U: return r.aopen / first_open - 1 - COST, 1
        if n > 0 and r.aopen <= D: return r.aopen / first_open - 1 - COST, 0
        if r.alow <= D: return -dn - COST, 0
        if r.ahigh >= U: return up - COST, 1
    return win["aclose"].iloc[-1] / first_open - 1 - COST, 0


SCENES = {
    1: "52주 신고가 돌파+거래대금 2배", 2: "20일 박스 돌파+거래 증가", 3: "정배열 20일선 눌림", 4: "상승 추세 60일선 지지",
    5: "투매 반등(3일 −15%, RSI<25)", 6: "시장 급락일 역행 강세", 7: "거래대금 폭증 첫날", 8: "상한가 당일",
    9: "갭상승 유지 양봉", 10: "장기 하락 후 첫 120일선 돌파", 11: "변동성 수축 후 볼린저 상단 돌파", 12: "20·60일선 골든크로스",
    13: "실적 서프라이즈 공시 직후", 14: "흑자전환 공시 직후", 15: "매출 성장 가속 공시 직후", 16: "상대강도 상위+52주 고점 근처",
    17: "3일 하락 뒤 장대양봉", 18: "52주 저점 근처 반등", 19: "소형주 거래 증가+20일선 돌파", 20: "20일선 대비 −15% 과대 이격",
}


def scenes(df):
    f = lambda c: df[c] if c in df else pd.Series(np.nan, index=df.index)
    new_rep = f("days_since_rep") <= 3
    s = {}
    s[1] = (df.aclose > df.hi252_prev) & (df.vr1 >= 2)
    s[2] = (df.aclose > df.hi20_prev) & (df.vr1 >= 1.5) & (df.r20.abs() < 0.15)
    s[3] = (df.ma20 > df.ma60) & (df.ma60 > df.ma120) & (df.d_ma20.between(-0.03, 0.01)) & (df.r5 < 0)
    s[4] = (df.ma60 > df.ma120) & (df.d_ma60.between(-0.02, 0.02)) & (df.r60 > 0.1)
    s[5] = (df.r3 <= -0.15) & (df.rsi14 < 25)
    s[6] = (df.m_r1 <= -0.02) & (df.r1 > 0.01)
    s[7] = (df.vr1 >= 5) & (df.r1 >= 0.05)
    s[8] = df.r1 >= 0.29
    s[9] = (df.gap >= 0.03) & (df.body > 0)
    s[10] = (df.aclose > df.ma120) & (df.groupby("code").aclose.shift(1) <= df.ma120_prev) & (df.below120_days >= 50)
    s[11] = (df.vol20_pct.shift(1) <= 0.2) & (df.aclose > df.bb_up)
    s[12] = (df.ma20 > df.ma60) & (df.ma20_prev <= df.ma60_prev)
    s[13] = new_rep & (f("op_yoy") >= 0.3) & (f("op_qoq") > 0) & (f("op") > 0)
    s[14] = new_rep & (f("turn_pos") == True)
    s[15] = new_rep & (f("rev_acc") > 0.05) & (f("rev_yoy") > 0.1)
    s[16] = (df.rs60_rank >= 0.95) & (df.d_hi252 >= -0.05)
    s[17] = df.down3_prev & (df.r1 >= 0.07)
    s[18] = (df.d_lo252 <= 0.10) & (df.r1 >= 0.04) & (df.vr1 >= 2)
    s[19] = (df.cap_rank <= 0.3) & (df.vr1 >= 2) & (df.aclose > df.ma20) & (df.groupby("code").aclose.shift(1) <= df.ma20_prev)
    s[20] = df.d_ma20 <= -0.15
    out = pd.DataFrame({f"s{k}": v.fillna(False).astype(bool) for k, v in s.items()}, index=df.index)
    return out
