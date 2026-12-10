#!/usr/bin/env python3
"""data/digest.json の形を検査する（Claude が厳選まとめを書いた後に実行）。"""
import json
import re
import sys
from pathlib import Path

CATS = ["stocks", "crypto", "private", "options", "sectors", "bonds", "forex", "world", "commodities", "etf", "funds"]
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def main():
    path = Path(__file__).resolve().parent.parent / "data" / "digest.json"
    errs = []
    try:
        d = json.loads(path.read_text("utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"NG: JSON として読めません: {e}")
        return 1
    if not ISO.match(str(d.get("generated", ""))):
        errs.append("generated は 2026-11-30T03:00:00Z の形で")
    ov = d.get("overview")
    if not ov:
        errs.append("overview が空です")
    elif isinstance(ov, list):
        if not 3 <= len(ov) <= 6:
            errs.append("overview は3〜5項目にしてください")
        for i, x in enumerate(ov):
            if isinstance(x, str):
                continue
            if not isinstance(x, dict) or not x.get("text"):
                errs.append(f"overview[{i}] は {{\"text\": …, \"tickers\": […]}} の形で")
            elif not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d", str(x.get("time", ""))):
                errs.append(f"overview[{i}] に time（素材の published、予定なら予定時刻の UTC）がありません")
            elif not str(x.get("tag", "")).strip():
                errs.append(f"overview[{i}] に tag（テーマ2〜5字。例「金融政策」）がありません")
            elif len(str(x["tag"]).strip()) > 6:
                errs.append(f"overview[{i}].tag が長すぎます（6字以内）")
            elif any(":" not in t for t in x.get("tickers", [])):
                errs.append(f"overview[{i}].tickers は [\"NASDAQ:NVDA\"] の形で")

    def check(item, where, top=False):
        for k in ("title", "summary", "time", "sources"):
            if not item.get(k):
                errs.append(f"{where}: {k} がありません")
        if len(item.get("title", "")) > 50:
            errs.append(f"{where}: title が長すぎます（{len(item['title'])}字）")
        summ = item.get("summary", "").replace("**", "")
        if len(summ) > 190:
            errs.append(f"{where}: summary が長すぎます（{len(summ)}字）")
        if item.get("summary", "").count("**") % 2:
            errs.append(f"{where}: ** の数が合いません")
        if "**" in item.get("title", ""):
            errs.append(f"{where}: title には ** を付けないでください")
        tk = item.get("tickers", [])
        if not isinstance(tk, list) or any(not isinstance(x, str) or ":" not in x for x in tk):
            errs.append(f"{where}: tickers は [\"NASDAQ:NVDA\"] の形で")
        for s in item.get("sources", []):
            if not str(s.get("url", "")).startswith("http") or not s.get("name"):
                errs.append(f"{where}: sources の形が不正です")

    top = d.get("top") or []
    if not 3 <= len(top) <= 8:
        errs.append(f"top は3〜8件にしてください（今 {len(top)}件）")
    for i, it in enumerate(top):
        check(it, f"top[{i}]", True)
    secs = d.get("sections") or {}
    for c in CATS:
        for i, it in enumerate(secs.get(c, [])):
            check(it, f"sections.{c}[{i}]")
    unknown = set(secs) - set(CATS)
    if unknown:
        errs.append(f"不明なカテゴリ: {sorted(unknown)}")
    if errs:
        print("NG\n- " + "\n- ".join(errs))
        return 1
    print(f"OK: top {len(top)}件 / " + " ".join(f"{c}:{len(secs.get(c, []))}" for c in CATS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
