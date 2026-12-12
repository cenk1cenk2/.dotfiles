# Kemper (PROFILER Native, Rig Manager, the Profiler over USB)

- **PROFILER Native draws only with the fork plus DXVK.** Its UI toolkit
  (`Gobosh`, `Win32Direct2DWindowImpl`) draws through Direct2D 1.1 on a
  flip-model DXGI swapchain. wined3d, in stock Wine and the fork alike,
  logs `Unimplemented swap effect 0x3` (stock: black window; fork: crash
  `c0000409`), and stock Wine's `d2d1` on DXVK fails on D3D10 interface
  queries. The fork's `d2d1` on DXVK (`winetricks dxvk`, with
  `WINE=/opt/wine-audio/bin/wine`) renders it.
- **Kemper authorization returns through a URL scheme.** The browser hands
  the code back as `com.kemper-amps.profiler.native://...`; the `kemper`
  package's `kemper-profiler-native-auth.desktop` opens those in
  `~/.wine-audio` with the fork, and `mimeapps.list` makes it the default.
- **Wine's menu builder is off in `~/.wine-audio`**
  (`winemenubuilder.exe` disabled in `DllOverrides`). Its entries and its
  URL handler run the system `wine`, which upgrades the prefix past the
  fork and fails every .NET app with "This application could not be
  started". Kemper apps start through the `kemper` command instead.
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
- **The Profiler's own USB audio is 2 in, 2 out at 44.1 kHz only**, on its
  own clock, so PipeWire resamples it into REAPER's 96 kHz graph. The
  WirePlumber rule puts it in Pro Audio; it otherwise comes up `off`.
