yay.opt.diff_menu = true
yay.opt.answer_diff = "All"
yay.opt.pager = "cat"

-- yay.opt only holds what this file sets, so the configured build dir cannot be read here.
local cache_file = (os.getenv("XDG_CACHE_HOME") or (os.getenv("HOME") .. "/.cache")) .. "/yay/maintainer_cache"

local function load_cache()
  local cache = {}
  local f = io.open(cache_file, "r")
  if not f then
    return cache
  end

  for line in f:lines() do
    local name, maintainer = line:match("^([^=]+)=(.*)$")
    if name then
      cache[name] = maintainer
    end
  end
  f:close()

  return cache
end

local function save_cache(cache)
  local names = {}
  for name, _ in pairs(cache) do
    names[#names + 1] = name
  end
  table.sort(names)

  local f = assert(io.open(cache_file, "w"))
  for _, name in ipairs(names) do
    f:write(name .. "=" .. cache[name] .. "\n")
  end
  f:close()
end

local function shell_quote(s)
  return "'" .. s:gsub("'", "'\\''") .. "'"
end

local function run(cmd)
  local p = assert(io.popen(cmd .. " 2>/dev/null; echo $?"))
  local lines = {}
  for line in p:lines() do
    lines[#lines + 1] = line
  end
  p:close()

  return lines, table.remove(lines) == "0"
end

local function git(dir, args)
  return run("git -C " .. shell_quote(dir) .. " " .. args)
end

local function installed_version(name)
  local lines, ok = run("pacman -Q " .. shell_quote(name))
  if ok and lines[1] then
    return lines[1]:match("^%S+%s+(%S+)$")
  end
end

local function printable(s)
  return (s:gsub("%c", "?"))
end

local pending = {}

yay.create_autocmd("UpgradeSelect", {
  desc = "warn on AUR maintainer changes",
  callback = function(event)
    yay.log.info("checking AUR maintainer changes")

    local cache = load_cache()

    for _, list in ipairs({ event.data.upgrades, event.data.pulled_dependencies }) do
      for _, pkg in ipairs(list) do
        if pkg.repository == "aur" or pkg.repository == "devel" then
          local cached = cache[pkg.name]
          if pkg.maintainer == "" then
            yay.log.warn("orphaned AUR package:", pkg.name)
          elseif cached == nil then
            pending[pkg.name] = pkg.maintainer
          elseif cached == pkg.maintainer then
            yay.log.debug("maintainer unchanged:", pkg.name, pkg.maintainer)
          else
            yay.log.error("new maintainer, double check build files:", pkg.name, "(was: " .. cached .. ", now: " .. pkg.maintainer .. ")")
            pending[pkg.name] = pkg.maintainer
          end
        end
      end
    end

    return { exclude = {}, skip_menu = false }
  end,
})

yay.create_autocmd("PostInstall", {
  desc = "record maintainers of installed AUR upgrades",
  callback = function(event)
    if next(pending) == nil then
      return
    end

    local cache = load_cache()
    local dirty = false

    -- PostInstall lists every resolved target, including AUR builds that failed in the last layer.
    for _, pkg in ipairs(event.data.packages) do
      if pkg.source == "aur" and pending[pkg.name] then
        local installed = installed_version(pkg.name)
        if installed and installed ~= pkg.local_version then
          cache[pkg.name] = pending[pkg.name]
          dirty = true
        end
      end
    end

    if dirty then
      yay.log.info("saving maintainer cache:", cache_file)
      save_cache(cache)
    end
  end,
})

-- Commit authors come from the pusher's git config and can be forged; the AUR maintainer field is the authoritative owner.
yay.create_autocmd("AURPreInstall", {
  desc = "warn on AUR commits by authors new to the reviewed history",
  callback = function(event)
    local dir = event.data.dir

    local _, reviewed = git(dir, "rev-parse -q --verify AUR_SEEN")
    if not reviewed then
      return
    end

    local authors, authors_ok = git(dir, "log --format=%ae AUR_SEEN")
    local commits, commits_ok = git(dir, "log --format=%ae%x09%h%x09%an AUR_SEEN..HEAD@{upstream}")
    if not (authors_ok and commits_ok) then
      yay.log.warn("cannot read AUR history, skipping commit author check:", event.match)
      return
    end

    local known = {}
    for _, email in ipairs(authors) do
      known[email] = true
    end

    local warned = {}
    for _, line in ipairs(commits) do
      local email, hash, name = line:match("^([^\t]*)\t([^\t]*)\t(.*)$")
      if email and not known[email] and not warned[email] then
        yay.log.error("new commit author, double check build files:", event.match, "(" .. printable(name) .. " <" .. printable(email) .. ">, " .. hash .. ")")
        warned[email] = true
      end
    end
  end,
})
