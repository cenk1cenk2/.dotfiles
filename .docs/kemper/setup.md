# Kemper setup

Needs the REAPER setup in `.docs/reaper/setup.md` first, `wine-audio` included.

## Prefix

Everything in `~/.wine-audio` runs through `/opt/wine-audio/bin/wine`, never the system `wine`.

```sh
export WINEPREFIX=~/.wine-audio WINE=/opt/wine-audio/bin/wine MANGOHUD=0 WINEDLLOVERRIDES=winemenubuilder.exe=d
$WINE wineboot -u
$WINE reg add 'HKCU\Software\Wine\DllOverrides' /v winemenubuilder.exe /t REG_SZ /d '' /f
```

## PROFILER Native

Download the Windows installer from the Kemper account. It is an MSI; its `-x86` name notwithstanding it is the x64 build.

```sh
export WINEPREFIX=~/.wine-audio WINE=/opt/wine-audio/bin/wine MANGOHUD=0
winetricks -q dxvk
$WINE msiexec /i 'Z:\home\<user>\Downloads\Profiler-Native-<version>-x86.msi' /qn
yabridgectl add "$WINEPREFIX/drive_c/Program Files/Common Files/VST3"
yabridgectl add "$WINEPREFIX/drive_c/Program Files/Common Files/CLAP"
yabridgectl sync
```

Authorize once with `kemper profiler-native`: **Start authorization** opens the browser, and its "open the app" link returns through the same launcher entry.

Point Native's rig library at `~/Documents/Kemper/Rigs`:

```sh
mkdir -p ~/Documents/Kemper/Rigs
rmdir "$WINEPREFIX/drive_c/users/$USER/AppData/Local/Kemper Amps/Profiler Native/Rigs"
ln -s ~/Documents/Kemper/Rigs "$WINEPREFIX/drive_c/users/$USER/AppData/Local/Kemper Amps/Profiler Native/Rigs"
```

Fill it from Rig Manager: select rigs or folders in Local Library, right-click → Export, into `Documents\Kemper\Rigs`.

In REAPER: Options → Preferences → Plug-ins → VST → **Re-scan**, then add **VST3: Profiler Native (Kemper Amps)** on the guitar track. The first load starts the Wine host and is slow.

## Rig Manager

With the Profiler plugged in and `rootfs` deployed (`70-kemper.rules`), REAPER and every Kemper app closed:

```sh
export WINEPREFIX=~/.wine-audio WINE=/opt/wine-audio/bin/wine MANGOHUD=0
winetricks -q --force remove_mono dotnet48 vcrun2022
$WINE winecfg /v win10
cp ~/Downloads/Rig_Manager_<version>_Windows\ 64-bit.msi "$WINEPREFIX/drive_c/rm.msi"
$WINE msiexec /i 'C:\rm.msi'
kemper register-usb
kemper rig-manager
```

The installer runs with its window; a silent install skips Kemper's USB steps. `kemper register-usb` restarts the prefix's Wine server, so it runs with nothing open. The title bar shows the Profiler's OS version once it is connected.

