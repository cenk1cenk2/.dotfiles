# Kemper (PROFILER Native, Rig Manager, the Profiler over USB)

- **Wine's menu builder is off in `~/.wine-audio`**
  (`winemenubuilder.exe` disabled in `DllOverrides`). Its entries and its
  URL handler run the system `wine`, which upgrades the prefix past the
  fork and fails every .NET app with "This application could not be
  started". Kemper apps start through the `kemper` command instead.
- **PROFILER Native draws only with `wine-audio` plus DXVK.** Its UI
  toolkit (`Gobosh`, `Win32Direct2DWindowImpl`) draws through Direct2D 1.1
  on a flip-model DXGI swapchain. wined3d, in stock Wine and the fork
  alike, logs `Unimplemented swap effect 0x3` (stock: black window; fork:
  crash `c0000409`), and stock Wine's `d2d1` on DXVK fails on D3D10
  interface queries. The fork's `d2d1` on DXVK (`winetricks dxvk`) renders
  it. yabridge bridges its VST3 and CLAP from the prefix's `Common Files`.
- **Its authorization returns through a URL scheme.** The browser hands the
  code back as `com.kemper-amps.profiler.native://...`. The launcher entry
  is also that scheme's handler (`mimeapps.list` makes it the default):
  `kemper profiler-native <url>` hands the URL to the running app with the
  fork's `wine start`. The licence lives in the prefix and is checked online
  every 30 days.
- **Rig Manager runs in the same prefix and reaches the amp over WinUSB.**
  It needs .NET 4.8 and VC++ 2022 (`winetricks remove_mono dotnet48
  vcrun2022`; winetricks leaves the prefix on Windows 7, so set Windows 10
  again before the MSI or it quits silently), Ibanez84's WinUSB patches plus
  the `newdev` stubs in `packages/wine-audio` (without them the MSI's
  `CleanupUSB` action aborts on `DiUninstallDevice` with error 1603), and
  `rootfs`'s `70-kemper.rules` for USB access.
- **Rig Manager finds the amp only through two interface GUIDs.** It
  enumerates `{c70dc4ee-1e29-496d-8c61-2203a4261c61}` and
  `{fbd8de61-48b4-4072-9a00-2bb4ac85aabf}`, which Kemper's Windows driver
  writes as `DeviceInterfaceGUIDs` and nothing writes under Wine; the GUIDs
  in `connectivity.dll` are not the ones it looks for. `kemper register-usb`
  writes them on interface 0 (`MI_00`, the vendor interface with the bulk
  endpoints), which the patched `wineusb.sys` registers when the device
  starts. On the device or audio interfaces they confuse it. The instance
  ID carries the USB port path, so a new port needs the command again.
  Wine's `regedit` corrupts `hex(7)` data from a `.reg` file; `reg add`
  writes it correctly.
- **Never update the Profiler's OS through Rig Manager under Wine**; use a
  USB stick on the amp, and back up to a stick before the first sync.
- **The Profiler is recorded over S/PDIF, and its USB audio is off.** Its
  S/PDIF output runs at 96 kHz (Output section, "Frequency") into the
  Scarlett, which hands it to the computer as capture channels 7/8
  (`capture_AUX6`/`AUX7`) and can monitor it through its own mixer with no
  latency. USB audio and S/PDIF share one source ("Rec. Source") on this
  model. The USB audio is 2 in, 2 out at 44.1 kHz only over full-speed USB
  on its own clock; beside the Scarlett it resyncs constantly
  (`hw:4 ... follower ... resync`) and crackles the whole graph at small
  buffers, so the WirePlumber rule sets the card profile `off`, leaving
  Rig Manager's USB untouched.
- **The Profiler never becomes the default device on connect.**
  `pipewire-pulse`'s `module-switch-on-connect` (`90-select.conf`) makes
  every newly appearing device the default and saves that choice in
  `~/.local/state/wireplumber/default-nodes`, which outranks
  `priority.session`; even toggling the card's profile counts as a connect.
  Its `blocklist=.*Kemper_Profiler.*` keeps the Profiler out of that, while
  other devices still switch on connect.
- **Rig Manager and PROFILER Native keep separate libraries.** Rig
  Manager's Local Library is one `repositoryR2.db` (SQLite) per folder;
  Native reads a plain tree of `.krig` and `.kipr` files from its `Rigs`
  folder and
  has no sync with Rig Manager. Native's `Rigs` in the prefix is a symlink
  to `~/Documents/Kemper/Rigs`, filled from Rig Manager's databases;
  rigs live outside the prefix and back up with `~/Documents`. Rig
  Manager's export does not convert old rigs: content from the `.kipr` era
  stays as it is, and Native reads it only under a `.kipr` name (the same
  content named `.krig` crashes Native on start). `~/Documents/Kemper/`
  has the extraction script and its notes.
