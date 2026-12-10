# Hyprland Configuration

Modular Hyprland configuration with feature parity to Sway setup.

## Structure

```
hyprland/.config/hypr/
├── hyprland.conf              # Main configuration file
├── hyprpaper.conf             # Wallpaper daemon configuration
├── hyprqt6engine.conf         # Qt6 platform theme configuration
├── application-style.conf     # Qt application styling
├── definitions.conf           # User variables and command definitions
├── themes/custom/
│   └── definitions.conf       # Theme colors, fonts, GTK settings
├── inputs/
│   ├── default-keyboard.conf  # Keyboard configuration (us,de,tr layouts)
│   └── default-touchpad.conf  # Touchpad and device-specific settings
├── outputs/
│   └── default-screen.conf    # Monitor configuration (with kanshi)
├── modes/
│   ├── resize.conf            # Resize mode (submap)
│   └── screenshot.conf        # Screenshot mode (submap)
├── config.d/
│   ├── 00-default.conf        # Default keybindings
│   ├── 50-systemd-user.conf   # Systemd integration
│   ├── 90-theming.conf        # GTK theme application
│   ├── 98-window-rules.conf   # Window rules
│   └── 99-autostart.conf      # Autostart applications
└── scripts/                   # Helper scripts (to be ported)
```

## Environment Variables

Environment variables are prepared by UWSM before Hyprland starts. Keep compositor, toolkit, and GPU selection variables in `uwsm/.config/uwsm/env*` so they reach Hyprland and the user systemd environment.

UWSM loads the common file plus profile files selected by the display-manager session:

- `uwsm/.config/uwsm/env` - common Wayland/toolkit/application environment.
- `uwsm/.config/uwsm/env-hyprland` - Hyprland desktop identity and Hyprcursor environment.
- `uwsm/.config/uwsm/env-amd` - AMD media acceleration profile.
- `uwsm/.config/uwsm/env-nvidia` - NVIDIA-default profile.
- `uwsm/.config/uwsm/env-hybrid` - Intel-driven compositor with NVIDIA as offload-only profile.

Common settings include `LIBSEAT_BACKEND=logind`, `WLR_XWAYLAND=/usr/local/bin/Xwayland`, Wayland Qt/GTK variables, cursor variables, `MANGOHUD=1`, `MOZ_ENABLE_WAYLAND=1`, and `DOCKER_BUILDKIT=1`.

## Hardware-Specific Sessions

Display-manager entries live in `rootfs/usr/local/share/wayland-sessions/` and select hardware profiles with UWSM's `-D` desktop list.

- **Hyprland AMD** runs `uwsm start -e -D Hyprland:Amd -- hyprland.desktop`.
- **Hyprland NVIDIA** runs `uwsm start -e -D Hyprland:Nvidia -- hyprland.desktop` and keeps NVIDIA as the default renderer/offload target.
- **Hyprland Hybrid** runs `uwsm start -e -D Hyprland:Hybrid -- hyprland.desktop` and gives Hyprland the Intel iGPU only, keeping the NVIDIA dGPU as an on-demand offload target.

`env-hybrid` detects the current `/dev/dri/card*` devices from sysfs vendor IDs at session start and exports `AQ_DRM_DEVICES` as the Intel card followed by the NVIDIA card. This avoids machine-specific udev rules while avoiding hard-coded card numbering in the shared dotfiles repo. The Intel card comes first, so the compositor renders on the iGPU; the NVIDIA card is still listed, because without it Proton cannot present from the dGPU and dGPU-wired outputs (the HDMI port, the muxed eDP) go dark. When the firmware hides the dGPU, the list is the Intel card alone. `env-hybrid` does not export global NVIDIA PRIME/offload variables such as `__NV_PRIME_RENDER_OFFLOAD=1`, `__GLX_VENDOR_LIBRARY_NAME=nvidia`, or `GBM_BACKEND=nvidia-drm` — those are per-game launch options (native OpenGL games need `prime-run`). It sets `GSK_RENDERER=ngl` so GTK4 apps skip their Vulkan renderer's device probe, and selects the dGPU for Proton with `DXVK_FILTER_DEVICE_NAME=NVIDIA` / `VKD3D_FILTER_DEVICE_NAME=NVIDIA`.

Which processes hold NVIDIA device nodes does not by itself decide whether the dGPU can suspend: in fine-grained mode an open `/dev/nvidia0` nets to zero runtime-PM references, and `/dev/nvidiactl` and bare `/dev/dri/renderD*` opens take none. The driver mechanics, the measured findings and the open in-session blocker live in the `bat` section of the repository `CLAUDE.md`.

Chromium-based apps (Brave, Slack, Spotify, Electron) held `/dev/nvidia0` through MangoHud, not through anything Chromium does itself: MangoHud installs an *implicit* Vulkan layer, so the loader injects `libMangoHud.so` into any process that creates an instance — Chromium's startup GPU probe qualifies even with `--disable-features=Vulkan` — and layer init unconditionally dlopens `libnvidia-ml`, whose NVML init opens the device node. MangoHud's `blacklist=` config does not help; it only suppresses the overlay, long after the library and NVML have loaded. `MANGOHUD=0` is the only lever that stops it.

`env-hybrid` leaves the Mesa EGL pin (`__EGL_VENDOR_LIBRARY_FILENAMES`) unset on purpose: `winewayland.drv` presents through EGL, so without NVIDIA EGL Wine offers a one-device list and every Proton title runs on the iGPU.

The local `prime-run` (`rootfs/usr/local/bin/prime-run`, shadowing `/usr/bin/prime-run` since `/usr/local/bin` precedes `/usr/bin` in `PATH`) adds `MANGOHUD=1` to the packaged script's three offload variables. It is for **directly launched** native titles only.

**Steam games do not go through it, and do not need it.** The steam-runtime launcher resets `PATH` to `…/pv-runtime/steam-runtime-steamrt/bin:/usr/bin:/bin`, so `prime-run %command%` resolves to `/usr/bin/prime-run` — which never hands `MANGOHUD=1` back, hence no overlay. Its `__VK_LAYER_NV_optimus=NVIDIA_only` is inert as well: pressure-vessel does not import `nvidia_layers.json` into the container (only the MangoHud layers are present), so `VK_LAYER_NV_optimus` cannot load and cannot filter the device list. Left alone, DXVK takes the first adapter Wine offers and lands on the iGPU. `env-hybrid` fixes this session-wide with `DXVK_FILTER_DEVICE_NAME=NVIDIA` and `VKD3D_FILTER_DEVICE_NAME=NVIDIA`, which the translation layers read themselves inside the container; the DXVK log then shows `Found device: Intel… Skipping: Device filter` followed by `Found device: NVIDIA GeForce RTX 5070 Laptop GPU`. Diagnose adapter problems with `PROTON_LOG=1 %command%`, which writes `~/steam-<appid>.log`. For the overlay, add `MANGOHUD=1 %command%` as the launch option; native OpenGL titles still need the `mangohud` wrapper for its `LD_PRELOAD`, chained as `prime-run mangohud <game>`.

Check holders wake-free with `tdp nvidia show`: it resolves device names from sysfs IDs plus `/usr/share/hwdata/pci.ids` and locates holders with `fuser`, so it only ever `stat()`s the device nodes — verified under `strace` as zero `openat` on `/dev/nvidia*` and no PCI config-space reads. `--smi` is the opt-in that wakes the GPU; `nvidia-smi`, `btop`, and `lspci` all wake it unconditionally.

dGPU runtime power management support lives in `rootfs/`:
- `etc/modprobe.d/nvidia-power.conf` — `NVreg_DynamicPowerManagement=0x02` (fine-grained RTD3, paired with the udev rule's `power/control=auto`), `NVreg_EnableS0ixPowerManagement=1` and `NVreg_DynamicPowerManagementVideoMemoryThreshold=0`. Copied to `/etc` by `./install.py rootfs`, so an edit needs a re-install.
- `etc/udev/rules.d/80-nvidia-pm.rules` — runtime PM `auto` for the GPU (`0x030000` / `0x030200`) and its HDMI audio function (`0x040300`), and starts `nvidia-persistenced` and `nvidia-powerd` through `SYSTEMD_WANTS` once the driver binds a GPU, so neither runs when the firmware hides the dGPU.
- `nvidia-persistenced` is a Proton stability workaround for vkd3d-proton swapchain failures (`VK_ERROR_UNKNOWN`, -13); never toggle it or `nvidia-smi -pm` live. Details in `CLAUDE.md`.

Use `Hyprland NVIDIA` when the whole desktop should run on NVIDIA or the HDMI port must drive a monitor. Use `Hyprland Hybrid` for laptop sessions: Intel drives the internal panel and the dGPU serves offloaded games.

## Tool Choices

### Core Components

- **Compositor**: Hyprland
- **Wallpaper**: hyprpaper (official Hyprland)
- **Idle Daemon**: hypridle (official Hyprland)
- **Lock Screen**: hyprlock (official Hyprland)
- **Clipboard Manager**: clipse
- **Monitor Hotplug**: kanshi (kept from Sway config)
- **Notification Daemon**: swaync
- **Status Bar**: waybar
- **OSD**: swayosd

### Compositor-Agnostic Tools (Work with both Sway and Hyprland)

- **Autotiling**: autotiling-rs
- **Screenshots**: grim, slurp, swappy
- **Clipboard**: wl-copy, wl-paste
- **Launcher**: rofi
- **Terminal**: kitty
- **Gamma Control**: wl-gammarelay-rs
- **Media Control**: playerctl
- **File Manager**: thunar
- **Power Alert**: poweralertd
- **Input Remapping**: input-remapper

### Hyprland-Specific Additions

- **Workspace Naming**: hyprland-autoname-workspaces (replaces sworkstyle)
- **Window Switcher**: rofi with hyprctl (replaces swayr)
- **Qt Theming**: hyprqt6engine (Qt6 platform theme)
- **Qt Application Styling**: hyprland-qt-support (UI styling for Qt apps)
- **Polkit Agent**: hyprpolkitagent (authentication agent)
- **PipeWire Control**: hyprpwcenter (GUI audio control center)
- **Cursor Theme**: hyprcursor (native Wayland cursor support, replaces xcursor)

## Qt Application Theming

### hyprqt6engine

Qt6 platform theme configured in `hyprqt6engine.conf`:

- Sets fonts (GUI and monospace)
- Icon theme integration
- Widget style (Fusion recommended)
- Color scheme support
- Menu and shortcut display settings

Environment variable `QT_QPA_PLATFORMTHEME=hyprqt6engine` is set in main config.

### hyprland-qt-support

Application styling configured in `application-style.conf`:

- **roundness** (0-3): UI element rounding level
- **border_width** (0-3): Border thickness
- **reduce_motion** (true/false): Disable transitions/hover effects

## Cursor Configuration

### hyprcursor

Hyprcursor provides native Wayland cursor support with improved performance over xcursor.

Configuration in `config.d/90-theming.conf`:

```hyprlang
# Environment variables
env = HYPRCURSOR_THEME, $cursor-theme
env = HYPRCURSOR_SIZE, 24

# Native cursor settings
cursor {
    no_hardware_cursors = false
    enable_hyprcursor = true
}
```

- **HYPRCURSOR_THEME**: Cursor theme name (uses `$cursor-theme` variable from theme definitions)
- **HYPRCURSOR_SIZE**: Cursor size in pixels (default: 24)
- **enable_hyprcursor**: Enable native hyprcursor support (true)
- **no_hardware_cursors**: Disable hardware cursors if needed (false by default)

The cursor theme is also set via gsettings for GTK application compatibility.

## Wallpaper Configuration

hyprpaper is configured in `hyprpaper.conf`:

- Preload wallpapers before setting them
- Set per-monitor or all monitors
- IPC enabled for dynamic wallpaper changes
- Use `hyprctl hyprpaper reload` to change wallpapers on the fly

Example:

```bash
# Change wallpaper for all monitors
hyprctl hyprpaper reload ,"~/new-wallpaper.png"

# Change wallpaper for specific monitor
hyprctl hyprpaper reload "DP-1,~/new-wallpaper.png"
```

## Scratchpad

The scratchpad is a hidden workspace (special workspace) where you can temporarily store windows and toggle them on/off with a single keybind.

**Usage:**

- Press `$mod + Shift + D` to send any window to the scratchpad
- Press `$mod + D` to toggle the scratchpad (show/hide all windows in it)
- Multiple windows can exist in the scratchpad - they all appear/disappear together
- Windows in the scratchpad overlay on top of your current workspace

**Use cases:**

- Quick access to terminal, music player, or notes
- Temporary storage for windows you want to hide but keep running
- Multi-monitor workflows where you want windows available on any screen

The scratchpad uses Hyprland's native `special:scratch` workspace feature - no plugins required.

## Recording Mode

`$mod + R` enters recording mode — screen recording, speech-to-text,
text-to-speech and the copywriter all live in this one submap (mirrors the sway
recording mode; there is no separate AI mode).

### Screen Recording

- **r** - Toggle recording (start/stop)
- **R** (Shift+r) - Pause/resume recording
- **o** - Open OBS window
- **Q** (Shift+q) - Stop recording
- **z** - Toggle zoom (1.5x, native cursor zoom)

### Speech-to-Text (stt)

- **s** - stt → type, AI-enriched
- **S** (Shift+s) - stt → type, raw
- **c** - stt → clipboard, AI-enriched
- **C** (Shift+c) - stt → clipboard, raw
- **q** - Stop stt

### Text-to-Speech (tts)

- **t** - tts play/stop — reads the clipboard aloud, stops it when already speaking
- **T** (Shift+t) - Stop speaking

### Copywriter

- **w** - Refine clipboard through the copywriter
- **W** (Shift+w) - Kill copywriter

### General

- **Esc** - Exit recording mode

Recording is driven by `recorder.py`, speech-to-text by `speech.py stt` (the
`--enrich` variants pass the transcript through the configured LLM enricher
first), text-to-speech by `speech.py tts` (Kokoro-FastAPI, streamed as
raw PCM into `ffplay`), and clipboard refinement by `copywriter.py`.

## Scripts to Port

The following scripts still need migration:

1. `swap-workspace.sh` - Workspace swapping functionality (optional advanced feature)
2. `upload-image.sh` - Screenshot upload

## Migrated Scripts

The following scripts have been successfully ported to Hyprland:

- ✅ `recorder.py` - Screen recording with wl-screenrec
- ✅ `screenshot.py` - Screenshot utility using hyprctl instead of swaymsg
- ✅ `display-profile.py` - Monitor profile switching using kanshictl (compositor-agnostic)
- ✅ `new-workspace.py` - Replaced with native Hyprland `empty` workspace dispatcher

## Keybindings Reference

### Main Modifier

- `$mod` = SUPER key

### Essential

- `$mod + Return` - Terminal (kitty)
- `$mod + Space` - Launcher (rofi)
- `$mod + P` - Clipboard (clipse)
- `$mod + Shift + Q` - Close window
- `$mod + Ctrl + Shift + W` - Reload config

### Focus Movement

- `$mod + h/j/k/l` - Focus left/down/up/right (vim keys)
- `$mod + arrows` - Focus monitor in direction

### Window Movement

- `$mod + Shift + h/j/k/l` - Move window
- `$mod + Shift + arrows` - Move to monitor

### Workspaces

- `$mod + 1-9/0` - Switch workspace
- `$mod + Shift + 1-9/0` - Move window to workspace
- `$mod + Ctrl + arrows` - Next/prev workspace on monitor
- `$mod + C` - Go to empty workspace
- `$mod + Shift + C` - Move window to empty workspace

### Scratchpad

- `$mod + D` - Toggle scratchpad (show/hide all scratchpad windows)
- `$mod + Shift + D` - Move current window to scratchpad

### Modes

- `$mod + Shift + R` - Resize mode
- `$mod + S` - Screenshot mode
- `$mod + R` - Recording mode

### Quick Access

- `$mod + N` - Toggle notifications
- `$mod + M` - Audio mixer
- `$mod + T` - Process manager
- `$mod + F1-F12` - Monitor profiles

## Migration from Sway

Key differences:

1. **Wallpaper**: swaybg → hyprpaper with config file
2. **Modes → Submaps**: Sway modes are Hyprland submaps
3. **Window Rules**: `for_window` → `windowrulev2`
4. **IPC**: `swaymsg` → `hyprctl`
5. **Exec**: `exec` → `exec-once`, `exec_always` → `exec`

## Color Scheme

Based on Base16 Seti UI with Catppuccin-inspired accents.

## Notes

- Device-specific input configs may need adjustment based on `hyprctl devices`
- Monitor configuration handled by kanshi
- GTK theme integration via xsettingsd and gsettings
- Systemd session management for clean startup/shutdown
- hyprpaper IPC enabled for dynamic wallpaper management
