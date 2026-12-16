# shellcheck shell=zsh

[[ -o interactive ]] || return 0

# Only pause Python-backed type-ahead; Tab bypasses the autocomplete worker.
zstyle -e ':autocomplete:' delay '
  [[ $LBUFFER == (tdp|prq|remsi.py|kf|jumpy|ssh-tunnel|update|upload|qf|argocd-core)[[:space:]]* ]] && reply=(0.18)
'

# Wrap only the function emitted by each generator, never the command itself.
znap function _tdp_completion 'eval "$(tdp completion zsh)"'
compdef _tdp_completion tdp

znap function _prq_completion 'eval "$(prq completion zsh)"'
compdef _prq_completion prq

znap function _remsipy_completion 'eval "$(remsi.py completion zsh)"'
compdef _remsipy_completion remsi.py

znap function _kf_completion 'eval "$(kf completion zsh)"'
compdef _kf_completion kf

znap function _yay_dep_completion 'eval "$(yay-dep completion zsh)"'
compdef _yay_dep_completion yay-dep

znap function _broken_links_completion 'eval "$(broken-links completion zsh)"'
compdef _broken_links_completion broken-links

znap function _jumpy_completion 'eval "$(jumpy completion zsh)"'
compdef _jumpy_completion jumpy

znap function _update_completion 'eval "$(update completion zsh)"'
compdef _update_completion update

znap function _ssh_tunnel_completion 'eval "$(ssh-tunnel completion zsh)"'
compdef _ssh_tunnel_completion ssh-tunnel

znap function _upload_completion 'eval "$(upload completion zsh)"'
compdef _upload_completion upload

znap function _argocd_core_completion 'eval "$(argocd-core completion zsh)"'
compdef _argocd_core_completion argocd-core

znap function _qf_completion 'eval "$(qf completion zsh)"'
compdef _qf_completion qf
