import os, time, requests, json
K = os.environ["KRX_API_KEY"].strip(); H = {"AUTH_KEY": K}
out = {}
for name, url in [("kospi", "https://data-dbg.krx.co.kr/svc/apis/sto/stk_bydd_trd"),
                  ("idx", "https://data-dbg.krx.co.kr/svc/apis/idx/kospi_dd_trd")]:
    for d in ("20150105", "20240105"):
        t = time.time(); r = requests.get(url, headers=H, params={"basDd": d}, timeout=60)
        out[f"{name}_{d}"] = {"status": r.status_code, "sec": round(time.time() - t, 2), "len": len(r.text), "head": r.text[:150]}
print(json.dumps(out, ensure_ascii=False, indent=1))
json.dump(out, open("model/diag.json", "w"), ensure_ascii=False, indent=1)
