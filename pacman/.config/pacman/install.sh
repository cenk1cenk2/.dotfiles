#!/usr/bin/env zsh

LOAD="${1:-minimum.txt}"
shift

echo "Loading packages from: $LOAD"

cat "$LOAD"

yay -S --needed --noconfirm --diffmenu=false "${@}" - <"$LOAD"

case "$LOAD" in
"gaming.txt")
  echo "Performing gaming specific setup..."
  # steamtinkerlaunch compat add
  sudo setcap 'CAP_SYS_NICE=eip' "$(which gamescope)"
  ;;
"audio.txt")
  echo "Performing audio specific setup..."
  if ! id -nG "$USER" | grep -qw realtime; then
    sudo usermod -aG realtime "$USER" &&
      print -P "\a\n%B%K{yellow}%F{black} ACTION NEEDED %f%k log out and back in to join the realtime group%b"
  fi
  ;;
*)
  echo "Nothing to perform additionally."
  ;;
esac
