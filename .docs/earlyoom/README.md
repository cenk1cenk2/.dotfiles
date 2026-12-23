# Out-of-memory handling (`earlyoom`)

- **`earlyoom` kills the largest process shortly before memory runs out.** The kernel acts only once it is gone, after minutes of a frozen desktop. The options live in `rootfs/etc/default/earlyoom`, which the packaged `earlyoom.service` reads, and `rootfs`'s `post` enables and restarts the service where the package is installed.
- **Both limits must hold:** available RAM at or below 5% and free swap at or below 10%. It sends SIGTERM there and SIGKILL at half of each. They are percentages, so every host shares one file.
- **`--sort-by-rss` is required.** The default order follows `oom_score`, and Kubernetes gives its small pods the highest adjustment, so they die first and free nothing.
- **`--ignore`, not `--avoid`, protects tmux and the uwsm session:** Hyprland and its launcher, Xwayland, the user `systemd`, `dbus-broker` and `greetd`. It matches process names, which the kernel cuts to 15 characters, so `dbus-broker-launch` shows as `dbus-broker-lau`. Apps uwsm starts stay eligible. In 1.9.0 `--avoid` subtracts 3 GiB from the size, and a process that ends up negative skips the size comparison, so a tiny avoided process was killed while the large one survived. The cost of `--ignore` is that a leak in one of these takes other apps first.
- **Notifications go over the system bus.** `-n` broadcasts each kill, and `systembus-notify` shows it in the session. Its package installs an XDG autostart entry, which runs as the user service `app-systembus\x2dnotify@autostart.service`. A host without a graphical session only logs.
- **Any system service can use the same path,** with no sudo rule: `dbus-send --system / net.nuetzlich.SystemNotifications.Notify "string:<title>" "string:<body>"`. ClamAV's `virus-event.sh` does. The notifier sends no urgency, so `swaync/.config/swaync/config.json` raises everything from it to critical.
- **What was killed:** `journalctl -u earlyoom`.

## Why not `systemd-oomd`

It never compares sizes. Under memory pressure it kills the cgroup whose pages the kernel scanned most, and memory size only breaks ties. With swap full, a runaway's anonymous memory is not scanned at all, while the file pages of ordinary apps are: a runaway scored 0 against 81 million for a small process reading a large file. Its swap mode skips any cgroup below 5% of swap, and the runaway behind this setup peaked at 11 MB. The 4 GB zram device fills almost at once, so both modes pick a bystander. Reconsider it only together with much larger swap.
