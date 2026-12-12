# REAPER guitar setup

Low-latency guitar through Kemper PROFILER Native in REAPER, on PipeWire, with a Focusrite Scarlett 8i6 (3rd Gen). The reasons behind each setting are in `README.md` beside this file; this file is the procedure for a new machine.

## 1. Packages

```sh
cd ~/.dotfiles/pacman/.config/pacman && ./install.sh audio.txt
```

This also adds the user to the `realtime` group, which only takes effect at the next login.

### yabridge from `master`

The released yabridge 5.1.1 loses mouse clicks on Wine newer than 9.21, so it is replaced by `yabridge-git` until a release carries the fix. Its PKGBUILD needs two changes for Arch's WoW64-only Wine, the same ones Arch's own `yabridge` package makes:

```sh
yay -G yabridge-git && cd yabridge-git
```

In `PKGBUILD`:

- `-Dbitbridge=true` becomes `-Dbitbridge=false`
- `install yabridge-host{,-32}.exe{,.so}` becomes `install yabridge-host.exe{,.so}`
- add `options=(!lto)` below `conflicts=('yabridge')`

```sh
makepkg -sC
sudo pacman -R --noconfirm yabridge
sudo pacman -U --noconfirm yabridge-git-*.pkg.tar.zst
```

`yabridgectl status` should list the 64-bit chainloaders and report `yabridge-host-32.exe` as not found.

### Plugin Wine (`wine-audio`)

```sh
sudo pacman -S --needed mingw-w64-gcc
cd ~/.dotfiles/packages/wine-audio
BUILDDIR=~/scratch/wine-audio/build SRCDEST=~/scratch/wine-audio/src PKGDEST=~/scratch/wine-audio/pkg makepkg -f
sudo pacman -U ~/scratch/wine-audio/pkg/wine-audio-*.pkg.tar.zst
```

The `*DEST`/`BUILDDIR` variables keep the clone and build tree out of the repository. Bumping the fork is a new `_commit`; every patch must still apply and still compile, since the fork carries some of the same stubs.

## 2. Deploy and restart audio

```sh
cd ~/.dotfiles && task deploy:linux:user
systemctl --user restart pipewire pipewire-pulse wireplumber
pw-metadata -n settings | grep min-quantum
```

`min-quantum` should read 32.

## 3. Scarlett

In `alsa-scarlett-gui`, for the input the guitar is plugged into (front input 1 or 2, the only ones with an instrument mode):

- **INST** on
- **Pad** on if the input clips with the gain knob at its minimum
- the input must not be in the mixes that feed the monitor outputs, or the dry guitar is heard under the amp

The same switches from a shell, for input 2:

```sh
amixer -c USB cset name='Line In 2 Level Capture Enum' Inst
amixer -c USB cset name='Line In 2 Pad Capture Switch' on
```

Front input 1 is `capture_AUX0` in PipeWire and `in1` in REAPER; input 2 is `capture_AUX1` and `in2`.

## 4. REAPER

Start it from the launcher. From a terminal it must be `GDK_BACKEND=x11 reaper`, or it runs without a window and swallows every later launch.

- Options → Preferences → Audio → Device: audio system **JACK**, "Auto-start jackd" **off**
- The title bar should read `96kHz ... 128spls ... JACK`
- Insert a track, right-click its record button: **Input: Mono → Input 2**, **Monitor Input**, then arm it
- Set the Scarlett's gain so the hardest playing peaks around -12 dB on the track meter, never reaching 0 dB

## 5. Kemper

PROFILER Native and Rig Manager: `.docs/kemper/setup.md`.

## Checking

- `pw-top`: the Scarlett input is the driver row at `128 96000`; REAPER and the output are the `+` rows under it. The `ERR` column counts dropouts.
- Real round trip: loop a cable from line output 3 to line input 3, turn the speakers down, then

  ```sh
  jack_iodelay
  pw-link jack_delay:out alsa_output.usb-Focusrite_Scarlett_8i6_USB_<serial>.pro-output-0:playback_AUX2
  pw-link alsa_input.usb-Focusrite_Scarlett_8i6_USB_<serial>.pro-input-0:capture_AUX2 jack_delay:in
  ```

- `ulimit -r` reads 98 once the `realtime` group is active.
