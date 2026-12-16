#!/usr/bin/env bash
# 厳選まとめが重なって動いたときに、すぐ終わるための判定。
# origin/main の data/digest.json が最近（既定30分以内）コミットされていれば、
# 別の回がすでにまとめを作ったとみなし、終了コード 0 で「スキップ」と表示する。
# まとめを作るべきときは終了コード 1 を返す。
#   SKIP_MIN=分  … 判定の時間（既定 30）
#   FORCE=1      … 判定せず必ず作る（手動で作り直したいとき）
set -u
SKIP_MIN=${SKIP_MIN:-30}
if [ "${FORCE:-0}" = "1" ]; then echo "FORCE=1 のため、まとめを作ります"; exit 1; fi
if ! git fetch -q origin main; then echo "fetch に失敗。まとめを作ります"; exit 1; fi
last=$(git log -1 --format=%ct origin/main -- data/digest.json)
if [ -z "$last" ]; then echo "digest.json の履歴なし。まとめを作ります"; exit 1; fi
age=$(( $(date +%s) - last ))
if [ "$age" -lt $((SKIP_MIN * 60)) ]; then
  echo "スキップ：digest.json は $((age / 60)) 分前に更新済み（${SKIP_MIN}分以内）。何もせず終了してください"
  exit 0
fi
echo "digest.json は $((age / 60)) 分前の更新。まとめを作ります"
exit 1
