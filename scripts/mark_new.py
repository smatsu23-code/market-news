#!/usr/bin/env python3
"""トップニュースのうち、前回の厳選まとめに無かった項目に "new": true を付ける。

前回分は git の HEAD にある data/digest.json（＝いま公開中のまとめ）。
同じ話題でも見出しは毎回書き直すので、出典 URL で照合する。
前回の top と各カテゴリのどれかと出典 URL が1つでも重なれば「既出」、
重ならず見出しも一致しなければ「新着」。
"""
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "data" / "digest.json"


def norm_url(u):
    u = str(u or "").strip()
    if not u.startswith("http"):
        return ""
    p = urlsplit(u)
    host = p.netloc.lower().removeprefix("www.")
    # Google ニュースの記事 URL はパスが記事 ID。他は ?mod= などの追跡用パラメータを捨てる
    return host + p.path.rstrip("/")


def norm_title(t):
    return re.sub(r"[\s、。・「」『』（）()]", "", str(t or ""))


def keys(items):
    urls, titles = set(), set()
    for it in items:
        titles.add(norm_title(it.get("title")))
        for s in it.get("sources", []) or []:
            n = norm_url(s.get("url"))
            if n:
                urls.add(n)
    return urls, titles


def main():
    cur = json.loads(PATH.read_text("utf-8"))
    try:
        prev = json.loads(subprocess.run(["git", "show", f"{sys.argv[1] if len(sys.argv) > 1 else 'HEAD'}:data/digest.json"], cwd=ROOT,
                                         capture_output=True, text=True, check=True).stdout)
    except Exception:  # noqa: BLE001
        prev = None
    if not prev:
        print("前回のまとめが見つからないため、New! は付けません")
        for it in cur.get("top", []):
            it.pop("new", None)
    elif prev.get("generated") == cur.get("generated"):
        print("前回と同じまとめなので、そのままにします")
        return 0
    else:
        old = list(prev.get("top", []))
        for v in (prev.get("sections") or {}).values():
            old += v
        urls, titles = keys(old)
        n = 0
        for it in cur.get("top", []):
            mine = {norm_url(s.get("url")) for s in it.get("sources", []) or []} - {""}
            if mine & urls or norm_title(it.get("title")) in titles:
                it.pop("new", None)
            else:
                it["new"] = True
                n += 1
        print(f"New!: {n}件 / トップ {len(cur.get('top', []))}件")
    PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=1) + "\n", "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
