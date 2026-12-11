# CLAUDE.md

Repository knowledge base for agent sessions. Scope today: Python
script conventions, waybar, kitty, OBS and input-remapper configuration, agent
notification hooks and state sync, and the `bat` laptop's NVIDIA dGPU
runtime power and panel self-refresh. The
claude, codex, opencode and hyprpilot stow packages live in
`~/.agents/config/`; their rules are in `~/.agents/CLAUDE.md`. Everything below is an established rule — apply it to
every new script (and every touch of an old one) without re-discussion.

Linux (Arch, Wayland) is the only deployment target. `Taskfile.yml` has
no darwin path, and a config directive that reads as macOS-specific is
not automatically dead — see the kitty section.

## UWSM environment files

- `uwsm/env-*` files are selected and sourced by UWSM's environment
  preloader for the active compositor/session profile. UWSM exports the
  resulting environment delta to systemd and D-Bus activation
  environments, marks those variables for cleanup, and unsets them
  during session shutdown.

- Do **not** add defensive `unset` lines just because another
  `uwsm/env-*` profile exports a variable. Profiles do not need to clean
  up each other's exports. Only unset a variable when it can be
  inherited from outside the selected UWSM profile and the selected
  profile must actively neutralize that inherited value.

### Unit-scoped environment from a profile

- **Everything a `uwsm/env-*` file exports reaches every unit and app**, since
  UWSM pushes it into the systemd and D-Bus activation environments. A
  variable meant for a few units only must not be exported there.
- **The pattern:** the profile writes a `KEY=value` file under
  `$XDG_RUNTIME_DIR`, and each unit that should see it carries a drop-in with
  `EnvironmentFile=-%t/<name>.env`. The profile decides whether the variable
  exists; the drop-in decides who gets it.
- **The leading `-` is what makes it shareable.** A missing file is a no-op,
  so the drop-ins ship to every machine and act only where a profile writes
  the file. A profile-specific `Environment=` line cannot do that.
- **The common `env` removes the file before a profile may write it.** The
  runtime dir outlives a session, and `env` is sourced ahead of the profile
  files, so a login under another profile starts without a stale value.
- **The file is in place before the compositor starts**: the preloader
  (`wayland-wm-env@`) runs the env files, then `wayland-wm@` starts and reads
  its drop-ins. It works on the compositor unit itself as well as on session
  services.
- **A unit's children inherit the variable**, so anything the compositor
  spawns directly carries it too; see the launcher note below.
- A drop-in in a new directory needs a re-stow (`--no-folding` links per
  file) and `systemctl --user daemon-reload`.
- No package uses the pattern today.

### Launching apps (`uwsm app`)

- **The launcher starts everything through `uwsm app`**: `M.menu` in
  `hyprland/.config/hypr/definitions.lua` runs rofi with
  `-run-command 'uwsm app -- {cmd}'`, so each app lands in its own unit under
  `app-graphical.slice` instead of piling up in the compositor's unit.
- **The default unit type is a scope, and a scope keeps the caller's
  environment.** rofi starts the app and systemd only adopts the running
  process, so the app inherits from rofi, which inherits from Hyprland. A
  variable scoped to the compositor unit therefore leaks into every launched
  app unless the launcher drops it (`env -u VAR rofi ...`).
- **`uwsm app -t service`, or `UWSM_APP_UNIT_TYPE=service`, has systemd start
  the app instead.** Its output goes to the journal and it is no child of the
  launcher. Whether uwsm forwards the caller's environment into such a unit
  is unverified; measure `/proc/<pid>/environ` before relying on it as an
  environment boundary.
- **Session services are units, not children of Hyprland**:
  `99-autostart.lua` starts a list of `*.service` units, and XDG autostart
  entries run as `app-<name>@autostart.service`. Both get the session
  environment, never the compositor unit's own.
- Terminals opened by a keybind are direct children of Hyprland, and so is
  everything typed into them.

## Session bus and keyring

- **The user `dbus-broker` runs with `LimitNOFILE=65536`** (`dbus/.config/systemd/user/dbus-broker.service.d/`).
  At the default 1024 it dies at about 500 peers, since it holds a socket and a
  pidfd for each, and its exit takes uwsm and every app with it. The journal
  shows `sockopt_get_peerpidfd ... Too many open files` from `dbus-broker-launch`.
- **What crossed the limit was `granted`.** Every `granted credential-process`
  call opens the Secret Service and waits on the bus, with no timeout, for a
  locked collection to unlock. A burst of them against a keyring still
  unlocking at login aborts `gnome-keyring-daemon`
  (`perform_next_unlock: assertion failed`), and the restarted daemon comes up
  locked, so every caller hangs. The burst came from the Amp runner's
  Kubernetes MCP server; the fix and the runner's ordering live in
  `~/.agents` (see its `CLAUDE.md`).
- **PAM unlocks `login` correctly at greetd login**, through the enabled
  `gnome-keyring-daemon.socket`; the `unable to locate daemon control file`
  line before it is the auth stage running before the user manager exists, and
  the two XDG autostart entries are skipped outside GNOME.
- **`org.freedesktop.secrets` activates the systemd unit**: the `dbus` package
  overrides the system activation file with one carrying
  `SystemdService=gnome-keyring-daemon.service`. The stock file runs the daemon
  itself, so after a crash the broker started a second daemon
  (`dbus-:1.2-org.freedesktop.secrets@0.service`) beside the unit's restart,
  each locked and prompting. `dbus-broker-launch` logs `Ignoring duplicate
  name` for the `/usr/share` copy, which is how to check the override took.
  A daemon restarted after login has lost the PAM password either way and
  prompts once.
- **`granted/.granted/config` is stowed**: it holds the browser settings only.
  granted rewrites it in place (`O_TRUNC` through the symlink), so a setting
  changed with `granted` shows up as a repo diff. Credentials and SSO tokens
  stay in the keyring, never in this file.

## Automounts (`rootfs-automount`)

- The three `norsu.thor.arpa` CIFS shares mount from native systemd units in
  `/etc/systemd/system` — `mnt-norsu-{rock,WD4P_1,WD4P_2}.{mount,automount}`,
  deployed by `./install.py rootfs-automount`. Nothing about them is in
  `/etc/fstab`, which carries only local disks.
- **A unit name is the escaped mount point**, `systemd-escape -p
  --suffix=mount /mnt/norsu/WD4P_1`. Moving a mount point renames both its
  units; a mismatched name is loaded and simply never triggers.
- `TimeoutIdleSec=60` plus `WantedBy=remote-fs.target` reproduce what
  `x-systemd.automount,x-systemd.idle-timeout=60s` gave in fstab. The package's
  `post` only runs `daemon-reload`; it does **not** enable the automounts.
  Placing a unit file does not wire it into `remote-fs.target`, and an
  unenabled automount is inert after a reboot — `/mnt/norsu/*` is then empty
  with no error anywhere — so enable them by hand once per machine:
  `sudo systemctl enable --now mnt-norsu-{rock,WD4P_1,WD4P_2}.automount`.
- **The `.mount` units need no `network-online.target` lines or `_netdev`.**
  `cifs` is a network filesystem by type, so systemd already gives each mount
  `After=` and `Wants=network-online.target` implicitly; only `nofail` would
  remove that. The automounts keep it off the boot path, since a mount starts
  only when `/mnt/norsu/*` is first opened.
- **The SMB credentials are not in this repo.** `/mnt/.norsu` is root-owned
  plaintext `username=` / `password=`, named to sit beside the `/mnt/norsu`
  tree it unlocks, and written by hand on a rebuilt machine. Every mount fails
  with a permission error until it exists.

## input-remapper

- **The package carries presets, never enablement.** Each machine opts in by
  hand: install `input-remapper` and `sudo systemctl enable --now
  input-remapper.service`. Autoload needs no unit of ours: the Arch package's
  `/etc/xdg/autostart/input-remapper-autoload.desktop` runs at every login,
  through uwsm's xdg-autostart generator.
- **Presets are portable across machines.** A mapping's `origin_hash` is md5 of
  the device's capabilities plus its name (`get_device_hash` in
  `inputremapper/utils.py`), not its USB path, so a preset applies to that
  model wherever it is plugged in and is inert where it is absent. Preset
  folders are named after the device, leading spaces included
  (`  Mouse for Windows`).
- **Stow only `config.json` and deliberate presets.** The app writes both in
  place, through the symlink, so a GUI edit shows up as a repo diff. A GUI
  preset rename moves the symlink itself, leaving the repo behind.
  `xmodmap.json` is regenerated from the active keyboard layout on every
  daemon start, and the GUI leaves an empty `new preset.json` for every device
  it was opened on; neither belongs in the repo.

## `install.py` and `cleanup.py`

- **`install.py` copies the packages stow cannot symlink**, driven by a
  `.install.json` at each package root; no package is named in the script.
  `rootfs` and `rootfs-geoclue` target `/` as `root:root` with sudo, `obs` and
  `opendeck` target `~` as the invoking user. Copied files are real files, so no
  edit is live on save — `task deploy:linux:system` covers the system packages,
  `task deploy:linux:user` the rest. A package's `post` commands run after its
  files land (`systemctl daemon-reload`, `udevadm control --reload`,
  `sysctl --system` for `rootfs`), for every selected package rather than only
  those that changed, because a run that installs a unit and then dies before
  reloading would otherwise leave the next run reporting nothing to do.
  `./install.py --dry-run` (or `task check`) reports what would change across
  every package; bare `task` only lists tasks and copies nothing.
- **`rootfs`'s `post` switches docker to socket activation** where docker is
  installed: `docker.service` is ordered after `network-online.target`, so an
  enabled service holds `multi-user.target` and the desktop until the network
  is online. `docker.socket` starts the daemon on first use instead. Containers
  with a restart policy then come up on the first docker call, not at boot.
- **`./cleanup.py` removes what past migrations left behind** (dangling stow
  links, stale system files, enablement of retired units, networkd on a
  NetworkManager host). It is a dry run by default; `./cleanup.py -y` applies.
  Run it on each machine after pulling, and again when the script changes.
  It never installs or removes packages: it prints the `yay` commands instead,
  for what the adopted `pacman/*.txt` lists are missing (a list counts once
  more than half of it is installed) and for packages in
  `pacman/.config/pacman/removed.log` still present. The `.log` extension
  keeps it out of the `*.txt` install lists.
- **Every retirement records its cleanup in the same commit.** Neither stow,
  `install.py` nor yay deletes anything, so a removal that only edits the repo
  leaves every machine that already deployed it carrying the old copy:
  - a stowed file removed or renamed: a `stale(...)` entry in `USER_PATHS`
  - a file `install.py` copied under `/`: an entry in `SYSTEM_PATHS`
  - a user unit that no longer ships: its enablement in `drop_enablement`
  - a package dropped from every `pacman/*.txt` list: a line in `removed.log`.
    Moving a package between lists is not a removal.

  Prefer `stale` over `unconditional` unless nothing but this repo can ever
  own the path, since `stale` keeps a real file an app wrote under that name.
- **Only tracked files are installed**, because the file list is `git ls-files`
  over the package. A file written but never `git add`ed is skipped in silence
  and the run still reports success, since nothing failed — it just had nothing
  to copy. `--dirty` adds the untracked files on top via
  `git ls-files -o --exclude-standard`, so gitignored paths (the OpenDeck
  `settings/` credentials, `plugins/`) stay out either way, and an untracked
  symlink is rejected exactly as a tracked one is. Their mode comes off the
  executable bit on disk, git recording nothing else.
- **Two destination prefixes get extra care**, because a bad file there costs
  privilege escalation or every means of authenticating. Both are floors keyed
  on the destination path, not on a package, so a new `/`-targeted package
  cannot opt out of them by omitting a rule:
  - `/etc/sudoers.d/` is validated with `visudo -c -f` *before* anything is
    written, and a pathless `sudo visudo -c` runs after as the gate — `-f`
    checks syntax only, it does **not** check owner or mode. `sudoers.d/clamav`
    needs mode `0440`, which git cannot express, so it sits in that package's
    `modes` map.
  - `/etc/pam.d/` is placed by `install` to a temp name plus `mv -T`, not by
    `install` directly. `install` is unlink-then-create, and `/etc/pam.d/other`
    is `pam_deny` on all four stanzas, so a crash between the two would deny
    every login until repaired by hand.
- **A `.install.json` path matching no file is an error**, not a silent
  no-op, and so is an unknown key or strategy name. The mistake this catches is
  the package-prefixed spelling (`rootfs/etc/sudoers.d/clamav` instead of
  `etc/sudoers.d/clamav`), which would install that file 0644 and skip its
  validation without a word. A package that declares `sudo` owns its files
  `root:root` unless it says otherwise.
- **All checks run before the first write**, across every selected package —
  config parse, git mode assert, sudoers validation, then the whole backup pass.
  A failure at any point leaves the system untouched, the same plan-then-abort
  behaviour stow has.
- Replaced files are backed up under `~/.local/state/dotfiles/install/<stamp>/`,
  keyed by `<package>/<path>` so two packages cannot clobber each other's copy,
  with a `manifest.json` recording each path's previous kind, mode, owner or
  symlink target.

## bat (hybrid laptop: Intel xe iGPU + NVIDIA RTX 5070)

Everything in this section was measured on `bat` and describes that machine
only. The files it names (`env-hybrid`, `nvidia-power.conf`,
`80-nvidia-pm.rules`, `electron-flags.conf`, `brave-flags.conf`) are shared
by every host, so a change made for `bat` is checked against the other
machines before it lands, and a finding here is not a rule for them.

### NVIDIA dGPU runtime power (hybrid profile, RTX 5070 / nvidia-open)

Goal state: the dGPU reaches D3cold whenever idle. Verified against driver
source at `/usr/src/nvidia-<version>/` — read the source, not the docs, when
these need re-checking.

#### Runtime power checks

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

#### Standing constraints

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
#### Linux 7.3 disables RTD3 (620.70.06, open)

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

#### Known blocker (610.43.03 and 610.57.04, parked)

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

#### 615.78.08 hybrid findings (2026-11-10)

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

#### Whether in-session D3cold is reachable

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

#### Verifying without waking the GPU

- `tdp nvidia show` — passive; marks pinning holders vs harmless
  (`nvidiactl`-only) ones. Unprivileged `fuser` cannot see other users'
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

### Intel xe eDP self-refresh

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

## Python scripts

### Dependencies & entry points

- `pyproject.toml` + uv shebang trampoline:

  ```
  #!/usr/bin/env -S sh -c 'd="$(dirname "$0")"; uv sync -q --project "$d" && exec "$d/.venv/bin/python" "$0" "$@"'
  ```

  Resolves the project from the script's own directory regardless of
  the shell's cwd (compositor keybinds hand us whatever working dir they
  have). `uv sync` bootstraps or updates `.venv` and exits, then `exec`
  replaces the shell with the venv's Python, so nothing of uv stays
  resident. `uv run` would: it stays the parent of every script it
  starts, ~20 MB each, which adds up across waybar's per-bar watchers
  and the deck plugins. PEP 723 inline metadata explicitly ignores
  project deps, so we stay with project-mode.

- **Never set `compile-bytecode = true` under `[tool.uv]`.** With it,
  every sync re-runs a full compile pass over the venv, ~100 worker
  processes even when nothing changed, enough to keep several cores busy
  under waybar's modules alone. Python caches `.pyc` on first import by
  itself.

- **Waybar status modules are watchers, not polls.** `status --watch`
  (`dotlib.waybar.watch`) stays up, reads state in-process and prints a
  line only on change; an empty `text` hides the module, so these
  modules carry no `interval`, `exec-if` or `signal`. A polled module
  starts the whole script, imports and all, on every tick of every bar.

- Single-script tools get their own `pyproject.toml` next to the
  script when they deserve pinned deps. Shared helpers live under a
  `lib/` package that imports normally.

- Re-export public names through `lib/__init__.py` using `from X
  import Y as Y`. Ruff treats that as an explicit public re-export
  (silences F401); LSP rename still works because those are real
  imported names. **No `__all__`** — the string entries in it don't
  refactor with symbol renames.

### CLI: click, class-based

- Each script has a class that owns its CLI. `cli = click.Group(...)`
  is a class attribute; subcommands hang off `@cli.command("name")`.
  `if __name__ == "__main__": MyClass.cli()` is the entrypoint.

- **Command callbacks are named `cmd_<verb>`, never the bare verb.**
  Decorating `def start():` inside a class where a method `start`
  also exists silently replaces the method with a `click.Command`
  object — `self.start()` then invokes the CLI runner instead of
  the method. We hit this with `start` / `stop` / `kill` / `run`.
  Always prefix the callback with `cmd_` and pin the subcommand
  name via `@cli.command("<verb>")` so the CLI-facing name stays
  clean.

- Class constants (`WAYBAR_MODULE`, `ICON`, `SYSTEM_PROMPT`, `log`)
  live on the class, not at module top. Module level only for
  things used across multiple classes or before a class definition.

- Flag help strings are **short**, end with a period, lean on click's
  defaults. `help="Text source."` — not a paragraph. click already
  prints the default, the choices, the type.

### Shared library: `dotlib`

- The scaffolding every scripts project needs lives once, in the `dotlib`
  package at `wayland/.config/wayland/lib/` (deployed
  `~/.config/wayland/lib`): `cli` (create_logger, RunResult, run),
  `desktop` (the headless flag), `notify`. Domain code stays in its own
  project — `hyprctl`, `rofi`, `window_icons` in hyprland; `stt`, `tts`,
  `waybar` and friends in wayland.

- `enrich` is in `dotlib` too, because two projects ask an LLM: the wayland
  scripts (`speech`, `copywriter`) and `remsi`, whose AI cutter used to carry
  its own copy of the chat-completions client.

- Each consumer declares it as a uv path dependency with
  `editable = true`, so an edit to `dotlib` is live in every consumer on
  the next run with **no `uv sync`**. A brand-new module still needs a
  re-stow, because the deploy is per-file symlinks (`--no-folding`).

- **The path is relative to the DEPLOYED location, not the repo.** uv
  resolves a path dependency against the directory holding the pyproject
  it reads, and stow deploys that file as a symlink, so a repo-relative
  path resolves to nothing. Hence three different strings for one target:
  `../lib`, `../../wayland/lib`, `../../.config/wayland/lib`. A script run
  from the repo checkout fails loudly rather than silently wrong.

- `dotlib/__init__.py` is deliberately **empty** — import submodules
  directly (`from dotlib.cli import create_logger`). An eager `__init__`
  would drag `rich` into consumers that only want a stdlib-only module.

- `jumpy` keeps its own **inlined copy of the Hyprland IPC**. Hyprctl is
  hyprland's domain and lives in that project; jumpy is a user command that
  happens to speak the same protocol, so it carries the subset it needs
  rather than coupling to a package it otherwise has nothing to do with.
  Keep the two in step by hand if the IPC changes.

  It is no longer stdlib-only — it uses click, rich and `dotlib` like every
  other script here. Home Assistant drives it over ssh, where neither `uv`
  nor `~/.local/bin` is on PATH, so its `shell_command` entries prepend the
  mise shims and call it by full path (`cluster/workloads/home-assistant!69`).
  That is what made the venv reachable and retired the stdlib-only rule.

- **`jumpy`'s positional operands are fixed from outside this repo.**
  `jumpy sound <class> <name>` and `jumpy display <profile>` are the
  spellings Home Assistant sends across ~23 call sites, which is why `sound`
  and `display` take `nargs=-1` and match on the operands instead of
  declaring proper click subcommands. Do not "tidy" them into
  `jumpy sound set ...`; that breaks automations in another repo.

### Logging: rich, stderr for traces

- `dotlib.cli.create_logger(verbose)` is the only way scripts set up
  logging. Installs a `RichHandler` on the root logger bound to
  `sys.stderr`. `--verbose` / `-v` flips level to DEBUG; default
  INFO. Call once in the click group callback.

- **Don't guard `log.debug(...)` with `isEnabledFor`.** The logger
  gates it automatically. Guarding is dead code.

### Stdout policy: per-script, not global

Two buckets. Pick the one that matches how the script is actually
used; don't assume one pattern fits all:

- **Pipe-involved scripts** (waybar modules, stdin/stdout sinks,
  anything whose output is parsed by another tool, e.g.
  `speech.py | hyprpilot ctl prompts send`): **stdout is for the
  payload only**. No `print("…")` for prose. Status / progress goes
  through `log.*` which lands on stderr. Use explicit
  `sys.stdout.write(...)` for the pipe-intended bytes.
  `copywriter`, `recorder`, `speech` all fall here.

- **Interactive scripts** (operator runs the command, reads the
  output on-screen, never pipes): **stdout is allowed for pretty
  output** — `rich.Console()` writing rules, tables, panels
  directly to stdout is fine. Keep the logger on stderr for
  timestamped traces / subprocess spawns so `-v` stays scannable.
  `remsi` fits here. The convention is two consoles:
  ```py
  console = Console()                        # stdout — prose
  _log_console = Console(file=sys.stderr,    # stderr — traces
                         stderr=True)
  ```

Whichever bucket: **nothing gets printed to stdout accidentally.**
If in doubt, ask; defaulting to pipe-only is the safe call.

### Rich output when scripts can use stdout

For the interactive bucket, use rich directly instead of stuffing
markup into `log.info` strings. It composes better and reads
cleaner on output:

- `console.rule("[bold yellow]Section[/]")` — horizontal divider
  with a title. Better than `log.info("── Section ──")`.
- `console.print(f"key: [bold]{value}[/]")` — key-value prose,
  no timestamp prefix.
- `rich.table.Table(show_header=True, box=None)` — tabular output
  (timelines, before/after comparisons). Add columns, add rows,
  `console.print(table)`.
- `rich.syntax.Syntax(text, "json")` — highlighted code / config.

Log messages still take rich markup (`markup=True` on the
handler) — keep `log.info("spawn: %s", ...)` plain; use markup
for per-item results (`log.info("  filler: [red]%s[/]", …)`).

### Subprocess discipline

- Wire `stdout` / `stderr` manually at each spawn site. We had a
  helper once; pulled it out because call shapes vary too much
  (capture / inherit / redirect) to abstract without awkwardness.

- **Always** call `log.debug("spawn: %s", " ".join(cmd))` before the
  subprocess call so `--verbose` traces every process we fork.

- Capturing callers (`subprocess.run(..., capture_output=True)`)
  dump `proc.stderr` through `log.debug("<tool> stderr: %s", ...)`
  after the call so verbose mode still surfaces the tool's chatter
  even when stdout is programmatic.

- Non-capture callers set both `stdout=sys.stderr` and
  `stderr=sys.stderr` explicitly. Inherit-stdout leaks into the
  user's pipe.

- Level policy: INFO for one-off user-facing spawns (enrichment
  CLIs, agent processes). DEBUG for waybar-polling / status spawns.

- **Every spawn that can block gets a `timeout`.** `dotlib.cli.run`
  starts the child in its own session and a timeout kills the whole
  process group, then `wait()`s it. Both matter: the AI CLIs fork
  children of their own (claude runs node, opencode spawns a local
  server), so killing the direct child orphans the rest, and an
  unreaped child stays a zombie for the life of the parent — which
  for a forked `copywriter` worker is unbounded. Callers catch
  `subprocess.TimeoutExpired`; `run` re-raises it rather than
  folding it into a returncode.

- **`Chime.play()` detaches by default.** It returns in ~10ms
  rather than the ~0.6s the tone lasts, so the popup or the write a
  chime announces is not held up by its own announcement.
  `wait=True` is for the callers that need the tone finished before
  the next line runs — `speech.py`'s mic-live cue, which has to be
  heard at full volume before the playback suppressor ducks it.
  Detached players are swept on the next `play()`, so a caller that
  outlives many chimes collects no zombies.

### Adapter pattern

Where a script talks to multiple providers (enrichment backends,
input sources, output sinks, AI agents), each provider is an
adapter class with a `Protocol` interface. The CLI flag picks the
adapter; the rest of the code never knows which one.

- Protocols live next to the adapters (`lib/enrich.py` has
  `EnrichAdapter` + `EnrichProvider` enum + two concrete classes).
  New adapters are pluggable by adding an enum value + a class; no
  core changes.

- **One call site: `match` inline.** CLI wiring is a `match` on the
  Provider enum value inside the click command callback — no factory,
  no indirection, the match lives with the flag it reads from.

- **Three or more call sites: one spec dataclass + one factory.**
  `lib/enrich.py` carries `EnrichSpec` (every knob every backend
  takes) and `build_enricher(spec, …)`; callers fill the spec from
  their flags and never name an adapter class. This replaced three
  duplicated `match` blocks — `copywriter.py` plus two in
  `speech.py`, where the socket override path had silently drifted
  into supporting fewer options than the CLI path. Don't reach for
  this until the duplication is real.

- **Delegate the vendor matrix rather than modelling it.** The
  claude / opencode / codex adapters collapsed into one that shells
  out to `hyprpilot <profile> --file`: the profile already carries
  model, permission mode, MCP set and the vendor's config-dir env,
  so a new agent backend is a hyprpilot config entry, not a class.
  `spec.model` names a model id for http and a profile id for
  hyprpilot — one flag, resolved per adapter. Profile ids are unprefixed
  (`claude/haiku`) and resolve under a config overlay from
  `~/.agents/config/hyprpilot`; the adapter passes `--config-profile
  personal`.

- hyprpilot only ever passes `--append-system-prompt`, so an agent
  profile keeps its vendor's own agent identity. Enrichment
  profiles therefore need `mcp.enabled: false` and a
  `system_prompt` reset, and those must be set in a **patch**, not
  on the profile body — patches fold over profiles, so a profile
  field silently loses to the root patch.

- Secrets cross process boundaries as the *name* of an env var, not
  the value — `EnrichSpec.api_key_env` is resolved at call time, so
  the key never enters speech's socket JSON.

### Typing & style

- **Don't quote forward-ref return types.** `def foo() -> Foo:`,
  not `def foo() -> "Foo":`. Use `from __future__ import
  annotations` at the module top so all annotations are strings at
  runtime regardless.

- **No backwards-compat wrappers.** Renames delete the old name in
  the same commit; this is a private codebase with one caller. A
  function that just forwards to the new name is dangling code.

- **Inline single-use helpers.** A three-line function called from
  exactly one site adds a search hop for readers. Inline it. If it
  grows to something that deserves its own name, extract later.

- **Brief docstrings.** First line says what. Follow with *why* or
  *gotchas* only when non-obvious. Two-line getters skip the
  docstring entirely.

- **No redundant comments.** `# increment counter` above `counter
  += 1` is noise. Comments explain *why* the code exists, not what
  it does.

### Exception handling

- Multi-type `except` clauses go **unparenthesised**:
  `except FileNotFoundError, ConnectionRefusedError:`. PEP 758 made
  that form legal in 3.14, `requires-python` pins `>=3.14`, and ruff's
  formatter strips the parens once it infers that target. Adding them
  back starts an edit war with the next format run.

## kitty

`kitty/.config/kitty/kitty.conf` is a vendored upstream sample with our
edits threaded through it, so most `#:` blocks document settings that are
not set. Read the active line, never the comment above it.

- **`cmd` is `super` on every platform, not just macOS.** kitty aliases
  `⌘` / `COMMAND` / `CMD` to `SUPER` in `options/utils.py`, so a
  `map cmd+...` line is a live binding here: `map cmd+shift+v
  paste_from_buffer a1` is Super+Shift+V. A macOS-looking `map cmd+*` is
  never safe to delete as dead weight — confirm with the probe below
  first. Only the `macos_*`-prefixed settings are genuinely inert.

- **`hide_window_decorations titlebar-only` is a Wayland value.** It hides
  the titlebar while keeping the window shadow for resizing, and parses to
  a distinct bitmask — `titlebar-only` is `0b10`, `yes` is `0b01`. The
  `#: On macOS, titlebar-only...` comment beneath it is stale upstream
  text from an older kitty.

- **The platform hook is `globinclude ${KITTY_OS}.conf`, deliberately not
  `include`.** `KITTY_OS` expands for both forms and resolves to `linux`.
  With no file behind it, `include` logs `Could not find included config
  file: ..., ignoring` on every start whereas `globinclude` is silent, so
  the hook survives with no placeholder file to maintain.

- **`kitty --debug-config` does not exist.** Read the effective config
  with the Python entry point instead:

  ```sh
  kitty +runpy "from kitty.config import load_config
  o = load_config('$HOME/.config/kitty/kitty.conf')
  print(o.font_size, o.hide_window_decorations)"
  ```

  `load_config()` with no path silently returns defaults, so passing the
  path is mandatory or the probe proves nothing.

## Keybinds

- **A bind takes the key the neovim config would use for the same action**,
  for muscle memory: `f` for find, so agents mode picks an agent on `f`.
  Semantic letters are the default, but where neovim's key differs, neovim
  wins, and some binds cannot be semantic at all.
- **A bind also stays on one side of the keyboard** with its modifiers, so it
  can be pressed one-handed. That can outrank both the semantic and the neovim
  key: copy is `c` beside paste on `v`, not neovim's `y` and `p`, and the split
  keys stay on `x`, `v` and `z`.
- An existing bind that looks arbitrary may be deliberate; ask before moving
  it to a "more semantic" key.

## Waybar modules

- Waybar reads its config once at startup and never re-reads it —
  `reload_style_on_change` covers `style.css` only. Renaming a
  script's CLI, or any `exec` / `exec-if` string, needs
  `systemctl --user restart waybar@<compositor>.service`. Without
  it the bar keeps invoking the old command and the module silently
  vanishes: a failing `exec-if` hides a module rather than reporting
  anything, and the command's own error surfaces only in the waybar
  journal (`journalctl --user -u 'waybar*'`).

- **A module can be limited to machines with `"hosts": [...]`**, an
  allow-list of short hostnames that waybar checks before building the module
  (undocumented in 0.16's man page, but honoured). `backlight` carries
  `["bat", "emanet"]`: with no screen backlight, waybar 0.16 falls back to any
  LED in the leds subsystem and shows 0%, and naming a missing `device` falls
  back the same way. A new laptop needs adding there.
- `hyprland.jsonc` is the only bar. `config.jsonc` holds the shared
  module definitions and `hyprland.jsonc` the compositor-specific ones;
  a module whose backing IPC is absent is instantiated and fails, so
  only `hyprland/*` modules belong in the latter.

- The `@define-color` palette lives once, at
  `wayland/.config/wayland/theme.css`, and `waybar`, `swaync` and
  `wlogout` each carry a `theme.css` symlink to it that their `style.css`
  imports. It used to sit inside the `sway` package with the other three
  pointing at it, so deleting sway silently broke all three themes.

- Custom module `signal` numbers come from `waybar-signal.sh`, which
  is the whole map: a module whose number is missing there is never
  poked and only refreshes on its `interval`.

## OBS Studio

- **The `obs/` package is not stowed.** OBS saves every config file by
  writing a temp file and renaming it over the target, which replaces a
  symlink with a real file on the first save (profile switch, any settings
  change, and every exit for the active scene collection) — a stowed deploy
  silently decouples from the repo. It is copied by `./install.py obs` instead,
  which also diffs live against the repo and backs up whatever it replaces.
- Repo is source of truth and deploy overwrites live, so intentional
  changes made in the OBS UI must be copied back into `obs/` by hand —
  diff live against the repo before deploying.
- The package carries the `mau5-h265` profile (NVENC HEVC
  `obs_nvenc_hevc_tex`, CQVBR target quality 18, preset p6, hybrid MP4,
  libfdk_aac 256 kbps) and the `mau5` scene collection. `user.ini` and the
  rest of `~/.config/obs-studio` stay app-managed, outside the repo.
- `recordEncoder.json` stores only non-default keys; obs-nvenc defaults
  (tune `hq`, multipass `qres`, profile `main`, 2 B-frames) fill the rest.
- `keyint_sec: 1` is there for `remsi`: its default `cut` encoder stream-copies
  and can only cut on keyframes, so the obs-nvenc auto GOP (250 frames, 4.17s
  at 60fps) left up to 4s of silence at every cut. `remsi`'s NVENC re-encode
  mirrors this profile, so change one, change both.

## OpenDeck (Stream Deck)

- **The `opendeck/` package is not stowed**, for the same reason as OBS: the app
  and its plugins rewrite these files in place. It is copied by
  `./install.py opendeck`, and **OpenDeck must be stopped first**
  (`systemctl --user stop app-opendeck@autostart.service`) or it overwrites the
  deploy on exit. It also rewrites the profile JSON in its own formatting after
  a restart, semantically identical — take its bytes rather than fighting it.
- **`settings/` is gitignored and must stay that way.** It holds live
  credentials: a Home Assistant long-lived token and a Spotify refresh token,
  access token and client secret. `plugins/` is gitignored too, 39M of
  downloaded bundles and binaries that are reinstalled from the OpenDeck UI,
  except our own `dev.kilic.*.sdPlugin` folders.
- **Our plugins' code lives in `opendeck/.config/opendeck/scripts/`**, one uv
  project: `deck.py` is the shared runtime (WebSocket loop, press/hold
  timing, state/title/image updates sent only on change), and `speech.py`,
  `sound.py`, `system.py` are the plugins. A `plugins/dev.kilic.<name>.sdPlugin/`
  folder holds only `manifest.json`, a `bin/` launcher that execs the script,
  and `icons/`. Being copied, the deployed `uv.lock` is regenerated next to the
  deployed copy; copy it back into the repo when dependencies change.
- **A plugin's tracebacks are only in its own log**,
  `~/.local/share/opendeck/logs/plugins/<plugin>.sdPlugin.log`, not the
  journal. An exception in a draw or `override` kills the whole plugin
  process, so every key of that plugin stops at once; check that log after
  every deploy.
- **A profile key's `action.plugin` is the plugin folder name, `.sdPlugin`
  included.** A key naming a plugin that is not loaded is dropped from the
  profile on load, with no error.
- **OpenDeck's environment has no `.zshenv` exports**, so anything needing the
  AI API keys runs as `zsh -c '<script> "$@"' zsh <args>`; through plain `sh`
  it fails with a 401.
- **The Home Assistant plugin renders `serviceData` twice**: nunjucks in the
  plugin with an empty context, then HA itself, because a press is sent as an
  `execute_script` sequence. An HA template there (relative steps like
  `states(...) + 5`) must be wrapped in `{% raw %}…{% endraw %}`.
- **The system plugin only queries a GPU driving a connected display.** Every
  NVML call restarts the driver's runtime-PM idle timer, so a hybrid laptop's
  sleeping dGPU is never asked; see the `bat` section.
- **Plugins write into the images tree**, so those files are theirs, not ours:
  the twelve multiobs Record / Pause / Scene icons on `Capture` (regenerated as
  a set on OBS connect), `Sound/Keypad.0.0` (pipewire, encodes the device name),
  and `HA/Keypad.13.0` (the sensor value rendered into the artwork). Replacing
  one is overwritten on the next event. A key whose `states[].image` points into
  `plugins/` has no file at all and is the plugin's to draw. Our own plugins
  draw the same way: the volume gauges, the play key (cover art, progress) and
  the System charts send data URIs that OpenDeck saves over the key's image
  files, so their source icons live in the plugin's `icons/` instead.
- **Several profile files are permanently dirty** and that is expected:
  `Default.json` carries the stopwatch's running text, `Music.json` the
  current track and position, and `Speech.json`, `Sound.json` and
  `System.json` the live titles and states our plugins set. The deck-level `profiles/sd-*.json` holds only
  `selected_profile`, so it is gitignored outright.
- Icons are 144x144 SVGs whose glyphs are Tela's own path data, recoloured to
  `#17191e` and knocked out of a coloured tile, with a dark plate across the top
  because most labels render `alignment: top, size: 13`. The keys OpenDeck draws
  text through the middle of get a dark key and a coloured glyph instead.
- Multiobs exposes `bgColorActive` / `bgColorInactive` / `bgColorIntermediate` /
  `fgColor` per key in the profile JSON. Setting those beats supplying an image,
  because they cannot be overwritten the way a file can.
- **Focus comes from Hyprland's event socket, never a poll.**
  `scripts/hyprland.py` holds the deck's own Hyprland IPC (`Hyprland`) and
  `Focus`, which follows `.socket2.sock` on a background thread, re-seeds from
  `j/activewindow` after every reconnect, and keeps the focused window's class,
  title and address. A key that acts on the focused window reads `Focus` on
  press instead of calling `hyprctl`. `activewindowv2` sends the address
  without `0x`, which the IPC and `send-key.py` want, so `Focus` adds it.
- **An agent desktop app's window is an agent like a tmux pane.**
  `dotlib.agents.WINDOWS` maps window classes to vendors, and
  `agents.windows(clients, focused)` shapes their windows as `running` shapes
  panes, with a `window` address where `pane` would be. It takes Hyprland's
  client list rather than asking, so each caller keeps its own IPC: the deck
  re-lists only when `Focus.windows` moved (window opened, closed, moved or
  retitled), the menu once per run. The sessions key, the menu and their
  next/previous step focus such an entry through `hl.dsp.focus`.
- **The Amp window lists as one entry per desktop thread.** The amp notify
  plugin (`~/.agents`, `config/amp/.config/amp/plugins/notify.ts`), running in
  an `amp-runner@` runner with no `TMUX_PANE`, writes each top-level thread to
  `$XDG_RUNTIME_DIR/agents/amp/<thread>.json` (url, title, state, profile,
  cwd, the plugin process's pid) on every title or state change.
  `agents.threads()` reads them on each call, drops a file whose pid is gone,
  and hides a thread idle for `THREAD_IDLE_SECONDS`, since Amp has no event
  for a thread closing. Such an entry carries `url` and `state` and is focused
  through `notify.py focus --url`; `agents.on_screen` marks it seen when the
  Amp window's title names its page. The menu drops a thread already in the
  waiting list. A new plugin version reaches a runner only when it restarts.
- **A key that switches to another app says so in yellow.** `Plugin.override(key)`
  returns an `Override(press=..., hold=...)` naming the app each side drives
  instead of its usual target. The overridden side's writing turns One Dark
  yellow (`#e5c07b`) and keeps its text, with a tag naming the app beside it:
  the hold hint along the bottom, or the label along the top, which the image
  then draws itself since OpenDeck's title takes no colour. Every key that
  follows focus goes through `override`, so yellow writing always means "this
  now drives <app>". The agents picker's press, for one, starts Amp's own
  dictation while an `amp-desktop` window has focus and stops Amp's take
  wherever focus is; otherwise it is the usual stt dictation. Holding the
  shortcut down through `hl.dsp.send_key_state` does not trigger Amp's
  hold-to-send.
- **Target apps are detected, never named by a caller.** Every `stt toggle`
  and `stt kill` checks each registered target (`SttTarget.all_hooks()`), so
  every dictation key (both modes' `s`, the deck, and Ctrl+Shift+D, which
  `hyprland/.config/hypr/applications.lua` binds for `amp-desktop` and replays
  to every other window) hands a take to Amp when Amp records or has focus.
  `--no-targets` opts one call out. A target is an `SttTargetHooks`: its
  `name`, `owns` (is this Hyprland client the target's), `records` (do the
  capturing binaries include its take), and `start` / `stop` / `cancel`. `Stt`
  takes a list of them and drives them in `hand_to_target`; adding a target is
  an `SttTarget` value plus a hooks class, and no caller changes. While
  the target records, `toggle` sends its stop (Enter for Amp) to its window
  wherever focus is; otherwise it starts a take (Ctrl+Shift+D) only in a
  focused target window. Amp's own second Ctrl+Shift+D (stop without sending)
  is no longer reachable from the keyboard. A started take ducks and pauses
  playback like an stt take, and the process follows the capture stream until
  it closes, so the room comes back however the take ends. A live stt take of
  our own still wins: `toggle` stops it first. `stt kill` (recording mode's
  `q`, the deck's STT hold) likewise kills a take of ours, and with none
  sends the target's `cancel` hook (Escape for Amp) wherever focus is, which
  discards the take unsent. The stt waybar module follows
  the targets' capture streams too, so a take shows as `󰍬 amp` however it
  started.
- **Whether a program records comes from its capture stream, never from the
  deck's memory.** `dotlib.microphone.Capturing` follows PipeWire's
  source-output events through `pulsectl` and keeps the binaries holding a
  capture stream open; Amp dictating shows up as `amp-desktop`. A take started
  or stopped in the app itself is seen like one from the deck: while Amp
  records, the agents key draws its tile in the live red the STT keys use, and
  both its press and hold stop and send the take, marked as overridden for
  `amp`.

## Icons

- The GTK, Qt, rofi and xsettingsd icon theme is `Tela-yellow-dark`, installed
  at `/usr/share/icons/`. It is **not a pacman package** and appears in no
  `pacman/*.txt` list, so a rebuilt machine has eight tracked files pointing at
  a theme that is not there; `index.theme` inherits `hicolor,Adwaita,breeze`, so
  the fallback is Adwaita rather than nothing.
- **Notification icons are freedesktop names, never absolute paths** —
  `notify-send -i` and the overlay both resolve a name through the configured theme,
  so a name follows the theme and degrades to Adwaita, where a hardcoded path
  simply breaks. `OsdIcon` in `dotlib/notify.py` is the shared set.
- **105 icon names in Tela carry literal `NaN` in their path data.** GTK 4.22
  spins on one, leaking gigabytes a second until the process drawing it (the
  overlay, swayosd) is OOM-killed — which
  is why `OsdIcon.SPEAKER` is `audio-volume-high` and not `audio-speakers`.
  Grep a candidate for `NaN` before adopting it; among the affected are
  `text-markdown`, `text-x-markdown`, `network-no-route` and `torrent`.
- Tela encodes volume and signal *level* with `opacity=".3"` rather than with
  shape, so `audio-volume-muted` renders as an unmuted speaker at any size where
  the fade is not obvious, and promoting the faded parts makes it identical to
  `audio-volume-high`. It ships no slashed speaker at all.
- `*.svg` is deliberately **not** in git-lfs: the whole set is ~81 KB of text
  that deltas well, and LFS would cost readable diffs, `git blame` and
  three-way merges. Fonts and raster art stay in LFS, where the size is real.

## Overlay (cards and submap hints)

- `scripts/overlay.py serve` (`overlay.service`, started from
  `99-autostart.lua`) owns two GTK4 layer-shell surfaces: the **card** that
  `dotlib.notify.Notification` draws stt/tts/copywriter progress on, and the
  **hints** shown while a Hyprland submap is active. swayosd keeps volume and
  brightness only.
- **Clients talk to it through `dotlib.overlay`**: JSON lines over
  `$XDG_RUNTIME_DIR/overlay.sock`, one kept connection per process, dropped
  silently when the daemon is down. Each `show` may carry a `position`
  (`center`, `bottom-right`); cards default to the corner, hints to the centre.
- **Hints come from Hyprland, not from the overlay's config**: the daemon
  follows `submap>>` on socket2 and reads `j/binds` for the active submap, so a
  bind inside a submap needs a `description` or it has no row. Submap names are
  icons only; the icon is the hint title and the waybar label.
- **Styling is the GTK theme's**: window background, `heading` / `title-2`
  label classes, `Gtk.ProgressBar`, and its `.keycap` style. The one rule of
  ours is the border, on the content box because GTK draws no CSS border on a
  toplevel's node, in the palette's `@bg_color_400` (swaync's notification
  border) because the theme's `@borders` is 12% white and invisible here.
- **A card's status pill belongs to the consumer.** `dotlib.notify.Status`
  is only a label and a symbolic icon; each script defines its own as class
  constants (`Stt.LISTENING`, `Tts.SPEAKING`, `Copywriter.REFINING`) and
  passes them in. `dotlib` names no phase of anyone's work. A `Status` may
  carry its own fill and text colour; without them the pill is the theme's
  `@accent_bg_color` / `@accent_fg_color` pair. The daemon applies a caller's
  colours as one display-wide rule over the card's pill, reloaded only when
  they change.
- **Keycaps are not `Gtk.ShortcutLabel`**, which capitalises every letter so
  `w` and `Shift+w` read alike. `Keycaps` is a box whose CSS name is set to
  `shortcut`, the only node the theme styles `.keycap` under; letters keep
  their case, capital only under Shift.
- The process re-execs itself with `LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so`,
  which has to load before libwayland-client; without it
  `Gtk4LayerShell.is_supported()` is false and `serve` refuses to start.

## GTK client-side decorations

- **Hyprland 0.56.2 ignores the x/y offset of `xdg_surface.set_window_geometry`.**
  A GTK app that insists on its own titlebar (headerbar apps such as
  `wdisplays`, libhandy apps such as `seahorse`) answers the KDE
  server-decoration `mode(2)` with `request_mode(1)` forever and keeps
  drawing its shadow, so the window lands shifted down-right by the shadow
  inset and clipped at the tile edge. Graphite's `0 0 50px transparent`
  shadow plus `margin: 10px` makes that inset 141px. Apps that accept
  server-side decorations (`pavucontrol`) send a zero offset and are fine.
- `gtk/.config/gtk-3.0/gtk.css` zeroes `decoration` shadow and margin, which
  makes GTK3 report a `(0, 0, …)` geometry. Verify with `WAYLAND_DEBUG=1
  <app> 2>&1 | grep set_window_geometry`. Running apps pick it up on restart.
- **Never stow `gtk-4.0/gtk.css`.** `gtk-config.sh gtk4-theme` copies the
  theme's whole `gtk.css` / `gtk-dark.css` there with `cp -f`, which writes
  through a stow symlink into the repo file. A GTK4 shadow override belongs
  in `_gtk4_theme`, appended after the copy (`window.csd`, not
  `decoration`).

## Agent notification hook

`wayland/.config/wayland/scripts/notify.py` is the only hook, shared by
Claude Code (`Notification` in both profiles' `settings.json`), codex
(`PermissionRequest` and `Stop` in both `config.toml`s) and opencode (the
`plugins/notify/tui.js` client plugin in both config dirs) and Amp (the
`~/.config/amp/plugins/notify.ts` plugin both accounts load), all stowed from
`~/.agents/config/{claude,codex,opencode,amp}`. The vendor is the
subcommand, the profile label its argument: `notify.py codex laravel`. It
sits in the wayland scripts project rather than any vendor's package
because most of it is the tmux/kitty/hyprland focus chain, which no vendor
owns.

- **All three payloads are the same shape** — `cwd` and `session_id`, plus
  `transcript_path` from Claude and codex — and differ only in what names the
  event: Claude sends a ready-made `message`; codex and opencode send
  `hook_event_name`, with `tool_name` on `PermissionRequest` and the answer
  inline as `last_assistant_message` on `Stop`. opencode adds a `Question`
  event of its own. Nothing parses a codex or opencode transcript.

- **opencode sends codex's shape, so `notify.py codex` and `notify.py
  opencode` are one command** registered under both names; the name it was
  invoked as picks only the vendor label. `notify.py amp` is the same command
  a third time.

- **Amp's plugin runs beside whichever Amp process runs the thread**: the TUI,
  or the `amp-runner@` systemd runner that serves threads the desktop app
  starts on this machine. `agent.end` goes out as `Stop` (cancelled turns and
  subagents skipped), the thread state turning `awaiting-approval` as
  `PermissionRequest` after 1.5 s, and every payload carries the thread's
  `url`. The profile label comes from `AMP_SETTINGS_FILE`
  (`~/.config/amp-kilic/settings.json` is `kilic`). It does nothing without
  `WAYLAND_DISPLAY` or `notify.py`, which keeps orbs and headless runners
  quiet. A runner's entry has no pane, so a click, the deck key and the
  Hyprland menu open the URL through `notify.py focus --url`, in `amp-desktop`
  when installed, and the plugin drops the entry with `notify.py dismiss
  --session` when the next prompt starts. `amp plugins exec` never calls the
  `agent.*` handlers; test with a real `amp -x` turn run outside the terminal,
  or `notify.py` stays quiet because its kitty window has focus. The Linux
  `amp-desktop` has one window and one instance, showing one account at a
  time, and opens every link there: a thread of the other account lands on
  a 403 "This Page Needs Another Account" until the window switches. A thread
  URL carries no account, so nothing on this side can route it.

- **opencode has no hooks, so a client (TUI) plugin stands in for them.** It
  runs in the terminal process, which is what hands `notify.py` the
  `TMUX_PANE` and kitty environment its focus check reads; a server plugin
  could run in a detached process with neither. `permission.asked` goes out as
  `PermissionRequest` with the permission's `action` as `tool_name`;
  `form.created` (a question waiting on an answer) as `Question`, an
  opencode-only event that reads "Waiting for your input" with the form's
  title as `tool_name` and context; and `session.execution.succeeded` /
  `failed` / `interrupted` as `Stop`, once per execution, carrying the newest
  assistant text since the last prompt from the client's message store. A
  permission alarms only after 1.5 s unanswered, because under hyprpilot's
  `--auto` the server still asks and the client replies at once; an interrupt
  for `shutdown` or `superseded` is silent. Subagent `Stop`s are skipped by
  `parentID` in the client's session store, which fills asynchronously, so a
  very short subagent can slip through. The client discovers `<config
  dir>/plugins/<name>/tui.*` by itself, so `cli.json` does not list it, and
  `opencode plugin list` shows whether it was found. `opencode run` loads no
  client plugins and never notifies.

- **`agents.toml` switches the hook's features per agent type**:
  `waiting`, `chime`, `bell` and `popup` in a `[vendors.<subcommand>]`
  table, read by pydantic-settings and all on by default. Amp keeps
  `waiting` and `bell` and drops `chime` and `popup`, since its desktop
  app notifies on its own. A file that fails validation logs a warning and
  falls back to everything on.

- **A hook's `timeout` is a cancel deadline, never a delay**, and
  Claude Code does not enforce it at all on a hook with `async: true`.
  A notification that arrives late is never the timeout's doing.

- **`idle_prompt` notifications wait out
  `messageIdleNotifThresholdMs`**, 60000 by default and 0 here.
  `permission_prompt` fires immediately, so the "waiting for your
  input" one is the only kind that is ever late. The delay is a
  per-turn `setTimeout` armed when a turn completes and guarded on no
  dialog being on screen, so 0 costs one notification at the end of a
  turn rather than a poll.

- **Panes are named across tmux servers.** Besides `default` there are the
  tmux-toggle-popup server (`popup`, its sessions named
  `<session>/<popup>`) and Amp's `amp-terminal`, and every server numbers its
  panes from `%0`. `dotlib.agents.pane_ref` keeps the bare id on the default
  server and writes `%id@<server>` elsewhere; the hook records that from
  `$TMUX`, and `tmux_panes()` lists every live socket in
  `/tmp/tmux-<uid>/`, so the picker and deck see popup agents too.
  `notify.py focus` runs every tmux call with `-L <server>`. A popup session
  has no client while its popup is closed, so focus opens it through the
  plugin's own `#{@popup-toggle} --id <session>`, run with `run-shell` on the
  default server's freshest client, and raises kitty through that client,
  since a popup's client runs under the default server and not under kitty.
  A pane on any other client-less server is selected but cannot be shown.
- **Agents list most recently active first**, below the waiting ones in the
  picker and throughout the deck's sessions key and next/previous
  (`agents.recency`). tmux keeps no focus time, so a pane ranks by its
  window's last output (`window_activity`) and a busy agent rises on its own;
  an Amp thread ranks by its runner's `updated`; an app window with neither
  follows, in Hyprland's focus order (`focusHistoryID`), which has no time.
- **The hook stays quiet when the pane is already being watched**,
  which is what makes a 0 threshold liveable. `Notify.focused()` wants
  every layer to agree: the pane is active in its tmux window, that
  window is the session's current one, and kitty reports the OS window
  hosting a client attached to that session as focused with the tab
  and window active. `is_active` alone is not enough — kitty marks the
  active window of every tab, including tabs nobody is looking at.
  Anything unreadable answers no, so a broken step costs a redundant
  popup rather than a missed one.

- **That key is not a `settings.json` setting** — it has no entry in
  the settings schema, so Claude Code reads it only from the
  `.claude.json` beside each profile's stowed files: app-managed state,
  outside stow, rewritten by live sessions, and carried by nothing in
  this repo. Set it by hand with that profile's sessions closed, and
  expect a new profile or a rebuilt machine to start at the 60 s
  default until someone does.

## synco (agent state sync)

- `synco agents --peer <host> | --archive` syncs Claude/codex transcripts, memories, plans and
  pastes, and opencode sessions as exports (below). The archive is a **mirror**: anything a
  machine's Claude cleanup expires leaves every side; it is not a long-term transcript backup.
- **Receipts** (`~/.local/state/synco/base/<transport>/<profile>.json`) record what both sides
  were last observed to agree on. A missing file is a delete only against a receipt; without
  one the path is new. Each profile root and its far side carry a `.synco-id`; a missing or
  changed marker discards the receipt and the run re-bootstraps with no deletes. After
  restoring a profile dir or the archive from a backup or snapshot, delete that side's
  `.synco-id`, or the stale receipt reads every newer file as deleted. After restoring an
  `opencode.db`, move that profile's opencode ledger aside too (below), a conscious bootstrap,
  or the restored rows read as edits made here.
- A path that exists locally but is not a regular file (a symlink, a dir where a file was, an
  unreadable subtree) is `held`, never read as deleted and never written through.
- **Policies** (`POLICIES`, first match, default RETAIN): memories, conflict sidecars and codex
  sessions/memories propagate; Claude transcripts (with their `<sid>/` dir), plans and pastes
  expire by age; `history.jsonl` is retained.
- **Age bands** come from `cleanupPeriodDays` (below 7 disables banding) with one day of
  slack: past N−1 days a file is never transferred and a far-side absence is a no-op; past
  N+1 an archive-only file is purged. Every machine must share the stowed value, since the
  shortest one wins. `Profile.sweeps` is true only where Claude actually runs:
  `~/.claude` is never swept, so its plans never expire.
- **Guards:** every run refuses a clock more than 5 minutes off a peer, either way, or one
  without NTP sync when the far clock cannot be read, as on the archive, since file times decide
  merges and bands and a copy carries its time across; a mass-delete gate (`--force-deletes`);
  `--max-delete 25`; `--max-expire 200`; `--no-deletes`. A pairing's first sync holds local-only propagate files
  as `unclaimed` until `--adopt`; remote-only ones are still pulled, so a first `--peer`
  pairing with a stale machine can bring its deleted memories back here.
- `cleanupPeriodDays` defaults to Claude's own 30 when settings.json omits it. It counts days
  since the file was last written: a resumed session or an edited plan starts over.
- Staging and file lists are scratch; backup bodies stay 14 days under `~/.local/state/synco`.
- **`--restore-from <stamp|dir>` puts this machine's backed-up copies back, then syncs.** The
  `-peer` bodies stay out, as they were never this machine's. Each restored file is stamped now
  and pushed whatever the far side holds, with the far copy backed up first, so a newer-wins merge
  elsewhere does not undo it. Copy-only append files (transcripts) are the exception: a machine
  holding a longer body still extends a restored shorter one.
- rclone filters are `--filter` rules: mixed `--include`/`--exclude` have an undefined order.

### WoW addons

- **`synco wow <root>` shares `agents`' far side through `sync_options` and `run_sync`.** A new
  sync command adds those two rather than its own `--peer` / `--archive` handling. Its profile is
  built from the arguments and is not in `PROFILES`, so `agents` never touches it.
- **Install paths differ per machine**, so `Profile.far` carries the far-side path: the flavor
  folder under the archive, `--peer-root` (default ROOT) on a peer.
- **`Merge.CHANGED` decides by receipt, not mtime.** Addon zips unpack with their own dates, so an
  update can look older than what it replaces. Only a first sync falls back to the newer mtime, so
  a client started before its first pull can overwrite real settings with its defaults.
- **`unit` counts one addon folder as one delete** for the gate and the caps.
- **A running `Wow.exe` refuses the sync**, because the client rewrites `SavedVariables` on logout
  over whatever was just pulled. `--archive` can only check this machine. It is found with
  `pgrep -f`, as a Wine game's comm can be whatever it named its main thread.
- **The server-synced caches stay out** (`*-cache.*`, `cache.md5`), and so does `Config.wtf`, which
  holds per-machine graphics settings. Addon managers keep their own database, so update addons
  from one machine and rescan on the other.

### codex sessions

- **Rollouts are canonical; codex's sqlite files are derived views.** `state_5.sqlite` and
  `thread_history_1.sqlite` are rebuilt from the rollouts, so they are deliberately unsynced.
  Never run `codex migrate-rollouts --apply` on a synced home. It renames a rewritten copy over
  each rollout, and a rewrite that does not extend the old bytes is an APPEND conflict against
  every other side's copy. Its staged
  `.<name>.paginated.tmp` files are excluded, and its `rollout-migrations/` journal is outside the
  includes.
- **A pulled rollout gets reindexed so the resume picker shows it.** The picker lists threads from
  `state_5.sqlite` only, and `codex resume <id>` finds a rollout without a row there anyway. When
  a run pulls under `sessions/` or `archived_sessions/`, synco starts `codex app-server` with that
  profile's `CODEX_HOME` and pages `thread/list` with `useStateDbOnly: false` and every source
  kind, archived and not. That scan writes the missing rows. It needs no login. app-server drops
  a request still pending when stdin closes, so the client keeps stdin open and reads each
  answer, under a 300 s deadline that kills the process group. A failure is only a warning.

### opencode sessions

- **The database never leaves the machine.** `opencode.db` holds sessions *and* credentials, so
  `reconcile` exports each session to `<root>/sessions/<id>.json` and the normal file machinery
  carries those. It runs before planning and, if anything was pulled, again after. It starts
  one `opencode serve --stdio --port 0` per profile, the way opencode's own `--standalone` does
  (password in the environment, URL on the first stdout line, stdin held open as the lease), with
  the profile's `OPENCODE_CONFIG_DIR` and `OPENCODE_DB`, and drives it over HTTP. The background
  service is never asked. `--dry-run` starts no server and exports nothing.
- **Import keeps every id and never merges.** An id already present is a 409, so a session that
  changed elsewhere is deleted here and imported again. A delete takes the children with it, so
  their exports are levelled first, every member's database body is written to the backup tree
  as `<id>.json.db`, and the session is read again just before the delete; if it moved, the
  replace waits a run. A replace is held under `--no-deletes` and while any `opencode` process
  runs on this machine. Import stamps `time.updated` with the import time, so imported sessions
  sort as just used, and two machines' exports of one session differ in bytes while carrying
  equal message ids.
- **The side that moved wins, shorter or not.** A revert deletes messages, so message ids do
  not only grow. The ledger (`~/.local/state/synco/opencode/<slug>.json`) records each session's
  `time.updated` and export size and mtime when the two last agreed. If only the database moved,
  it is exported again; if only the export moved, it replaces the database row; if both moved,
  the database's body becomes the export and the other is parked as
  `<id>.json.conflict-incoming-<stamp>`. `Merge.SESSION` applies the same rule against the
  receipt. Without a ledger entry or a receipt the longer message-id list wins, so a lost ledger
  can undo a revert that has not landed yet; the overwritten export is backed up first. Equal
  ids are `same`, so a title rename alone never propagates. Sidecars are never imported.
- **`sessions/**` is RETAIN, and an edit beats a delete.** A session deleted here has its export
  removed (with a backup, counted against `--max-delete`, held under `--no-deletes`) unless the
  export changed since, in which case it is imported again. The far side keeps its copy, and an
  absence elsewhere never deletes from a database. The ledger is keyed to the database file's
  inode, so a recreated database starts over rather than reading every session as deleted. An
  unreadable ledger refuses the profile instead: moving it aside is a conscious bootstrap, after
  which the longer list wins and a revert whose replace is still pending can be undone. A
  missing ledger bootstraps the same way, backing up every export it overwrites. During a
  replace the members' entries
  read `REPLACING`, so a kill at any point leaves exports to import, never deletions.
- **Listing all sessions needs the API.** `opencode session list` lists one project's root
  sessions; `GET /api/session` with neither `directory` nor `project` lists every session,
  children included, paged by `cursor.next`.
- **An import needs the session's directory to exist here**, as `GET /api/location` resolves it.
  Without it the export is held and retried on every run, which `-v` explains. Sessions from old
  `/tmp` scratchpads or deleted worktrees stay held for good, and so do their children.
- **A database still mid V1→V2 migration is refused.** Each server start resumes that migration
  in the background, so a listing is partial until it finishes. Leave opencode running on that
  profile until `GET /api/experimental/migration/v1` says `completed`.
- `--sanitize` is never used: it redacts every text, tool input and output and the directory.
