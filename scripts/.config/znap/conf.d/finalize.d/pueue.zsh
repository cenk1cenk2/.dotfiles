# shellcheck shell=zsh

(( $+commands[pueue] )) || return 0
alias q=pueue

[[ -o interactive && -z $ZNAP_HEADLESS ]] || return 0

to-pueue-task-widget() {
  if [[ $BUFFER == 'q add -- '* ]]; then
    BUFFER="${BUFFER#q add -- }"
  else
    BUFFER="q add -- $BUFFER"
  fi

  zle .end-of-line
}

zle -N to-pueue-task-widget
bindkey '^S' to-pueue-task-widget
bindkey -M vicmd '^S' to-pueue-task-widget
bindkey -M viins '^S' to-pueue-task-widget
