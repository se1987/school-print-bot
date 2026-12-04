#!/usr/bin/env bash
# PostToolUse(Bash) フック: Claude が PR を作成したことを検知し、
# CI 監視と AI レビューボット（review-bot.conf の REVIEWER）への定期レビュー依頼を始めるよう Claude に指示する。
#
# フックからは MCP ツール（PR の購読や定期タスクの作成）を直接呼べないため、
# additionalContext で Claude に手順を渡す。PR 作成以外のコマンドでは何も出力しない。
set -euo pipefail

input="$(cat)"
command="$(jq -r '.tool_input.command // ""' <<<"$input")"
output="$(jq -r '.tool_response | if type == "object" then (.stdout // "") else tostring end' <<<"$input")"

# PR 作成コマンドか判定する
#   - gh pr create
#   - gh api ... repos/OWNER/REPO/pulls への POST（-f/-F/--field/--input があると gh api は POST になる）
# -X / --method で明示されたメソッド（最後の指定が有効）。GET などが明示されていれば、-f があっても作成ではない
method="$(grep -Eo -e '(^|[[:space:]])(-X[[:space:]]*|--method[[:space:]=]+)[A-Za-z]+' <<<"$command" | tail -n1 | sed -E 's/.*(-X|--method)[[:space:]=]*//' | tr '[:lower:]' '[:upper:]' || true)"

is_pr_create=false
if grep -Eq '(^|[;&|[:space:]])gh[[:space:]]+pr[[:space:]]+create' <<<"$command"; then
  is_pr_create=true
elif grep -Eq '(^|[;&|[:space:]])gh[[:space:]]+api' <<<"$command" \
  && grep -Eq 'repos/[^/[:space:]"'"'"']+/[^/[:space:]"'"'"']+/pulls([[:space:]"'"'"'?]|$)' <<<"$command" \
  && { [ "$method" = POST ] \
    || { [ -z "$method" ] && grep -Eq '[[:space:]](-f|-F|--field|--raw-field|--input)[[:space:]=]' <<<"$command"; }; }; then
  is_pr_create=true
fi
[ "$is_pr_create" = true ] || exit 0

# 作成された PR の URL を出力から拾う。URL がなければ反応しない
# （コマンド文字列だけで判定すると、PR 作成コマンドを文字列として含むだけのコマンドでも誤って反応するため。
#   gh api で --jq .number のように URL を捨てると検知できないので、PR 作成時は html_url を出力する）
pr_url="$(grep -Eo 'https://github\.com/[^/[:space:]"]+/[^/[:space:]"]+/pull/[0-9]+' <<<"$output" | head -n1 || true)"
[ -n "$pr_url" ] || exit 0
owner="$(cut -d/ -f4 <<<"$pr_url")"
repo="$(cut -d/ -f5 <<<"$pr_url")"
number="$(cut -d/ -f7 <<<"$pr_url")"
target="${owner}/${repo}#${number}"

REVIEWER=coderabbit
conf="$(dirname "$0")/review-bot.conf"
# shellcheck source=/dev/null
[ -f "$conf" ] && . "$conf"
case "$REVIEWER" in
  codex) bot_name="Codex" ;;
  *) bot_name="CodeRabbit" ;;
esac

context="$(cat <<EOF
[PR 作成フック] PR ${target} が作成されました。リポジトリの .claude/settings.json の設定により、次の2つを行ってください。

1. CI の監視: subscribe_pr_activity で owner=${owner}, repo=${repo}, pullNumber=${number} を購読し、CI の結果やレビューに対応する。
2. ${bot_name} への定期レビュー依頼: create_trigger で、このセッションに戻ってくる1時間ごとの定期タスクを作る。
   - name: "Review nudge ${owner}/${repo}#${number}"
   - cron_expression: "0 * * * *"
   - initiation: "human_schedule"
   - prompt: 「リポジトリのルートで bash .claude/hooks/review-nudge.sh ${owner} ${repo} ${number} を実行する。最後の行が CLOSED なら、list_triggers で name が "Review nudge ${owner}/${repo}#${number}" の定期タスクを探して delete_trigger で削除する。GAVE_UP なら、ボットが同じコミットへの依頼に応答していないことをユーザーに一度だけ伝える（同じコミットについて伝え済みなら何もしない）。REQUESTED・ALREADY_REVIEWED・RECENTLY_REQUESTED なら他には何もしない。スクリプトがエラーになったら、その内容をユーザーに伝える。」
   同じ name の定期タスクがすでにあれば作らない。スクリプトは最新コミットが ${bot_name} に未レビューで、前回の依頼から1時間たっているときだけ、1コミットにつき最大3回までコメントを投稿する。

作成したことをユーザーに一言伝えること。
EOF
)"

jq -n --arg ctx "$context" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $ctx}}'
