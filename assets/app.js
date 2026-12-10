/* Market News — 個人用トレーディングニュース */
(() => {
  "use strict";

  const TABS = [
    ["top", "トップニュース"], ["stocks", "株"], ["crypto", "暗号資産"], ["private", "民間企業"],
    ["options", "オプション"], ["sectors", "セクター"], ["bonds", "国債"], ["forex", "通貨"],
    ["world", "世界指数"], ["commodities", "商品"], ["etf", "ETF"], ["funds", "投資信託"],
  ];
  const LABEL = Object.fromEntries(TABS);
  const SUB = {
    top: "海外の主要マーケットニュース",
    stocks: "米国株を中心とした株式市場", crypto: "ビットコインなど暗号資産", private: "IPO・M&A・未上場企業",
    options: "オプション・ボラティリティ", sectors: "業種別の動き", bonds: "米国債・金利・中央銀行",
    forex: "為替・ドル円", world: "日欧アジアの株価指数", commodities: "原油・金・農産物など",
    etf: "ETFの資金フロー・新商品", funds: "投資信託・運用会社",
  };
  const WORKFLOW = "update.yml";
  const PAGE = 50;
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const store = {
    get(k, d) { try { const v = localStorage.getItem("mn." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("mn." + k, JSON.stringify(v)); } catch { /* 保存できない環境 */ } },
  };

  const state = {
    news: [], cal: null, meta: null,
    tab: (location.hash.slice(1) in LABEL) ? location.hash.slice(1) : "top",
    q: "", shown: PAGE, calMode: store.get("calMode", "high"),
    lastVisit: store.get("lastVisit", null),
  };

  // ---------- 時刻 ----------
  const fmt = (d, opt) => new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo", ...opt }).format(d);
  const jstParts = (d) => {
    const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(d).map((x) => [x.type, x.value]));
    return { ymd: `${p.year}-${p.month}-${p.day}`, wd: p.weekday, hm: `${p.hour}:${p.minute}` };
  };
  const WD = { Sun: "日", Mon: "月", Tue: "火", Wed: "水", Thu: "木", Fri: "金", Sat: "土" };
  const ago = (d) => {
    const m = Math.round((Date.now() - d) / 60000);
    if (m < 1) return "たった今";
    if (m < 60) return `${m}分前`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h}時間前`;
    return `${Math.floor(h / 24)}日前`;
  };

  function clocks() {
    const now = new Date();
    const zone = (tz, label, open) => {
      const t = new Intl.DateTimeFormat("ja-JP", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(now);
      return `<span class="${open ? "open" : ""}">${label}<b>${t}</b></span>`;
    };
    const ny = new Date(now.toLocaleString("en-US", { timeZone: "America/New_York" }));
    const nyMin = ny.getHours() * 60 + ny.getMinutes();
    const nyOpen = ny.getDay() >= 1 && ny.getDay() <= 5 && nyMin >= 570 && nyMin < 960;
    const tk = new Date(now.toLocaleString("en-US", { timeZone: "Asia/Tokyo" }));
    const tkMin = tk.getHours() * 60 + tk.getMinutes();
    const tkOpen = tk.getDay() >= 1 && tk.getDay() <= 5 && ((tkMin >= 540 && tkMin < 690) || (tkMin >= 750 && tkMin < 930));
    const ld = new Date(now.toLocaleString("en-US", { timeZone: "Europe/London" }));
    const ldMin = ld.getHours() * 60 + ld.getMinutes();
    const ldOpen = ld.getDay() >= 1 && ld.getDay() <= 5 && ldMin >= 480 && ldMin < 990;
    $("#clocks").innerHTML = zone("Asia/Tokyo", "東京", tkOpen) + zone("Europe/London", "ロンドン", ldOpen) + zone("America/New_York", "NY", nyOpen);
  }

  // ---------- データ ----------
  async function getJSON(path) {
    const r = await fetch(`${path}?t=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error(`${path}: ${r.status}`);
    return r.json();
  }

  async function loadAll() {
    const [n, c, m, d, tk] = await Promise.allSettled([getJSON("data/news.json"), getJSON("data/calendar.json"), getJSON("data/meta.json"), getJSON("data/digest.json"), state.tmap ? Promise.resolve(null) : getJSON("data/tickers.json")]);
    getJSON("data/postprime.json").then(renderPP, () => {});
    getJSON("data/feargreed.json").then(renderFG, () => {});
    getJSON("data/form13f.json").then(renderF13, () => {});
    if (d.status === "fulfilled" && d.value && d.value.generated) state.digest = d.value;
    if (tk.status === "fulfilled" && tk.value) buildTickers(tk.value.tickers || []);
    if (n.status === "fulfilled") state.news = (n.value.items || []).filter((x) => x.title);
    if (c.status === "fulfilled") state.cal = c.value;
    if (m.status === "fulfilled") state.meta = m.value;
    renderTabs(); renderNews(); renderCalendar(); renderHealth(); renderStatus();
  }

  // ---------- PostPrime 新着（P1 など） ----------
  function renderPP(pp) {
    const box = $("#pp");
    const p = pp && pp.posts && pp.posts[0];
    if (!box || !p) return;
    let seen = "";
    try { seen = localStorage.getItem("ppSeen") || ""; } catch (e) { /* 保存できない環境 */ }
    const d = new Date(p.published);
    const fresh = Date.now() - d.getTime() < 48 * 3600e3 && String(p.id) !== seen;
    const when = `${d.toLocaleString("ja-JP", { timeZone: "Asia/Tokyo", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}・${ago(d)}`;
    box.innerHTML = `<a class="pp-main" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">
      <span class="pp-head">${fresh ? '<span class="new">NEW</span>' : ""}<span class="pp-lb">${esc(p.label)}</span>PostPrime 新着<span class="pp-when">${esc(when)}</span></span>
      <span class="pp-title">${esc(p.title)}</span></a>
      ${pp.posts.length > 1 ? `<details class="pp-more"><summary>前の投稿</summary>${pp.posts.slice(1).map((x) => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer"><span class="pp-lb">${esc(x.label)}</span>${esc(x.title)}<span class="pp-when">${esc(new Date(x.published).toLocaleDateString("ja-JP", { timeZone: "Asia/Tokyo", month: "numeric", day: "numeric" }))}</span></a>`).join("")}</details>` : ""}`;
    box.hidden = false;
    box.querySelector(".pp-main").addEventListener("click", () => { try { localStorage.setItem("ppSeen", String(p.id)); } catch (e) { /* 無視 */ } });
  }

  // ---------- Form 13F（著名投資家の四半期ごとの保有株報告） ----------
  const usd = (v) => {
    const oku = v / 1e8;
    return oku >= 100 ? `${Math.round(oku).toLocaleString("ja-JP")}億ドル` : oku >= 1 ? `${oku.toFixed(1)}億ドル` : `${Math.round(v / 1e4).toLocaleString("ja-JP")}万ドル`;
  };
  const jd = (s) => { const [y, m, d] = s.split("-").map(Number); return { y, m, d }; };
  const periodJa = (s) => { const p = jd(s); return `${p.y}年${p.m}月末`; };
  function renderF13(data) {
    const box = $("#f13");
    if (!box || !data || !data.filers || !data.filers.length) return;
    const seenKey = (f) => `f13Seen_${f.cik}`;
    const isNew = (f) => {
      const lt = f.latest; if (!lt) return false;
      let seen = ""; try { seen = localStorage.getItem(seenKey(f)) || ""; } catch (e) { /* 保存できない環境 */ }
      return Date.now() - new Date(lt.accepted).getTime() < 7 * 86400e3 && seen !== lt.accession;
    };
    const chips = (list, cls, lb, fmt) => list && list.length ? `<div class="f13-chg"><span class="f13-k ${cls}">${lb}</span>${list.slice(0, 6).map((x) => `<span class="f13-c" title="${esc(x.issuer)}">${esc(x.name)}${fmt ? `<small>${esc(fmt(x))}</small>` : ""}</span>`).join("")}${list.length > 6 ? `<span class="f13-c more">ほか${list.length - 6}</span>` : ""}</div>` : "";
    const pc = (x) => `${x.chg > 0 ? "+" : ""}${x.chg}%`;
    const one = (f) => {
      const lt = f.latest; if (!lt) return "";
      const d = new Date(lt.accepted);
      const when = `${d.toLocaleDateString("ja-JP", { timeZone: "Asia/Tokyo", month: "numeric", day: "numeric" })}提出・${ago(d)}`;
      const ch = lt.changes;
      const diff = lt.prev && lt.prev.total ? (lt.total - lt.prev.total) / lt.prev.total * 100 : null;
      const sum = lt.amendment
        ? `${periodJa(lt.period)}時点分の<b>訂正・追加開示</b>（13F-HR/A）`
        : `${periodJa(lt.period)}時点・${lt.count}銘柄・総額 <b>${usd(lt.total)}</b>${diff == null ? "" : `<span class="${diff >= 0 ? "up" : "down"}">（前期比 ${diff >= 0 ? "+" : ""}${diff.toFixed(1)}%）</span>`}`;
      const changes = ch ? chips(ch.new, "nw", "新規", null) + chips(ch.added, "ad", "買い増し", pc) + chips(ch.reduced, "rd", "一部売却", pc) + chips(ch.sold, "sd", "全売却", null) : "";
      const noChg = ch && !ch.new.length && !ch.added.length && !ch.reduced.length && !ch.sold.length ? `<div class="f13-none">前の四半期から株数の変化はありません</div>` : "";
      const top = (lt.top || []).map((x) => `<li><span class="f13-n" title="${esc(x.issuer)}">${esc(x.name)}</span><span class="f13-bar"><i style="width:${Math.min(100, x.pct / ((lt.top[0] && lt.top[0].pct) || 100) * 100)}%"></i></span><span class="f13-p">${x.pct}%</span></li>`).join("");
      const hist = (f.filings || []).slice(1, 5).map((x) => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.form)}<span>${esc(periodJa(x.period))}時点・${esc(x.filed)}提出</span></a>`).join("");
      return `<div class="f13-one" data-cik="${esc(f.cik)}">
        <a class="f13-main" href="${esc(lt.url)}" target="_blank" rel="noopener noreferrer">
          <span class="pp-head">${isNew(f) ? '<span class="new">NEW</span>' : ""}<span class="f13-lb">13F</span>${esc(f.name)}${f.person ? `（${esc(f.person)}）` : ""}<span class="pp-when">${esc(when)}</span></span>
          <span class="f13-sum">${sum}</span></a>
        ${changes}${noChg}
        ${top ? `<details class="pp-more"><summary>保有上位${lt.top.length}銘柄</summary><ol class="f13-top">${top}</ol></details>` : ""}
        ${hist ? `<details class="pp-more"><summary>過去の提出</summary>${hist}</details>` : ""}
      </div>`;
    };
    const nx = data.next;
    let next = "";
    if (nx) {
      const p = jd(nx.deadline), dl = new Date(Date.UTC(p.y, p.m - 1, p.d));
      const days = Math.ceil((dl - Date.now()) / 86400e3);
      next = `<p class="note">次の提出期限：<b>${p.y}/${p.m}/${p.d}</b>（${esc(periodJa(nx.period))}時点分${days > 0 ? `・あと${days}日` : ""}）。期限前に出ることもあります。出典：<a href="https://www.sec.gov/edgar/search/" target="_blank" rel="noopener noreferrer">SEC EDGAR</a>${data.filers.some((f) => f.source === "13f.info") ? '（取得は <a href="https://13f.info/" target="_blank" rel="noopener noreferrer">13f.info</a> 経由）' : ""}</p>`;
    }
    box.innerHTML = data.filers.map(one).join("") + next;
    box.hidden = false;
    // 開いたら「見た」にする
    box.querySelectorAll(".f13-one").forEach((el) => {
      const f = data.filers.find((x) => x.cik === el.dataset.cik);
      const mark = () => { try { localStorage.setItem(seenKey(f), f.latest.accession); } catch (e) { /* 無視 */ } const n = el.querySelector(".new"); if (n) n.remove(); };
      el.querySelector(".f13-main").addEventListener("click", mark);
      el.querySelectorAll("details").forEach((d) => d.addEventListener("toggle", () => d.open && mark()));
    });
    const fresh = data.filers.filter(isNew);
    if (fresh.length) toast(`Form 13F の新しい提出：${fresh.map((f) => f.person || f.name).join("、")}`, 6000);
  }

  // ---------- 恐怖と強欲指数 ----------
  function fgColor(v) {
    return v < 25 ? "#d32f2f" : v < 45 ? "#f57c00" : v <= 55 ? "#9e9e9e" : v <= 75 ? "#7cb342" : "#2e7d32";
  }
  function gauge(v) {
    // 半円メーター（左＝恐怖、右＝強欲）
    const a = Math.PI * (1 - v / 100), cx = 50, cy = 50, r = 40;
    const x = cx + r * Math.cos(a), y = cy - r * Math.sin(a);
    const segs = [[0, 25, "#d32f2f"], [25, 45, "#f57c00"], [45, 55, "#bdbdbd"], [55, 75, "#9ccc65"], [75, 100, "#2e7d32"]].map(([s, e, c]) => {
      const p = (t) => { const b = Math.PI * (1 - t / 100); return `${(cx + r * Math.cos(b)).toFixed(1)} ${(cy - r * Math.sin(b)).toFixed(1)}`; };
      return `<path d="M ${p(s)} A ${r} ${r} 0 0 1 ${p(e)}" stroke="${c}" stroke-width="9" fill="none" opacity=".85"/>`;
    }).join("");
    return `<svg viewBox="0 0 100 56" class="fg-svg" aria-hidden="true">${segs}<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/><circle cx="${cx}" cy="${cy}" r="3.5" fill="currentColor"/></svg>`;
  }
  function renderFG(fg) {
    const box = $("#fg");
    if (!box || !fg) return;
    const one = (k, name) => {
      const d = fg[k];
      if (!d || d.score == null) return "";
      const diff = (p, lb) => p == null ? "" : `<span>${lb} <b style="color:${fgColor(p)}">${p}</b></span>`;
      return `<a class="fg-one" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer" title="${esc(name)}の元ページを開く">
        <span class="fg-name">${esc(name)}</span>${gauge(d.score)}
        <span class="fg-val" style="color:${fgColor(d.score)}">${d.score}</span><span class="fg-rt" style="color:${fgColor(d.score)}">${esc(d.rating)}</span>
        <span class="fg-hist">${diff(d.prev, "前日")}${diff(d.week, "1週前")}${diff(d.month, "1か月前")}</span></a>`;
    };
    const html = one("stocks", "株（CNN）") + one("crypto", "暗号資産");
    const rb = rainbow(fg.rainbow);
    if (!html && !rb) return;
    box.innerHTML = `<div class="card-head"><h2>恐怖と強欲指数</h2><span class="fg-upd">${fg.updated ? esc(ago(new Date(fg.updated))) + "取得" : ""}</span></div>${html ? `<div class="fg-row">${html}</div>` : ""}${rb}`;
    box.hidden = false;
  }

  // ビットコイン・レインボーチャートの現在帯（左＝投げ売り、右＝最大バブル）
  function rainbow(r) {
    if (!r || r.band == null || !Array.isArray(r.bands)) return "";
    const segs = r.bands.map((b, i) => [b, i]).reverse().map(([b, i]) =>
      `<span class="rb-seg${i === r.band ? " on" : ""}" style="background:${esc(b[2])}" title="${esc(b[1])}（${esc(b[0])}）"></span>`).join("");
    const pct = (v) => (v > 0 ? "+" : "") + v.toFixed(1) + "%";
    const sub = [
      r.days != null ? `${r.days}日目${r.avg_days ? `（平均${r.avg_days}日）` : ""}` : "",
      r.to_upper != null ? `上の帯まで <b>${pct(r.to_upper)}</b>` : "",
      r.to_lower != null ? `下の帯まで <b>${pct(r.to_lower)}</b>` : "",
    ].filter(Boolean).join("・");
    return `<a class="rb" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" title="レインボーチャートの元ページを開く">
      <span class="fg-name">BTC レインボーチャート（Dynamic）</span>
      <span class="rb-bar">${segs}</span>
      <span class="rb-label"><i class="rb-dot" style="background:${esc(r.color)}"></i><b>${esc(r.label_ja)}</b> <span>${esc(r.label)}</span>${r.estimated ? ' <span class="rb-est" title="元ページが取れず、前回の式と現在値から推定">推定</span>' : ""}</span>
      <span class="fg-hist">${sub}</span></a>`;
  }

  // ---------- タブ ----------
  function counts() {
    const c = { top: state.news.length };
    for (const it of state.news) for (const k of it.cats || []) c[k] = (c[k] || 0) + 1;
    return c;
  }
  function renderTabs() {
    const c = counts();
    $("#tabs").innerHTML = TABS.map(([k, v]) => `<button data-tab="${k}" class="${k === state.tab ? "on" : ""}">${v}<span class="n">${c[k] || 0}</span></button>`).join("");
  }

  // ---------- ニュース ----------
  function filtered() {
    let list = state.news;
    if (state.tab !== "top") list = list.filter((x) => (x.cats || []).includes(state.tab));
    if (state.q) {
      const q = state.q.toLowerCase();
      list = list.filter((x) => `${x.title} ${x.summary} ${x.title_en} ${x.summary_en} ${x.source} ${(x.tickers || []).join(" ")}`.toLowerCase().includes(q));
    }
    return list;
  }
  const isNew = (it) => state.lastVisit && it.published > state.lastVisit;

  function metaLine(it, withTime) {
    const d = new Date(it.published);
    const chips = (it.cats || []).filter((k) => k !== state.tab && LABEL[k]).slice(0, 3).map((k) => `<button class="chip" data-tab="${k}">${LABEL[k]}</button>`).join("");
    return `<div class="meta">${isNew(it) ? '<span class="new">NEW</span>' : ""}<span class="src">${esc(it.source)}</span>${withTime ? `<span>${ago(d)}</span>` : ""}${chips}<button class="orig" data-en>原文</button><a class="orig" href="${esc(it.link)}" target="_blank" rel="noopener noreferrer">元記事 ↗</a></div><div class="en">${esc(it.title_en)}${it.summary_en ? "<br>" + esc(it.summary_en) : ""}</div>`;
  }


  // ---------- 銘柄タグ ----------
  const TYPE_JA = { stock: "株", index: "指数", forex: "為替", commodity: "商品", bond: "債券", crypto: "暗号資産", etf: "ETF" };
  function buildTickers(list) {
    state.tmap = {};
    for (const t of list) state.tmap[t.sym] = t;
  }
  const tinfo = (sym) => (state.tmap && state.tmap[sym]) || { sym, type: "stock", label: sym.split(":").pop(), ja: [] };
  function tagRow(syms) {
    if (!syms || !syms.length) return "";
    return `<div class="tks">${syms.slice(0, 5).map((s) => {
      const t = tinfo(s);
      const name = (t.ja && t.ja[0] && t.ja[0] !== t.label) ? `<small>${esc(t.ja[0])}</small>` : "";
      return `<button class="tk tk-${t.type}" data-sym="${esc(s)}" title="${esc(TYPE_JA[t.type] || "")}：${esc(s)}"><i></i><b>${esc(t.label)}</b>${name}</button>`;
    }).join("")}</div>`;
  }
  const reEsc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // 数字・値動き・金融政策の色付け（上昇＝緑、下落＝赤、政策＝黄、数値＝太字）
  const NUM = String.raw`[+＋\-−]?\d[\d,，]*(?:\.\d+)?\s*(?:％|%|ポイント|bp|ベーシスポイント|倍|兆|億|万|千)?(?:ドル|円|ユーロ|人|件|台|バレル|トン)?`;
  const MOD = String.raw`(?:近く|超|強|弱|程度|あまり|ほど|以上)?(?:の|も|と)?`;
  const MOVE = [
    ["pol", String.raw`利上げ|利下げ|金利据え置き|据え置き|引き締め|金融緩和|追加緩和|量的緩和|タカ派|ハト派`],
    ["up", `${NUM}${MOD}(?:高|上昇|上げ|増|上伸|急騰|反発|プラス|値上がり)`],
    ["dn", `${NUM}${MOD}(?:安|下落|下げ|減|急落|マイナス|低下|値下がり)`],
    ["up", String.raw`急騰|急伸|続伸|反発|上昇|回復|最高値|過去最高|高値|上回(?:った|る|り)|好調|(?<!売り|取り|立ち|打ち|仕|繰り|売)上げた?|増加|流入|上振れ|改善|好成績`],
    ["dn", String.raw`急落|続落|反落|下落|縮小|減少|低迷|悪化|安値|割り込(?:み|んだ|む)|下回(?:った|る|り)|流出|下押し|売られ|下振れ|伸び悩|低下|下げ`],
    ["num", NUM.replace(String.raw`(?:ドル|円|ユーロ|人|件|台|バレル|トン)?`, String.raw`(?:ドル|円|ユーロ|人|件|台|バレル|トン)?`)],
  ];
  function hl(text, syms) {
    return hlCore(text, syms).replace(/\*\*(.+?)\*\*/g, '<strong class="key">$1</strong>').replace(/\*\*/g, "");
  }
  const plain = (t) => String(t ?? "").replace(/\*\*/g, "");
  function hlCore(text, syms) {
    const h = esc(text);
    const parts = [];  // [type, pattern]
    MOVE.slice(0, 3).forEach((m) => parts.push(m));
    if (syms && syms.length && state.tmap) {
      const words = [];
      for (const s of syms) {
        const t = tinfo(s);
        for (const w of [...(t.ja || []), t.label]) if (w && w.length >= 2) words.push([esc(w), t.type]);
      }
      words.sort((a, b) => b[0].length - a[0].length);
      if (words.length) {
        const tk = Object.fromEntries(words);
        parts.push(["tk", words.map((w) => reEsc(w[0])).join("|"), tk]);
      }
    }
    MOVE.slice(3).forEach((m) => parts.push(m));
    const rx = new RegExp(parts.map((p) => `(${p[1]})`).join("|"), "g");
    return h.replace(rx, (m, ...g) => {
      const i = g.findIndex((x, k) => k < parts.length && x !== undefined);
      const [kind, , tk] = parts[i];
      if (kind === "tk") return `<span class="hl hl-${tk[m]}">${m}</span>`;
      if (kind === "num" && !/\d/.test(m)) return m;
      if (kind === "num" && /^\d{1,4}$/.test(m.trim())) return m; // 日付などの小さな整数は色付けしない
      return `<span class="mv mv-${kind}">${m}</span>`;
    });
  }
  function tvUrl(sym) {
    const [ex, code] = sym.includes(":") ? sym.split(":") : ["", sym];
    return `https://jp.tradingview.com/symbols/${encodeURIComponent(ex ? `${ex}-${code}` : code)}/`;
  }
  function openTicker(btn) {
    const sym = btn.dataset.sym, t = tinfo(sym);
    let pop = $("#tkpop");
    if (!pop) { pop = document.createElement("div"); pop.id = "tkpop"; pop.className = "tkpop"; document.body.appendChild(pop); }
    if (pop.dataset.sym === sym && pop.classList.contains("show")) { pop.classList.remove("show"); return; }
    pop.dataset.sym = sym;
    pop.innerHTML = `<div class="tkpop-head"><span class="tk tk-${t.type}"><i></i><b>${esc(t.label)}</b></span><span>${esc((t.ja || [])[0] || "")}・${esc(TYPE_JA[t.type] || "")}</span><button class="x" aria-label="閉じる">×</button></div>
      <div class="tradingview-widget-container" id="tkpop-w"></div>
      <a class="orig" href="${tvUrl(sym)}" target="_blank" rel="noopener noreferrer">TradingView でチャートを開く ↗</a>`;
    const r = btn.getBoundingClientRect();
    const w = Math.min(340, innerWidth - 24);
    pop.style.width = w + "px";
    pop.style.left = Math.max(12, Math.min(r.left, innerWidth - w - 12)) + "px";
    pop.style.top = (r.bottom + 6 + 300 > innerHeight ? Math.max(12, r.top - 306) : r.bottom + 6) + "px";
    pop.classList.add("show");
    tv("#tkpop-w", "embed-widget-mini-symbol-overview.js", { symbol: sym, width: "100%", height: 200, locale: "ja", dateRange: "1M", colorTheme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light", isTransparent: true, autosize: false, largeChartUrl: "" });
  }

  // ---------- トップ（厳選まとめ） ----------
  const srcLinks = (arr) => (arr || []).slice(0, 4).map((x) => `<a class="orig" href="${esc(x.url || x.link)}" target="_blank" rel="noopener noreferrer">${esc(x.name || x.source)} ↗</a>`).join("");
  function digestCard(x, big, isNew) {
    const t = x.time ? new Date(x.time) : null;
    return `<article class="dg ${big ? "big" : ""}${isNew ? " is-new" : ""}">
      ${tagRow(x.tickers)}
      <h3>${isNew ? `<span class="new-badge" title="前回の更新には無かった項目">New!</span>` : ""}${hl(x.title, x.tickers)}</h3>
      ${x.summary ? `<p>${hl(x.summary, x.tickers)}</p>` : ""}
      ${x.why ? `<p class="why"><b>注目点</b>${hl(x.why, x.tickers)}</p>` : ""}
      <div class="meta">${t ? `<span>${ago(t)}</span>` : ""}${srcLinks(x.sources)}</div>
    </article>`;
  }
  const byScore = (a, b) => (b.score || 0) - (a.score || 0) || (b.published > a.published ? 1 : -1);
  function autoPick(cat, n) {
    const cut = new Date(Date.now() - 30 * 3600e3).toISOString();
    let l = state.news.filter((x) => x.published >= cut && (!cat || (x.cats || []).includes(cat)));
    if (l.length < n) l = state.news.filter((x) => !cat || (x.cats || []).includes(cat));
    return [...l].sort(byScore).slice(0, n).map((x) => ({ title: x.title, summary: x.summary, time: x.published, tickers: x.tickers, sources: [{ name: x.source, url: x.link }, ...(x.related || []).slice(0, 2).map((r) => ({ name: r.source, url: r.link }))] }));
  }
  function renderTop() {
    const el = $("#news");
    const dg = state.digest;
    const c = counts();
    const fresh = dg && (Date.now() - new Date(dg.generated)) < 36 * 3600e3;
    const when = dg ? fmt(new Date(dg.generated), { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
    let html = `<div class="sec-head"><h1>トップニュース</h1><span class="sub">${fresh ? `Claude が厳選・要約（${when} 時点）` : "重要度の高い順（自動選択）"}${fresh && dg.top?.some((x) => x.new === true) ? `<span class="new-badge new-count">New! 前回から新着 ${dg.top.filter((x) => x.new === true).length}件</span>` : ""}</span></div>`;
    if (fresh && dg.overview) {
      // 箇条書き：配列ならそのまま、文字列なら「。」で区切る
      const pts = Array.isArray(dg.overview) ? dg.overview
        : String(dg.overview).split(/(?<=。)/).map((x) => x.trim()).filter(Boolean);
      // 【タグ】【内容】の順：左の列にテーマ（tag）と銘柄タグ、右の列に本文
      html += `<div class="overview"><div class="ov-head"><b>今日の要点</b><span>${pts.length}項目</span></div><ol class="ov-list">${pts.map((x) => {
        const o = typeof x === "string" ? { text: x, tickers: [] } : x;
        const theme = o.tag ? `<span class="ov-theme">${esc(o.tag)}</span>` : "";
        const tags = theme || (o.tickers && o.tickers.length) ? `${theme}${tagRow(o.tickers)}` : `<span class="ov-none">—</span>`;
        // 時刻：元ニュースの日本時間。未来の時刻（指標の予定など）は「予定」として色を変える
        const d = o.time ? new Date(o.time) : null;
        const ok = d && !isNaN(d);
        const fut = ok && d > Date.now();
        const tm = ok ? `<time class="ov-time${fut ? " fut" : ""}" datetime="${esc(o.time)}" title="${fut ? "予定（日本時間）" : `${ago(d)}（日本時間）`}">${fut ? "<small>予定</small>" : ""}${fmt(d, { month: "numeric", day: "numeric" })} <b>${jstParts(d).hm}</b></time>` : `<span class="ov-time"></span>`;
        return `<li>${tm}<div class="ov-tags">${tags}</div><div class="ov-t">${hl(String(o.text || "").replace(/。$/, ""), o.tickers)}</div></li>`;
      }).join("")}</ol></div>`;
    }
    const newest = (arr) => [...arr].sort((a, b) => String(b.time || "").localeCompare(String(a.time || "")));
    const top = newest(fresh && dg.top?.length ? dg.top : autoPick(null, 6));
    html += `<div class="dg-top">${top.map((x, i) => digestCard(x, i === 0, fresh && x.new === true)).join("")}</div>`;
    if (fresh) {
      const perSrc = {};
      const later = state.news.filter((x) => x.published > dg.generated && ((x.major && (x.nsrc || 1) >= 2) || (x.nsrc || 1) >= 3))
        .sort(byScore).filter((x) => (perSrc[x.source] = (perSrc[x.source] || 0) + 1) <= 2).slice(0, 5)
        .sort((a, b) => b.published.localeCompare(a.published));
      if (later.length) html += `<div class="later"><h2>まとめ以降の注目（自動）</h2>${later.map((x) => `<a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer"><span class="lt-meta">${ago(new Date(x.published))}・${esc(x.source)}</span>${hl(x.title, x.tickers)}</a>`).join("")}</div>`;
    }
    for (const [k, label] of TABS) {
      if (k === "top") continue;
      const items = newest(fresh && dg.sections?.[k]?.length ? dg.sections[k] : autoPick(k, 3));
      if (!items.length) continue;
      html += `<section class="dg-sec"><div class="dg-sec-head"><h2>${label}</h2><button class="chip" data-tab="${k}">${label}の記事一覧 ${c[k] || 0}件 ›</button></div>
        <div class="dg-list">${items.map((x) => digestCard(x, false)).join("")}</div></section>`;
    }
    el.innerHTML = html;
  }

  function renderNews() {
    if (state.tab === "top" && !state.q) return renderTop();
    const list = filtered();
    const el = $("#news");
    const head = `<div class="sec-head"><h1>${state.q ? `「${esc(state.q)}」の検索結果` : LABEL[state.tab]}</h1><span class="sub">${state.q ? `${list.length}件` : `${SUB[state.tab]} ・ ${list.length}件`}</span></div>`;
    if (!list.length) {
      el.innerHTML = head + `<div class="list"><div class="empty">${state.news.length ? "該当するニュースはまだありません。" : "まだニュースがありません。右上の「今すぐ更新」を押すか、次の自動更新をお待ちください。"}</div></div>`;
      return;
    }
    let html = head;
    let rest = list;
    if (!state.q && list.length >= 5) {
      const [a, ...b] = list;
      const side = b.slice(0, 4);
      rest = b.slice(4);
      html += `<div class="hero">
        <article class="hero-main">${tagRow(a.tickers)}<a href="${esc(a.link)}" target="_blank" rel="noopener noreferrer"><h3>${hl(a.title, a.tickers)}</h3></a>${a.summary ? `<p>${hl(a.summary, a.tickers)}</p>` : ""}${metaLine(a, true)}</article>
        <div class="hero-side">${side.map((x) => `<a href="${esc(x.link)}" target="_blank" rel="noopener noreferrer"><div class="meta" style="margin:0">${isNew(x) ? '<span class="new">NEW</span>' : ""}<span class="src">${esc(x.source)}</span><span>${ago(new Date(x.published))}</span></div><h4>${hl(x.title, x.tickers)}</h4></a>`).join("")}</div>
      </div>`;
    }
    const today = jstParts(new Date()).ymd;
    const page = rest.slice(0, state.shown);
    html += `<div class="list">${page.map((it) => {
      const d = new Date(it.published); const p = jstParts(d);
      const t = p.ymd === today ? `<b>${p.hm}</b>${ago(d)}` : `<b>${Number(p.ymd.slice(5, 7))}/${Number(p.ymd.slice(8))}</b>${p.hm}`;
      return `<article class="item"><div class="time">${t}</div><div>${tagRow(it.tickers)}<a class="t" href="${esc(it.link)}" target="_blank" rel="noopener noreferrer">${hl(it.title, it.tickers)}</a>${it.summary ? `<p>${hl(it.summary, it.tickers)}</p>` : ""}${metaLine(it, false)}</div></article>`;
    }).join("")}</div>`;
    if (rest.length > state.shown) html += `<button class="more" id="more">さらに表示（残り ${rest.length - state.shown}件）</button>`;
    el.innerHTML = html;
  }

  // ---------- 今週の主な予定 ----------
  function calWindow() {
    const now = new Date();
    const p = jstParts(now);
    const base = new Date(`${p.ymd}T00:00:00+09:00`);
    const dow = new Date(`${p.ymd}T12:00:00+09:00`).getUTCDay(); // 0=日
    let start, end, label;
    if (dow === 0 || dow === 6) { // 週末は来週分を出す
      start = base;
      end = new Date(base.getTime() + ((dow === 6 ? 8 : 7) * 86400000));
      label = "来週の主な予定";
    } else {
      start = new Date(base.getTime() - (dow - 1) * 86400000);
      end = new Date(start.getTime() + 7 * 86400000);
      label = "今週の主な予定";
    }
    return { start, end, label };
  }

  function renderCalendar() {
    const box = $("#calendar");
    document.querySelectorAll("#calFilter button").forEach((b) => b.classList.toggle("on", b.dataset.v === state.calMode));
    if (!state.cal || !state.cal.events) { box.innerHTML = '<div class="empty small">予定データがまだありません。</div>'; return; }
    const { start, end, label } = calWindow();
    const s = jstParts(start), e = jstParts(new Date(end.getTime() - 1));
    $("#calTitle").innerHTML = `${label}<small>${Number(s.ymd.slice(5, 7))}/${Number(s.ymd.slice(8))}〜${Number(e.ymd.slice(5, 7))}/${Number(e.ymd.slice(8))}・日本時間</small>`;
    let evs = state.cal.events.filter((x) => { const t = new Date(x.time); return t >= start && t < end; });
    if (state.calMode === "high") evs = evs.filter((x) => x.impact === "high" || (x.impact === "holiday" && x.country === "USD"));
    if (!evs.length) { box.innerHTML = '<div class="empty small">この期間の予定はありません。</div>'; return; }
    const now = Date.now();
    const nextIdx = evs.findIndex((x) => new Date(x.time).getTime() > now);
    const today = jstParts(new Date()).ymd;
    const byDay = new Map();
    evs.forEach((x, i) => { const p = jstParts(new Date(x.time)); if (!byDay.has(p.ymd)) byDay.set(p.ymd, { wd: p.wd, list: [] }); byDay.get(p.ymd).list.push({ ...x, hm: p.hm, i }); });
    box.innerHTML = [...byDay].map(([ymd, d]) => `
      <div class="day ${ymd === today ? "today" : ""}">
        <h3><span>${Number(ymd.slice(5, 7))}/${Number(ymd.slice(8))}（${WD[d.wd]}）</span><span>${ymd === today ? "今日" : ""}</span></h3>
        ${d.list.map((x) => {
          const past = new Date(x.time).getTime() < now;
          const fc = [x.actual && `結果 ${esc(x.actual)}`, x.forecast && `予想 ${esc(x.forecast)}`, x.previous && `前回 ${esc(x.previous)}`].filter(Boolean).join("　");
          return `<div class="ev ${past ? "past" : ""} ${x.i === nextIdx ? "next" : ""}" title="${esc(x.title_en)}">
            <span class="tm">${x.impact === "holiday" ? "終日" : x.hm}</span><i class="imp ${x.impact}"></i>
            <span class="nm">${x.flag} ${esc(x.title)}${fc ? `<small>${fc}</small>` : ""}</span></div>`;
        }).join("")}
      </div>`).join("");
  }

  // ---------- 状態表示 ----------
  function renderStatus() {
    const m = state.meta;
    if (!m) { $("#status").innerHTML = ""; return; }
    const d = new Date(m.updated);
    $("#status").innerHTML = `最終更新 <b>${fmt(d, { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })}</b><br>${ago(d)}`;
  }

  function renderHealth() {
    const m = state.meta;
    if (!m) { $("#health").innerHTML = '<div class="empty small">まだ一度も更新されていません。</div>'; return; }
    const pct = (a, b) => Math.min(100, Math.round((a / Math.max(1, b)) * 100));
    const fr = pct(m.feeds_ok, m.feeds_total);
    let html = `<div>取得元 ${m.feeds_ok}/${m.feeds_total} 件が正常</div><div class="bar"><i class="${fr < 60 ? "bad" : fr < 85 ? "warn" : ""}" style="width:${fr}%"></i></div>`;
    if (m.deepl_usage) {
      const u = pct(m.deepl_usage.used, m.deepl_usage.limit);
      html += `<div>DeepL 今月の使用量 ${m.deepl_usage.used.toLocaleString()} / ${m.deepl_usage.limit.toLocaleString()} 文字（${u}%）</div><div class="bar"><i class="${u > 90 ? "bad" : u > 75 ? "warn" : ""}" style="width:${u}%"></i></div>`;
    }
    if (m.google_usage) {
      const u = pct(m.google_usage.used, m.google_usage.limit);
      html += `<div>Google翻訳 今月 ${m.google_usage.used.toLocaleString()} 文字（${u}%）</div><div class="bar"><i style="width:${u}%"></i></div>`;
    }
    html += `<div>前回の更新で新たに邦訳 <b>${m.new_translated}</b>件・掲載 ${m.total}件・翻訳待ち ${m.pending}件</div>`;
    if (m.translate_error) html += `<div style="color:var(--down)">翻訳エラー：${esc(m.translate_error)}</div>`;
    if (m.calendar_ok === false) html += `<div style="color:var(--down)">予定データの取得に失敗（前回分を表示中）</div>`;
    const ng = (m.feeds || []).filter((f) => !f.ok);
    if (ng.length) html += `<details><summary>取得できなかった取得元（${ng.length}）</summary><ul>${ng.map((f) => `<li class="ng">${esc(f.name)}［${esc(LABEL[f.category] || f.category)}］${esc(f.error || "")}</li>`).join("")}</ul></details>`;
    $("#health").innerHTML = html;
  }

  // ---------- TradingView ----------
  function tv(container, file, cfg) {
    const c = $(container);
    if (!c) return;
    c.innerHTML = '<div class="tradingview-widget-container__widget"></div>';
    const s = document.createElement("script");
    s.src = `https://s3.tradingview.com/external-embedding/${file}`;
    s.async = true;
    s.text = JSON.stringify(cfg);
    c.appendChild(s);
  }
  function widgets() {
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    const theme = dark ? "dark" : "light";
    tv("#tv-ticker", "embed-widget-ticker-tape.js", {
      symbols: [
        { proName: "FOREXCOM:SPXUSD", title: "S&P 500" }, { proName: "FOREXCOM:NSXUSD", title: "ナスダック100" },
        { proName: "FOREXCOM:DJI", title: "NYダウ" }, { proName: "INDEX:NKY", title: "日経平均" },
        { proName: "FX_IDC:USDJPY", title: "ドル円" }, { proName: "FX:EURUSD", title: "ユーロドル" },
        { proName: "TVC:GOLD", title: "金" },
        { proName: "TVC:USOIL", title: "WTI原油" }, { proName: "BITSTAMP:BTCUSD", title: "ビットコイン" },
        { proName: "CAPITALCOM:VIX", title: "VIX" },
      ],
      showSymbolLogo: true, isTransparent: true, displayMode: "adaptive", colorTheme: theme, locale: "ja",
    });
    tv("#tv-overview", "embed-widget-market-overview.js", {
      colorTheme: theme, dateRange: "1D", showChart: true, locale: "ja", width: "100%", height: 470,
      isTransparent: true, showSymbolLogo: true, showFloatingTooltip: true,
      tabs: [
        { title: "指数", symbols: [{ s: "FOREXCOM:SPXUSD", d: "S&P 500" }, { s: "FOREXCOM:NSXUSD", d: "ナスダック100" }, { s: "FOREXCOM:DJI", d: "NYダウ" }, { s: "INDEX:NKY", d: "日経平均" }, { s: "INDEX:DEU40", d: "DAX" }, { s: "FOREXCOM:UKXGBP", d: "FTSE100" }] },
        { title: "為替", symbols: [{ s: "FX_IDC:USDJPY", d: "ドル円" }, { s: "FX:EURUSD", d: "ユーロドル" }, { s: "FX_IDC:EURJPY", d: "ユーロ円" }, { s: "FX:GBPUSD", d: "ポンドドル" }, { s: "TVC:DXY", d: "ドル指数" }] },
        { title: "債券", symbols: [{ s: "TVC:US02Y", d: "米2年債" }, { s: "TVC:US10Y", d: "米10年債" }, { s: "TVC:US30Y", d: "米30年債" }, { s: "TVC:JP10Y", d: "日本10年債" }, { s: "TVC:DE10Y", d: "独10年債" }] },
        { title: "商品", symbols: [{ s: "TVC:USOIL", d: "WTI原油" }, { s: "TVC:UKOIL", d: "ブレント原油" }, { s: "TVC:GOLD", d: "金" }, { s: "TVC:SILVER", d: "銀" }, { s: "COMEX:HG1!", d: "銅" }] },
        { title: "暗号資産", symbols: [{ s: "BITSTAMP:BTCUSD", d: "ビットコイン" }, { s: "BITSTAMP:ETHUSD", d: "イーサリアム" }, { s: "BINANCE:SOLUSDT", d: "ソラナ" }, { s: "BITSTAMP:XRPUSD", d: "XRP" }] },
      ],
    });
  }

  // ---------- 更新ボタン ----------
  function cfg() {
    const host = location.hostname;
    const defOwner = host.endsWith(".github.io") ? host.split(".")[0] : "";
    const defRepo = host.endsWith(".github.io") ? (location.pathname.split("/").filter(Boolean)[0] || "") : "";
    return {
      owner: store.get("owner", "") || defOwner, repo: store.get("repo", "") || defRepo,
      token: store.get("token", ""), auto: store.get("auto", true), autoMin: store.get("autoMin", 60),
    };
  }

  let toastTimer;
  function toast(msg, ms = 4000) {
    const t = $("#toast"); t.textContent = msg; t.classList.add("show");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), ms);
  }

  let busy = false;
  async function triggerUpdate(auto = false) {
    if (busy) return;
    const c = cfg();
    if (!c.token || !c.owner || !c.repo) {
      if (!auto) { toast("最初に設定（歯車）でトークンを登録してください"); openSettings(); }
      return;
    }
    busy = true;
    const btn = $("#refresh"), label = btn.querySelector("span");
    btn.disabled = true; btn.classList.add("spin");
    const before = state.meta ? state.meta.updated : "";
    const started = Date.now();
    const api = `https://api.github.com/repos/${encodeURIComponent(c.owner)}/${encodeURIComponent(c.repo)}/actions/workflows/${WORKFLOW}`;
    const headers = { Authorization: `Bearer ${c.token}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28" };
    const done = (msg) => { busy = false; btn.disabled = false; btn.classList.remove("spin"); label.textContent = "今すぐ更新"; if (msg) toast(msg, 6000); };
    try {
      store.set("lastDispatch", Date.now());
      const r = await fetch(`${api}/dispatches`, { method: "POST", headers, body: JSON.stringify({ ref: "main" }) });
      if (r.status !== 204) {
        const why = r.status === 401 ? "トークンが無効か期限切れです" : r.status === 404 ? "ユーザー名・リポジトリ名、またはトークンの権限（Actions: 読み書き）を確認してください" : r.status === 403 ? "トークンに Actions の書き込み権限がありません" : `GitHub エラー ${r.status}`;
        return done(`更新を開始できませんでした：${why}`);
      }
      toast(auto ? "前回から時間がたっているので、自動で最新ニュースを集めています（1〜3分）" : "最新ニュースを集めて邦訳しています（1〜3分）");
      for (let i = 0; i < 60; i++) {
        await new Promise((res) => setTimeout(res, 8000));
        label.textContent = `更新中 ${Math.round((Date.now() - started) / 1000)}秒`;
        try {
          const m = await getJSON("data/meta.json");
          if (m.updated && m.updated !== before) {
            await loadAll();
            return done(`更新しました：新たに ${m.new_translated}件を邦訳`);
          }
        } catch { /* 公開の反映待ち */ }
        if (i % 3 === 2) {
          try {
            const rr = await fetch(`${api}/runs?per_page=1&event=workflow_dispatch`, { headers });
            const run = (await rr.json()).workflow_runs?.[0];
            if (run && new Date(run.created_at).getTime() > started - 60000 && run.status === "completed" && run.conclusion !== "success") {
              return done(`更新に失敗しました（${run.conclusion}）。GitHub の Actions 画面で詳細を確認できます`);
            }
          } catch { /* 無視 */ }
        }
      }
      done("時間内に反映されませんでした。少したってからページを開き直してください");
    } catch (e) {
      done(`通信エラー：${e.message}`);
    }
  }

  function maybeAutoUpdate() {
    const c = cfg();
    if (!c.auto || !c.token || !state.meta) return;
    const age = (Date.now() - new Date(state.meta.updated)) / 60000;
    const sinceDispatch = (Date.now() - store.get("lastDispatch", 0)) / 60000;
    if (age >= c.autoMin && sinceDispatch >= 10) triggerUpdate(true);
  }

  // ---------- 設定 ----------
  function openSettings() {
    const c = cfg();
    $("#s-owner").value = c.owner; $("#s-repo").value = c.repo; $("#s-token").value = c.token;
    $("#s-auto").checked = c.auto; $("#s-autoMin").value = c.autoMin;
    $("#settings").showModal();
  }
  $("#settings").addEventListener("close", () => {
    if ($("#settings").returnValue !== "save") return;
    store.set("owner", $("#s-owner").value.trim()); store.set("repo", $("#s-repo").value.trim());
    store.set("token", $("#s-token").value.trim()); store.set("auto", $("#s-auto").checked);
    store.set("autoMin", Math.max(15, Number($("#s-autoMin").value) || 60));
    toast("保存しました");
  });

  // ---------- イベント ----------
  document.addEventListener("click", (e) => {
    const tkb = e.target.closest("button.tk");
    if (tkb) { e.preventDefault(); openTicker(tkb); return; }
    if (e.target.closest("#tkpop .x") || (!e.target.closest("#tkpop") && $("#tkpop"))) $("#tkpop")?.classList.remove("show");
    const t = e.target.closest("[data-tab]");
    if (t) { $("#tkpop")?.classList.remove("show"); e.preventDefault(); state.tab = t.dataset.tab; state.shown = PAGE; state.q = ""; $("#q").value = ""; history.replaceState(null, "", `#${state.tab}`); renderTabs(); renderNews(); scrollTo({ top: 0 }); return; }
    if (e.target.closest("[data-en]")) { e.target.closest("article, .hero-main").classList.toggle("show-en"); return; }
    if (e.target.id === "more") { state.shown += PAGE; renderNews(); return; }
    const cf = e.target.closest("#calFilter button");
    if (cf) { state.calMode = cf.dataset.v; store.set("calMode", state.calMode); renderCalendar(); }
  });
  let qTimer;
  $("#q").addEventListener("input", (e) => { clearTimeout(qTimer); qTimer = setTimeout(() => { state.q = e.target.value.trim(); state.shown = PAGE; renderNews(); }, 200); });
  $("#refresh").addEventListener("click", () => triggerUpdate(false));
  $("#openSettings").addEventListener("click", openSettings);
  addEventListener("hashchange", () => { const h = location.hash.slice(1); if (h in LABEL) { state.tab = h; renderTabs(); renderNews(); } });
  // タブに戻ってきた時、表示が古ければ最新データを読み直す
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && !busy) loadAll().then(maybeAutoUpdate); });

  // ---------- 起動 ----------
  clocks(); setInterval(clocks, 30000); setInterval(renderStatus, 60000);
  widgets();
  loadAll().then(() => {
    maybeAutoUpdate();
    setTimeout(() => store.set("lastVisit", new Date().toISOString().replace(/\.\d+Z$/, "Z")), 4000);
  });
})();
