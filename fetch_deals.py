"""
阿傑的世界 — 低價機票雷達 資料抓取腳本（只用 Python 標準函式庫）

用法：
  python fetch_deals.py --demo        產生示範資料（不需 API 金鑰），先看網頁長相
  python fetch_deals.py               抓真實價格（需設定環境變數 TP_TOKEN）

資料來源：Travelpayouts / Aviasales Data API（免費申請：https://www.travelpayouts.com/）
  申請後到「Profile → API token」複製 token，然後：
    PowerShell:  $env:TP_TOKEN = "你的token"; python fetch_deals.py
  注意：這是「別人搜尋過的快取價格」，冷門航線（例如部分台中航線）可能資料較少。

輸出：
  data/deals.json   目前達標低價（給程式用）
  data/deals.js     同內容，包成 window.DEALS，讓 index.html 直接雙擊開啟也能讀
  data/history.json 每條航線觀察過的價格（用來算「平常低價」）
  data/state.json   每組低價第一次出現時間、已消失低價的存活紀錄
"""
import argparse
import json
import os
import random
import statistics
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))  # 台北時間
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

ORIGINS = {
    "RMQ": "台中",
    "TPE": "桃園",
    "KHH": "高雄",
}

# 監控航線：(出發, 目的地, 城市, 國家)。台中航線請依實際有開的直飛航班調整。
ROUTES = [
    # ── 台中出發 ──
    ("RMQ", "HKG", "香港", "香港"),
    ("RMQ", "MFM", "澳門", "澳門"),
    ("RMQ", "NRT", "東京成田", "日本"),
    ("RMQ", "KIX", "大阪關西", "日本"),
    ("RMQ", "OKA", "沖繩", "日本"),
    ("RMQ", "ICN", "首爾仁川", "韓國"),
    ("RMQ", "BKK", "曼谷", "泰國"),
    ("RMQ", "SGN", "胡志明市", "越南"),
    ("RMQ", "HAN", "河內", "越南"),
    ("RMQ", "DAD", "峴港", "越南"),
    ("RMQ", "PVG", "上海浦東", "中國大陸"),
    # ── 桃園出發 ──
    ("TPE", "NRT", "東京成田", "日本"),
    ("TPE", "KIX", "大阪關西", "日本"),
    ("TPE", "OKA", "沖繩", "日本"),
    ("TPE", "ICN", "首爾仁川", "韓國"),
    ("TPE", "PUS", "釜山", "韓國"),
    ("TPE", "BKK", "曼谷", "泰國"),
    ("TPE", "SGN", "胡志明市", "越南"),
    ("TPE", "MNL", "馬尼拉", "菲律賓"),
    ("TPE", "KUL", "吉隆坡", "馬來西亞"),
    ("TPE", "SIN", "新加坡", "新加坡"),
    ("TPE", "PVG", "上海浦東", "中國大陸"),
    # ── 高雄出發 ──
    ("KHH", "NRT", "東京成田", "日本"),
    ("KHH", "KIX", "大阪關西", "日本"),
    ("KHH", "ICN", "首爾仁川", "韓國"),
    ("KHH", "MNL", "馬尼拉", "菲律賓"),
    ("KHH", "SGN", "胡志明市", "越南"),
    ("KHH", "KUL", "吉隆坡", "馬來西亞"),
]

THRESHOLD = 0.90        # 低於平常低價 9 折才上榜
MIN_NIGHTS, MAX_NIGHTS = 2, 7
MONTHS_AHEAD = 6
HISTORY_DAYS = 60       # 平常低價用最近 60 天觀察值
MIN_SAMPLES = 15        # 樣本太少就不判斷
DEFAULT_AVG_LIFE_H = 9  # 還沒有消失紀錄時的預設平均存活（小時）


def now():
    return datetime.now(TZ)


def load(name, default):
    p = os.path.join(DATA, name)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return default


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def month_list(n):
    d = date.today().replace(day=1)
    out = []
    for _ in range(n):
        out.append(d.strftime("%Y-%m"))
        d = (d + timedelta(days=32)).replace(day=1)
    return out


# ───────────────────────── 抓價 ─────────────────────────
def fetch_route(token, o, d):
    """回傳 [{dep, ret, price, airline, link}]，直飛來回、TWD。"""
    results = []
    for m in month_list(MONTHS_AHEAD):
        q = urllib.parse.urlencode({
            "origin": o, "destination": d, "departure_at": m,
            "one_way": "false", "direct": "true", "currency": "twd",
            "sorting": "price", "limit": 200, "token": token,
        })
        url = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates?" + q
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                js = json.load(r)
        except Exception as e:  # noqa: BLE001
            print(f"  ! {o}-{d} {m}: {e}", file=sys.stderr)
            continue
        for it in js.get("data", []):
            if not it.get("return_at"):
                continue
            dep = it["departure_at"][:10]
            ret = it["return_at"][:10]
            nights = (date.fromisoformat(ret) - date.fromisoformat(dep)).days
            if not (MIN_NIGHTS <= nights <= MAX_NIGHTS):
                continue
            results.append({
                "dep": dep, "ret": ret, "price": int(it["price"]),
                "airline": it.get("airline", ""),
                "link": "https://www.aviasales.com" + it["link"] if it.get("link") else "",
            })
    return results


def demo_fares(o, d):
    """示範用假價格：每條航線一個基準價，隨機產生幾十組來回。"""
    base = {"HKG": 6500, "MFM": 6000, "NRT": 12500, "KIX": 11000, "OKA": 7800,
            "ICN": 9000, "PUS": 7300, "BKK": 9500, "SGN": 8500, "HAN": 8200,
            "DAD": 8800, "PVG": 9000, "MNL": 5600, "KUL": 8500, "SIN": 10500}[d]
    if o == "RMQ":
        base = int(base * 1.05)
    airlines = {"HKG": "HX", "MFM": "NX", "NRT": "IT", "KIX": "IT", "OKA": "MM",
                "ICN": "TW", "PUS": "BX", "BKK": "FD", "SGN": "VJ", "HAN": "VJ",
                "DAD": "VJ", "PVG": "MU", "MNL": "5J", "KUL": "AK", "SIN": "TR"}
    rnd = random.Random(f"{o}{d}{now():%Y%m%d%H}")
    out = []
    for _ in range(20):
        dep = date.today() + timedelta(days=rnd.randint(4, 150))
        n = rnd.randint(MIN_NIGHTS, MAX_NIGHTS)
        f = rnd.gauss(1.0, 0.09)
        if rnd.random() < 0.05:
            f = rnd.uniform(0.55, 0.85)  # 偶爾的超殺價
        out.append({"dep": dep.isoformat(), "ret": (dep + timedelta(days=n)).isoformat(),
                    "price": int(base * max(f, 0.5) / 10) * 10 + 7,
                    "airline": airlines[d], "link": ""})
    return out


def demo_history(o, d):
    base = demo_fares(o, d)
    mid = statistics.median(f["price"] for f in base)
    t0 = now()
    return [{"t": (t0 - timedelta(days=random.randint(1, 50))).isoformat(),
             "p": int(mid * random.gauss(1.0, 0.1))} for _ in range(80)]


# ───────────────────────── 計算 ─────────────────────────
def percentile(vals, q):
    vals = sorted(vals)
    k = (len(vals) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def tier(ratio):
    if ratio < 0.80:
        return "rare", "罕見低價"
    if ratio < 0.85:
        return "very", "很低"
    if ratio <= 0.90:
        return "low", "低價"
    return "fair", "低於行情"   # 只有 SerpApi 會出現：低於 Google 一般價格區間，但不到九折


# ───────────────────────── SerpApi（Google Flights）─────────────────────────
# 每次搜尋 = 一條航線 × 一組固定日期，免費額度很少，所以只給台中用，並限制每天次數。
SERP_ORIGINS = {"RMQ"}
SERP_DAILY = int(os.environ.get("SERPAPI_DAILY", "3"))  # 免費 100 次/月 ≈ 每天 3 次
SERP_DATES_PER_ROUTE = 4      # 每條航線看幾組週末
SERP_CACHE_DAYS = 10          # 查過的結果保留幾天，之後重查
SERP_THRESHOLD = 1.0          # 低於 Google「一般價格區間」下限才上榜


def serp_candidates():
    """週五出發、週一回（3 晚），往後第 1、3、5、7 週的週末。日期在外圈，讓每條航線輪流先被查到。"""
    today = date.today()
    fri = today + timedelta(days=(4 - today.weekday()) % 7)
    out = []
    for i in range(SERP_DATES_PER_ROUTE):
        dep = fri + timedelta(weeks=1 + i * 2)
        ret = dep + timedelta(days=3)
        for o, d, _, _ in ROUTES:
            if o in SERP_ORIGINS:
                out.append((o, d, dep.isoformat(), ret.isoformat()))
    return out


def serp_search(api_key, o, d, dep, ret):
    q = urllib.parse.urlencode({
        "engine": "google_flights", "departure_id": o, "arrival_id": d,
        "outbound_date": dep, "return_date": ret, "type": 1, "stops": 1,  # 1 = 只要直飛
        "currency": "TWD", "hl": "zh-tw", "gl": "tw", "api_key": api_key,
    })
    with urllib.request.urlopen("https://serpapi.com/search.json?" + q, timeout=90) as r:
        js = json.load(r)
    if js.get("error"):
        raise RuntimeError(js["error"])
    flights = [f for f in js.get("best_flights", []) + js.get("other_flights", []) if f.get("price")]
    pi = js.get("price_insights", {})
    res = {"price": None, "airline": "", "typical": pi.get("typical_price_range"),
           "level": pi.get("price_level"), "t": now().isoformat(),
           "link": js.get("search_metadata", {}).get("google_flights_url", "")}
    if flights:
        best = min(flights, key=lambda f: f["price"])
        segs = best.get("flights", [])
        res["price"] = int(best["price"])
        res["airline"] = segs[0].get("airline", "") if segs else ""
    return res


def run_serp(api_key, state):
    today = date.today().isoformat()
    cache = load("serp_cache.json", {})
    cache = {k: v for k, v in cache.items()
             if v["dep"] > today and (now() - datetime.fromisoformat(v["t"])).days < SERP_CACHE_DAYS}
    used = state.get("serp_used", {}).get(today, 0)
    cands = serp_candidates()
    cands.sort(key=lambda c: cache.get("|".join(c), {}).get("t", ""))  # 沒查過的優先，再來是最舊的
    for o, d, dep, ret in cands:
        if used >= SERP_DAILY:
            break
        try:
            r = serp_search(api_key, o, d, dep, ret)
        except Exception as e:  # noqa: BLE001
            if "returned any results" not in str(e):
                print(f"  ! SerpApi {o}-{d} {dep}: {e}", file=sys.stderr)
                break
            # 這天沒有直飛：記下來（也算一次額度），換下一組
            r = {"price": None, "airline": "", "typical": None, "level": None,
                 "t": now().isoformat(), "link": ""}
        used += 1
        cache[f"{o}|{d}|{dep}|{ret}"] = {"o": o, "d": d, "dep": dep, "ret": ret, **r}
        print(f"  SerpApi {o}-{d} {dep}→{ret}: {r['price']}（一般 {r['typical']}）")
    state["serp_used"] = {today: used}
    save("serp_cache.json", cache)
    print(f"· SerpApi 今天已用 {used}/{SERP_DAILY} 次，快取 {len(cache)}/{len(cands)} 組日期")
    return cache


def heat(ratio, alive_h, avg_h):
    # 折扣分 60：9 折=20、8 折=40、7 折=60
    disc = max(0.0, min(60.0, (0.9 - ratio) * 200 + 20))
    # 存活分 40：活越短越熱；還活著時上限 32
    rel = alive_h / avg_h if avg_h else 1
    surv = max(0.0, min(40.0, 40 - rel * 20))
    surv = min(surv, 32.0)
    score = round(disc + surv)
    label = "超熱" if score >= 75 else "很熱" if score >= 58 else "溫熱" if score >= 42 else "還好"
    return score, round(disc), round(surv), label


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="產生示範資料，不打 API")
    args = ap.parse_args()

    token = os.environ.get("TP_TOKEN", "")
    serp_key = os.environ.get("SERPAPI_KEY", "")
    if not args.demo and not token and not serp_key:
        sys.exit("沒有設定 TP_TOKEN 或 SERPAPI_KEY。先用 --demo 看示範，或參考 README 申請金鑰。")

    t = now()
    history = load("history.json", {})
    state = load("state.json", {"seen": {}, "gone": []})
    if args.demo:
        state = {"seen": {}, "gone": [{"key": "x", "life_h": random.uniform(4, 14)} for _ in range(10)]}
        history = {}

    deals, cutoff = [], t - timedelta(days=HISTORY_DAYS)
    alive_keys = set()

    def add_deal(o, d, city, country, f, usual_low, usual_rng, ratio, src):
        rk = f"{o}-{d}"
        key = f"{rk}|{f['dep']}|{f['ret']}|{f['price']}"
        alive_keys.add(key)
        first = state["seen"].setdefault(key, t.isoformat())
        if args.demo:
            first = (t - timedelta(hours=random.uniform(0.3, 30))).isoformat()
            state["seen"][key] = first
        alive_h = (t - datetime.fromisoformat(first)).total_seconds() / 3600
        lives = [g["life_h"] for g in state["gone"] if g["key"].startswith(rk)] or \
                [g["life_h"] for g in state["gone"]]
        avg_h = statistics.mean(lives) if lives else DEFAULT_AVG_LIFE_H
        score, ds, ss, hl = heat(ratio, alive_h, avg_h)
        tid, tname = tier(ratio)
        nights = (date.fromisoformat(f["ret"]) - date.fromisoformat(f["dep"])).days
        deals.append({
            "origin": o, "originName": ORIGINS[o], "dest": d, "city": city, "country": country,
            "dep": f["dep"], "ret": f["ret"], "nights": nights,
            "price": f["price"], "airline": f["airline"], "link": f["link"], "src": src,
            "usualLow": round(usual_low), "usualRange": usual_rng,
            "ratio": round(ratio, 3), "tier": tid, "tierName": tname,
            "heat": score, "heatDisc": ds, "heatSurv": ss, "heatLabel": hl,
            "firstSeen": first, "aliveH": round(alive_h, 1), "avgLifeH": round(avg_h, 1),
        })

    for o, d, city, country in ROUTES:
        rk = f"{o}-{d}"
        if not args.demo and not token:
            continue
        print(f"· {rk} {city}")
        fares = demo_fares(o, d) if args.demo else fetch_route(token, o, d)
        if args.demo:
            history[rk] = demo_history(o, d)

        # 每組日期只留最低價
        best = {}
        for f in fares:
            k = (f["dep"], f["ret"])
            if k not in best or f["price"] < best[k]["price"]:
                best[k] = f

        # 更新歷史
        h = [x for x in history.get(rk, []) if datetime.fromisoformat(x["t"]) > cutoff]
        if not args.demo:
            h += [{"t": t.isoformat(), "p": f["price"]} for f in best.values()]
        history[rk] = h

        samples = [x["p"] for x in h]
        if len(samples) < MIN_SAMPLES:
            continue
        usual_low = percentile(samples, 0.25)   # 平常低價：觀察值的第 25 百分位
        usual_rng = (int(percentile(samples, 0.2) // 100 * 100), int(percentile(samples, 0.8) // 100 * 100))

        for f in best.values():
            ratio = f["price"] / usual_low
            if ratio > THRESHOLD:
                continue
            add_deal(o, d, city, country, f, usual_low, usual_rng, ratio, "tp")

    # ── SerpApi：台中航線，用 Google 的「一般價格區間」當基準 ──
    if serp_key and not args.demo:
        info = {(o, d): (city, country) for o, d, city, country in ROUTES}
        for e in run_serp(serp_key, state).values():
            if not e["price"] or not e.get("typical"):
                continue
            lo, hi = e["typical"]
            ratio = e["price"] / lo
            if ratio > SERP_THRESHOLD:
                continue
            city, country = info[(e["o"], e["d"])]
            add_deal(e["o"], e["d"], city, country, e, lo, (int(lo), int(hi)), ratio, "serp")

    # 消失的低價 → 記錄存活時間
    for key, first in list(state["seen"].items()):
        if not token and not args.demo:
            break  # 這輪沒查 Travelpayouts，不能把它的低價當成消失
        if key not in alive_keys:
            life = (t - datetime.fromisoformat(first)).total_seconds() / 3600
            state["gone"].append({"key": key, "life_h": round(life, 2), "gone": t.isoformat()})
            del state["seen"][key]
    state["gone"] = state["gone"][-500:]

    deals.sort(key=lambda x: x["ratio"])
    out = {
        "updated": t.isoformat(), "demo": args.demo,
        "routes": len(ROUTES), "origins": ORIGINS,
        "threshold": THRESHOLD, "deals": deals,
    }
    save("deals.json", out)
    if not args.demo:  # 示範資料不寫進歷史，避免污染真實的平常低價
        save("history.json", history)
        save("state.json", state)
    with open(os.path.join(DATA, "deals.js"), "w", encoding="utf-8") as fh:
        fh.write("window.DEALS = " + json.dumps(out, ensure_ascii=False) + ";\n")
    print(f"完成：{len(deals)} 組達標低價，已寫入 data/")


if __name__ == "__main__":
    main()
