#!/usr/bin/env bash
# 厳選まとめを書く前に、素材（data/pool.json）が新しいか確かめる。
# 古ければ（既定60分超）ニュース収集を手動で起動し、最大10分待って取り込む。
# GitHub の定時実行が遅れたり飛ばされたりしても、古い素材でまとめを作らないため。
set -u
MAX_AGE=${MAX_AGE:-3600}
REPO=${REPO:-smatsu23-code/market-news}
age() {
  python3 -c "
import json, datetime
u = json.load(open('data/pool.json'))['updated']
t = datetime.datetime.fromisoformat(u.replace('Z', '+00:00'))
print(int((datetime.datetime.now(datetime.timezone.utc) - t).total_seconds()))"
}
git pull -q --rebase origin main
a=$(age)
if [ "$a" -lt "$MAX_AGE" ]; then echo "素材は新しい（$((a / 60))分前）"; exit 0; fi
echo "素材が古い（$((a / 60))分前）。ニュース収集を起動します"
if ! gh api -X POST "repos/$REPO/actions/workflows/update.yml/dispatches" -f ref=main; then
  echo "収集を起動できませんでした。今ある素材で続けます"; exit 0
fi
for _ in $(seq 1 40); do
  sleep 15
  git pull -q --rebase origin main
  a=$(age)
  if [ "$a" -lt 900 ]; then echo "素材を更新しました（$((a / 60))分前）"; exit 0; fi
done
echo "10分待っても素材が更新されませんでした。今ある素材で続けます"
