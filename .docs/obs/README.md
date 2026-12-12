# OBS Studio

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
