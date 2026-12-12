# Kemper setup

Needs the REAPER setup in `.docs/reaper/setup.md` first, `wine-audio` included.

## Prefix

Everything in `~/.wine-audio` runs through `/opt/wine-audio/bin/wine`, never the system `wine`.

```sh
export WINEPREFIX=~/.wine-audio WINE=/opt/wine-audio/bin/wine MANGOHUD=0 WINEDLLOVERRIDES=winemenubuilder.exe=d
$WINE wineboot -u
$WINE reg add 'HKCU\Software\Wine\DllOverrides' /v winemenubuilder.exe /t REG_SZ /d '' /f
```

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

