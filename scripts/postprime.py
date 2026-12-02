#!/usr/bin/env python3
"""PostPrime（高橋ダン）の「P1」投稿の新着を data/postprime.json に保存する。

ログインなしで見られるプロフィールページの HTML に埋め込まれた投稿一覧（__NEXT_DATA__）を読む。
取得に失敗しても前回のファイルを残し、ニュース更新は止めない。
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USER = "dantakahashi"
URL = f"https://postprime.com/{USER}"
OUT = Path(__file__).resolve().parent.parent / "data" / "postprime.json"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
KEEP = 5


def main():
    req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept": "text/html", "Accept-Language": "ja"})
    with urllib.request.urlopen(req, timeout=25) as r:
        html = r.read().decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise RuntimeError("投稿データが見つからない（ページの形が変わった可能性）")
    props = json.loads(m.group(1))["props"]["pageProps"]
    state = json.loads(props["dehydratedStateStr"])
    posts = []
    for q in state.get("queries", []):
        if q.get("queryKey", [None])[0] != "profile-posts":
            continue
        for page in q["state"]["data"]["pages"]:
            posts += page["data"]["posts"]
    out = []
    for p in posts:
        # type=paid がプライム投稿。サイト上の「P1」「P3」は無料で見られる分数。P1（1分）だけを対象にする
        mins = p.get("free_minutes") or 0
        if p.get("type") != "paid" or p.get("status") != "activated" or mins != 1:
            continue
        out.append({
            "id": p["id"],
            "title": (p.get("title") or "").strip(),
            "label": f"P{mins}" if mins else "P",
            "free_minutes": mins,
            "published": p.get("published_at") or p.get("created_at"),
            "url": f"https://postprime.com/{USER}/posts/{p['id']}",
        })
    out.sort(key=lambda x: x["published"] or "", reverse=True)
    if not out:
        raise RuntimeError("P1 投稿が0件")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "author": "高橋ダン", "profile": URL, "posts": out[:KEEP],
    }, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"PostPrime: {len(out)}件中 {min(len(out), KEEP)}件を保存（最新 {out[0]['label']} {out[0]['published']} {out[0]['title']}）")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"PostPrime の取得に失敗（前回のものを使う）: {e}", file=sys.stderr)
