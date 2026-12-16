# shellcheck shell=sh

jq=/usr/bin/jq
[ -x "$jq" ] || jq=jq
pueue status -j 2>/dev/null | "$jq" -r '
  [.tasks[].status | to_entries[] | (.value.result // .key)
    | if type == "object" then "Failed" else . end]
  | group_by(.)
  | map("\(.[0]): \(length)")
  | join(" | ")
' 2>/dev/null
