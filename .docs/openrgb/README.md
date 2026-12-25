# openrgb

- **The package carries the unit, never enablement.** Each machine opts in by hand after deploying: `systemctl --user enable --now openrgb.service`.
- **Profiles are named after the host.** The unit loads `~/.config/OpenRGB/profiles/<hostname>.json` and skips a host that has none or lacks `openrgb`. A new machine gets one with `openrgb --save-profile <hostname>`, moved into the package and re-stowed.
- **A profile stores every detected controller**, including the ones left dark. Remove the entries the service should not touch.
- **Colours are decimal `0xBBGGRR`**: `65280` is green `00FF00`, `255` is red `FF0000`, `16777215` is white. Devices without a brightness setting are at full brightness when the highest channel is `FF`.
- **The server has to keep running.** The Corsair MM700 mousepad has only the `Direct` mode in OpenRGB: nothing is saved to the pad. The server resends its colours periodically, and the pad returns to its firmware lighting when it exits. Restart the unit after plugging in a device that was absent at start.
- **`~/.config/OpenRGB/OpenRGB.json` is not stowed.** OpenRGB rewrites it in place with every detector it knows, which would show up as a repo diff.
- **Leave the packaged system `openrgb.service` disabled.** It loads no profile, and both servers use port 6742.
- **Access to the devices comes from the package's udev rules.** After the first install, replug USB devices or run `sudo udevadm control --reload && sudo udevadm trigger`, then restart the unit.
