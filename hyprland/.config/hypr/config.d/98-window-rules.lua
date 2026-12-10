-- Window Rules

hl.window_rule({
  name = "tiled-noborder-workspace",
  match = { float = false, workspace = "w[tv1]" },
  border_size = 0,
})

hl.window_rule({
  name = "floating-max-size",
  match = { float = true },
  max_size = "(monitor_w) (monitor_h)",
})

-- hl.window_rule({
--   name = "context-menu",
--   match = { class = "^()$", title = "^()$" },
--   opaque = true,
--   float = "off",
-- })

-- hl.window_rule({
--   name = "default-float-size",
--   match = { float = true },
--   center = true,
-- })

hl.window_rule({
  name = "save-file-dialog",
  match = { title = "^(Save File)$" },
  float = true,
  center = true,
})

hl.window_rule({
  name = "open-file-dialog",
  match = { title = "^(Open File|Select File|Choose File)$" },
  float = true,
  center = true,
})

hl.window_rule({
  name = "screen-share-dialog",
  match = { title = ".* is sharing your screen\\.$" },
  float = true,
  center = false,
  border_size = 0,
  opaque = true,
})

-- hl.window_rule({
--   name = "meet",
--   match = { title = "Meet - .*$" },
--   float = true,
--   center = false,
--   border_size = 0,
--   opaque = true,
-- })

hl.window_rule({
  name = "picture-in-picture",
  match = { title = "^(Picture[- ]in[- ][Pp]icture)$" },
  pin = true,
  float = true,
  center = false,
  border_size = 0,
  opaque = true,
})

-- Moonlight's borderless mode only tiles under Hyprland; the stream window is titled
-- "<host> - Moonlight", the launcher plain "Moonlight".
hl.window_rule({
  name = "moonlight-stream",
  match = { class = "^(com\\.moonlight_stream\\.Moonlight)$", title = "^(.+ - Moonlight)$" },
  fullscreen = true,
})

-- Fullscreen inhibit idle - prevent screen lock during fullscreen
hl.window_rule({
  name = "fullscreen-idle-inhibit",
  match = { fullscreen = true },
  idle_inhibit = "fullscreen",
})

-- shell class rules

hl.window_rule({
  name = "floating-shell",
  match = { class = "floating_shell" },
  float = true,
  border_size = 1,
  size = "(monitor_w*0.65) (monitor_h*0.65)",
})

hl.window_rule({
  name = "floating-shell-lg",
  match = { class = "floating_shell_lg" },
  float = true,
  border_size = 1,
  size = "(monitor_w*0.75) (monitor_h*0.75)",
})

hl.window_rule({
  name = "floating-shell-portrait",
  match = { class = "floating_shell_portrait" },
  float = true,
  border_size = 1,
  size = "(monitor_w*0.65) (monitor_h*0.75)",
})

hl.window_rule({
  name = "floating-shell-portrait-lg",
  match = { class = "floating_shell_portrait_lg" },
  float = true,
  border_size = 1,
  size = "(monitor_w*0.75) (monitor_h*0.85)",
})

hl.window_rule({
  name = "clipse",
  match = { class = "clipse" },
  float = true,
  border_size = 1,
  size = "(monitor_w*0.65) (monitor_h*0.65)",
})

hl.window_rule({
  name = "lxappearance",
  match = { class = "^(lxappearance)$" },
  float = true,
})

hl.window_rule({
  name = "pamac",
  match = { class = "org.manjaro.pamac.manager" },
  float = true,
  center = true,
  size = "(monitor_w*0.85) (monitor_h*0.85)",
})

hl.window_rule({
  name = "yazi",
  match = { class = "yazi" },
  float = true,
  size = "(monitor_w*0.65) (monitor_h*0.65)",
})

hl.window_rule({
  name = "numbat",
  match = { class = "numbat" },
  float = true,
  size = "(monitor_w*0.4) (monitor_h*0.75)",
})

hl.window_rule({
  name = "file-chooser",
  match = { title = "FileChooser" },
  float = true,
  size = "(monitor_w*0.65) (monitor_h*0.65)",
})

hl.window_rule({
  name = "brave",
  match = { class = "brave-browser" },
  opaque = true,
})

hl.window_rule({
  name = "bitwarden",
  match = { class = "Bitwarden" },
  float = true,
  size = "(monitor_w*0.75) (monitor_h*0.70)",
})

hl.window_rule({
  name = "brave-bitwarden",
  match = { class = "^(brave-)(.*)$", title = "Bitwarden" },
  float = true,
})

hl.window_rule({
  name = "1password",
  match = { class = "1Password" },
  float = true,
  size = "(monitor_w*0.75) (monitor_h*0.70)",
})

-- kept out of screen captures; see screen-share.lua
local screen_share = require("screen-share")

screen_share.window("clipse", { class = "clipse" })
screen_share.window("bitwarden", { class = "Bitwarden" })
screen_share.window("brave-bitwarden", { class = "^(brave-)(.*)$", title = "Bitwarden" })
screen_share.window("brave-whatsapp", { class = "^(brave-)(.*)$", title = "WhatsApp Web" })
screen_share.window("1password", { class = "1Password" })

hl.window_rule({
  name = "obsidian",
  match = { class = "md.obsidian.Obsidian" },
  float = true,
  size = "(monitor_w*0.95) (monitor_h*0.95)",
  opaque = true,
})

hl.window_rule({
  name = "zathura",
  match = { class = "org.pwmt.zathura" },
  float = true,
  border_size = 1,
  opaque = true,
  size = "(monitor_w*0.50) (monitor_h*0.95)",
})

hl.window_rule({
  name = "swayimg",
  match = { class = "swayimg" },
  float = true,
  border_size = 0,
  opaque = true,
  size = "(monitor_w*0.95) (monitor_h*0.95)",
})

hl.window_rule({
  name = "swappy",
  match = { class = "swappy" },
  float = true,
})

hl.window_rule({
  name = "mpv",
  match = { class = "mpv" },
  opaque = true,
})

hl.window_rule({
  name = "virt-manager",
  match = { class = "virt-manager" },
  opaque = true,
})

hl.window_rule({
  name = "zenity",
  match = { class = "^(zenity)$" },
  float = true,
  size = "(monitor_w*0.75) (monitor_h*0.95)",
})

hl.window_rule({
  name = "hyprpwcenter",
  match = { class = "^(hyprpwcenter)$" },
  float = true,
  size = "(monitor_w*0.75) (monitor_h*0.95)",
})

hl.window_rule({
  name = "hyprland-share-picker",
  match = { class = "^(hyprland-share-picker)$" },
  float = true,
  size = "(monitor_w*0.50) (monitor_h*0.50)",
})

hl.window_rule({
  name = "steam",
  match = { class = "steam" },
  opaque = true,
})

-- Under winewayland, Proton's explorer.exe /desktop (the system tray host) maps as an
-- untitled, screen-sized transparent surface with the game's steam_app class. Wine
-- re-asserts its size, so it is parked on a special workspace rather than resized.
-- A window that maps untitled lands there too; toggle special:wine-tray to reach it.
hl.window_rule({
  name = "wine-tray-host",
  match = { class = "^(steam_app_[0-9]+)$", title = "^()$" },
  float = true,
  border_size = 0,
  no_initial_focus = true,
  workspace = "special:wine-tray silent",
})

-- Skips untitled windows so the tray host above keeps its transparency. A hidden
-- workspace gets no frame callbacks, and a game waiting on one stops answering pings.
hl.window_rule({
  name = "proton-window",
  match = { class = "^(steam_app_[0-9]+)$", title = "negative:^()$" },
  opaque = true,
  render_unfocused = true,
})

-- render.cm_auto_hdr offers HDR to a fullscreen window and switches the monitor
-- when the window takes it. Chromium takes it, so a fullscreen YouTube video
-- flips the screen to HDR. Keep such windows in SDR; games, mpv and moonlight
-- still switch.
hl.window_rule({
  name = "no-auto-hdr",
  match = { class = "^(brave-browser)$" },
  no_auto_hdr = true,
})
