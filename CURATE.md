# Claude による厳選まとめの作り方

定期実行される Claude のセッションが、この手順でトップページの「トップニュース」と各カテゴリの厳選要約（`data/digest.json`）を作る。

## 手順

0. **最初に** `bash scripts/should_skip.sh` を実行する。「スキップ」と表示された（終了コード 0）なら、main の `data/digest.json` が90分以内に別の回で更新済みなので、**ほかのファイルは読まず、何もせずに終了する**（定時の回と遅れた回が重なったときに使う量を減らすため）。「まとめを作ります」と表示されたら（終了コード 1）次へ進む
1. `bash scripts/ensure_fresh.sh` で最新にする（`git pull` に加え、素材が60分より古ければニュース収集を起動して最大10分待つ。GitHub の定時実行は遅れたり飛ばされたりするため）
2. 次を読む
   - `data/pool.json`：直近36時間の話題（同じ話題は1件にまとめ済み）のうち重要度上位60件（上位に入らないカテゴリは各5件まで補う。合計60〜110件ほど）を重要度順に並べた英語の素材。`nsrc` は報じた媒体の数、`related` は同じ話題を報じた別媒体
   - `data/calendar.json`：今週の経済指標の予定（要点を書くときの参考）
3. 選ぶ
   - **top**：市場全体を動かす、または投資判断に効く話題を **6件**（サイトでは新しい順に並ぶ）
   - **sections**：次の11カテゴリそれぞれ **3件**（素材が足りなければ少なくてよい）。top と重複させない
     `stocks`(株) `crypto`(暗号資産) `private`(民間企業：IPO・M&A・未上場) `options`(オプション・ボラティリティ) `sectors`(セクター) `bonds`(国債・金利・中央銀行) `forex`(通貨) `world`(世界指数：日欧アジア) `commodities`(商品) `etf`(ETF) `funds`(投資信託・運用会社)
   - 優先：複数の大手媒体（Reuters、Bloomberg、WSJ、FT、CNBC、MarketWatch、Nikkei Asia、CoinDesk など）が報じた話題、数字の動きがはっきりしている話題、今後の予定に関わる話題
   - 除外：株価ページ・人物紹介ページ・PR記事・個人向けの節約記事・市場と関係の薄い政治や芸能の話題・小さな地方媒体だけが報じた話題・同じ話の言い換え
4. 書く（すべて日本語、自分の言葉で。原文の文章をそのまま訳し写さない）
   - `title`：40字以内。何が起きたかが一目でわかる見出し
   - `summary`：2〜3文、150字以内。素材にある事実だけを書く。素材にない数字や理由を足さない
   - **太字**：`summary`・`why`・`overview` の中で、投資判断に一番効く箇所（数字の変化、決定事項、予定など）を `**…**` で囲む。1項目につき1〜2か所まで。`title` には付けない
   - 数字や値動きは「1.5％高」「4％近く上げた」「利上げ」のように、数字と方向が分かる書き方にする（サイトで自動的に上昇＝緑・下落＝赤・金融政策＝黄に色付けされる）
   - `why`：top のみ。投資家にとっての注目点を60字以内（任意）
   - `sources`：素材の `link` と `related` から最大3件（http で始まる URL だけ） `{"name": 媒体名, "url": URL}`。大手媒体を先に
   - `time`：素材の `published` をそのまま
   - `tickers`：その記事の主役になっている銘柄・指数・通貨・商品・暗号資産を、重要な順に最大4つ。TradingView の銘柄コードで書く（例 `NASDAQ:NVDA`、`TSE:7203`、`TVC:USOIL`、`BITSTAMP:BTCUSD`）。まず `scripts/tickers.json` にあるコードを使う（素材の `tickers` は自動で付けた候補なので、合っていなければ直す）。辞書にない銘柄は正しいコードが確かな時だけ書き、必要なら `scripts/tickers.json` に追記してよい（`ja` に本文で使った日本語名を入れると本文が色付けされる）。本文（title / summary）では、`ja` にある日本語名で銘柄を書く
   - `overview`：今日の相場の要点を **3〜5個の箇条書き**。各項目は `{"time": "…", "tag": "…", "tickers": ["…"], "text": "…"}`。サイトでは **時刻｜【タグ】｜【内容】の順**で1項目1行に並ぶ（時刻は日本時間で表示）
     - `time`：その項目の元になった素材の `published`（UTC の ISO 形式のまま）。予定の項目は、予定時刻を UTC で書く（例 日本時間22:30 → `"2026-12-10T13:30:00Z"`。サイトで「予定」と色分けされる）
     - `tag`：その項目のテーマを2〜5字で必ず付ける（例「金融政策」「決算」「為替」「日本株」「米国株」「原油」「暗号資産」「指標予定」「地政学」）
     - `tickers`：関係する銘柄コードを最大3つ（なければ空）
     - `text`：内容。1項目60字以内、文末の「。」は不要。tag と同じ言葉で書き出さず、結論（何がどう動いたか）から書く
     - 予定（雇用統計・CPI・FOMC など）が近ければ1項目入れる（tag は「指標予定」、time は予定時刻）。text には時刻を書かない（時刻は time で表示される）。並びは重要な順
5. `data/digest.json` に下の形で保存し、`python3 scripts/check_digest.py` で検査する（エラーが出たら直す）
6. `python3 scripts/mark_new.py` を**毎回**実行する。前回のまとめ（git の HEAD にある `data/digest.json`）と出典 URL・見出しで照合し、前回の top にも各カテゴリにも無かったトップニュースに `"new": true` を付ける（サイトで「New!」バッジが出る。カテゴリ別の欄には付けない）。`new` は手で書かない。**コミットより前に**実行すること（コミット後だと自分自身と比べてしまう）
7. `git add data/digest.json scripts/tickers.json && git commit -m "Claude 厳選まとめ" && git push origin HEAD:main`（作業ブランチにいても main に送る。push に失敗したら `git pull --rebase origin main` してからもう一度）

## digest.json の形

```json
{
  "generated": "2026-11-30T03:00:00Z",
  "by": "Claude",
  "overview": [{"time": "2026-11-29T21:30:00Z", "tag": "金融政策", "tickers": ["TVC:US10Y"], "text": "…"}, {"time": "2026-11-30T13:30:00Z", "tag": "指標予定", "tickers": [], "text": "…"}],
  "top": [{"title": "…", "summary": "…", "why": "…", "time": "…", "new": true, "tickers": ["NASDAQ:NVDA", "SP:SPX"], "sources": [{"name": "Reuters", "url": "https://…"}]}],
  "sections": {"stocks": [{"title": "…", "summary": "…", "time": "…", "sources": [{"name": "…", "url": "…"}]}], "crypto": [], "…": []}
}
```
