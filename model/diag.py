# 진단 + 복구(2026-12-18): 장중 릴레이의 재시도 창(12:00)이 끝난 뒤, GitHub 러너에서 '가상 2억 계좌'만 다시 계산한다.
# model/paper/state.json의 acct_error가 있으면 live.py는 계좌만 다시 계산하는 경로로 간다(모의 운용 신호는 다시 만들지 않음).
# 결과(성공 여부, 출력 끝부분, 캐시 상태)를 model/diag.json에 남기고, 성공하면 model/paper도 함께 커밋되게 스테이징한다.
import os, sys, json, subprocess, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
out = {"at": dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")}
r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pandas", "pyarrow", "numpy", "numba", "lightgbm", "scikit-learn"],
                   capture_output=True, text=True)
out["pip"] = r.returncode
r = subprocess.run([sys.executable, os.path.join(HERE, "live.py")], capture_output=True, text=True, timeout=2400, cwd=ROOT,
                   env={**os.environ, "PAPER_FINAL": "1", "PYTHONUNBUFFERED": "1"})
keep = lambda s: [x for x in s.splitlines() if x.strip() and "Warning" not in x and "s.columns" not in x and "nscene" not in x
                  and "np.sort" not in x and "searchsorted" not in x]
out["code"] = r.returncode
out["stdout_tail"] = keep(r.stdout)[-25:]
out["stderr_tail"] = keep(r.stderr)[-40:]
cache = os.path.join(HERE, "live_cache")
out["cache"] = {f: os.path.getsize(os.path.join(cache, f)) for f in sorted(os.listdir(cache))} if os.path.isdir(cache) else None
try:
    st = json.load(open(os.path.join(HERE, "paper", "state.json"), encoding="utf-8"))
    out["acct_error"] = st.get("acct_error")
except Exception as e:
    out["acct_error"] = f"state 읽기 실패 {e}"
out["acct19_exists"] = os.path.exists(os.path.join(HERE, "paper", "acct19.json"))
json.dump(out, open(os.path.join(HERE, "diag.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False, indent=1))
if out["acct19_exists"] and not out["acct_error"]:
    subprocess.run(["git", "add", "model/paper"], cwd=ROOT)
