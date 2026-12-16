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
ev = df[df.event & (df.date > pd.Timestamp("2023-01-01"))].drop_duplicates("code").sample(15, random_state=2)
ok = tot = 0; detail = []
for _, e in ev.iterrows():
    try:
        js = requests.get(f"https://finance.daum.net/api/quote/A{e.code}/days?symbolCode=A{e.code}&page=1&perPage=100&pagination=true&startDate=", headers=H, timeout=20).json()["data"]
    except Exception:
        continue
    dm = pd.DataFrame(js); dm["date"] = pd.to_datetime(dm["date"].str[:10])
    g = df[df.code == e.code].set_index("date")
    m = dm.set_index("date").join(g[["aclose", "raw_close"]], how="inner")
    if len(m) < 30: continue
    ra = (m.aclose / m.aclose.iloc[-1]).values; rd = (m.tradePrice / m.tradePrice.iloc[-1]).values
    tot += 1; good = bool(np.allclose(ra, rd, rtol=0.01)); ok += good
    detail.append({"code": e.code, "match": good})
out["adj_vs_daum"] = {"checked": tot, "match": ok, "detail": detail,
                      "note": "다음금융 최근 100거래일 비율 비교(분할·권리락이 그 안에 있을 때만 의미 있음)"}
json.dump(out, open("results/verify.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(out)
