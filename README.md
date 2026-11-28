# Market News（個人用トレーディングニュース）

海外のマーケットニュースを RSS で集め、DeepL で邦訳して表示する個人用サイトです。
GitHub Actions が 1日6回（日本時間 6:30 / 9:30 / 12:30 / 16:30 / 21:30 / 23:30）と、サイトの「今すぐ更新」ボタンで更新します。

## しくみ

1. `scripts/update.py` が `scripts/feeds.json` の取得元（CNBC、MarketWatch、WSJ、FT、Yahoo Finance、CoinDesk、FRB、Google News 経由の Reuters / Bloomberg など約30本）から記事を集める
2. 見出し（主要媒体は要約も）を DeepL API Free で邦訳。月 50万文字の無料枠を、枠の更新日まで均等に割り振って使う
3. 経済指標の予定は Forex Factory の週間カレンダーから取得し、指標名を日本語に置き換える
4. `data/` に保存して GitHub Pages に公開

## 費用

すべて無料枠で動きます（GitHub Actions：公開リポジトリは無料、DeepL API Free：月 50万文字まで無料）。

## 設定

| 場所 | 名前 | 内容 |
|---|---|---|
| Settings → Secrets and variables → Actions | `DEEPL_API_KEY` | DeepL API Free のキー（必須） |
| 同上 | `GOOGLE_TRANSLATE_API_KEY` | Google Cloud Translation のキー（任意。入れると訳せる記事数が約2倍） |
| Settings → Pages → Source | GitHub Actions | 公開方法 |
| サイト右上の歯車 | GitHub トークン | 「今すぐ更新」ボタン用（Actions の読み書き権限だけ） |

## 調整

- 取得元の追加・停止：`scripts/feeds.json`
- 要約の長さ・対象：`.github/workflows/update.yml` の `SUMMARY_CHARS` / `SUMMARY_MIN_PRIORITY`
- 更新時刻：`.github/workflows/update.yml` の `cron`（UTC で書く。日本時間 −9 時間）
