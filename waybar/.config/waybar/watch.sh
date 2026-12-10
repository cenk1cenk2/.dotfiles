#!/bin/sh
# Publishes one status watcher's lines to $XDG_RUNTIME_DIR/waybar/<name>.json
# for every bar to `tail -F`, so a module costs one watcher however many bars
# show it. Run by waybar-watch@<name>.service.
#
# Each line is written to a temp file and renamed over the target: tail -F
# follows the rename and never sees a half-written line.

out="$XDG_RUNTIME_DIR/waybar/$1.json"

# Runtime-PM state of the NVIDIA dGPU, read from sysfs only: anything that
# talks to the driver (nvidia-smi, NVML, the nvidia_0 backlight) resets its
# idle timer and keeps it awake. The firmware drops the dGPU off the PCI bus
# in integrated mode, so finding none means "integrated", not an error.
dgpu_status() {
  dev=
  for d in /sys/bus/pci/devices/*; do
    read -r vendor <"$d/vendor" && read -r class <"$d/class" || continue
    case "$vendor:$class" in 0x10de:0x0300* | 0x10de:0x0302*)
      dev=$d
      break
      ;;
    esac
  done
  if [ -z "$dev" ]; then
    echo '{"text": "󰘚","tooltip": "Integrated mode: no dGPU on the PCI bus"}'
    return
  fi
  last=
  tick=0
  while :; do
    read -r state <"$dev/power/runtime_status"
    # The tooltip's totals move while the state holds, so refresh every 30 s.
    if [ "$state" != "$last" ] || [ $((tick % 15)) -eq 0 ]; then
      read -r awake <"$dev/power/runtime_active_time"
      read -r asleep <"$dev/power/runtime_suspended_time"
      jq -nc --arg state "$state" --argjson awake "$awake" --argjson asleep "$asleep" '{
        text: "󰢮",
        class: (if $state == "suspended" then "" else "warning" end),
        tooltip: "dGPU \($state)\nasleep \($asleep / 60000 | floor)m, awake \($awake / 60000 | floor)m since boot (\(if $awake + $asleep > 0 then $asleep * 100 / ($awake + $asleep) | floor else 0 end)% asleep)"
      }'
      last=$state
    fi
    tick=$((tick + 1))
    sleep 2
  done
}

case "$1" in
  stt) set -- "$HOME/.config/wayland/scripts/speech.py" stt status --watch ;;
  tts) set -- "$HOME/.config/wayland/scripts/speech.py" tts status --watch ;;
  copywriter) set -- "$HOME/.config/wayland/scripts/copywriter.py" status --watch ;;
  recorder) set -- "$HOME/.config/wayland/scripts/recorder.py" status --watch ;;
  zoom) set -- "$HOME/.config/hypr/scripts/zoom.py" status --watch ;;
  remote) set -- "$HOME/.config/hypr/scripts/virtual-display.py" status --name SUNSHINE --watch ;;
  gpu)
    set -- sh -c 'nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits -lms 5000 |
      awk '"'"'{c=($1>=72)?"critical":(($1>=62)?"warning":""); printf "{\"text\":\"%d\",\"class\":\"%s\"}\n",$1,c; fflush()}'"'"''
    ;;
  dgpu) set -- dgpu_status ;;
  *)
    echo "unknown watcher: $1" >&2
    exit 2
    ;;
esac

"$@" | while IFS= read -r line; do
  printf '%s\n' "$line" >"$out.tmp" && mv -f "$out.tmp" "$out"
done
