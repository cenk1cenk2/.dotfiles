# shellcheck shell=zsh

function open() {
  handlr open "$@"
}

[[ -o interactive ]] || return 0

_open() {
  _arguments -s \
    '(-s --selector)'{-s,--selector}'[override the configured selector command]:selector:_command_names -e' \
    '(-e --enable-selector)'{-e,--enable-selector}'[override whether the selector is enabled]:enabled:(true false)' \
    '*:path or url:_files'
}
compdef _open open
