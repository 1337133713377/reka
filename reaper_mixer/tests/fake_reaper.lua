-- Faux REAPER minimal pour exécuter le pont hors de REAPER.
-- Usage : REKA_IPC=<dir> lua5.4 fake_reaper.lua <__startup.lua> <stopfile>
--
-- Projet de départ : comme un projet d'utilisateur (MAIN.rpp) — pistes sans
-- nom, piste 1 en mono sur l'entrée 1, pistes 2 et 3 en stéréo 3/4 et 5/6.
local startup, stopfile = arg[1], arg[2]
local now = 0.0
local tracks = {}
local saved = 0
local project = "C:/Projets/MAIN.rpp"
local last_action, opened = nil, nil
local deferred, atexit_fn
local installed = {
  { "VST3: Pro-Q 4 (FabFilter)", "FabFilter Pro-Q 4.vst3" },
  { "VST: ReaLimit (Cockos)", "realimit.dll" },
  { "JS: Volume Adjustment", "utility/volume" },
  { "JS: REKA Spectrum", "REKA/reka_spectrum.jsfx" },   -- analyseur de REKA
}
local gmem, gmem_name = {}, nil
local extstate = {}             -- données rangées dans le projet : section, clé, valeur
local last_guid = 0

-- Identifiant d'un effet : comme REAPER, neuf pour un effet ajouté ou copié, gardé s'il est déplacé
local function new_guid()
  last_guid = last_guid + 1
  return string.format("{%08X-0000-4000-8000-0123456789AB}", last_guid)
end

local function new_track(rec_input, hw_dst)
  local tr = { name = "", fx = {}, sends = {},
               values = { I_FXEN = 1, B_MAINSEND = 1, I_RECINPUT = rec_input or 0,
                          I_RECARM = 1, I_RECMON = 1, I_RECMODE = 0 } }
  if hw_dst then tr.sends[1] = { I_DSTCHAN = hw_dst } end
  return tr
end

local function load_user_project()
  tracks = { new_track(0, 0), new_track(1026, 2), new_track(1028, 4) }
end
load_user_project()

reaper = {}
function reaper.time_precise() return now end
function reaper.GetTrack(_, i) return tracks[i + 1] end
function reaper.CountTracks() return #tracks end
function reaper.InsertTrackAtIndex(i) table.insert(tracks, i + 1, new_track(0, nil)) end
function reaper.DeleteTrack(tr)
  for i, t in ipairs(tracks) do
    if t == tr then table.remove(tracks, i); return end
  end
  error("DeleteTrack : piste inconnue")
end
function reaper.GetSetMediaTrackInfo_String(tr, key, value, set)
  assert(key == "P_NAME")
  if set then tr.name = value end
  return true, tr.name
end
function reaper.SetMediaTrackInfo_Value(tr, key, v) tr.values[key] = v; return true end
function reaper.GetMediaTrackInfo_Value(tr, key) return (tr.values[key] or 0) + 0.0 end
function reaper.GetTrackNumSends(tr, cat) assert(cat == 1); return #tr.sends end
function reaper.CreateTrackSend(tr, dest) assert(dest == nil); tr.sends[#tr.sends + 1] = {}; return #tr.sends - 1 end
function reaper.SetTrackSendInfo_Value(tr, cat, idx, key, v) assert(cat == 1); tr.sends[idx + 1][key] = v; return true end
function reaper.TrackFX_AddByName(tr, name)
  for _, p in ipairs(installed) do
    if p[1] == name or "JS:" .. p[2] == name then
      -- ReaLimit : 2,5 ms d'anticipation à 48 kHz (120 échantillons)
      local pdc = name:find("ReaLimit") and 120 or 0
      tr.fx[#tr.fx + 1] = { name = p[1], enabled = true, open = false, pdc = pdc, params = {},
                            guid = new_guid() }
      return #tr.fx - 1
    end
  end
  return -1
end
function reaper.TrackFX_Delete(tr, i) table.remove(tr.fx, i + 1); return true end
-- Comme REAPER : en déplacement, `to` est l'index d'arrivée ; en copie, l'index d'insertion
function reaper.TrackFX_CopyToTrack(src, from, dst, to, is_move)
  local fx = src.fx[from + 1]
  assert(fx, "TrackFX_CopyToTrack : effet source absent")
  if is_move then
    table.remove(src.fx, from + 1)
  else
    fx = { name = fx.name, enabled = fx.enabled, open = false, pdc = fx.pdc, params = {},
           data = fx.data, extra = fx.extra, guid = new_guid() }
  end
  table.insert(dst.fx, math.min(to, #dst.fx) + 1, fx)
end
function reaper.TrackFX_GetFXGUID(tr, i) return tr.fx[i + 1] and tr.fx[i + 1].guid end
function reaper.SetProjExtState(_, section, key, value)
  extstate[section] = extstate[section] or {}
  extstate[section][key] = value ~= "" and value or nil
  return #value
end
function reaper.GetProjExtState(_, section, key)
  local value = (extstate[section] or {})[key] or ""
  return value ~= "" and 1 or 0, value
end
function reaper.TrackFX_SetEnabled(tr, i, e) tr.fx[i + 1].enabled = e end
function reaper.TrackFX_SetParam(tr, i, p, v) tr.fx[i + 1].params[p] = v; return true end
function reaper.gmem_attach(name) gmem_name = name end
function reaper.gmem_read(i) return gmem[i] or 0 end
function reaper.TrackFX_GetEnabled(tr, i) return tr.fx[i + 1].enabled end
function reaper.TrackFX_GetOpen(tr, i) return tr.fx[i + 1].open end
function reaper.TrackFX_Show(tr, i, flag) tr.fx[i + 1].open = (flag == 3) end
function reaper.TrackFX_GetCount(tr) return #tr.fx end
function reaper.TrackFX_GetFXName(tr, i) return true, tr.fx[i + 1].name end
function reaper.TrackFX_SetNamedConfigParm(tr, i, key, value)
  if key ~= "vst_chunk" or tr.fx[i + 1].name:find("^JS:") then return false end
  tr.fx[i + 1].data = { value }
  return true
end

-- État d'une piste : le bloc <FXCHAIN> a la forme de ceux de REAPER, réglages compris
function reaper.GetTrackStateChunk(tr)
  local out = { "<TRACK {" .. tostring(tr) .. "}", '  NAME "' .. tr.name .. '"', "  PEAKCOL 16576" }
  if #tr.fx > 0 then
    out[#out + 1] = "  <FXCHAIN"
    out[#out + 1] = "    SHOW 0"
    for _, fx in ipairs(tr.fx) do
      out[#out + 1] = "    BYPASS " .. (fx.enabled and 0 or 1) .. " 0 0"
      local file = ""
      for _, p in ipairs(installed) do if p[1] == fx.name then file = p[2] end end
      if fx.name:find("^JS:") then
        out[#out + 1] = '    <JS "' .. file .. '" ""'
      else
        out[#out + 1] = '    <VST "' .. fx.name .. '" "' .. file .. '" 0 "" 1234 ""'
      end
      for _, line in ipairs(fx.data or {}) do out[#out + 1] = "      " .. line end
      out[#out + 1] = "    >"
      for _, line in ipairs(fx.extra or {}) do out[#out + 1] = "    " .. line end
      out[#out + 1] = "    FLOATPOS 0 0 0 0"
      out[#out + 1] = "    FXID " .. fx.guid
      out[#out + 1] = "    WAK 0 0"
    end
    out[#out + 1] = "  >"
  end
  out[#out + 1] = ">"
  return true, table.concat(out, "\n") .. "\n"
end
function reaper.SetTrackStateChunk(tr, chunk)
  assert(chunk:find("^<TRACK "), "état de piste sans <TRACK")
  tr.fx = {}
  local depth, enabled, fx = 0, true, nil
  for raw in chunk:gmatch("[^\n]+") do
    local line = raw:match("^%s*(.-)%s*$")
    if line:sub(1, 1) == "<" then
      depth = depth + 1
      local kind, name = line:match('^<(%u+) "([^"]*)"')
      if depth == 3 and (kind == "VST" or kind == "JS") then
        for _, p in ipairs(installed) do
          if p[1] == name or p[2] == name then name = p[1] end
        end
        fx = { name = name, enabled = enabled, open = false, pdc = 0, params = {}, data = {}, extra = {},
               guid = new_guid() }
        tr.fx[#tr.fx + 1] = fx
      end
    elseif line == ">" then
      depth = depth - 1
    elseif depth == 2 and line:find("^BYPASS ") then
      enabled = line:find("^BYPASS 0") ~= nil
    elseif depth == 2 and fx and line:find("^FXID ") then
      fx.guid = line:sub(6)
    elseif depth == 2 and fx and line:find("^WET ") then
      fx.extra[#fx.extra + 1] = line
    elseif depth == 3 and fx then
      fx.data[#fx.data + 1] = line
    end
  end
  assert(depth == 0, "état de piste mal fermé")
  return true
end
function reaper.EnumProjects() return 0, project end
function reaper.Main_SaveProject() saved = saved + 1 end
function reaper.Main_openProject(name)
  assert(name:sub(1, 9) == "noprompt:", "ouverture sans « noprompt: »")
  opened = name:sub(10)
  project = opened
  extstate = {}
  tracks = { new_track(1024, 0) }   -- autre projet : une seule piste, stéréo 1/2
end
function reaper.IsProjectDirty() return 0 end
function reaper.Main_OnCommand(id) last_action = id end
function reaper.GetAppVersion() return "7.22/linux-test" end
local device = { MODE = "ASIO", IDENT_IN = "Voicemeeter Potato Insert Virtual ASIO",
                 IDENT_OUT = "Voicemeeter Potato Insert Virtual ASIO", SRATE = "48000", BSIZE = "256" }
function reaper.GetAudioDeviceInfo(key) return true, device[key] end
function reaper.TrackFX_GetNamedConfigParm(tr, i, key)
  if key == "pdc" then return true, tostring(tr.fx[i + 1].pdc or 0) end
  return false, ""
end
function reaper.GetInputOutputLatency() return 256, 288 end
function reaper.EnumInstalledFX(i)
  local p = installed[i + 1]
  if not p then return false end
  return true, p[1], p[2]
end
function reaper.ShowConsoleMsg(s) end
function reaper.defer(fn) deferred = fn end
function reaper.atexit(fn) atexit_fn = fn end

-- L'analyseur « joue » : sur une piste écoutée dont la chaîne est active, il
-- écrit des bandes (de plus en plus fortes vers les graves) et son compteur
local function run_analyzers()
  for _, tr in ipairs(tracks) do
    for _, fx in ipairs(tr.fx) do
      if fx.name == "JS: REKA Spectrum" and gmem_name == "REKA_spectrum"
          and tr.values.I_FXEN ~= 0 and fx.enabled then
        local base = math.floor(fx.params[0] or 0) * 32
        for b = 0, 23 do gmem[base + b] = -10 - b * 2 end
        gmem[base + 31] = (gmem[base + 31] or 0) + 1
      end
    end
  end
end

dofile(startup)

-- Résumé pour le test Python, réécrit à chaque tour
local function summary()
  local parts = { "saved=" .. saved, "action=" .. tostring(last_action),
                  "opened=" .. tostring(opened), "tracks=" .. #tracks }
  for i, tr in ipairs(tracks) do
    parts[#parts + 1] = string.format("t%d=%s|in%d|arm%d|mon%d|mode%d|main%d|dst%s", i, tr.name,
      tr.values.I_RECINPUT, tr.values.I_RECARM, tr.values.I_RECMON, tr.values.I_RECMODE or 0,
      tr.values.B_MAINSEND, tostring(tr.sends[1] and tr.sends[1].I_DSTCHAN))
    local chain = {}
    for _, fx in ipairs(tr.fx) do chain[#chain + 1] = fx.name:gsub("%s", "_") end
    parts[#parts + 1] = string.format("fx%d=%s", i, table.concat(chain, ","))
  end
  local labels = 0
  for _ in pairs(extstate.REKA_FX or {}) do labels = labels + 1 end
  parts[#parts + 1] = "labels=" .. labels
  -- Fichier à part, puis renommé : le test ne le lit jamais à moitié écrit
  local path = os.getenv("REKA_IPC") .. "/fake_summary.txt"
  local out = io.open(path .. ".tmp", "w")
  out:write(table.concat(parts, " ") .. "\n")
  out:close()
  os.rename(path .. ".tmp", path)
end

while true do
  local f = io.open(stopfile, "r")
  if f then f:close(); break end
  local fn = deferred
  deferred = nil
  if not fn then break end
  fn()
  run_analyzers()
  summary()
  now = now + 0.034
  os.execute("sleep 0.03")
end
if atexit_fn then atexit_fn() end
