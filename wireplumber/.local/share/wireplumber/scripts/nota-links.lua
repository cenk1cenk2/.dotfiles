-- Ports are linked directly: a loopback module's capture side is a stream node,
-- which privacy indicators report as a recording and EasyEffects pulls into its
-- chains.

log = Log.open_topic ("s-nota-links")

local SCARLETT_IN = "alsa_input.usb-Focusrite_Scarlett_8i6_USB_*.pro-input-0"
local SCARLETT_OUT = "alsa_output.usb-Focusrite_Scarlett_8i6_USB_*.pro-output-0"

local ROUTES = {
  { SCARLETT_IN, "capture_AUX0", "nota_in", "input_FL" },
  { SCARLETT_IN, "capture_AUX1", "nota_in", "input_FLC" },
  { SCARLETT_IN, "capture_AUX6", "nota_in", "input_FC" },
  { SCARLETT_IN, "capture_AUX7", "nota_in", "input_FR" },
  { "easyeffects_sink", "monitor_FL", "nota_in", "input_FRC" },
  { "easyeffects_sink", "monitor_FR", "nota_in", "input_RC" },
  { "nota_main", "monitor_FL", SCARLETT_OUT, "playback_FL" },
  { "nota_main", "monitor_FR", SCARLETT_OUT, "playback_FR" },
}

local links = {}

nodes_om = ObjectManager { Interest { type = "node" } }
ports_om = ObjectManager { Interest { type = "port" } }

local function findPort (node_name, port_name)
  local node = nodes_om:lookup {
    Constraint { "node.name", "matches", node_name },
  }
  if not node then
    return nil
  end

  return ports_om:lookup {
    Constraint { "node.id", "=", tostring (node ["bound-id"]) },
    Constraint { "port.name", "=", port_name },
  }
end

local function rescan ()
  local wanted = {}

  for _, route in ipairs (ROUTES) do
    local output = findPort (route [1], route [2])
    local input = findPort (route [3], route [4])

    if output and input then
      local key = output ["bound-id"] .. ":" .. input ["bound-id"]
      wanted [key] = true

      if not links [key] then
        log:info (string.format ("link %s:%s to %s:%s",
            route [1], route [2], route [3], route [4]))

        links [key] = Link ("link-factory", {
          ["link.output.node"] = output.properties ["node.id"],
          ["link.output.port"] = output ["bound-id"],
          ["link.input.node"] = input.properties ["node.id"],
          ["link.input.port"] = input ["bound-id"],
        })
        links [key]:activate (Feature.Proxy.BOUND)
      end
    end
  end

  for key in pairs (links) do
    if not wanted [key] then
      links [key] = nil
    end
  end
end

nodes_om:connect ("objects-changed", rescan)
ports_om:connect ("objects-changed", rescan)

nodes_om:activate ()
ports_om:activate ()
