#!/usr/bin/env python3
"""ビットコイン・レインボーチャートの「Current Band (Dynamic)」を data/feargreed.json の rainbow に保存する。

blockchaincenter.net のページに埋め込まれた日次価格を読み、ページと同じ計算（2012年以降の
半年ごとの安値に冪乗則を当てはめ、1.3倍刻みで9本の帯を引く）で現在の帯を出す。
ページが取れないときは、前回の当てはめ式と CoinGecko の現在値で帯だけ推定する。
"""
import json
import math
import re
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "feargreed.json"
PAGE = "https://www.blockchaincenter.net/bitcoin-rainbow-chart/"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
GENESIS = date(2009, 1, 3)
START, END = "2012-01-01", "2032-12-31"
# 上（高値圏）から順に。ページの帯名と色
BANDS = [
    ("Maximum Bubble Territory", "最大バブル圏", "#c00000"),
    ("Sell. Seriously, SELL!", "売れ。本気で売れ！", "#d64018"),
    ("FOMO intensifies", "FOMO 加速", "#ed7d31"),
    ("Is this a bubble?", "バブル？", "#f6b45a"),
    ("HODL!", "ガチホ（HODL）", "#ffeb84"),
    ("Still cheap", "まだ割安", "#b1d580"),
    ("Accumulate", "買い集め", "#63be7b"),
    ("BUY!", "買い！", "#54989f"),
    ("Basically a Fire Sale", "投げ売り価格", "#4472c4"),
]


def fetch(url, accept="text/html,application/xhtml+xml,*/*"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def parse_prices(html):
    """ページの Next.js データから [(YYYY-MM-DD, 価格)] を取り出す（\\" でエスケープされている）。"""
    rows = re.findall(r'\\?"time\\?":\\?"(\d{4}-\d{2}-\d{2})\\?",\\?"price\\?":([0-9.eE+-]+)', html)
    seen, out = set(), []
    for t, p in rows:
        if t not in seen:
            seen.add(t)
            out.append((t, float(p)))
    out.sort()
    return out


def days(t):
    return (date.fromisoformat(t) - GENESIS).days


def compute(data):
    """ページの計算をそのまま移したもの。data は日付順の [(日付, 価格)]。"""
    allp = [(t, p) for t, p in data if p > 0]
    view = [(t, p) for t, p in allp if START <= t <= END]
    n = len(allp)
    lows = []
    for i, (t, p) in enumerate(allp):
        lo, hi = max(0, i - 180), min(n - 1, i + 180)
        if all(allp[j][1] >= p for j in range(lo, hi + 1) if j != i):
            lows.append((t, p))
    lows = [(t, p) for t, p in lows if START <= t <= END]
    xs, ys = [], []
    for t, p in lows:
        d = days(t)
        if d > 0:
            xs.append(math.log10(d))
            ys.append(math.log10(p))
    w = len(xs)
    if w < 2:
        raise ValueError("当てはめに使う安値が足りない")
    sx, sy = sum(xs), sum(ys)
    sxy = sum(a * b for a, b in zip(xs, ys))
    sxx = sum(a * a for a in xs)
    den = w * sxx - sx * sx
    slope = 0 if den == 0 else (w * sxy - sx * sy) / den
    icpt = (sy - slope * sx) / w
    my = sy / w
    tot = sum((b - my) ** 2 for b in ys)
    res = sum((b - (slope * a + icpt)) ** 2 for a, b in zip(xs, ys))
    r2 = 1 if tot == 0 else 1 - res / tot

    def edges(t):
        c = 10 ** (slope * math.log10(days(t)) + icpt)
        return [c * 1.3 ** (8 - e) for e in range(10)]

    def band(t, p):
        k = edges(t)
        for r in range(1, 9):
            if p > k[r]:
                return r - 1
        return 8

    bands = [band(t, p) for t, p in view]
    t_now, p_now = view[-1]
    cur = bands[-1]
    streak = 0
    for b in reversed(bands):
        if b != cur:
            break
        streak += 1
    total = runs = run = 0
    inside = False
    for b in bands:
        if b == cur:
            run += 1
            if not inside:
                inside, runs = True, runs + 1
        elif inside:
            total, run, inside = total + run, 0, False
    if inside:
        total += run
    if runs > 1 and inside:  # 平均は今いる途中の区間を除く
        total, runs = total - run, runs - 1
    avg = round(total / runs) if runs else 0
    k = edges(t_now)
    return {"band": cur, "price": p_now, "date": t_now, "days": streak, "avg_days": avg,
            "to_upper": None if cur == 0 else round((k[cur] - p_now) / p_now * 100, 1),
            "to_lower": None if cur == 8 else round((k[cur + 1] - p_now) / p_now * 100, 1),
            "fit": {"slope": slope, "intercept": icpt, "r2": round(r2, 4)}}


def estimate(prev):
    """ページが取れないとき：前回の式と CoinGecko の現在値で帯だけ出す。"""
    fit = prev["fit"]
    p = float(json.loads(fetch("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd",
                               "application/json"))["bitcoin"]["usd"])
    t = datetime.now(timezone.utc).date().isoformat()
    c = 10 ** (fit["slope"] * math.log10(days(t)) + fit["intercept"])
    k = [c * 1.3 ** (8 - e) for e in range(10)]
    cur = next((r - 1 for r in range(1, 9) if p > k[r]), 8)
    out = {"band": cur, "price": p, "date": t, "avg_days": prev.get("avg_days"), "fit": fit, "estimated": True,
           "to_upper": None if cur == 0 else round((k[cur] - p) / p * 100, 1),
           "to_lower": None if cur == 8 else round((k[cur + 1] - p) / p * 100, 1)}
    same = prev.get("band") == cur and prev.get("days") is not None
    gap = (date.fromisoformat(t) - date.fromisoformat(prev["date"])).days if prev.get("date") else 0
    out["days"] = prev["days"] + max(0, gap) if same else 1
    return out


def main():
    try:
        all_ = json.loads(OUT.read_text("utf-8"))
    except Exception:  # noqa: BLE001
        all_ = {}
    prev = all_.get("rainbow") or {}
    try:
        data = parse_prices(fetch(PAGE))
        if len(data) < 2000:
            raise ValueError(f"価格が {len(data)} 件しか読めない（ページの形が変わった可能性）")
        rb = compute(data)
    except Exception as e:  # noqa: BLE001
        print(f"レインボーチャートのページから計算できない: {e}", file=sys.stderr)
        if not prev.get("fit"):
            return
        try:
            rb = estimate(prev)
        except Exception as e2:  # noqa: BLE001
            print(f"推定にも失敗（前回の値を使う）: {e2}", file=sys.stderr)
            return
    en, ja, color = BANDS[rb["band"]]
    rb.update({"label": en, "label_ja": ja, "color": color, "bands": [[a, b, c] for a, b, c in BANDS],
               "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "url": PAGE})
    all_["rainbow"] = rb
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(all_, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"レインボーチャート: {en}（{ja}） {rb['days']}日目 ${rb['price']:,.0f}" + (" ※推定" if rb.get("estimated") else ""))


if __name__ == "__main__":
    main()
