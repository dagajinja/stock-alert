# -*- coding: utf-8 -*-
"""KRX 일별 원자료 → 수정주가 패널 + 피처 + 실적(공시일 기준) + 지수/시장 폭.
결과: work/panel.parquet (종목×일, 정답 계산·장면·모델이 함께 쓴다)"""
import glob, os
import numpy as np, pandas as pd

DATA = os.environ.get("MODEL_DATA", "data")
os.makedirs("work", exist_ok=True)


def load_prices(codes=None):
    flt = [("code", "in", list(codes))] if codes is not None else None
    df = pd.concat([pd.read_parquet(f, filters=flt) for f in sorted(glob.glob(f"{DATA}/krx_*.parquet"))], ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    df = df.drop_duplicates(["code", "date"]).sort_values(["code", "date"], ignore_index=True)
    # 거래정지일: 시가·고가·저가가 0 → 종가로 채우고 표시
    df["halt"] = (df["vol"].fillna(0) <= 0) | (df["open"].fillna(0) <= 0)
    for c in ("open", "high", "low"):
        df.loc[df[c].fillna(0) <= 0, c] = df["close"]
    return df


def adjust(df):
    """수정계수: 기준가(종가−전일대비) ÷ 전날 실제 종가. 0.5% 넘게 다르면 권리락·분할."""
    prev_close = df.groupby("code")["close"].shift(1)
    base = df["close"] - df["chg"]
    f = (base / prev_close).where(prev_close > 0)
    f = f.where((f - 1).abs() > 0.005, 1.0).fillna(1.0).clip(0.02, 50)
    df["event"] = f != 1.0
    # t일의 계수는 t일 이전 가격 전체에 곱한다 → 뒤에서부터 누적곱(자기 자신 제외)
    rev = f[::-1].groupby(df["code"][::-1]).cumprod()[::-1]
    mult = (rev / f)
    for c in ("open", "high", "low", "close"):
        df["a" + c] = df[c] * mult
    df["raw_close"] = df["close"]
    return df.drop(columns=["open", "high", "low"])


def rsi(s, n=14):
    d = s.diff(); up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def features(df):
    g = df.groupby("code", sort=False)
    c, h, l, v = df["aclose"], df["ahigh"], df["alow"], df["val"]
    gc = g["aclose"]
    df["age"] = g.cumcount()
    for n in (1, 3, 5, 20, 60, 120):
        df[f"r{n}"] = gc.pct_change(n, fill_method=None)
    for n in (5, 20, 60, 120):
        df[f"ma{n}"] = gc.transform(lambda s: s.rolling(n, min_periods=n).mean())
        df[f"d_ma{n}"] = c / df[f"ma{n}"] - 1
    df["ma20_prev"] = g["ma20"].shift(1); df["ma60_prev"] = g["ma60"].shift(1)
    df["ma120_prev"] = g["ma120"].shift(1)
    df["hi20_prev"] = g["ahigh"].transform(lambda s: s.rolling(20, min_periods=20).max().shift(1))
    df["hi252_prev"] = g["ahigh"].transform(lambda s: s.rolling(252, min_periods=120).max().shift(1))
    df["lo252"] = g["alow"].transform(lambda s: s.rolling(252, min_periods=120).min())
    df["d_hi252"] = c / df["hi252_prev"] - 1
    df["d_lo252"] = c / df["lo252"] - 1
    lr = np.log(c).groupby(df["code"]).diff().round(10)   # 수정계수 스케일과 무관하게 같은 값(시점 절단 검사)
    df["vol20"] = lr.groupby(df["code"]).transform(lambda s: s.rolling(20, min_periods=15).std())
    df["vol20_pct"] = df.groupby("code")["vol20"].transform(lambda s: s.rolling(120, min_periods=60).rank(pct=True))
    df["val5"] = g["val"].transform(lambda s: s.rolling(5, min_periods=5).mean())
    df["val20"] = g["val"].transform(lambda s: s.rolling(20, min_periods=20).mean())
    df["val60"] = g["val"].transform(lambda s: s.rolling(60, min_periods=40).mean())
    df["vr1"] = v / df.groupby("code")["val60"].shift(1)
    df["vr5"] = df["val5"] / df["val60"]
    df["turn"] = df["val20"] / df["cap"]
    df["rsi14"] = gc.transform(rsi)
    df["gap"] = df["aopen"] / g["aclose"].shift(1) - 1
    df["body"] = df["aclose"] / df["aopen"] - 1
    df["range"] = (h - l) / c
    df["down3"] = (g["r1"].transform(lambda s: (s < 0).astype(float).rolling(3).sum()) == 3)
    df["down3_prev"] = g["down3"].shift(1).fillna(False).astype(bool)
    df["bb_up"] = df["ma20"] + 2 * gc.transform(lambda s: s.rolling(20, min_periods=20).std())
    df["lcap"] = np.log(df["cap"].clip(lower=1))
    df["below120_days"] = g["d_ma120"].transform(lambda s: (s < 0).astype(float).rolling(60, min_periods=60).sum())
    return shrink(df.drop(columns=["fluc", "shares", "val5"], errors="ignore"))


KEEP64 = ("aopen", "ahigh", "alow", "aclose")


def shrink(df):
    for c in df.columns:
        if df[c].dtype == np.float64 and c not in KEEP64:
            df[c] = df[c].astype(np.float32)
    return df


def index_features(df):
    # 시장 지수는 학습·실전 모두 같은 방식으로: 전 종목 시총가중(전날 시총) 수익률로 만든다(PREREG_CHANGES 1번)
    if True:
        t = df.loc[~df.halt, ["code", "date", "market", "cap", "r1"]].copy(); t["w"] = t.groupby("code")["cap"].shift(1)
        t = t.dropna(subset=["w", "r1"])
        idx = (t.assign(x=t.r1 * t.w).groupby(["market", "date"])[["x", "w"]].sum().reset_index())
        idx["ret"] = idx.x / idx.w
        idx["close"] = idx.groupby("market")["ret"].transform(lambda s: (1 + s).cumprod())
        idx = idx.rename(columns={"market": "index"})[["date", "index", "close"]]
    idx["date"] = pd.to_datetime(idx["date"]); idx = idx.sort_values(["index", "date"])
    gi = idx.groupby("index")["close"]
    idx["m_r1"] = gi.pct_change(); idx["m_r5"] = gi.pct_change(5); idx["m_r20"] = gi.pct_change(20)
    idx["m_r60"] = gi.pct_change(60)
    idx["m_d20"] = idx["close"] / gi.transform(lambda s: s.rolling(20).mean()) - 1
    idx["m_d60"] = idx["close"] / gi.transform(lambda s: s.rolling(60).mean()) - 1
    idx["m_vol20"] = gi.transform(lambda s: np.log(s).diff().rolling(20).std())
    m = idx.rename(columns={"index": "market"}).set_index(["date", "market"])
    key = pd.MultiIndex.from_arrays([df["date"], df["market"]])
    for col in ("m_r1", "m_r5", "m_r20", "m_r60", "m_d20", "m_d60", "m_vol20"):
        df[col] = m[col].reindex(key).values.astype(np.float32)
    df["breadth"] = (df["d_ma20"] > 0).groupby([df["date"], df["market"]]).transform("mean")
    df["rs20"] = df["r20"] - df["m_r20"]; df["rs60"] = df["r60"] - df["m_r60"]
    df["rs60_rank"] = df.groupby("date")["rs60"].rank(pct=True)
    df["cap_rank"] = df.groupby("date")["cap"].rank(pct=True)
    # 코스피 국면(전 종목 공통)
    k = idx[idx["index"] == "KOSPI"].set_index("date")
    df["kospi_r60"] = k["m_r60"].reindex(df["date"]).values.astype(np.float32)
    df["kospi_vol20"] = k["m_vol20"].reindex(df["date"]).values.astype(np.float32)
    return df


def fundamentals(df):
    """DART 분기 실적 → 접수일 기준으로 종목·날짜에 붙인다(asof, 접수일 ≤ t)."""
    fp, cp = f"{DATA}/dart_fin.parquet", f"{DATA}/dart_corp.parquet"
    if not (os.path.exists(fp) and os.path.exists(cp)):
        print("DART 자료 없음 — 실적 피처 생략"); return df
    fin, corp = pd.read_parquet(fp), pd.read_parquet(cp)
    # 회사 ↔ 종목코드: 상장사는 stock_code, 상장폐지사는 KRX 이름(유일 매칭)으로
    names = df.groupby("code")["name"].last().reset_index()
    m1 = corp[corp.stock_code != ""][["corp_code", "stock_code"]].rename(columns={"stock_code": "code"})
    nolist = corp[corp.stock_code == ""]
    uniq = nolist.groupby("corp_name").filter(lambda x: len(x) == 1)
    m2 = names[~names.code.isin(m1.code)].merge(uniq, left_on="name", right_on="corp_name")[["corp_code", "code"]]
    cmap = pd.concat([m1, m2]).drop_duplicates("corp_code")
    num = lambda s: pd.to_numeric(s.astype(str).str.replace(",", "").str.strip(), errors="coerce")
    fin["cur"], fin["cum"] = num(fin["cur"]), num(fin["cum"])
    fin = fin.sort_values("fs").drop_duplicates(["corp_code", "year", "rc", "acc"], keep="first")  # CFS 우선
    q = {"11013": 1, "11012": 2, "11014": 3, "11011": 4}
    fin["q"] = fin["rc"].map(q)
    fin["rdate"] = pd.to_datetime(fin["rcept_no"].astype(str).str[:8], errors="coerce")
    w = fin.pivot_table(index=["corp_code", "year", "q"], columns="acc", values="cur", aggfunc="first")
    wc = fin.pivot_table(index=["corp_code", "year", "q"], columns="acc", values="cum", aggfunc="first")
    rd = fin.groupby(["corp_code", "year", "q"])["rdate"].max()
    w = w.join(rd).reset_index()
    # 4분기 = 연간(사업보고서 thstrm) − 3분기 누적
    c3 = wc.reset_index(); c3 = c3[c3.q == 3].set_index(["corp_code", "year"])
    for a in ("rev", "op", "ni"):
        if a not in w: w[a] = np.nan
        m4 = w.q == 4
        key = list(zip(w.loc[m4, "corp_code"], w.loc[m4, "year"]))
        cum3 = c3[a].reindex(key).values if a in c3 else np.nan
        w.loc[m4, a] = w.loc[m4, a].values - cum3
    w = w.sort_values(["corp_code", "year", "q"])
    gw = w.groupby("corp_code")
    for a in ("rev", "op", "ni"):
        w[a + "_yoy"] = (w[a] - gw[a].shift(4)) / gw[a].shift(4).abs()
        w[a + "_qoq"] = (w[a] - gw[a].shift(1)) / gw[a].shift(1).abs()
    w["rev_acc"] = w["rev_yoy"] - gw["rev_yoy"].shift(1)
    w["opm"] = w["op"] / w["rev"]; w["opm_chg"] = w["opm"] - gw["opm"].shift(4)
    w["turn_pos"] = (w["op"] > 0) & (gw["op"].shift(4) <= 0)
    w["ni_ttm"] = gw["ni"].transform(lambda s: s.rolling(4, min_periods=4).sum())
    w["op_ttm"] = gw["op"].transform(lambda s: s.rolling(4, min_periods=4).sum())
    w = w.merge(cmap, on="corp_code").dropna(subset=["rdate"])
    cols = ["rev_yoy", "op_yoy", "ni_yoy", "op_qoq", "rev_acc", "opm", "opm_chg", "turn_pos", "ni_ttm", "op_ttm", "op"]
    w = w[["code", "rdate"] + cols].sort_values("rdate")
    for col in ("rev_yoy", "op_yoy", "ni_yoy", "op_qoq", "rev_acc"):
        w[col] = w[col].clip(-5, 20)
    keys = df[["code", "date"]].reset_index().sort_values("date")
    w["turn_pos"] = w["turn_pos"].astype(float)
    a = pd.merge_asof(keys, w.rename(columns={"rdate": "fdate"}), left_on="date", right_on="fdate", by="code",
                      direction="backward").set_index("index").reindex(df.index)   # 접수일 ≤ t 만 붙는다
    assert (a["fdate"].isna() | (a["fdate"] <= a["date"])).all(), "실적 누수"
    for col in cols + ["fdate"]:
        df[col] = a[col].values if col == "fdate" else a[col].values.astype(np.float32)
    del a, keys
    df["days_since_rep"] = (df["date"] - df["fdate"]).dt.days
    df["pe"] = df["cap"] / df["ni_ttm"].where(df["ni_ttm"] > 0)
    df["pe"] = 1 / df["pe"]   # 이익수익률(음수·0 처리 쉬움)
    df["op_ttm_cap"] = df["op_ttm"] / df["cap"]
    return df


def universe(df):
    common = df["code"].str[-1].eq("0") & ~df["name"].str.contains("스팩|리츠|REIT", na=False)
    bad = df["sect"].fillna("").str.contains("관리|정리|환기|주의|SPAC")
    return (common & ~bad & ~df["halt"] & (df["age"] >= 120) & (df["raw_close"] >= 2000)
            & (df["cap"] >= 5e10) & (df["val20"] >= 2e9))


def build():
    df = load_prices(); print("원자료", len(df), df.code.nunique(), "종목", df.date.min(), df.date.max(), flush=True)
    df = adjust(df); df = features(df); print("피처", flush=True)
    df = index_features(df); df = fundamentals(df)
    df["univ"] = universe(df)
    print("유니버스 행", int(df.univ.sum()))
    df = shrink(df)
    df.to_parquet("work/panel.parquet", index=False)
    return df


if __name__ == "__main__":
    build()
