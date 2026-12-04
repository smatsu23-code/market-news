#!/usr/bin/env python3
"""Form 13F（機関投資家の四半期ごとの保有株報告）の新しい提出を SEC EDGAR から見つけ、
data/form13f.json に「最新の提出・主な保有・前の四半期からの売買」を保存する。

見張る投資家は scripts/form13f.json。ふだんは提出一覧を1回読むだけで、新しい提出が出た時だけ
保有明細（情報表 XML）を読む。取得に失敗しても前回のファイルを残し、ニュース更新は止めない。
SEC は自動取得に User-Agent の明示を求めるので、環境変数 SEC_USER_AGENT があればそれを使う。
"""
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zlib
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONF = ROOT / "scripts" / "form13f.json"
OUT = ROOT / "data" / "form13f.json"
UA = os.environ.get("SEC_USER_AGENT") or "market-news-reader 346624269+smatsu23-code@users.noreply.github.com"
KEEP_FILINGS = 6
TOP = 10
FORMS = ("13F-HR", "13F-HR/A")


def get(url, as_json=False, ua=None):
    # SEC の案内どおりの見出し（User-Agent・Accept-Encoding・Host）を付ける
    req = urllib.request.Request(url, headers={"User-Agent": ua or UA, "Accept-Encoding": "gzip, deflate", "Host": url.split("/")[2]})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            elif r.headers.get("Content-Encoding") == "deflate":
                body = zlib.decompress(body)
    except urllib.error.HTTPError as e:
        # 断られた理由を記録に残す（SEC は本文に理由を書く）
        raw = e.read()
        if e.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        msg = re.sub(r"<[^>]+>|\s+", " ", raw[:4000].decode("utf-8", "replace")).strip()
        raise RuntimeError(f"{url} → HTTP {e.code}: {msg[:300]}") from None
    time.sleep(0.25)  # SEC のお願い（毎秒10回まで）より十分ゆっくり
    return json.loads(body) if as_json else body


def filing_url(cik, acc):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{acc}-index.htm"


def list_filings(cik):
    sub = get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", as_json=True)
    r = sub["filings"]["recent"]
    out = []
    for i, form in enumerate(r["form"]):
        if form not in FORMS:
            continue
        out.append({
            "form": form,
            "accession": r["accessionNumber"][i],
            "filed": r["filingDate"][i],
            "accepted": r["acceptanceDateTime"][i],
            "period": r["reportDate"][i],
            "url": filing_url(cik, r["accessionNumber"][i]),
        })
    out.sort(key=lambda x: x["accepted"], reverse=True)
    return sub.get("name") or "", out


def parse_infotable(xml_bytes):
    """情報表 XML を銘柄（CUSIP）ごとに合算する。同じ銘柄が運用者別に何行にも分かれているため。"""
    root = ET.fromstring(xml_bytes)
    strip = lambda t: t.rsplit("}", 1)[-1]  # 名前空間を外す
    rows = {}
    for el in root.iter():
        if strip(el.tag) != "infoTable":
            continue
        f = {}
        for c in el.iter():
            tag = strip(c.tag)
            if tag in ("nameOfIssuer", "titleOfClass", "cusip", "value", "sshPrnamt", "sshPrnamtType", "putCall") and c.text:
                f[tag] = c.text.strip()
        if f.get("putCall"):  # オプションは株の保有と混ぜない
            continue
        cusip = f.get("cusip", "").upper()
        if not cusip:
            continue
        h = rows.setdefault(cusip, {"cusip": cusip, "issuer": f.get("nameOfIssuer", ""), "cls": f.get("titleOfClass", ""), "value": 0, "shares": 0})
        h["value"] += int(float(f.get("value", "0") or 0))
        h["shares"] += int(float(f.get("sshPrnamt", "0") or 0))
    return list(rows.values())


def holdings(cik, acc):
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
    idx = get(base + "index.json", as_json=True)
    names = [i["name"] for i in idx["directory"]["item"]]
    xmls = [n for n in names if n.lower().endswith(".xml") and n.lower() != "primary_doc.xml"]
    if not xmls:
        raise RuntimeError(f"{acc}: 保有明細の XML が見つからない")
    # 情報表は1つのはず。複数あれば大きい（行の多い）方を使う
    best = []
    for n in xmls:
        rows = parse_infotable(get(base + n))
        if len(rows) > len(best):
            best = rows
    return best


# ---------- 予備：13f.info（SEC の 13F を整理して載せているサイト） ----------
# SEC は GitHub Actions のサーバーからの取得を「申告のない自動ツール」として断るため、その時はこちらを使う
ALT = "https://13f.info"
ALT_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def list_filings_alt(cik):
    html = get(f"{ALT}/manager/{int(cik):010d}", ua=ALT_UA).decode("utf-8", "replace")
    m = re.search(r"<title>(.*?) 13F", html, re.S)
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        period = re.search(r'data-order="(\d{4}-\d{2}-\d{2})"\s*>\s*<a href="/13f/(\d{18})', tr)
        form = re.search(r'title="(13F-HR(?:/A)?)"', tr)
        filed = re.findall(r'data-order="(\d{4}-\d{2}-\d{2})"', tr)
        if not (period and form and len(filed) >= 2):
            continue
        raw = period.group(2)
        acc = f"{raw[:10]}-{raw[10:12]}-{raw[12:]}"
        out.append({"form": form.group(1), "accession": acc, "filed": filed[-1],
                    # 受付時刻は載っていないので、提出日の米国夕方（SEC の締め時刻ごろ）とみなす
                    "accepted": f"{filed[-1]}T21:00:00.000Z", "period": period.group(1),
                    "url": filing_url(cik, acc), "alt": raw})
    out.sort(key=lambda x: (x["filed"], x["accession"]), reverse=True)
    return (m.group(1).strip() if m else ""), out


def holdings_alt(acc):
    # 列：銘柄コード, 銘柄名, 種類, CUSIP, 評価額（千ドル）, 比率, 株数, プット/コール, …（銘柄ごとに合算済み）
    data = get(f"{ALT}/data/13f/{acc.replace('-', '')}", as_json=True, ua=ALT_UA)["data"]
    rows = {}
    for r in data:
        if len(r) < 7 or (len(r) > 7 and r[7]):  # オプションは除く
            continue
        cu = str(r[3]).upper()
        h = rows.setdefault(cu, {"cusip": cu, "issuer": r[1] or "", "cls": r[2] or "", "value": 0, "shares": 0})
        h["value"] += int(round(float(r[4] or 0) * 1000))
        h["shares"] += int(float(r[6] or 0))
    return list(rows.values())


def ja_name(h, names):
    n = names.get(h["issuer"].upper()) or h["issuer"].title()
    # 同じ会社の A株・B株などを見分けられるようにする
    m = re.search(r"\bCL(?:ASS)? ?([A-Z])\b", h.get("cls", "").upper())
    if m:
        n += f"（{m.group(1)}株）"
    return n


def compare(cur, prev, names):
    """前の四半期と株数を比べる。新規・買い増し・一部売却・全売却に分ける。"""
    p = {h["cusip"]: h for h in prev}
    c = {h["cusip"]: h for h in cur}
    out = {"new": [], "added": [], "reduced": [], "sold": []}
    for cu, h in c.items():
        o = p.get(cu)
        item = {"name": ja_name(h, names), "issuer": h["issuer"], "cusip": cu, "shares": h["shares"], "value": h["value"]}
        if not o or o["shares"] == 0:
            out["new"].append(item)
        elif h["shares"] != o["shares"]:
            item["prev_shares"] = o["shares"]
            item["chg"] = round((h["shares"] - o["shares"]) / o["shares"] * 100, 1)
            out["added" if h["shares"] > o["shares"] else "reduced"].append(item)
    for cu, o in p.items():
        if cu not in c:
            out["sold"].append({"name": ja_name(o, names), "issuer": o["issuer"], "cusip": cu, "shares": 0, "prev_shares": o["shares"], "value": 0, "prev_value": o["value"]})
    out["new"].sort(key=lambda x: -x["value"])
    out["added"].sort(key=lambda x: -x["value"])
    out["reduced"].sort(key=lambda x: x["chg"])
    out["sold"].sort(key=lambda x: -x["prev_value"])
    return out


def presidents_day(y):
    d = date(y, 2, 1)
    d += timedelta(days=(0 - d.weekday()) % 7)  # 2月最初の月曜
    return d + timedelta(days=14)  # 第3月曜


def next_deadline(today=None):
    """次の提出期限：四半期末から45日後（土日・祝日なら翌営業日）。"""
    today = today or datetime.now(timezone.utc).date()
    for y in (today.year - 1, today.year, today.year + 1):
        for qe in (date(y, 3, 31), date(y, 6, 30), date(y, 9, 30), date(y, 12, 31)):
            d = qe + timedelta(days=45)
            while d.weekday() >= 5 or d == presidents_day(d.year) or (d.month, d.day) in ((1, 1), (7, 4), (11, 11), (12, 25)):
                d += timedelta(days=1)
            if d >= today:
                return {"period": qe.isoformat(), "deadline": d.isoformat()}
    return None


def build(filer, prev_entry, names):
    cik = filer["cik"]
    try:
        sec_name, fl = list_filings(cik)
        src = "SEC"
    except Exception as e:  # noqa: BLE001
        print(f"13F: SEC から取れないので 13f.info を使う（{str(e)[:120]}）", file=sys.stderr)
        sec_name, fl = list_filings_alt(cik)
        src = "13f.info"
    hold = (lambda acc: holdings(cik, acc)) if src == "SEC" else holdings_alt
    if not fl:
        raise RuntimeError("13F の提出が見つからない")
    latest = fl[0]
    entry = {
        "cik": str(int(cik)), "name": filer.get("name") or sec_name, "person": filer.get("person", ""),
        "edgar": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik):010d}&type=13F-HR&dateb=&owner=include&count=40",
        "source": src,
        "filings": [{k: f[k] for k in ("form", "accession", "filed", "accepted", "period", "url")} for f in fl[:KEEP_FILINGS]],
    }
    # 前回と同じ提出なら明細は読み直さない
    if prev_entry and prev_entry.get("latest", {}).get("accession") == latest["accession"] and prev_entry["latest"].get("top"):
        entry["latest"] = prev_entry["latest"]
        entry["first_seen"] = prev_entry.get("first_seen")
        return entry, False

    cur = hold(latest["accession"])
    total = sum(h["value"] for h in cur)
    info = dict(latest)
    info.update({
        "total": total, "count": len(cur),
        "top": [{"name": ja_name(h, names), "issuer": h["issuer"], "value": h["value"], "shares": h["shares"],
                 "pct": round(h["value"] / total * 100, 1) if total else 0} for h in sorted(cur, key=lambda x: -x["value"])[:TOP]],
    })
    if latest["form"] == "13F-HR":
        # 比べる相手：これより前の四半期の、訂正でない提出
        prev = next((f for f in fl[1:] if f["form"] == "13F-HR" and f["period"] < latest["period"]), None)
        if prev:
            info["prev"] = {"accession": prev["accession"], "period": prev["period"], "url": prev["url"],
                            "total": None}
            ph = hold(prev["accession"])
            info["prev"]["total"] = sum(h["value"] for h in ph)
            info["changes"] = compare(cur, ph, names)
    else:
        # 訂正（13F-HR/A）。バフェットの場合は、非公開扱いにしていた銘柄の後出し開示が多い
        info["amendment"] = True
    entry["latest"] = info
    entry["first_seen"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return entry, True


def main():
    conf = json.loads(CONF.read_text("utf-8"))
    names = {k.upper(): v for k, v in conf.get("names", {}).items()}
    old = {}
    if OUT.exists():
        try:
            old = {f["cik"]: f for f in json.loads(OUT.read_text("utf-8")).get("filers", [])}
        except Exception:  # noqa: BLE001
            old = {}
    filers, changed = [], False
    for f in conf.get("filers", []):
        key = str(int(f["cik"]))
        try:
            entry, new = build(f, old.get(key), names)
            changed |= new
            lt = entry["latest"]
            print(f"13F {entry['name']}: 最新 {lt['form']} 提出 {lt['filed']}（{lt['period']} 末時点）{'★新着' if new else '変更なし'}")
            filers.append(entry)
        except Exception as e:  # noqa: BLE001
            print(f"13F {f.get('name') or key} の取得に失敗（前回のものを使う）: {e}", file=sys.stderr)
            if key in old:
                filers.append(old[key])
    if not filers:
        return
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "next": next_deadline(),
        "filers": filers,
    }, ensure_ascii=False, indent=1) + "\n", "utf-8")
    # 新着があったことを後の手順（通知）に伝える
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out and changed and old:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write("new=true\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"13F の確認に失敗（前回のものを使う）: {e}", file=sys.stderr)
