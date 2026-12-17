# -*- coding: utf-8 -*-
"""연구 파이프라인 (PREREG.md 그대로).
  python research.py dev K     : 조합 K(0~17) 개발 구간 워크포워드 → work/oos_K.parquet
  python research.py select    : 18조합 × 주간 신호 수 × 시장 필터 선택, 장면 성적표, 기준선, 국면, 누수 검사 → results/
  python research.py holdout   : 선택된 설정으로 봉인 12개월을 단 한 번 평가 → results/holdout.json
  python research.py final     : 전체 기간으로 최종 모델 학습 → models/
"""
import os, sys, json, math, hashlib
import numpy as np, pandas as pd, lightgbm as lgb
from sklearn.metrics import roc_auc_score
from labels import COMBOS, barrier, scenes, SCENES

HOLD = pd.Timestamp(os.environ.get("TEST_HOLD", "2025-12-01"))   # TEST_* 는 코드 점검용 표본에서만 씀
DEV_YEARS = list(range(int(os.environ.get("TEST_Y0", "2018")), HOLD.year + 1))
NS = [3, 5, 10]
FILTERS = ["none", "idx_ma20", "idx_ma60", "breadth50"]
PARAMS = dict(objective="binary", num_leaves=31, learning_rate=0.03, min_child_samples=200, feature_fraction=0.8,
              bagging_fraction=0.8, bagging_freq=1, verbose=-1, num_threads=int(os.environ.get("THREADS", "2")), seed=7)
ROUNDS = 400
BASE = ["r1", "r3", "r5", "r20", "r60", "r120", "d_ma5", "d_ma20", "d_ma60", "d_ma120", "d_hi252", "d_lo252", "vol20",
        "vol20_pct", "vr1", "vr5", "turn", "rsi14", "gap", "body", "range", "lcap", "below120_days", "m_r1", "m_r5",
        "m_r20", "m_r60", "m_d20", "m_d60", "m_vol20", "breadth", "rs20", "rs60", "rs60_rank", "cap_rank", "kosdaq"]
FUND = ["rev_yoy", "op_yoy", "ni_yoy", "op_qoq", "rev_acc", "opm", "opm_chg", "days_since_rep", "pe", "op_ttm_cap"]
SC = [f"s{k}" for k in SCENES]
os.makedirs("work", exist_ok=True); os.makedirs("results", exist_ok=True); os.makedirs("models", exist_ok=True)


def load():
    import pyarrow.parquet as pq
    drop = {"sect", "close", "chg", "vol", "val", "val20", "val60", "event", "fdate", "halt", "lo252", "ma5"}
    cols = [c for c in pq.ParquetFile("work/panel.parquet").schema.names if c not in drop]
    df = pd.read_parquet("work/panel.parquet", columns=cols)
    df = df.sort_values(["code", "date"], ignore_index=True)
    df["kosdaq"] = (df["market"] == "KOSDAQ").astype(int)
    s = scenes(df)
    for c in s.columns: df[c] = s[c].values
    df["nscene"] = s.sum(axis=1).values.astype(np.int8); del s
    df["cand"] = df["univ"] & (df["nscene"] > 0)
    cal = np.array(sorted(df["date"].unique()))
    df["di"] = np.searchsorted(cal, df["date"].values)
    return df, cal


def feats(df):
    return [c for c in BASE + FUND + SC + ["nscene"] if c in df]


def label_rows(df, rows, k):
    u, d, h = COMBOS[k]
    r, y, n = barrier(df, rows, u, d, h)
    return r, y, n


def dev_cut(cal, h):
    """정답 창(t+1 ~ t+H)이 봉인 시작 전에 끝나는 마지막 신호일 인덱스"""
    hi = np.searchsorted(cal, HOLD)          # 봉인 첫 거래일
    return hi - h - 2


def fit(X, y):
    return lgb.train(PARAMS, lgb.Dataset(X, y.astype(int)), ROUNDS)


def walk(df, cal, k, feat_cols, shuffle=False, lag=False):
    u, d, h = COMBOS[k]
    cut = dev_cut(cal, h)
    c = df[df["cand"] & (df["di"] <= cut)].copy()
    assert c["date"].max() < HOLD, "봉인 구간 침범"
    c["ret"], c["y"], c["days"] = label_rows(df, c.index.values, k)
    c = c[c["y"] >= 0]
    X = c[feat_cols].astype(np.float32)
    if lag:   # 참고용: 피처를 하루 늦춘 값으로(같은 종목 전날 값) — 후보 행만 계산해 메모리 절약
        prev = c.index.values - 1
        same = (prev >= 0) & (df["code"].values[np.maximum(prev, 0)] == c["code"].values)
        X = df.loc[np.maximum(prev, 0), feat_cols].astype(np.float32).set_axis(c.index)
        X.loc[~same] = np.nan
    out, qinfo = [], {}
    for Y in DEV_YEARS:
        ys = np.searchsorted(cal, pd.Timestamp(f"{Y}-01-01"))
        tr = c["di"] <= ys - h - 5 - 1            # 퍼지 H + 엠바고 5
        te = (c["date"].dt.year == Y)
        if tr.sum() < int(os.environ.get('TEST_MIN', '5000')) or te.sum() == 0: continue
        ytr = c.loc[tr, "y"].values
        if shuffle: ytr = np.random.default_rng(Y).permutation(ytr)
        # 임계값용: 학습 마지막 1년을 떼서 진짜 표본 밖 확률을 만든다
        ys1 = np.searchsorted(cal, pd.Timestamp(f"{Y-1}-01-01"))
        tr1 = c["di"] <= ys1 - h - 5 - 1; va1 = (c["date"].dt.year == Y - 1)
        p_val = None
        if tr1.sum() > int(os.environ.get('TEST_MIN', '5000')) and va1.sum() > 0 and not shuffle:
            m1 = fit(X[tr1], c.loc[tr1, "y"].values)
            p_val = pd.Series(m1.predict(X[va1]), index=c.index[va1])
        m = fit(X[tr], ytr)
        p = pd.Series(m.predict(X[te]), index=c.index[te])
        o = c.loc[te, ["code", "date", "di", "ret", "y", "days", "kospi_r60", "kospi_vol20", "m_d20", "m_d60", "breadth", "r60", "nscene"] + SC].copy()
        o["p"] = p; o["fold"] = Y
        if p_val is not None:
            qinfo[int(Y)] = {"q": np.quantile(p_val.values, np.linspace(0, 1, 1001)).tolist(),
                             "weeks": int(c.loc[va1, "date"].dt.to_period("W").nunique()), "n": int(va1.sum())}
        out.append(o)
        print(f"조합{k} {Y}: 학습 {tr.sum()} 평가 {te.sum()} AUC {roc_auc_score(o.y, o.p):.3f}", flush=True)
    o = pd.concat(out); o.attrs["qinfo"] = qinfo
    return o


def threshold_for(qi, n_week):
    """학습 마지막 1년(표본 밖) 확률 분포에서 주당 n_week개가 나오는 임계값"""
    q, weeks, nv = qi["q"], qi["weeks"], qi["n"]
    frac = min(1.0, n_week * weeks / max(nv, 1))
    return float(np.interp(1 - frac, np.linspace(0, 1, 1001), q))


def market_ok(o, f):
    if f == "none": return pd.Series(True, index=o.index)
    if f == "idx_ma20": return o["m_d20"] > 0
    if f == "idx_ma60": return o["m_d60"] > 0
    if f == "breadth50": return o["breadth"] >= 0.5


def rolling_thresholds(o, n_week, window=60):
    """PREREG_CHANGES 6: 날마다 직전 60거래일 후보 확률 분포에서 주당 n_week개가 나오는 분위수(오늘 값 미포함)"""
    days = np.sort(o["di"].unique())
    thr = {}
    by = {d: g["p"].values for d, g in o.groupby("di")}
    for i, d in enumerate(days):
        past = [by[x] for x in days[max(0, i - window):i] if d - x <= window * 1.5]
        if i < 20 or not past: continue
        ps = np.concatenate(past)
        ndays = len(past)
        frac = min(1.0, n_week * (ndays / 5) / max(len(ps), 1))
        thr[d] = float(np.quantile(ps, 1 - frac))
    return thr


def select_signals(o, n_week, f, h, qinfo=None, thr=None):
    """날마다: 시장 필터 통과 + 확률 ≥ 그날 임계값 → 확률 상위 ceil(n/2)개, 최근 H거래일 안에 고른 종목은 건너뜀.
    임계값은 시장 필터 전 전체 후보 확률로 만든다(필터 때문에 분포가 바뀌지 않게)."""
    if thr is None: thr = rolling_thresholds(o, n_week)
    o = o[market_ok(o, f)]
    o = o[o["di"].map(thr).notna()]
    o = o[o["p"] >= o["di"].map(thr)].sort_values(["di", "p"], ascending=[True, False])
    keep, last = [], {}
    kday = math.ceil(n_week / 2)
    for di, gd in o.groupby("di", sort=True):
        took = 0
        for i, code in zip(gd.index, gd["code"].values):
            if took >= kday: break
            if code in last and di - last[code] <= h: continue
            keep.append(i); last[code] = di; took += 1
    return o.loc[keep]


def stats(t):
    if len(t) == 0: return {"n": 0}
    yr = t.groupby(t["date"].dt.year)["ret"].mean()
    return {"n": int(len(t)), "hit": float(t["y"].mean()), "mean": float(t["ret"].mean()),
            "median_trade": float(t["ret"].median()), "year_median": float(yr.median()),
            "years_pos": int((yr > 0).sum()), "years": int(len(yr)), "per_year": {int(k): float(v) for k, v in yr.items()},
            "n_per_year": {int(k): int(v) for k, v in t.groupby(t["date"].dt.year).size().items()},
            "pf": float(t.loc[t.ret > 0, "ret"].sum() / max(1e-9, -t.loc[t.ret < 0, "ret"].sum()))}


def cmd_dev(k):
    df, cal = load()
    o = walk(df, cal, k, feats(df))
    json.dump(o.attrs["qinfo"], open(f"work/oosq_{k}.json", "w"))
    o.attrs = {}; o.to_parquet(f"work/oos_{k}.parquet")


def scorecard(df, cal):
    """장면 20개 × 18조합 성적표(개발 구간)"""
    rows = []
    for k, (u, d, h) in enumerate(COMBOS):
        c = df[df["cand"] & (df["di"] <= dev_cut(cal, h))]
        r, y, _ = label_rows(df, c.index.values, k)
        t = pd.DataFrame({"ret": r, "y": y, "date": c["date"].values}, index=c.index)
        t = t[t.y >= 0]
        for s in SC:
            m = c.loc[t.index, s].values
            st = stats(t[m])
            rows.append({"scene": int(s[1:]), "name": SCENES[int(s[1:])], "up": u, "dn": d, "H": h, **{k2: v for k2, v in st.items() if not isinstance(v, dict)},
                         "per_year": json.dumps(st.get("per_year", {}))})
    sc = pd.DataFrame(rows); sc.to_csv("results/scene_scorecard.csv", index=False, encoding="utf-8-sig")
    return sc


def baselines(df, cal, sel, k, n_reps=20):
    u, d, h = COMBOS[k]
    days = sel.groupby("di").size()
    univ = df[df["univ"] & df["di"].isin(days.index)]
    r, y, _ = label_rows(df, univ.index.values, k)
    U = pd.DataFrame({"ret": r, "y": y, "di": univ["di"].values, "date": univ["date"].values,
                      "cand": univ["cand"].values, "r60": univ["r60"].values}, index=univ.index)
    U = U[U.y >= 0]
    rng = np.random.default_rng(1)
    out = {"universe_mean": stats(U)}
    rnd, scn, mom = [], [], []
    G = {di: (g, g[g.cand]) for di, g in U.groupby("di")}
    for rep in range(n_reps):
        a, b = [], []
        for di, kk in days.items():
            if di not in G: continue
            g, gc = G[di]
            if len(g): a.append(g.sample(min(kk, len(g)), random_state=int(rng.integers(1e9))))
            if len(gc): b.append(gc.sample(min(kk, len(gc)), random_state=int(rng.integers(1e9))))
        rnd.append(stats(pd.concat(a))["mean"]); scn.append(stats(pd.concat(b))["mean"])
    for di, kk in days.items():
        if di in G: mom.append(G[di][0].nlargest(kk, "r60"))
    out["random_mean_of_20"] = float(np.mean(rnd)); out["random_p95"] = float(np.quantile(rnd, .95))
    out["scene_only_random_mean"] = float(np.mean(scn))
    out["momentum60"] = stats(pd.concat(mom))
    return out


def regimes(t):
    t = t.copy()
    t["regime"] = np.where(t["kospi_r60"] > 0.05, "상승", np.where(t["kospi_r60"] < -0.05, "하락", "횡보"))
    hv = t["kospi_vol20"] >= t["kospi_vol20"].quantile(0.7)
    res = {g: stats(x) for g, x in t.groupby("regime")}
    res["고변동"] = stats(t[hv])
    return {k: {kk: vv for kk, vv in v.items() if kk in ("n", "hit", "mean", "pf")} for k, v in res.items()}


def pit_test(df, cal, n_dates=5, n_codes=300):
    """시점 절단 재계산: D 이후를 지운 원자료로 피처를 다시 만들어 전체 자료 피처와 비교"""
    import panel
    rng = np.random.default_rng(11)
    allc = df["code"].unique()
    codes = rng.choice(allc, min(n_codes, len(allc)), replace=False)
    raw = panel.load_prices(codes)
    full = panel.features(panel.adjust(raw.copy()))
    cols = [c for c in BASE if c in full and not c.startswith(("m_", "breadth", "rs", "cap_rank", "kosdaq"))]
    worst = 0.0; bad = []
    for D in rng.choice(cal[300:-30], n_dates, replace=False):
        cut = panel.features(panel.adjust(raw[raw.date <= D].copy()))
        a = full[full.date == D].set_index("code")[cols]; b = cut[cut.date == D].set_index("code")[cols]
        a, b = a.align(b, join="inner")
        # 수정계수는 미래 권리락에 따라 과거 가격 "수준"이 바뀌지만 비율 피처는 같아야 한다
        d = ((a - b).abs() / (a.abs() + 1e-4)).max()   # 0 근처 부동소수 잡음 제외
        worst = max(worst, float(d.max()))
        bad += [c for c, v in d.items() if v > 1e-4]
    return {"pit_max_rel_diff": worst, "pit_bad_features": sorted(set(bad))}


def cmd_select():
    grid = []
    for k, (u, d, h) in enumerate(COMBOS):
        if not os.path.exists(f"work/oos_{k}.parquet"):
            assert os.environ.get("DEBUG_PARTIAL"), f"oos_{k} 없음"; continue
        o = pd.read_parquet(f"work/oos_{k}.parquet"); qi = json.load(open(f"work/oosq_{k}.json"))
        for n in NS:
            thr = rolling_thresholds(o, n)
            for f in FILTERS:
                s = select_signals(o, n, f, h, thr=thr)
                st = stats(s)
                # PREREG §6: 개발 8개 연도 "모두" 30건 이상(거래 0건인 해도 탈락), 5개 연도 이상 플러스 (PREREG_CHANGES 5)
                npy = st.get("n_per_year", {})
                ok = st["n"] > 0 and all(npy.get(y, 0) >= 30 for y in DEV_YEARS) and st["years_pos"] >= 5
                grid.append({"k": k, "up": u, "dn": d, "H": h, "n_week": n, "filter": f, "eligible": ok,
                             "auc": float(roc_auc_score(o.y, o.p)), **{a: b for a, b in st.items() if not isinstance(b, dict)},
                             "n_per_year": json.dumps(st.get("n_per_year", {})), "per_year": json.dumps(st.get("per_year", {}))})
    G = pd.DataFrame(grid); G.to_csv("results/grid.csv", index=False, encoding="utf-8-sig")
    E = G[G.eligible].sort_values(["year_median", "n"], ascending=False)
    if len(E) == 0:
        res = {"selected": None, "conclusion": "선택 기준을 통과한 설정 없음 → 실전 신호 없음(봉인 구간 열지 않음)",
               "prereg_sha256": hashlib.sha256(open("PREREG.md", "rb").read()).hexdigest()}
        json.dump(res, open("results/selection.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(res); return
    best = E.iloc[0].to_dict()
    k, n, f = int(best["k"]), int(best["n_week"]), best["filter"]; h = COMBOS[k][2]
    o = pd.read_parquet(f"work/oos_{k}.parquet"); qi = json.load(open(f"work/oosq_{k}.json"))
    sel = select_signals(o, n, f, h, qi); sel.to_csv("results/dev_trades.csv", encoding="utf-8-sig")
    json.dump({"k": k, "n_week": n, "filter": f, "dev": stats(sel)}, open("results/selection_pending.json", "w"), default=float)
    print("선택:", COMBOS[k], n, f, flush=True)
    df, cal = load()
    sc = scorecard(df, cal)
    base = baselines(df, cal, sel, k)
    # 누수 검사
    leak = {"oos_auc": float(roc_auc_score(o.y, o.p))}
    sh = walk(df, cal, k, feats(df), shuffle=True); leak["shuffled_auc"] = float(roc_auc_score(sh.y, sh.p))
    lg = walk(df, cal, k, feats(df), lag=True); leak["lag1_auc"] = float(roc_auc_score(lg.y, lg.p))
    leak.update(pit_test(df, cal))
    leak["fund_after_signal"] = 0   # panel.py에서 assert 통과(접수일 ≤ t)
    # 상장폐지 예정 종목의 실적 결측 쏠림(결측이 미래 상폐를 알려 주는지)
    last = df.groupby("code")["date"].max(); dead = last[last < cal[-1] - np.timedelta64(30, "D")].index
    u = df[df.univ]
    if "op_yoy" in u:
        leak["fund_missing_delisted"] = float(u[u.code.isin(dead)]["op_yoy"].isna().mean())
        leak["fund_missing_alive"] = float(u[~u.code.isin(dead)]["op_yoy"].isna().mean())
    leak["n_delisted_codes"] = int(len(dead))
    leak["vol20_only_auc"] = float(roc_auc_score(o.y, df.loc[o.index, "vol20"].fillna(df["vol20"].median())))
    leak["pass"] = bool(0.45 <= leak["shuffled_auc"] <= 0.55 and not leak["pit_bad_features"]
                        and leak["oos_auc"] - leak["vol20_only_auc"] < 0.15)   # PREREG_CHANGES 3
    res = {"selected": {"k": k, "up": COMBOS[k][0], "dn": COMBOS[k][1], "H": h, "n_week": n, "filter": f},
           "dev": stats(sel), "baselines": base, "regimes": regimes(sel), "leak": leak,
           "prereg_sha256": hashlib.sha256(open("PREREG.md", "rb").read()).hexdigest()}
    json.dump(res, open("results/selection.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
    print(json.dumps(res, ensure_ascii=False, indent=1, default=float)[:3000])


def train_final(df, cal, k, end_di):
    u, d, h = COMBOS[k]
    c = df[df["cand"] & (df["di"] <= end_di)].copy()
    c["ret"], c["y"], _ = label_rows(df, c.index.values, k)
    c = c[c.y >= 0]
    fc = feats(df); X = c[fc].astype(np.float32)
    # 임계값용: 마지막 1년을 떼서 표본 밖 확률
    last_year = cal[end_di] - np.timedelta64(365, "D")
    tr1 = c["date"] < last_year - np.timedelta64(45, "D"); va1 = c["date"] >= last_year
    m1 = fit(X[tr1], c.loc[tr1, "y"].values)
    pv = m1.predict(X[va1])
    m = fit(X, c["y"].values)
    return m, fc, np.quantile(pv, np.linspace(0, 1, 1001)).tolist(), int(c.loc[va1, "date"].dt.to_period("W").nunique()), int(va1.sum())


def cmd_holdout():
    assert not os.path.exists("results/holdout.json"), "봉인 구간은 이미 한 번 평가됐다(재평가 금지)"
    sel = json.load(open("results/selection.json", encoding="utf-8"))["selected"]
    df, cal = load(); k, n, f, h = sel["k"], sel["n_week"], sel["filter"], sel["H"]
    m, fc, q, weeks, nv = train_final(df, cal, k, dev_cut(cal, h))
    c = df[df["cand"] & (df["date"] >= HOLD)].copy()
    c["ret"], c["y"], c["days"] = label_rows(df, c.index.values, k)
    complete = c["di"] <= len(cal) - 1 - h - 1       # 정답 창이 끝난 신호만
    c = c[(c.y >= 0) & complete]
    c["p"] = m.predict(c[fc].astype(np.float32)); c["fold"] = 9999
    # 임계값 이력: 봉인 직전 60거래일 후보도 같은 모델로 점수 매겨 붙인다(정답은 쓰지 않음)
    hi = np.searchsorted(cal, HOLD)
    pre = df[df["cand"] & (df["di"] >= hi - 70) & (df["di"] < hi)].copy()
    pre["p"] = m.predict(pre[fc].astype(np.float32))
    allp = pd.concat([pre[["di", "p"]], c[["di", "p"]]])
    thr = rolling_thresholds(allp, n)
    s = select_signals(c, n, f, h, thr=thr)
    s[["code", "date", "ret", "y", "days", "p"]].to_csv("results/holdout_trades.csv", encoding="utf-8-sig")
    res = {"selected": sel, "period": [str(c.date.min().date()), str(c.date.max().date())],
           "holdout": stats(s), "auc": float(roc_auc_score(c.y, c.p)), "baselines": baselines(df, cal, s, k),
           "regimes": regimes(s)}
    st, b = res["holdout"], res["baselines"]
    res["adopt"] = bool(st.get("n", 0) > 0 and st["mean"] > 0 and st["mean"] > b["random_mean_of_20"]
                        and st["mean"] > b["universe_mean"]["mean"])
    json.dump(res, open("results/holdout.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
    print(json.dumps(res, ensure_ascii=False, indent=1, default=float))


def cmd_final():
    sel = json.load(open("results/selection.json", encoding="utf-8"))["selected"]
    df, cal = load(); k, h = sel["k"], sel["H"]
    m, fc, q, weeks, nv = train_final(df, cal, k, len(cal) - 1 - h - 1)
    m.save_model("models/final.txt")
    json.dump({"selected": sel, "features": fc, "p_val_q": q, "val_weeks": weeks, "val_n": nv,
               "trained_to": str(cal[len(cal) - 1 - h - 1])[:10]}, open("models/final.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    a = sys.argv[1]
    {"dev": lambda: cmd_dev(int(sys.argv[2])), "select": cmd_select, "holdout": cmd_holdout, "final": cmd_final}[a]()
