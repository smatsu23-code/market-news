#!/usr/bin/env python3
"""恐怖と強欲指数（CNN の株式版と alternative.me の暗号資産版）を data/feargreed.json に保存する。

片方が取れなくても、もう片方と前回の値を残す。ニュース更新は止めない。
"""
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "feargreed.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
JA = {"extreme fear": "極度の恐怖", "fear": "恐怖", "neutral": "中立", "greed": "強欲", "extreme greed": "極度の強欲"}


def get(url, headers=None):
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def iso_ts(sec):
    return datetime.fromtimestamp(float(sec), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rnd(x):
    return None if x is None else round(float(x))


def cnn():
    d = get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
            {"Referer": "https://edition.cnn.com/", "Origin": "https://edition.cnn.com"})["fear_and_greed"]
    ts = d.get("timestamp")
    t = iso_ts(ts / 1000 if isinstance(ts, (int, float)) and ts > 1e11 else ts) if isinstance(ts, (int, float)) else ts
    return {"score": rnd(d["score"]), "rating": JA.get(str(d.get("rating", "")).lower(), d.get("rating")),
            "prev": rnd(d.get("previous_close")), "week": rnd(d.get("previous_1_week")),
            "month": rnd(d.get("previous_1_month")), "time": t,
            "url": "https://edition.cnn.com/markets/fear-and-greed"}


def crypto():
    rows = get("https://api.alternative.me/fng/?limit=31")["data"]
    v = lambda i: int(rows[i]["value"]) if len(rows) > i else None  # noqa: E731
    return {"score": v(0), "rating": JA.get(rows[0]["value_classification"].lower(), rows[0]["value_classification"]),
            "prev": v(1), "week": v(7), "month": v(30), "time": iso_ts(rows[0]["timestamp"]),
            "url": "https://alternative.me/crypto/fear-and-greed-index/"}


def main():
    try:
        out = json.loads(OUT.read_text("utf-8"))
    except Exception:  # noqa: BLE001
        out = {}
    for key, fn in (("stocks", cnn), ("crypto", crypto)):
        try:
            out[key] = fn()
            print(f"恐怖と強欲指数 {key}: {out[key]['score']} {out[key]['rating']}")
        except Exception as e:  # noqa: BLE001
            print(f"恐怖と強欲指数 {key} の取得に失敗（前回の値を使う）: {e}", file=sys.stderr)
    if out:
        out["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
