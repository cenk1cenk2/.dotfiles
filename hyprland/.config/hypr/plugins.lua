-- Hyprland Plugins

-- A plugin loads after the first config pass and reloads the config itself,
-- so its table only exists on the second pass.
local plugin = hl.plugin or {}

if plugin.hymission then
  plugin.hymission.gesture({ fingers = 3, direction = "vertical", action = "toggle" })
end
