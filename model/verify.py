# -*- coding: utf-8 -*-
"""독립 재계산: (1) 트리플 배리어를 별도 코드로 5,000건 다시 계산 (2) 거래 기록으로 성적 다시 계산
(3) 수정주가를 다음금융 일별 시세와 표본 대조"""
import json, numpy as np, pandas as pd, requests
from labels import COMBOS, barrier, barrier_slow

sel = json.load(open("results/selection.json", encoding="utf-8"))
k = sel["selected"]["k"]; u, d, h = COMBOS[k]
df = pd.read_parquet("work/panel.parquet", columns=["code", "date", "aopen", "ahigh", "alow", "aclose", "univ", "event", "raw_close"])
df = df.sort_values(["code", "date"], ignore_index=True)
out = {}
rows = df.index[df.univ & (df.date < pd.Timestamp("2025-12-01"))]
rows = np.random.default_rng(5).choice(rows, min(5000, len(rows)), replace=False)
r, y, _ = barrier(df, rows, u, d, h)
diff = 0; checked = 0
for i, rr, yy in zip(rows, r, y):
    r2, y2 = barrier_slow(df, i, u, d, h)
    if np.isnan(rr) and np.isnan(r2): continue
    checked += 1
    if not (abs(rr - r2) < 1e-9 and yy == y2): diff += 1
out["barrier_checked"] = checked; out["barrier_mismatch"] = diff

t = pd.read_csv("results/dev_trades.csv")
dv = sel["dev"]
out["trades_recalc"] = {"n": int(len(t)), "mean": float(t.ret.mean()), "hit": float(t.y.mean())}
out["trades_match"] = bool(len(t) == dv["n"] and abs(t.ret.mean() - dv["mean"]) < 1e-9)

H = {"Referer": "https://finance.daum.net/", "User-Agent": "Mozilla/5.0"}
# 수정계수 대조: 권리락·분할일의 계수(KRX 기준가 ÷ 전날 종가)를 다음금융의 기준가(prevClosingPrice) ÷ 전날 종가와 비교
full = df.sort_values(["code", "date"])
full["prev_raw"] = full.groupby("code")["raw_close"].shift(1)
full["fac"] = (full.groupby("code")["aclose"].shift(1) / full["prev_raw"]) / (full["aclose"] / full["raw_close"])
ev = full[full.event & (full.date > full.date.max() - pd.Timedelta(days=120))]
ev = ev.sample(min(25, len(ev)), random_state=2)
ok = tot = 0; detail = []
for _, e in ev.iterrows():
    try:
        js = requests.get(f"https://finance.daum.net/api/quote/A{e.code}/days?symbolCode=A{e.code}&page=1&perPage=100&pagination=true", headers=H, timeout=20).json()["data"]
    except Exception:
        continue
    dm = pd.DataFrame(js); dm["date"] = pd.to_datetime(dm["date"].str[:10]); dm = dm.sort_values("date").set_index("date")
    if e.date not in dm.index: continue
    i = dm.index.get_loc(e.date)
    if i == 0: continue
    daum_fac = dm["prevClosingPrice"].iloc[i] / dm["tradePrice"].iloc[i - 1]
    if not daum_fac > 0:
        detail.append({"code": e.code, "date": str(e.date.date()), "match": None, "note": "다음금융 기준가 없음(거래 재개일) — 비교 불가"}); continue
    ours = float(full.loc[(full.code == e.code) & (full.date == e.date), "aclose"].iloc[0] / e.raw_close)
    prev = full[(full.code == e.code) & (full.date < e.date)].iloc[-1]
    our_fac = float((prev.aclose / prev.raw_close) / ours)
    tot += 1; good = bool(abs(our_fac - daum_fac) < 0.01 * daum_fac); ok += int(good)
    detail.append({"code": e.code, "date": str(e.date.date()), "ours": round(our_fac, 4), "daum": round(daum_fac, 4), "match": bool(good)})
out["adj_vs_daum"] = {"checked": tot, "match": ok, "detail": detail,
                      "note": "최근 120일 권리락·분할일 계수: 우리(KRX 전일대비) vs 다음금융 기준가"}
json.dump(out, open("results/verify.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
print(out)
