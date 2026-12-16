#!/usr/bin/env python3
"""海外マーケットニュースを集めて邦訳し、data/*.json に書き出す。

GitHub Actions から実行する想定。標準ライブラリのみで動く。

環境変数
  DEEPL_API_KEY            DeepL API のキー（必須。末尾 :fx なら Free 版）
  GOOGLE_TRANSLATE_API_KEY Google Cloud Translation のキー（任意。DeepL の枠を使い切ったときの予備）
  RUNS_PER_DAY             1日に何回動く想定で翻訳枠を割り振るか（既定 8）
  SUMMARY_CHARS            要約を何文字まで訳すか（既定 110。増やすと記事数が減る）
  SUMMARY_MIN_PRIORITY     要約まで訳す取得元の優先度（既定 3＝主要媒体だけ。1 にすると全記事）
  MAX_CHARS_PER_RUN        1回の更新で訳す最大文字数（既定 8000）
  DRY_RUN=1                翻訳 API を呼ばず、英語に [未翻訳] を付けて書き出す（動作確認用）
"""
from __future__ import annotations

import calendar as _cal
import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
FEEDS_FILE = ROOT / "scripts" / "feeds.json"
NEWS_FILE = DATA / "news.json"
CAL_FILE = DATA / "calendar.json"
META_FILE = DATA / "meta.json"
STATE_FILE = DATA / "state.json"

UTC = dt.timezone.utc
JST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime.now(UTC)

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 personal-news-reader"

RUNS_PER_DAY = int(os.environ.get("RUNS_PER_DAY", "8"))
SUMMARY_CHARS = int(os.environ.get("SUMMARY_CHARS", "110"))
SUMMARY_MIN_PRIORITY = int(os.environ.get("SUMMARY_MIN_PRIORITY", "3"))
MAX_CHARS_PER_RUN = int(os.environ.get("MAX_CHARS_PER_RUN", "8000"))
DRY_RUN = os.environ.get("DRY_RUN") == "1"

KEEP_DAYS = 7            # 訳した記事を残す日数
KEEP_MAX = 900           # 訳した記事の最大保持数
PENDING_HOURS = 36       # 未翻訳の記事をこの時間まで翻訳待ちにする
POOL_TOP = 60            # pool.json に入れる話題（重要度上位）
POOL_PER_CAT = 5         # 上位に入らなくても各カテゴリこの件数は pool.json に入れる
MAX_AGE_HOURS = 72       # これより古い記事は取り込まない

CATEGORIES = ["stocks", "crypto", "private", "options", "sectors", "bonds",
              "forex", "world", "commodities", "etf", "funds"]

# 記事をタブに振り分けるキーワード（英語、単語境界で判定）
KEYWORDS = {
    "crypto": r"bitcoin|btc|crypto\w*|ethereum|ether|stablecoins?|blockchain|solana|xrp|coinbase|binance|tokens?|defi|microstrategy|strategy inc",
    "private": r"ipo|ipos|initial public offering|mergers?|acquisitions?|acquires?|acquired|buyout|takeover|private equity|spac|venture capital|startup|raises \$\S+|funding round|valuation of|go public|going public|deal to buy|to buy .{0,40} for \$",
    "options": r"options? (trad\w*|market|activity|volume|bets?|expir\w*|flows?)|call options|put options|vix|volatility index|implied volatility|derivatives?|0dte|gamma squeeze|put-call|options traders",
    "sectors": r"sectors?|semiconductors?|chipmakers?|chip stocks|tech stocks|bank stocks|banks|energy stocks|health ?care|pharma\w*|biotech|retailers?|utilities|industrials|real estate|reits?|airlines?|automakers?|homebuilders|defense stocks|ai stocks|software stocks|megacaps?|magnificent seven",
    "bonds": r"treasur(y|ies)|yields?|bonds?|10-year|2-year|30-year|gilts?|bunds?|jgbs?|debt|federal reserve|the fed|fed's|fomc|rate cuts?|rate hikes?|interest rates?|central bank|boj|ecb",
    "forex": r"dollar|yen|euro|currenc(y|ies)|forex|fx|sterling|pound|yuan|renminbi|exchange rates?|usd/jpy|dxy|franc|rupee",
    "world": r"nikkei|topix|stoxx|ftse|dax|cac|hang seng|shanghai|shenzhen|csi 300|kospi|sensex|nifty|asx|asian (stocks|markets|shares)|european (stocks|markets|shares)|global (stocks|markets)|emerging markets?|world stocks|msci",
    "commodities": r"oil|crude|brent|wti|gold|silver|copper|natural gas|lng|wheat|corn|soybeans?|opec\+?|commodit(y|ies)|iron ore|platinum|palladium|lithium|uranium|coffee|cocoa|sugar",
    "etf": r"etfs?|exchange-traded|spdr|ishares|invesco qqq|ark invest",
    "funds": r"mutual funds?|fund managers?|asset managers?|vanguard|fidelity|blackrock|inflows|outflows|401\(k\)|hedge funds?|pension funds?|money market funds?",
    "stocks": r"stocks?|shares|equit(y|ies)|s&p 500|s&p|nasdaq|dow jones|the dow|wall street|earnings|profit|revenue|guidance|rally|sell-?off|russell 2000|buybacks?|dividends?",
}
# 記事ではない株価ページ等（Google News 経由で混ざる）を除く
JUNK_RE = re.compile(r"interactive stock chart|profile and biography|returns chart|seasonal returns|stock forecast|price prediction|stock price (&|and) (latest )?news|stock price,? (quote|news|history)|historical (prices|data)|\| (quote|stock quote)|\([A-Z0-9]{1,8}\.[A-Z]{1,3}\)\s*(\||$)|^[A-Z]{3,6}\d{6}[CP]\d{8}", re.I)
# 銘柄タグ（scripts/tickers.json）
TICKERS = None
TYPE_ORDER = {"stock": 0, "crypto": 1, "etf": 2, "commodity": 3, "forex": 4, "index": 5, "bond": 6}


def ticker_rules():
    global TICKERS
    if TICKERS is None:
        try:
            raw = json.loads((ROOT / "scripts" / "tickers.json").read_text("utf-8"))["tickers"]
        except Exception:  # noqa: BLE001
            raw = []
        TICKERS = [(t["sym"], t["type"], re.compile(r"(?<![\w$])(?:" + t["en"] + r")", re.I)) for t in raw if t.get("en")]
    return TICKERS


def find_tickers(text: str, limit: int = 4):
    hits = []
    for sym, typ, rx in ticker_rules():
        m = rx.search(text)
        if m:
            hits.append((TYPE_ORDER.get(typ, 9), m.start(), sym))
    hits.sort()
    return [h[2] for h in hits[:limit]]


KEYWORD_RE = {k: re.compile(r"(?<![\w$])(" + v + r")(?![\w])", re.I) for k, v in KEYWORDS.items()}


# ---------------------------------------------------------------- 共通
def log(*a):
    print(*a, file=sys.stderr, flush=True)


def http(url, data=None, headers=None, timeout=25, retries=2, method=None):
    h = {"User-Agent": UA, "Accept": "*/*"}
    h.update(headers or {})
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=h, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            body = e.read() if hasattr(e, "read") else b""
            if e.code in (429, 500, 502, 503, 504) and i < retries:
                time.sleep(2 * (i + 1) ** 2)
                last = e
                continue
            return e.code, body
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries:
                time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except Exception:  # noqa: BLE001
        return default


def save_json(path, obj, compact=False):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if compact else json.dumps(obj, ensure_ascii=False, indent=1)
    Path(path).write_text(txt + "\n", "utf-8")


def iso(d: dt.datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_date(s: str | None):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
        if d is not None:
            return d if d.tzinfo else d.replace(tzinfo=UTC)
    except Exception:  # noqa: BLE001
        pass
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=UTC)
    except Exception:  # noqa: BLE001
        return None


TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def clean_text(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(TAG_RE.sub(" ", html.unescape(s)))
    return WS_RE.sub(" ", s).strip()


def shorten(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    cut = s[:n]
    # 文の区切りで切れるならそこで
    m = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if m >= n * 0.5:
        return cut[: m + 1]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > n * 0.6 else cut).rstrip(",;:- ") + "…"


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


# ---------------------------------------------------------------- RSS
def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def child_text(el, *names):
    """names の順に優先して子要素の文字列を返す（link は guid より優先）。"""
    for name in names:
        for c in el:
            if local(c.tag) != name:
                continue
            if name == "link" and c.get("href"):
                if c.get("rel", "alternate") == "alternate":
                    return c.get("href")
                continue
            t = (c.text or "").strip()
            if t and (name != "guid" or t.startswith("http")):
                return t
    return ""


def parse_feed(raw: bytes):
    raw = raw.lstrip()
    # 先頭の BOM や不正な文字を少しだけ緩く扱う
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        txt = raw.decode("utf-8", "replace")
        txt = re.sub(r"&(?!(?:[a-zA-Z]+|#\d+|#x[0-9a-fA-F]+);)", "&amp;", txt)
        root = ET.fromstring(txt.encode("utf-8"))
    items = [e for e in root.iter() if local(e.tag) in ("item", "entry")]
    out = []
    for it in items:
        title = clean_text(child_text(it, "title"))
        link = child_text(it, "link", "guid")
        desc = child_text(it, "description", "summary", "encoded", "content")
        date = parse_date(child_text(it, "pubdate", "published", "updated", "date", "issued"))
        src = ""
        for c in it:
            if local(c.tag) == "source":
                src = (c.text or "").strip()
        if title and link:
            out.append({"title": title, "link": link.strip(), "desc": clean_text(desc), "date": date, "src": src})
    return out


def classify(text: str, base: str):
    cats = []
    if base in CATEGORIES:
        cats.append(base)
    elif base == "top":
        pass
    for k, rx in KEYWORD_RE.items():
        if k not in cats and rx.search(text):
            cats.append(k)
    # キーワード一致だけの「株」は他の専門タブがある時は付けすぎないよう後ろに置く
    return cats[:4]


def fetch_feed(feed):
    try:
        code, body = http(feed["url"], headers={"Accept": "application/rss+xml, application/xml, text/xml, */*"})
        if code != 200:
            return feed, [], f"HTTP {code}"
        return feed, parse_feed(body), None
    except Exception as e:  # noqa: BLE001
        return feed, [], str(e)[:200]


def collect():
    feeds = [f for f in load_json(FEEDS_FILE, {"feeds": []})["feeds"] if f.get("enabled", True)]
    results, status = [], []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for feed, entries, err in ex.map(fetch_feed, feeds):
            status.append({"name": feed["name"], "category": feed.get("category"), "ok": err is None, "count": len(entries), "error": err})
            if err:
                log(f"  ✗ {feed['name']} [{feed.get('category')}] {err}")
            else:
                log(f"  ✓ {feed['name']} [{feed.get('category')}] {len(entries)}件")
            for e in entries:
                results.append((feed, e))

    items = {}
    cutoff = NOW - dt.timedelta(hours=MAX_AGE_HOURS)
    for feed, e in results:
        date = e["date"] or NOW
        if date < cutoff or date > NOW + dt.timedelta(hours=2):
            continue
        title, source = e["title"], feed["name"]
        if feed["name"] == "Google News":
            # 「見出し - 媒体名」の形
            if " - " in title:
                title, source = title.rsplit(" - ", 1)
                source = {"Bloomberg.com": "Bloomberg", "The Wall Street Journal": "WSJ", "Financial Times": "Financial Times", "AP News": "Associated Press"}.get(source.strip(), source.strip())
            elif e["src"]:
                source = e["src"]
            desc = ""  # Google News の説明文は見出しの繰り返しなので使わない
        else:
            desc = e["desc"]
            if norm_title(desc).startswith(norm_title(title)[:40]):
                desc = desc[len(title):].strip(" -–:")
        title = title.strip()
        if len(title) < 12 or JUNK_RE.search(title):
            continue
        key = norm_title(title)
        iid = hashlib.sha1(key.encode()).hexdigest()[:12]
        cats = classify(f"{title} {desc}", feed.get("category", "top"))
        prev = items.get(iid)
        if prev:
            for c in cats:
                if c not in prev["cats"]:
                    prev["cats"].append(c)
            prev["priority"] = max(prev["priority"], feed.get("priority", 1))
            continue
        items[iid] = {
            "id": iid,
            "title_en": title,
            "summary_en": shorten(desc, SUMMARY_CHARS) if desc and feed.get("priority", 1) >= SUMMARY_MIN_PRIORITY else "",
            "link": e["link"],
            "source": source,
            "published": iso(date),
            "cats": cats,
            "priority": feed.get("priority", 1),
        }
    return items, status


# ---------------------------------------------------------------- 重複まとめと重要度
STOP = set("""a an the and or of to in on for with at by from as is are was were be been its it this that after
before over under amid into about than more most new says say said will would could may might up down out
not no but has have had he she they we you their his her our your how why what when who which while
vs per via just also now ahead first week year years day today report reports""".split())


# 信頼度の高い媒体（重要度の計算で重く数える）
MAJOR = {s.lower() for s in """Reuters|Bloomberg|Bloomberg.com|CNBC|WSJ|The Wall Street Journal|Financial Times|MarketWatch|Barron's|
The Economist|Nikkei Asia|Associated Press|AP News|Yahoo Finance|Federal Reserve|Fortune|Axios|Business Insider|
The New York Times|The Washington Post|CoinDesk|The Block|Cointelegraph|Investing.com|Morningstar|Seeking Alpha|BBC|
The Guardian|Forbes|Kiplinger|ETF.com|ETF Trends|Benzinga|Politico|Semafor|Fox Business|CNN|NPR|Al Jazeera|
South China Morning Post|The Japan Times|Kyodo News|Caixin Global|Handelsblatt|Le Monde|Investopedia|Decrypt""".replace("\n", "").split("|")}


def is_major(src: str) -> bool:
    return src.lower().strip() in MAJOR


def tokens(t: str):
    return {w for w in re.findall(r"[a-z0-9$%.]+", t.lower()) if len(w) > 2 and w not in STOP}


def score_and_cluster(items):
    """似た見出しを同じ話題としてまとめ、報じた媒体の数・優先度・新しさで重要度を付ける。"""
    its = sorted(items, key=lambda x: x["published"], reverse=True)
    clusters = []  # [tokens, [items]]
    for it in its:
        tk = tokens(it["title_en"])
        if not tk:
            continue
        best, best_j = None, 0.0
        for c in clusters:
            inter = len(tk & c[0])
            if inter < 3:
                continue
            j = inter / len(tk | c[0])
            if j > best_j:
                best, best_j = c, j
        if best is not None and best_j >= 0.34:
            best[1].append(it)
            best[0] |= tk
        else:
            clusters.append([set(tk), [it]])
    now_h = NOW.timestamp() / 3600
    for _, members in clusters:
        srcs = []
        for m in members:
            if m["source"] not in srcs:
                srcs.append(m["source"])
        lead = max(members, key=lambda m: (bool(m.get("title")), is_major(m["source"]), m.get("priority", 2), len(m.get("summary_en") or "")))
        age = now_h - dt.datetime.fromisoformat(lead["published"].replace("Z", "+00:00")).timestamp() / 3600
        weight = sum(1.0 if is_major(x) else 0.35 for x in srcs)
        sc = 2.5 * min(weight, 6) + lead.get("priority", 2) + max(0.0, 4 - age / 6) - (0 if is_major(lead["source"]) else 2)
        cats = []
        for m in members:
            for c in m.get("cats", []):
                if c not in cats:
                    cats.append(c)
        rel = [{"source": m["source"], "link": m["link"]} for m in members if m is not lead][:6]
        for m in members:
            m["cluster"] = lead["id"]
            m["score"] = round(sc, 2)
            m["nsrc"] = len(srcs)
        lead["lead"] = True
        lead["related"] = rel
        lead["cats"] = cats[:5]
        for m in members:
            if m is not lead:
                m["lead"] = False
    return clusters


# ---------------------------------------------------------------- 翻訳
class Budget:
    """無料枠を月末（＝枠の更新日）まで均等に使うための計算。"""

    def __init__(self, state):
        self.state = state

    @staticmethod
    def days_until(reset_day: int) -> int:
        today = NOW.astimezone(JST).date()
        y, m = today.year, today.month
        last = _cal.monthrange(y, m)[1]
        if today.day < min(reset_day, last):
            target = dt.date(y, m, min(reset_day, last))
        else:
            y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
            target = dt.date(y2, m2, min(reset_day, _cal.monthrange(y2, m2)[1]))
        return max(1, (target - today).days)

    def per_run(self, remaining: int, reset_day: int | None) -> int:
        days = self.days_until(reset_day) if reset_day else 30
        return max(0, min(MAX_CHARS_PER_RUN, int(remaining / days / RUNS_PER_DAY)))


class DeepL:
    name = "DeepL"

    def __init__(self, key, state):
        self.key = key
        self.base = "https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com"
        self.state = state.setdefault("deepl", {})
        self.used = self.limit = None
        self.dead = False

    def _h(self):
        return {"Authorization": f"DeepL-Auth-Key {self.key}", "Content-Type": "application/json"}

    def budget(self):
        code, body = http(self.base + "/v2/usage", headers=self._h())
        if code != 200:
            log(f"DeepL usage 取得失敗 HTTP {code} {body[:200]!r}")
            self.dead = code in (401, 403, 456)
            return 0
        u = json.loads(body)
        self.used, self.limit = u.get("character_count", 0), u.get("character_limit", 500000)
        # 使用量が減っていたら枠が更新された日＝毎月の更新日として覚える
        last = self.state.get("last_count")
        if last is not None and self.used < last:
            self.state["reset_day"] = NOW.astimezone(JST).day
        self.state["last_count"] = self.used
        remaining = self.limit - self.used - 5000
        return Budget(self.state).per_run(remaining, self.state.get("reset_day"))

    def translate(self, texts):
        out = []
        for i in range(0, len(texts), 40):
            chunk = texts[i : i + 40]
            payload = json.dumps({"text": chunk, "target_lang": "JA"}).encode()
            code, body = http(self.base + "/v2/translate", data=payload, headers=self._h(), timeout=60)
            if code != 200:
                raise RuntimeError(f"DeepL HTTP {code} {body[:200]!r}")
            out += [t["text"] for t in json.loads(body)["translations"]]
        return out


class GoogleCloud:
    name = "Google"
    MONTHLY = 480000

    def __init__(self, key, state):
        self.key = key
        self.state = state.setdefault("google", {})
        month = NOW.astimezone(UTC).strftime("%Y-%m")
        if self.state.get("month") != month:
            self.state.update({"month": month, "used": 0})
        self.dead = False

    def budget(self):
        remaining = self.MONTHLY - self.state["used"]
        return Budget(self.state).per_run(remaining, 1)

    def translate(self, texts):
        out = []
        for i in range(0, len(texts), 50):
            chunk = texts[i : i + 50]
            payload = json.dumps({"q": chunk, "target": "ja", "format": "text"}).encode()
            url = "https://translation.googleapis.com/language/translate/v2?key=" + urllib.parse.quote(self.key)
            code, body = http(url, data=payload, headers={"Content-Type": "application/json"}, timeout=60)
            if code != 200:
                raise RuntimeError(f"Google HTTP {code} {body[:200]!r}")
            out += [html.unescape(t["translatedText"]) for t in json.loads(body)["data"]["translations"]]
            self.state["used"] += sum(len(t) for t in chunk)
        return out


class Dry:
    name = "DRY"
    dead = False

    def budget(self):
        return MAX_CHARS_PER_RUN

    def translate(self, texts):
        return ["[未翻訳] " + t for t in texts]


def engines(state):
    if DRY_RUN:
        return [Dry()]
    es = []
    if os.environ.get("DEEPL_API_KEY"):
        es.append(DeepL(os.environ["DEEPL_API_KEY"].strip(), state))
    if os.environ.get("GOOGLE_TRANSLATE_API_KEY"):
        es.append(GoogleCloud(os.environ["GOOGLE_TRANSLATE_API_KEY"].strip(), state))
    return es


def cost(item):
    return len(item["title_en"]) + len(item.get("summary_en") or "")


def pick_round_robin(pending, budget):
    """タブごとに順番に1件ずつ取り、どのタブにも記事が行き渡るように選ぶ。"""
    queues = {}
    order = ["top"] + CATEGORIES
    for c in order:
        q = [it for it in pending if (it["cats"][0] if it["cats"] else "top") == c]
        q.sort(key=lambda x: (x.get("score", 0), x["published"]), reverse=True)
        queues[c] = q
    chosen, used, seen = [], 0, set()
    progress = True
    while progress:
        progress = False
        for c in order:
            q = queues[c]
            while q and q[0]["id"] in seen:
                q.pop(0)
            if not q:
                continue
            it = q[0]
            if used + cost(it) > budget:
                q.pop(0)
                continue
            q.pop(0)
            seen.add(it["id"])
            chosen.append(it)
            used += cost(it)
            progress = True
    return chosen, used


def translate_items(pending, state, stats):
    es = [e for e in engines(state)]
    if not es:
        log("翻訳キーが設定されていません（DEEPL_API_KEY）")
        stats["translate_error"] = "翻訳キー未設定"
        return []
    done = []
    rest = list(pending)
    for eng in es:
        if not rest:
            break
        try:
            b = eng.budget()
        except Exception as e:  # noqa: BLE001
            log(f"{eng.name} 予算取得失敗: {e}")
            continue
        if eng.dead or b <= 0:
            log(f"{eng.name}: 今回使える枠なし")
            continue
        chosen, used = pick_round_robin(rest, b)
        if not chosen:
            continue
        texts, idx = [], []
        for it in chosen:
            idx.append((it, len(texts), bool(it["summary_en"])))
            texts.append(it["title_en"])
            if it["summary_en"]:
                texts.append(it["summary_en"])
        try:
            tr = eng.translate(texts)
        except Exception as e:  # noqa: BLE001
            log(f"{eng.name} 翻訳失敗: {e}")
            stats["translate_error"] = str(e)[:200]
            continue
        for it, i, has_sum in idx:
            it["title"] = tr[i].strip()
            it["summary"] = tr[i + 1].strip() if has_sum else ""
            it["engine"] = eng.name
            done.append(it)
        ids = {it["id"] for it in chosen}
        rest = [it for it in rest if it["id"] not in ids]
        stats.setdefault("chars", {})[eng.name] = used
        log(f"{eng.name}: {len(chosen)}件 / {used}文字 を翻訳（今回の枠 {b}文字）")
        if isinstance(eng, DeepL) and eng.used is not None:
            stats["deepl_usage"] = {"used": eng.used + used, "limit": eng.limit}
    if isinstance(es[-1], GoogleCloud):
        stats["google_usage"] = {"used": es[-1].state["used"], "limit": GoogleCloud.MONTHLY}
    return done


# ---------------------------------------------------------------- 経済指標カレンダー
COUNTRY = {"USD": "米国", "JPY": "日本", "EUR": "ユーロ圏", "GBP": "英国", "CNY": "中国",
           "CAD": "カナダ", "AUD": "豪州", "NZD": "NZ", "CHF": "スイス", "ALL": "全体"}
FLAG = {"USD": "🇺🇸", "JPY": "🇯🇵", "EUR": "🇪🇺", "GBP": "🇬🇧", "CNY": "🇨🇳", "CAD": "🇨🇦", "AUD": "🇦🇺", "NZD": "🇳🇿", "CHF": "🇨🇭"}

EVENT_JA = {
    "CPI m/m": "消費者物価指数(CPI) 前月比", "CPI y/y": "消費者物価指数(CPI) 前年比",
    "Core CPI m/m": "コアCPI 前月比", "Core CPI y/y": "コアCPI 前年比",
    "PPI m/m": "生産者物価指数(PPI) 前月比", "Core PPI m/m": "コアPPI 前月比", "PPI y/y": "PPI 前年比",
    "Non-Farm Employment Change": "非農業部門雇用者数（雇用統計）", "Unemployment Rate": "失業率",
    "Average Hourly Earnings m/m": "平均時給 前月比", "Unemployment Claims": "新規失業保険申請件数",
    "ADP Non-Farm Employment Change": "ADP雇用統計", "JOLTS Job Openings": "JOLTS求人件数",
    "Challenger Job Cuts y/y": "チャレンジャー人員削減数 前年比",
    "FOMC Statement": "FOMC声明", "Federal Funds Rate": "FF金利（米政策金利）",
    "FOMC Press Conference": "FOMC記者会見", "FOMC Meeting Minutes": "FOMC議事録",
    "FOMC Economic Projections": "FOMC経済見通し", "Beige Book": "ベージュブック（地区連銀経済報告）",
    "Core PCE Price Index m/m": "コアPCEデフレーター 前月比", "PCE Price Index m/m": "PCEデフレーター 前月比",
    "Personal Income m/m": "個人所得 前月比", "Personal Spending m/m": "個人消費支出 前月比",
    "Retail Sales m/m": "小売売上高 前月比", "Core Retail Sales m/m": "コア小売売上高 前月比",
    "ISM Manufacturing PMI": "ISM製造業景況指数", "ISM Services PMI": "ISM非製造業景況指数",
    "ISM Manufacturing Prices": "ISM製造業 価格指数",
    "Advance GDP q/q": "GDP速報値 前期比", "Prelim GDP q/q": "GDP改定値 前期比", "Final GDP q/q": "GDP確定値 前期比",
    "Advance GDP Price Index q/q": "GDP速報値 価格指数",
    "CB Consumer Confidence": "コンファレンスボード消費者信頼感指数",
    "Prelim UoM Consumer Sentiment": "ミシガン大学消費者信頼感指数（速報）",
    "Revised UoM Consumer Sentiment": "ミシガン大学消費者信頼感指数（確報）",
    "Prelim UoM Inflation Expectations": "ミシガン大学期待インフレ率（速報）",
    "Revised UoM Inflation Expectations": "ミシガン大学期待インフレ率（確報）",
    "Building Permits": "住宅着工許可件数", "Housing Starts": "住宅着工件数", "New Home Sales": "新築住宅販売件数",
    "Existing Home Sales": "中古住宅販売件数", "Pending Home Sales m/m": "中古住宅販売保留 前月比",
    "Durable Goods Orders m/m": "耐久財受注 前月比", "Core Durable Goods Orders m/m": "コア耐久財受注 前月比",
    "Empire State Manufacturing Index": "NY連銀製造業景況指数", "Philly Fed Manufacturing Index": "フィラデルフィア連銀製造業景況指数",
    "Flash Manufacturing PMI": "製造業PMI（速報）", "Flash Services PMI": "サービス業PMI（速報）",
    "Final Manufacturing PMI": "製造業PMI（確報）", "Final Services PMI": "サービス業PMI（確報）",
    "Manufacturing PMI": "製造業PMI", "Non-Manufacturing PMI": "非製造業PMI",
    "Caixin Manufacturing PMI": "財新 製造業PMI", "Caixin Services PMI": "財新 サービス業PMI",
    "Crude Oil Inventories": "原油在庫（EIA）", "Natural Gas Storage": "天然ガス在庫",
    "Trade Balance": "貿易収支", "Industrial Production m/m": "鉱工業生産 前月比",
    "Prelim Industrial Production m/m": "鉱工業生産（速報）前月比",
    "Chicago PMI": "シカゴPMI", "Employment Cost Index q/q": "雇用コスト指数 前期比",
    "Factory Orders m/m": "製造業受注 前月比", "Wholesale Inventories m/m": "卸売在庫 前月比",
    "Prelim Wholesale Inventories m/m": "卸売在庫（速報）前月比", "Import Prices m/m": "輸入物価 前月比",
    "Federal Budget Balance": "財政収支", "Current Account": "経常収支",
    "Prelim Nonfarm Productivity q/q": "非農業部門労働生産性（速報）", "Prelim Unit Labor Costs q/q": "単位労働コスト（速報）",
    "10-y Bond Auction": "10年債入札", "30-y Bond Auction": "30年債入札", "3-y Bond Auction": "3年債入札",
    "BOJ Policy Rate": "日銀 政策金利", "Monetary Policy Statement": "金融政策声明",
    "BOJ Press Conference": "日銀総裁 記者会見", "BOJ Outlook Report": "日銀 展望レポート",
    "Tokyo Core CPI y/y": "東京都区部コアCPI 前年比", "National Core CPI y/y": "全国コアCPI 前年比",
    "Tankan Manufacturing Index": "日銀短観 大企業製造業", "Tankan Non-Manufacturing Index": "日銀短観 大企業非製造業",
    "Household Spending y/y": "家計支出 前年比", "Average Cash Earnings y/y": "現金給与総額 前年比",
    "Main Refinancing Rate": "ECB 政策金利（主要リファイナンス金利）", "ECB Press Conference": "ECB 記者会見",
    "Official Bank Rate": "英中銀 政策金利", "CPI Flash Estimate y/y": "CPI速報 前年比",
    "Core CPI Flash Estimate y/y": "コアCPI速報 前年比", "German Prelim CPI m/m": "独CPI（速報）前月比",
    "German ifo Business Climate": "独IFO景況感指数", "German ZEW Economic Sentiment": "独ZEW景況感指数",
    "GDP q/y": "GDP 前年比", "GDP q/q": "GDP 前期比", "Retail Sales y/y": "小売売上高 前年比",
    "Industrial Production y/y": "鉱工業生産 前年比", "Fixed Asset Investment ytd/y": "固定資産投資 年初来",
    "Bank Holiday": "祝日（休場）", "Treasury Currency Report": "米財務省 為替報告書",
}
SPEAKER_JA = {
    "Fed Chair": "FRB議長", "FOMC Member": "FOMCメンバー", "BOJ Gov": "日銀総裁", "ECB President": "ECB総裁",
    "BOE Gov": "英中銀総裁", "Treasury Sec": "米財務長官", "President": "大統領",
}


def event_ja(title, country, cache, missing):
    if title in EVENT_JA:
        return EVENT_JA[title]
    m = re.match(r"^(.*?) Speaks$", title)
    if m:
        who = m.group(1)
        for k, v in SPEAKER_JA.items():
            if who.startswith(k):
                rest = who[len(k):].strip()
                return f"{v}{(' ' + rest) if rest else ''} 発言"
        return f"{who} 発言"
    if title in cache:
        return cache[title]
    missing.add(title)
    return title


def build_calendar(state, eng_list):
    urls = ["https://nfs.faireconomy.media/ff_calendar_thisweek.json",
            "https://nfs.faireconomy.media/ff_calendar_nextweek.json"]
    raw, ok = [], False
    for u in urls:
        try:
            code, body = http(u, headers={"Accept": "application/json"})
            if code == 200:
                raw += json.loads(body)
                ok = True
            else:
                log(f"カレンダー {u} HTTP {code}")
        except Exception as e:  # noqa: BLE001
            log(f"カレンダー {u} 失敗: {e}")
    if not ok:
        return None
    keep_countries = {"USD", "JPY", "EUR", "GBP", "CNY"}
    cache = state.setdefault("event_ja", {})
    missing = set()
    events, seen = [], set()
    for e in raw:
        c, imp = e.get("country"), (e.get("impact") or "").lower()
        if c not in keep_countries:
            continue
        if imp not in ("high", "medium", "holiday"):
            continue
        if c != "USD" and imp == "medium" and c != "JPY":
            continue
        d = parse_date(e.get("date"))
        if not d:
            continue
        key = (e.get("title"), c, iso(d))
        if key in seen:
            continue
        seen.add(key)
        events.append({"title_en": e.get("title", ""), "country": c, "country_ja": COUNTRY.get(c, c),
                       "flag": FLAG.get(c, ""), "time": iso(d), "impact": imp,
                       "forecast": e.get("forecast") or "", "previous": e.get("previous") or "",
                       "actual": e.get("actual") or ""})
    for ev in events:
        ev["title"] = event_ja(ev["title_en"], ev["country"], cache, missing)
    # 辞書にない指標名だけ翻訳（毎週同じ名前が多いので覚えておく）
    if missing and eng_list:
        names = sorted(missing)
        for eng in eng_list:
            try:
                tr = eng.translate(names)
                for n, t in zip(names, tr):
                    cache[n] = t
                break
            except Exception as e:  # noqa: BLE001
                log(f"指標名の翻訳失敗: {e}")
        for ev in events:
            ev["title"] = cache.get(ev["title_en"], ev["title"])
    events.sort(key=lambda x: x["time"])
    return {"source": "Forex Factory (faireconomy.media)", "updated": iso(NOW), "events": events}


# ---------------------------------------------------------------- main
def main():
    DATA.mkdir(exist_ok=True)
    state = load_json(STATE_FILE, {})
    old = load_json(NEWS_FILE, {"items": []})
    known = {it["id"]: it for it in old.get("items", [])}
    pending_old = {it["id"]: it for it in state.get("pending", [])}

    log("ニュース取得中…")
    fresh, feed_status = collect()

    # 既に訳したものはタブ情報（と壊れたリンク）だけ更新
    for iid, it in fresh.items():
        if iid in known:
            if not known[iid].get("link", "").startswith("http"):
                known[iid]["link"] = it["link"]
            for c in it["cats"]:
                if c not in known[iid]["cats"]:
                    known[iid]["cats"].append(c)

    pending = {**pending_old, **{k: v for k, v in fresh.items() if k not in known}}
    pend_cut = iso(NOW - dt.timedelta(hours=PENDING_HOURS))
    pending = {k: v for k, v in pending.items() if v["published"] >= pend_cut}
    log(f"新着（未翻訳）{len(pending)}件")

    # 同じ話題をまとめ、各話題の代表記事だけを翻訳対象にする
    recent_cut = iso(NOW - dt.timedelta(hours=PENDING_HOURS))
    pool = [it for it in known.values() if it["published"] >= recent_cut] + list(pending.values())
    score_and_cluster(pool)
    translated_clusters = {it["cluster"] for it in known.values() if it.get("cluster") and it["published"] >= recent_cut}
    to_translate = [it for it in pending.values() if it.get("lead") and it["cluster"] not in translated_clusters]
    log(f"話題 {len({it.get('cluster') for it in pool})}件（翻訳候補 {len(to_translate)}件）")

    stats = {}
    done = translate_items(to_translate, state, stats)
    for it in done:
        it.pop("priority", None)
        known[it["id"]] = it
        pending.pop(it["id"], None)

    keep_cut = iso(NOW - dt.timedelta(days=KEEP_DAYS))
    items = sorted((it for it in known.values() if it["published"] >= keep_cut and not JUNK_RE.search(it["title_en"])), key=lambda x: x["published"], reverse=True)[:KEEP_MAX]
    for it in items:
        it["major"] = is_major(it["source"])
        it["tickers"] = find_tickers(f"{it['title_en']} {it.get('summary_en', '')}")
    # 代表記事でない訳済み記事は、同じ話題の代表がある場合は一覧から外す
    leads_shown = {it["cluster"] for it in items if it.get("lead")}
    items = [it for it in items if it.get("lead", True) or it.get("cluster") not in leads_shown]
    save_json(NEWS_FILE, {"updated": iso(NOW), "items": items}, compact=True)
    state["pending"] = list(pending.values())

    # Claude が厳選・要約するための素材（英語原文、話題ごと、重要度順）
    topics = {}
    for it in pool:
        c = it.get("cluster")
        if not c:
            continue
        lead = topics.get(c)
        if it.get("lead") or lead is None:
            topics[c] = it
    ranked = sorted((t for t in topics.values() if not JUNK_RE.search(t["title_en"])), key=lambda x: x.get("score", 0), reverse=True)
    # Claude が毎回全部読むので、重要度上位だけに絞る（読む量＝使用量を減らす）
    cand, seen_ids = ranked[:POOL_TOP], {t["id"] for t in ranked[:POOL_TOP]}
    for c in CATEGORIES:  # 記事の少ないカテゴリも素材が足りるように各カテゴリ上位 POOL_PER_CAT 件は入れる
        for t in [t for t in ranked if c in t.get("cats", [])][:POOL_PER_CAT]:
            if t["id"] not in seen_ids:
                cand.append(t)
                seen_ids.add(t["id"])
    save_json(DATA / "pool.json", {"updated": iso(NOW), "note": "CURATE.md の手順で Claude が digest.json を作るための素材", "topics": [
        {"id": t["id"], "score": t.get("score"), "nsrc": t.get("nsrc"), "published": t["published"], "source": t["source"],
         "title_en": t["title_en"], "summary_en": t.get("summary_en", ""), "title_ja": t.get("title", ""),
         "cats": t.get("cats", []), "tickers": find_tickers(f"{t['title_en']} {t.get('summary_en', '')}"),
         "link": t["link"], "related": t.get("related", [])} for t in cand]})

    log("経済指標カレンダー取得中…")
    cal = build_calendar(state, [e for e in engines(state) if not getattr(e, "dead", False)])
    if cal:
        save_json(CAL_FILE, cal)
    else:
        log("カレンダーは前回のものを使います")

    meta = {
        "updated": iso(NOW),
        "new_translated": len(done),
        "pending": len(pending),
        "total": len(items),
        "feeds": feed_status,
        "feeds_ok": sum(1 for f in feed_status if f["ok"]),
        "feeds_total": len(feed_status),
        "calendar_ok": cal is not None,
        **stats,
    }
    save_json(META_FILE, meta)
    save_json(STATE_FILE, state, compact=True)
    log(f"完了: 新規翻訳 {len(done)}件 / 掲載 {len(items)}件 / 翻訳待ち {len(pending)}件")


if __name__ == "__main__":
    main()
