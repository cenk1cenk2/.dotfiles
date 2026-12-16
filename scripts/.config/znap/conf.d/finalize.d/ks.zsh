# shellcheck shell=zsh

function ks() {
  local context
  if [[ $# -gt 0 && $1 != -* ]]; then
    context=$1
    shift
    set -- --context "$context" "$@"
  else
    local -i i
    for ((i = 1; i <= $#; i++)); do
      case ${@[i]} in
      --context=*) context=${@[i]#--context=} ;;
      --context) context=${@[i + 1]} ;;
      esac
    done
    [[ -n $context ]] || context="$(command kubectl config current-context 2>/dev/null)"
  fi

  tmux-title "k9s${context:+@$context}" k9s "$@"
}

[[ -o interactive ]] || return 0

_ks() {
  (( CURRENT == 2 )) || return 1
  local -a contexts=(${(f)"$(command kubectl config get-contexts -o name 2>/dev/null)"})
  compadd -- "${contexts[@]}"
}
compdef _ks ks
