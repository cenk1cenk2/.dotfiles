# input-remapper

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
