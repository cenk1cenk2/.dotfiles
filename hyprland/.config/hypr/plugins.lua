-- Hyprland Plugins

local d = require("definitions")
local theme = require("themes.custom.definitions")

-- A plugin loads after the first config pass and reloads the config itself,
-- so its table only exists on the second pass.
local plugin = hl.plugin or {}

-- Theme colors are rgb(rrggbb); hymission's colors carry alpha as rgba(rrggbbaa).
local function alpha(color, hex)
  return (color:gsub("^rgb%((%x+)%)$", "rgba(%1" .. hex .. ")"))
end

if plugin.hymission then
  hl.config({
    plugin = {
      hymission = {
        workspace_strip_thickness = 360,
        workspace_strip_force_show = 0,
        niri_mode = 1,
        gesture_close_restores_focus = 0,

        backdrop_blur = 1,
        backdrop_color = alpha(theme.derived.bg, "cc"),
        show_focus_indicator = 1,
        focus_selected_color = alpha(theme.colors[3], "f2"),
        focus_hover_color = alpha(theme.colors[15], "8c"),
        focus_title_color = alpha(theme.derived.text, "ff"),

        workspace_strip_background_color = alpha(theme.derived.bg, "e6"),
        workspace_strip_inactive_color = alpha(theme.colors[0], "cc"),
        workspace_strip_active_color = alpha(theme.colors[0], "cc"),
        workspace_strip_empty_color = alpha(theme.colors[0], "99"),
        workspace_strip_new_color = alpha(theme.colors[0], "cc"),
        workspace_strip_hover_tint_color = alpha(theme.derived.text, "14"),
        workspace_strip_active_tint_color = alpha(theme.derived.text, "1a"),
        workspace_strip_plus_color = alpha(theme.colors[3], "e6"),
      },
    },
  })

  -- up opens every workspace, down only the current one
  plugin.hymission.gesture({ fingers = 3, direction = "vertical", action = "toggle", recommand = true })
  hl.bind(("%s + Tab"):format(d.mod), function()
    plugin.hymission.toggle("forceall")
  end)
  hl.bind(("%s + SHIFT + Tab"):format(d.mod), function()
    plugin.hymission.toggle("onlycurrentworkspace")
  end)
end
