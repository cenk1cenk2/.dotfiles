# bat (hybrid laptop: Intel xe iGPU + NVIDIA RTX 5070)

Everything in this file was measured on `bat` and describes that machine
only. The files it names (`env-hybrid`, `nvidia-power.conf`,
`80-nvidia-pm.rules`, `electron-flags.conf`, `brave-flags.conf`) are shared
by every host, so a change made for `bat` is checked against the other
machines before it lands, and a finding here is not a rule for them.

## NVIDIA dGPU runtime power (hybrid profile, RTX 5070 / nvidia-open)

Goal state: the dGPU reaches D3cold whenever idle. Verified against driver
source at `/usr/src/nvidia-<version>/` — read the source, not the docs, when
these need re-checking.

### Runtime power checks

- **Open `/dev/nvidia0` handles alone do not prove RTD3 is blocked.**
  In fine-grained mode, `nv_start_device` releases the initialization power
  reference before returning (`nv.c`); retaining initialized driver state
  is not the same as retaining a power reference. Check runtime state and
  active operations. `/dev/nvidiactl` opens bypass `nv_start_device`, and
  bare `/dev/dri/renderD*` opens take no ref (`nv_drm_open`).
- **`NVreg_DynamicPowerManagementVideoMemoryThreshold` is a cap in MB, not a
  toggle**: GCOFF (full power-off, video memory dropped) requires used vidmem
  <= threshold, and RM keeps ~2MiB allocated, so `0` rules GCOFF out and the
  GPU idles in GC6 (D3cold, video memory in self-refresh). `nvidia-power.conf`
  sets `0` per the open-gpu-kernel-modules#905 workaround for the GPU waking
  straight back up after GCOFF. On a notebook the GC6 path is taken anyway
  (see the blocker below), so it may be inert here.
- **Any `nvidia-smi` invocation resets the runtime-PM idle timer** as well as
  waking a sleeping GPU — polling it keeps an active GPU active forever.
  `tdp nvidia show` is passive (sysfs only) precisely for this; smi runs only
  with `--smi`.

### Standing constraints

- `nvidia-persistenced` is **configured as a Proton stability workaround**
  for vkd3d-proton swapchain creation failures with `VK_ERROR_UNKNOWN` (-13)
  in `dxgi_vk_swap_chain_recreate_swapchain_in_present_task`, followed by a
  `vkGetPastPresentationTimingEXT` fault — a crash seconds in, or an endless
  retry loop showing as a black screen. Its necessity on 615.78.08 is
  unverified: `NVreg_GpuInitOnProbe` defaults to auto (`2`), and
  `nv_close_device` retains initialized state after last-client close when
  probe-time initialization is enabled. Keep the workaround until a fresh
  hybrid test passes. Never toggle the daemon or `nvidia-smi -pm` live;
  use a fresh boot for a controlled persistence test.
  It is not enabled at boot, and neither is `nvidia-powerd` (Dynamic Boost,
  which shifts power budget from the CPU to the dGPU):
  `80-nvidia-pm.rules` starts both through `SYSTEMD_WANTS` once the
  driver has bound a GPU, so a dGPU the firmware GPU mode hides never starts
  them. Drop-ins also condition both units on `/proc/driver/nvidia/gpus`
  being non-empty, guarding any other start.
- `NVreg_DynamicPowerManagement=0x02` (FINE) forces fine-grained RTD3 and
  pairs with `80-nvidia-pm.rules` writing `power/control=auto`: the driver's
  own `nv_allow_runtime_suspend()` call (`dynamic-power.c`, gated on the
  regkey being exactly `0x03`/DEFAULT) is just `pm_runtime_allow`, which the
  udev rule does instead. Change one, change both.
- `nvidia-power.conf` may only carry parameters the open kernel module
  actually declares (`kernel-open/nvidia/nv-reg.h`); an unknown one is
  logged as `unknown parameter ... ignored` at module load and does nothing.
- `env-hybrid` sets `MANGOHUD=0`, overriding the common env: the MangoHud
  implicit Vulkan layer dlopens NVML into every Vulkan process, so
  Chromium/Electron GPU processes hold `/dev/nvidia0` and pay its CPU cost.
  Games opt back in with `MANGOHUD=1 %command%`. `__EGL_VENDOR_LIBRARY_FILENAMES`
  stays commented out: the Mesa EGL pin hides the dGPU from Proton:
  `winewayland.drv` presents through EGL, so without NVIDIA EGL, Wine offers
  a one-device list and every game lands on the iGPU. Hyprland and hyprpaper
  holding `nvidia0` is expected; handles alone do not establish a PM blocker.
- Proton titles reach the dGPU via `DXVK_FILTER_DEVICE_NAME=NVIDIA` and
  `VKD3D_FILTER_DEVICE_NAME=NVIDIA` in `env-hybrid` — read by DXVK/vkd3d
  inside the pressure-vessel container. `prime-run` (`rootfs/usr/local/bin`)
  cannot do this job for Steam: the steam-runtime launcher resets `PATH` to
  `…/steam-runtime-steamrt/bin:/usr/bin:/bin`, so `prime-run %command%`
  resolves to `/usr/bin/prime-run`, and its `__VK_LAYER_NV_optimus` is inert
  because pressure-vessel does not import `nvidia_layers.json` into the
  container. Use `MANGOHUD=1 %command%` for the overlay.
### Linux 7.3 disables RTD3 (620.70.06, open)

- **On linux-zen 7.3 the driver turns runtime D3 off at probe**, so the dGPU
  stays in D0 everywhere, greeter and TTY included.
  `/proc/driver/nvidia/gpus/<PCI-address>/power` reads `Runtime D3 status:
  Not supported` with `NVreg_DynamicPowerManagement=0x02`, and `Disabled by
  default` with `0x03`. Read that line before any other sleep debugging:
  nothing below it applies until it says `Enabled (fine-grained)`.
- **The cause is the kernel, not the driver version.** Since 7.3 every kernel
  thread starts in an empty root, so `filp_open` of
  `/sys/bus/pci/devices/<PCI-address>/config` in `nv_get_pci_sysfs_config`
  (`kernel-open/nvidia/nv-pci.c`) fails inside the `nv-probe` thread.
  `sysfs_config_file` stays NULL, `nv_dynamic_power_available` returns false
  and `rm_init_dynamic_power_management` disables the feature. Nothing is
  logged, and `_PR3` on the root port is present and irrelevant. Tracked in
  [open-gpu-kernel-modules#1507 — RTD3 silently "Not supported" on Linux 7.3](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1507);
  the fix is the unmerged
  [PR #1512 — nvidia: Open the PCI sysfs config file through init's root on Linux 7.3](https://github.com/NVIDIA/open-gpu-kernel-modules/pull/1512).
  620.70.06 does not carry it (`grep -r userspace_init_fs
  /usr/src/nvidia-<version>/` is empty). NVIDIA tracks it as internal bug
  7039712, with no release named.
- **The machine stays on 7.3 regardless**, for that kernel's other fixes, and
  carries no workaround. The loss is sleep at the greeter and on a TTY only,
  since the dGPU never slept inside a Hyprland session before either.
- **Three workarounds exist and are not applied:** a 7.2 kernel, on which
  620.70.06 enables RTD3 normally; PR #1512 applied to the DKMS source, which
  a report in #1507 confirms on 620.70.06 with this same 7.3.4-zen2 kernel; or
  an unbind and bind of the GPU from process context after the module loads,
  which probes synchronously. The rebind needs a lock against parallel runs
  and a restart of `nvidia-powerd`, which exits cleanly when its device goes
  away.
- **620.70.06 changes nothing about the in-session blocker below.** Its
  release notes list no runtime-PM fix, and #905, PR #1074, PR #1181 and
  PR #1299 are all still open.
- **Nothing in a session is measurable while RTD3 is off**, so the in-session
  findings below are untested on Hyprland 0.57 and Aquamarine 0.16. The
  Aquamarine 0.16.0 release notes list no change to device probing.

### Known blocker (610.43.03 and 610.57.04, parked)

- With every userspace pin fixed, the GPU sleeps only until the desktop
  session's first wake of the device, then never again: the driver's
  runtime-PM usage count sticks at 1 (`cnt-1` in `rpm:*` trace events after
  toggling `power/control` on→auto). Upstream, unfixed, not GB206-specific:
  [open-gpu-kernel-modules#905](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/905)
  (sleeps once per boot; system suspend reportedly resets it),
  [#1121](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1121)
  (`usage_count=1` with zero openers),
  [#1071](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1071)
  (mechanism: `RmRemoveIdleHoldoff` reschedules forever, so
  `nv_indicate_idle` never drops the ref; candidate patch
  [PR #1074](https://github.com/NVIDIA/open-gpu-kernel-modules/pull/1074)).
  A near-twin (5070 Ti GB205, Panther Lake, Arch, 610.57.04) sleeps
  repeatedly in
  [#1300](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1300)
  with `DynamicPowerManagement=3`, no `EnableS0ixPowerManagement`, and
  persistenced off — its only residual is NVPCF ACPI wakes, patched by
  [PR #1181](https://github.com/NVIDIA/open-gpu-kernel-modules/pull/1181).
  This laptop carries the `NPCF` device in `SSDT25`.
- Driver mechanics (verified in `/usr/src/nvidia-<version>/`): exactly three
  sites touch `usage_count` in `kernel-open/nvidia/nv.c` — `nv_indicate_idle`
  (-1), `nv_indicate_not_idle` (+1), `nv_idle_holdoff` (+1, taken on every
  resume in `dynamic-power.c` `RmTransitionDynamicPower`). On a notebook
  `RmConfigureUpstreamPortForRTD3` short-circuits on `b_mobile_config_enabled`,
  so the GC6 path is used and the GCOFF checks (`VideoMemoryThreshold`,
  `clients_gcoff_disallow_refcount`) are never evaluated; every idle gate
  reduces to the GSP query `RmCheckForGcxSupportOnCurrentState`. No
  nvkms/fbdev/HDA ref exists on that path (`fbdev=0` is inert;
  [#759](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/759) was
  fixed in 595.45.04).
- RM core is **not** prebuilt: DKMS compiles `nv-kernel.o` from `src/nvidia/`
  (no `nv-kernel.o_binary` in the tree), so cherry-picking PR #1181 / #1074
  or adding `-DDEBUG` to `src/nvidia/Makefile` for the state-transition
  trace is a local rebuild. `NVreg_RmMsg` is dead in release builds
  (`NV_PRINTF_STRINGS_ALLOWED 0`); `NVreg_EnableGpuFirmwareLogs=1` is the
  only lever that exposes the GSP-side verdict. `kernel-open` symbols are
  ftrace-able (`nv_indicate_idle`, `nv_idle_holdoff`, `nv_pmops_runtime_*`);
  only `nv-kernel.o` refuses kprobes, because linux-zen lacks
  `CONFIG_KPROBE_EVENTS_ON_NOTRACE`.

### 615.78.08 hybrid findings (2026-11-10)

- **The dGPU sleeps outside a graphical session and never inside one.** On
  linux-zen 7.2.11, Hyprland 0.56.2 and Aquamarine 0.15.1 it reaches D3cold
  within about two seconds of every logout, at the greeter and on a TTY, and
  stays there. A Hyprland login wakes it and it stays D0/active until that
  session ends, on AC and on battery alike.
- **Neither daemon blocks sleep.** `nvidia-persistenced` and `nvidia-powerd`
  run throughout the greeter and TTY suspends. `nvidia-powerd` reports
  unsupported DC power-limit tables and `SysPwrLimitGetInfo` / JPAC errors;
  they are not a cause.
- **The compositor is not the pin.** With Hyprland, hyprpaper and
  hyprpolkitagent held to Mesa EGL by unit drop-ins, `AQ_DRM_DEVICES` listing
  the Intel card alone, the session apps stopped, and no process holding or
  mapping any NVIDIA node, the GPU still stays awake. `nvidia-smi` then lists
  no process, 2 MiB used and P8, and `dma_buf/bufinfo` holds no NVIDIA
  buffer.
- **None of these release it inside a session:** unplugging AC, switching to
  another VT, toggling `power/control` to `on` and back, opening and closing
  `card1`, stopping every app that had loaded `libEGL_nvidia`.
- **A login runs this sequence** (function trace of the driver's entry
  points): Hyprland probes the connectors on `card1` and wakes the GPU, even
  when `card1` is not in `AQ_DRM_DEVICES`; the post-wake idle holdoff is
  released five seconds later, as designed; the Electron GPU processes of the
  autostarted apps then spend two seconds on some 30 opens and 400 ioctls and
  close everything; after that no process enters the driver again, and it
  never indicates idle.
- **What is left is one firmware answer.** The driver's precondition timer
  fires every five seconds (`GC6_PRECONDITION_CHECK_TIME`) and asks
  `NV2080_CTRL_CMD_INTERNAL_GCX_ENTRY_PREREQUISITE` through
  `RmCheckForGcxSupportOnCurrentState`. The reply is two booleans,
  `bIsGC6Satisfied` and `bIsGCOFFSatisfied`, so a rebuilt RM can print the
  refusal but not its reason. At logout the answer flips with no driver call
  preceding it.
- **No reference in source explains the D0.** An open `/dev/nvidia0` nets to
  zero in fine-grained mode: `nv_start_device` takes a COARSE ref and drops a
  FINE ref before returning, and both count while the mode is FINE. RM API
  calls take their ref in `rmapiPrologue` and drop it in `rmapiEpilogue`.
  `nv_drm_open` takes nothing, and with `nvidia_drm.fbdev=Y` the driver owns
  modeset from load, so a compositor taking DRM master changes nothing.
- **Aquamarine keeps no renderer on the dGPU.** 0.15.1 carries
  [aquamarine PR #239 — drm: keep secondary renderers alive only when they're needed](https://github.com/hyprwm/aquamarine/pull/239),
  so with nothing on HDMI both renderers are on `card0`.
- **The open lead is the Electron probe.** A login in which no Electron or
  Chromium app starts is untested. `electron-flags.conf` enables
  `AcceleratedVideoEncoder` and `AcceleratedVideoEncodeLinux`, the cheapest
  thing to drop first; those GPU processes render on Intel
  (`--render-node-override=/dev/dri/renderD128`) and only probe the dGPU.
  The setups that do sleep, as in
  [omarchy #1776 — Laptop / Hybrid GPU Power Management Issue (NVIDIA, iGPU + dGPU)](https://github.com/basecamp/omarchy/issues/1776),
  pin Mesa EGL for the whole session, which keeps every app off NVIDIA's
  library and not only the compositor. That pin hides the dGPU from Proton
  here, and dropping the dGPU from `AQ_DRM_DEVICES` kills the HDMI port,
  which is wired to it.
- GLVND loading every EGL vendor is the known upstream mechanism behind
  compositors and apps opening the dGPU:
  [egl-wayland #89 — egl needs an early out to prevent waking the dGPU unnecessarily](https://github.com/NVIDIA/egl-wayland/issues/89).
  KWin users scope the Mesa pin to the compositor's unit for the same reason.
- The PCI GPU has `power/control=auto` and `d3cold_allowed=1`; HDMI audio
  has `power/control=auto` and is runtime-suspended. Only the Intel-driven
  internal panel is active. `/proc/driver/nvidia/gpus/<PCI-address>/power`
  confirms `Runtime D3 status: Enabled (fine-grained)`, video memory active,
  and self-refresh/off support. No missing prerequisite is established by
  these checks or the
  [NVIDIA 615.78.08 Runtime D3 manual](https://download.nvidia.com/XFree86/Linux-x86_64/615.78.08/README/dynamicpowermanagement.html).
- NVPCF wake patches address a different observation, repeated wakes after a
  successful suspend:
  [PR #1181 — Don't wake a runtime-suspended dGPU to service NVPCF/GPS ACPI notifies](https://github.com/NVIDIA/open-gpu-kernel-modules/pull/1181)
  and
  [PR #1299 — nvidia: defer NVPCF notifications until runtime resume](https://github.com/NVIDIA/open-gpu-kernel-modules/pull/1299)
  do not apply to a GPU that never suspends again.

### Whether in-session D3cold is reachable

- **It is reachable on this driver branch, on other laptops.** Reports in
  #1507 show Blackwell notebooks cycling in and out of D3cold: an RTX 5090
  Legion Pro 7 on 615.78.08 "with a Wayland compositor holding the device",
  and an RTX 5070 Ti Legion Pro 5 on Arch, linux-zen and 620.70.06. Neither
  names its compositor or its apps. So the pin here is this session's content
  or this laptop's firmware, not the driver generation.
- **#905 is a different bug and does not describe this machine.** There the
  GPU suspends and an ACPI GPE wakes it a second later, on Lenovo AMD
  laptops; the fix is a kernel DMI quirk, and
  `DynamicPowerManagementVideoMemoryThreshold=0` is its workaround. Here the
  GPU never suspends inside a session at all.
- **The Electron probe is the only untested lead, and upstream supports it.**
  [electron#47292 — Electron apps waking up Nvidia D3cold on hybrid system](https://github.com/electron/electron/issues/47292)
  was closed as Chromium's, and NVIDIA's own comment on egl-wayland #89 is
  that the platform libraries return early when the display server is not on
  an NVIDIA GPU, but an app that calls `eglQueryDevicesEXT` itself or
  enumerates Vulkan devices wakes the dGPU regardless. No Chromium flag stops
  it; `--render-node-override` only moves rendering.
- **The order to test in, once the power file reads `Enabled
  (fine-grained)`:** a login with no Electron or Chromium app started; if
  the GPU then sleeps, drop `AcceleratedVideoEncoder` and
  `AcceleratedVideoEncodeLinux` from `electron-flags.conf` and
  `brave-flags.conf`; if it still wakes, hide the dGPU per app rather than
  per session, which keeps NVIDIA EGL for Proton.
  [libnvidia-hide](https://github.com/Kelsios/libnvidia-hide) does that with
  an `LD_PRELOAD` launcher and is untested here.
- **If a session with no Electron app still never sleeps, nothing local is
  left.** The refusal is the firmware's two-boolean answer, and only a
  driver or firmware change moves it.

### Verifying without waking the GPU

- `tdp nvidia show` — passive; reads the driver's RTD3 mode from
  `/proc/driver/nvidia/gpus/<PCI-address>/power`, which leaves a sleeping GPU
  asleep, and marks a `/dev/nvidia<N>` or `nvidia-uvm` holder as pinning only
  in coarse-grained mode. In fine-grained mode no holder pins, so an awake GPU
  points at something calling into the driver instead. `tdp gpu show` lists
  awake and asleep time per card. Unprivileged `fuser` cannot see other users'
  processes, so root daemons (persistenced) are invisible in its holder list.
- `cat /sys/class/drm/card1/device/power_state` / `power/runtime_status` —
  sysfs reads never wake it. `nvidia-smi`, `btop`, `lspci` all do.
- Root-readable `/sys/kernel/tracing` rpm events show whether the driver
  attempts suspend. Use a positive control before interpreting silence;
  zero events alone cannot distinguish a held reference from an unmet idle
  condition, even with zero device holders.
- **Tracing who enters the driver:** the function tracer with
  `:mod:nvidia_drm` plus `nvidia_unlocked_ioctl`, `nvidia_open`,
  `nvidia_close`, `nvkms_unlocked_ioctl`, `nv_indicate_idle`,
  `nv_indicate_not_idle`, `nv_idle_holdoff` and `nv_pmops_runtime_*` in
  `set_ftrace_filter`. Append the names one write at a time and check the
  line count afterwards: one unknown name in a combined write leaves the
  filter empty, which traces every kernel function. The buffer lives in the
  kernel, so a trace armed before a logout still holds the transition after
  the next login. `options/func_stack_trace` on
  `nv_kthread_q_schedule_q_item` shows which RM timer is firing.
- **Hyprland is on VT 1.** greetd runs with `vt = 1` and the session stays on
  the greeter's VT, so Ctrl+Alt+F1 returns from a console. `vt = "next"`
  lands it on whichever VT is free at boot, `tty2` here, behind a `tty1` that
  greetd has already emptied through `Conflicts=getty@tty1.service`.
- Naming the stuck ref: kprobes on `nvidia:nv_indicate_idle`,
  `nv_indicate_not_idle`, `nv_idle_holdoff` plus the `rpm_usage` tracepoint
  with `options/stacktrace`, filtered on the dGPU PCI address, across one
  sleep/wake cycle in a zero-holder session. `power/runtime_usage` is absent
  (`CONFIG_PM_ADVANCED_DEBUG` off), so ftrace is the only usage-count readout.

## Intel xe eDP self-refresh

- **`bat`'s OLED panel (`desc:Samsung Display Corp. ATNA60KA04-0`, Panther
  Lake, `xe` driver) runs PSR1**, which is on by default because nothing in
  `/etc/kernel/cmdline` turns it off. The panel supports PSR1 only, with no
  Panel Replay, so `xe.enable_psr=0` alone disables it; the
  `xe.enable_panel_replay=0` other reports pair with it does nothing here.
- **A PSR state change can leave the panel black until the next frame**, and
  Hyprland's `debug:vfr = true` sends no frame while nothing changes, so the
  screen stays dark until input. Any key or mouse move fixes it. It shows on
  the first new workspace after login, and on every live PSR toggle. Other
  hosts have no PSR panel and never do this. It is not hypridle: its listeners
  fire only after an idle timeout, and its journal shows no run at the moment
  the screen goes dark.
- **Toggle it live, with no reboot**, through debugfs:
  `echo 0x1 | sudo tee /sys/kernel/debug/dri/0/i915_edp_psr_debug` turns it
  off, `0x0` restores the default, and
  `/sys/kernel/debug/dri/0/eDP-1/i915_psr_status` reports the mode. The write
  blanks the panel once and does not survive a reboot.
- **PSR stays on deliberately.** Turning it off costs roughly 0.5–1.5 W on a
  static screen, and it can keep the CPU out of PC10, which outweighs a
  blackout that one keypress clears. The fix if that changes is
  `xe.enable_psr=0` in `/etc/kernel/cmdline` plus a UKI rebuild; boot-menu
  cmdline edits are ignored under Secure Boot. Turning off `vfr` on `bat`
  only hides the symptom, at the cost of rendering every frame at 120 Hz.
