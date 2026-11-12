--[[
  REKA — pont entre l'application et REAPER.

  Chargé au démarrage de REAPER par Scripts/__startup.lua, uniquement quand
  REAPER est lancé par REKA (variable d'environnement REKA_IPC).
  Lancé à la main, REAPER n'exécute rien de ce fichier.

  Échanges par fichiers texte dans le dossier REKA_IPC :
    commands.txt  écrit par l'app   : commandes numérotées
    state.txt     écrit par le pont : projet, pistes, effets, carte son, accusés (~5 fois/s)
    fxlist.txt    écrit par le pont : plugins installés, sur demande
    spectrum.txt  écrit par le pont : spectre de chaque strip (~15 fois/s), si demandé
    fxexport.txt  écrit par le pont : effets des pistes et leurs réglages, sur
                  demande (passage au moteur intégré de REKA)
  Une ligne par enregistrement, champs séparés par des tabulations,
  « \ », tabulation et retour à la ligne échappés en \\, \t, \n.
  Chaque fichier se termine par « END <n> » : un fichier lu pendant son
  écriture est simplement ignoré jusqu'au tour suivant.

  Une strip de l'app est désignée par son premier canal d'insert Voicemeeter :
  sa piste est la première piste REAPER dont l'entrée commence sur ce canal.
  Le câblage des pistes existantes n'est jamais modifié ; une piste n'est
  créée que lorsqu'on ajoute un effet à une strip qui n'en a pas.

  Analyseur de spectre (commande « spectrum ») : l'effet JSFX « REKA Spectrum »
  (Effects/REKA/reka_spectrum.jsfx, installé par l'app) est placé en dernier
  sur la piste de chaque strip, après tous ses effets ; il laisse passer le
  son tel quel et écrit ses bandes dans la mémoire partagée « REKA_spectrum ».
  Il est caché dans l'état envoyé à l'app (les index des effets ne bougent
  pas : il reste toujours le dernier), et retiré quand l'analyseur s'éteint
  ou au démarrage du pont.
]]

local DIR = os.getenv("REKA_IPC")
if not DIR or DIR == "" then return end
DIR = DIR:gsub("\\", "/"):gsub("/+$", "")

local CMD_PATH = DIR .. "/commands.txt"
local STATE_PATH = DIR .. "/state.txt"
local FXLIST_PATH = DIR .. "/fxlist.txt"
local SPECTRUM_PATH = DIR .. "/spectrum.txt"
local FXEXPORT_PATH = DIR .. "/fxexport.txt"

local STATE_PERIOD = 0.2     -- s : écriture de l'état, sert aussi de battement de cœur
local AUTOSAVE_PERIOD = 30   -- s : sauvegarde du projet s'il a été modifié
local MAX_ERRORS = 20
local SPECTRUM_PERIOD = 0.066    -- s : spectres envoyés à l'app
local ANALYZER_PERIOD = 1.0      -- s : analyseurs remis en place (nouvelle piste, projet…)
local SPECTRUM_STALE = 0.6       -- s : sans nouvelle analyse, la strip est muette
local ANALYZER_NAME = "REKA Spectrum"
local ANALYZER_QUERIES = { "JS:REKA/reka_spectrum.jsfx", "JS:REKA/reka_spectrum", "JS:REKA Spectrum" }
local GMEM = "REKA_spectrum"
local GMEM_STRIDE = 32           -- cases par strip ; la dernière compte les analyses

local session = nil          -- identifiant de la session de l'app
local last_seq = 0           -- dernière commande exécutée
local state_n = 0
local last_state_t = 0
local last_autosave_t = reaper.time_precise()
local errors = {}            -- { {seq, message}, ... }
local spectrum_channels = nil -- canaux des strips analysées (nil : analyseur éteint)
local spectrum_n = 0
local last_spectrum_t = 0
local last_analyzer_t = -1e9
local analyses = {}          -- canal → { compteur, instant du dernier changement }
local analyzer_missing = false

-- ------------------------------------------------------------------ texte
local UNESCAPE = { ["\\"] = "\\", t = "\t", n = "\n" }

local function unescape(s)
  return (s:gsub("\\(.)", UNESCAPE))
end

local function escape(s)
  s = tostring(s or "")
  s = s:gsub("\\", "\\\\"):gsub("\t", "\\t"):gsub("\r", ""):gsub("\n", "\\n")
  return s
end

local function split(line)
  local fields = {}
  for field in (line .. "\t"):gmatch("([^\t]*)\t") do
    fields[#fields + 1] = unescape(field)
  end
  return fields
end

local function read_file(path)
  local f = io.open(path, "rb")
  if not f then return nil end
  local data = f:read("a")
  f:close()
  return data
end

local function write_file(path, data)
  local f = io.open(path, "wb")
  if not f then return false end
  f:write(data)
  f:close()
  return true
end

local function add_error(seq, message)
  errors[#errors + 1] = { seq, message }
  if #errors > MAX_ERRORS then table.remove(errors, 1) end
end

-- ----------------------------------------------------------------- projet
local function project_path()
  local _, path = reaper.EnumProjects(-1)
  return path or ""
end

local function save_project()
  -- Un projet sans fichier ouvrirait « Enregistrer sous » (invisible) : on évite
  if project_path() ~= "" then reaper.Main_SaveProject(0, false) end
end

-- Premier canal (0-based) écouté par une piste, ou nil (pas d'entrée, MIDI)
local function input_channel(tr)
  local v = math.floor(reaper.GetMediaTrackInfo_Value(tr, "I_RECINPUT"))
  if v < 0 or v & 4096 ~= 0 then return nil end
  return v & 1023
end

local function find_track(channel)
  channel = tonumber(channel)
  for t = 0, reaper.CountTracks(0) - 1 do
    local tr = reaper.GetTrack(0, t)
    if input_channel(tr) == channel then return tr end
  end
  return nil
end

local function strip_track(channel)
  local tr = find_track(channel)
  if not tr then error("aucune piste REAPER n'écoute les canaux de cette strip", 0) end
  return tr
end

-- ------------------------------------------------- analyseur de spectre
local function is_analyzer(tr, i)
  local _, name = reaper.TrackFX_GetFXName(tr, i, "")
  return (name or ""):find(ANALYZER_NAME, 1, true) ~= nil
end

local function remove_analyzers(tr)
  for i = reaper.TrackFX_GetCount(tr) - 1, 0, -1 do
    if is_analyzer(tr, i) then reaper.TrackFX_Delete(tr, i) end
  end
end

-- Un seul analyseur, en dernier sur la piste ; false si REAPER ne le trouve pas
local function ensure_analyzer(tr, channel)
  local found = nil
  for i = reaper.TrackFX_GetCount(tr) - 1, 0, -1 do
    if is_analyzer(tr, i) then
      if found then reaper.TrackFX_Delete(tr, i) else found = i end
    end
  end
  if not found then
    found = -1
    for _, query in ipairs(ANALYZER_QUERIES) do
      found = reaper.TrackFX_AddByName(tr, query, false, -1)
      if found >= 0 then break end
    end
    if found < 0 then return false end
    reaper.TrackFX_SetParam(tr, found, 0, channel)
  end
  local last = reaper.TrackFX_GetCount(tr) - 1
  if found ~= last then reaper.TrackFX_CopyToTrack(tr, found, tr, last, true) end
  return true
end

-- Analyseurs sur les pistes des strips analysées, et nulle part ailleurs
local function sync_analyzers()
  local wanted = {}
  for _, channel in ipairs(spectrum_channels or {}) do
    local tr = find_track(channel)
    if tr then wanted[tr] = channel end
  end
  local missing = false
  for t = 0, reaper.CountTracks(0) - 1 do
    local tr = reaper.GetTrack(0, t)
    if wanted[tr] then
      if not ensure_analyzer(tr, wanted[tr]) then missing = true end
    else
      remove_analyzers(tr)
    end
  end
  if missing and not analyzer_missing then
    add_error(0, "REAPER ne trouve pas l'effet « REKA Spectrum » (Effects/REKA) : "
                 .. "relance REAPER depuis REKA pour l'installer")
  end
  analyzer_missing = missing
end

-- Bandes de chaque strip analysée, lues dans la mémoire partagée de l'effet
local function write_spectrum(now)
  spectrum_n = spectrum_n + 1
  local out = { "SPECTRUM " .. spectrum_n }
  for _, channel in ipairs(spectrum_channels or {}) do
    local base = channel * GMEM_STRIDE
    local count = reaper.gmem_read(base + GMEM_STRIDE - 1)
    local seen = analyses[channel]
    if not seen or seen[1] ~= count then
      analyses[channel] = { count, now }
      seen = analyses[channel]
    end
    if count > 0 and now - seen[2] < SPECTRUM_STALE then
      local values = {}
      for b = 0, 23 do values[#values + 1] = math.floor(reaper.gmem_read(base + b) + 0.5) end
      out[#out + 1] = "S\t" .. channel .. "\t" .. table.concat(values, ",")
    end
  end
  out[#out + 1] = "END " .. spectrum_n
  write_file(SPECTRUM_PATH, table.concat(out, "\n") .. "\n")
end

-- Nouvelle piste câblée sur l'insert Voicemeeter : entrée stéréo `channel`
-- → effets → sortie matérielle sur la même paire de canaux.
local function create_track(channel, name)
  channel = tonumber(channel)
  local index = reaper.CountTracks(0)
  reaper.InsertTrackAtIndex(index, true)
  local tr = reaper.GetTrack(0, index)
  reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", name, true)
  reaper.SetMediaTrackInfo_Value(tr, "I_RECINPUT", 1024 + channel)  -- 1024 = stéréo
  reaper.SetMediaTrackInfo_Value(tr, "I_RECMODE", 2)     -- aucun enregistrement
  reaper.SetMediaTrackInfo_Value(tr, "I_RECMON", 1)      -- écoute de l'entrée
  reaper.SetMediaTrackInfo_Value(tr, "I_RECARM", 1)
  reaper.SetMediaTrackInfo_Value(tr, "B_MAINSEND", 0)    -- pas d'envoi au master
  local send = reaper.CreateTrackSend(tr, nil)          -- nil = sortie matérielle
  reaper.SetTrackSendInfo_Value(tr, 1, send, "I_SRCCHAN", 0)
  reaper.SetTrackSendInfo_Value(tr, 1, send, "I_DSTCHAN", channel)
  reaper.SetTrackSendInfo_Value(tr, 1, send, "D_VOL", 1.0)
  return tr
end

local function write_fxlist(request)
  local lines = { "FXLIST " .. request }
  if reaper.EnumInstalledFX then
    local i = 0
    while true do
      local ok, name, ident = reaper.EnumInstalledFX(i)
      if not ok then break end
      lines[#lines + 1] = escape(name) .. "\t" .. escape(ident)
      i = i + 1
    end
  else
    lines[#lines + 1] = "UNSUPPORTED"  -- REAPER < 6.37
  end
  lines[#lines + 1] = "END " .. request
  write_file(FXLIST_PATH, table.concat(lines, "\n") .. "\n")
end

-- Effets de chaque piste qui écoute une entrée, avec tout ce qu'il faut pour
-- les recharger ailleurs : fichier du plugin, « chunk » de réglages (VST2) et
-- valeur normalisée de chaque paramètre, avec son nom.
local function named(tr, fx, key)
  if not reaper.TrackFX_GetNamedConfigParm then return "" end
  local ok, value = reaper.TrackFX_GetNamedConfigParm(tr, fx, key)
  return ok and value or ""
end

local function write_fxexport(request)
  local lines = { "FXEXPORT " .. request }
  local seen = {}
  for t = 0, reaper.CountTracks(0) - 1 do
    local tr = reaper.GetTrack(0, t)
    local channel = input_channel(tr)
    if channel and not seen[channel] then  -- même règle que find_track
      seen[channel] = true
      local chain_on = reaper.GetMediaTrackInfo_Value(tr, "I_FXEN") ~= 0
      lines[#lines + 1] = "TRACK\t" .. channel .. "\t" .. (chain_on and "1" or "0")
      for fx = 0, reaper.TrackFX_GetCount(tr) - 1 do
        local _, name = reaper.TrackFX_GetFXName(tr, fx, "")
        local params = {}
        for p = 0, reaper.TrackFX_GetNumParams(tr, fx) - 1 do
          local _, pname = reaper.TrackFX_GetParamName(tr, fx, p, "")
          local value = reaper.TrackFX_GetParamNormalized(tr, fx, p)
          params[#params + 1] = escape(pname):gsub("[=;]", "_") .. "=" .. string.format("%.9g", value)
        end
        lines[#lines + 1] = table.concat({
          "FX", channel, fx, escape(named(tr, fx, "fx_type")), escape(named(tr, fx, "fx_ident")),
          escape(name), reaper.TrackFX_GetEnabled(tr, fx) and "1" or "0",
          escape(named(tr, fx, "vst_chunk")), table.concat(params, ";") }, "\t")
      end
    end
  end
  lines[#lines + 1] = "END " .. request
  write_file(FXEXPORT_PATH, table.concat(lines, "\n") .. "\n")
end

-- -------------------------------------------------------------- commandes
local HANDLERS = {
  -- Donne le nom de la strip à sa piste si celle-ci n'a pas encore de nom
  ensure_name = function(a)
    local tr = find_track(a[1])
    if not tr then return end
    local _, name = reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", "", false)
    if name == "" then reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", a[2], true) end
  end,
  rename = function(a)
    local tr = find_track(a[1])
    if tr then reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", a[2], true) end
  end,
  add_fx = function(a)  -- canal, nom de la strip, création autorisée (1/0), plugin
    local tr = find_track(a[1])
    if not tr then
      if a[3] ~= "1" then strip_track(a[1]) end  -- lève l'erreur explicite
      tr = create_track(a[1], a[2])
    end
    if reaper.TrackFX_AddByName(tr, a[4], false, -1) < 0 then
      error("REAPER ne trouve pas le plugin « " .. a[4] .. " »", 0)
    end
    save_project()
  end,
  remove_fx = function(a)
    reaper.TrackFX_Delete(strip_track(a[1]), tonumber(a[2]))
    save_project()
  end,
  -- Déplace (ou copie) un effet, dans sa chaîne ou vers la piste d'une autre strip :
  -- canal source, index, canal cible, nom de la strip cible, création autorisée
  -- (1/0), index d'arrivée, copie (1/0). Les réglages du plugin suivent.
  move_fx = function(a)
    if not reaper.TrackFX_CopyToTrack then
      error("cette version de REAPER ne sait pas déplacer un effet (5.95 ou plus récent)", 0)
    end
    local src, from = strip_track(a[1]), tonumber(a[2])
    if not from or from < 0 or from >= reaper.TrackFX_GetCount(src) then
      error("effet introuvable sur la piste d'origine", 0)
    end
    local dst = find_track(a[3])
    if not dst then
      if a[5] ~= "1" then strip_track(a[3]) end  -- lève l'erreur explicite
      dst = create_track(a[3], a[4])
    end
    local copy = a[7] == "1"
    local last = reaper.TrackFX_GetCount(dst)
    if dst == src and not copy then last = last - 1 end  -- déplacement : la chaîne garde sa taille
    local to = math.max(0, math.min(tonumber(a[6]) or last, last))
    if dst == src and not copy and to == from then return end
    reaper.TrackFX_CopyToTrack(src, from, dst, to, not copy)
    save_project()
  end,
  fx_enabled = function(a)
    reaper.TrackFX_SetEnabled(strip_track(a[1]), tonumber(a[2]), a[3] == "1")
    save_project()
  end,
  chain_enabled = function(a)
    reaper.SetMediaTrackInfo_Value(strip_track(a[1]), "I_FXEN", a[2] == "1" and 1 or 0)
    save_project()
  end,
  open_fx = function(a)  -- bascule la fenêtre flottante du plugin
    local tr, fx = strip_track(a[1]), tonumber(a[2])
    reaper.TrackFX_Show(tr, fx, reaper.TrackFX_GetOpen(tr, fx) and 2 or 3)
  end,
  open_project = function(a)
    save_project()
    reaper.Main_openProject("noprompt:" .. a[1])
  end,
  save = function() save_project() end,
  -- Analyseur de spectre : 1 et la liste des canaux des strips, ou 0
  spectrum = function(a)
    if a[1] == "1" then
      if not reaper.gmem_attach then
        error("cette version de REAPER n'a pas de mémoire partagée (REAPER 6 ou plus récent)", 0)
      end
      spectrum_channels = {}
      for channel in (a[2] or ""):gmatch("%d+") do
        spectrum_channels[#spectrum_channels + 1] = tonumber(channel)
      end
      reaper.gmem_attach(GMEM)
    else
      spectrum_channels = nil
      write_file(SPECTRUM_PATH, "OFF\n")
    end
    analyses = {}
    sync_analyzers()
    last_analyzer_t = reaper.time_precise()
  end,
  list_fx = function(a) write_fxlist(a[1]) end,
  export_fx = function(a) write_fxexport(a[1]) end,
  action = function(a) reaper.Main_OnCommand(tonumber(a[1]), 0) end,
}

local function process_commands()
  local data = read_file(CMD_PATH)
  if not data then return false end
  local cmd_session, rev = data:match("^CMDS (%S+) (%d+)\n")
  if not cmd_session or not data:find("\nEND " .. rev .. "\n", 1, true) then
    return false  -- fichier absent ou en cours d'écriture
  end
  if cmd_session ~= session then  -- nouvelle session de l'app : on repart de zéro
    session, last_seq, errors = cmd_session, 0, {}
  end
  local changed = false
  for line in data:gmatch("([^\n]*)\n") do
    local seq_text, rest = line:match("^(%d+)\t(.*)$")
    local seq = tonumber(seq_text)
    if seq and seq > last_seq then
      local args = split(rest)
      local verb = table.remove(args, 1)
      local handler = HANDLERS[verb]
      if handler then
        local ok, err = pcall(handler, args)
        if not ok then add_error(seq, tostring(err)) end
      else
        add_error(seq, "commande inconnue : " .. tostring(verb))
      end
      last_seq = seq
      changed = true
    end
  end
  return changed
end

-- ------------------------------------------------------------------- état
local function device_line()
  if not reaper.GetAudioDeviceInfo then return nil end
  local fields = { "DEVICE" }
  for _, key in ipairs({ "MODE", "IDENT_IN", "IDENT_OUT", "SRATE", "BSIZE" }) do
    local _, value = reaper.GetAudioDeviceInfo(key, "")
    fields[#fields + 1] = escape(value)
  end
  return table.concat(fields, "\t")
end

-- Latence d'un plugin (compensation, en échantillons) ; -1 si REAPER ne la donne pas
local function fx_latency(tr, i)
  if not reaper.TrackFX_GetNamedConfigParm then return -1 end
  local ok, has, value = pcall(reaper.TrackFX_GetNamedConfigParm, tr, i, "pdc")
  if ok and has then return math.floor(tonumber(value) or -1) end
  return -1
end

-- Latences d'entrée et de sortie de la carte son (échantillons)
local function latency_line()
  if not reaper.GetInputOutputLatency then return nil end
  local ok, input, output = pcall(reaper.GetInputOutputLatency)
  if not ok then return nil end
  return "LATENCY\t" .. math.floor(tonumber(input) or 0) .. "\t" .. math.floor(tonumber(output) or 0)
end

local function build_state()
  state_n = state_n + 1
  local out = {
    "STATE " .. state_n,
    "SESSION " .. (session or "-"),
    "ACK " .. last_seq,
    "VERSION " .. escape(reaper.GetAppVersion()),
    "PROJECT\t" .. escape(project_path()),
  }
  out[#out + 1] = device_line()
  out[#out + 1] = latency_line()
  for t = 0, reaper.CountTracks(0) - 1 do
    local tr = reaper.GetTrack(0, t)
    local _, name = reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", "", false)
    -- L'analyseur de spectre de REKA n'est pas un effet de l'utilisateur : caché
    local user_fx = {}
    for i = 0, reaper.TrackFX_GetCount(tr) - 1 do
      if not is_analyzer(tr, i) then user_fx[#user_fx + 1] = i end
    end
    local count = #user_fx
    out[#out + 1] = table.concat({
      "TRACK", t, escape(name),
      reaper.GetMediaTrackInfo_Value(tr, "I_FXEN") ~= 0 and 1 or 0,
      count,
      math.floor(reaper.GetMediaTrackInfo_Value(tr, "I_RECINPUT")),
      math.floor(reaper.GetMediaTrackInfo_Value(tr, "I_RECARM")),
      math.floor(reaper.GetMediaTrackInfo_Value(tr, "I_RECMON")),
      reaper.GetTrackNumSends(tr, 1),
    }, "\t")
    for n, i in ipairs(user_fx) do
      local _, fx_name = reaper.TrackFX_GetFXName(tr, i, "")
      out[#out + 1] = table.concat({
        "FX", t, n - 1, escape(fx_name),
        reaper.TrackFX_GetEnabled(tr, i) and 1 or 0,
        reaper.TrackFX_GetOpen(tr, i) and 1 or 0,
        fx_latency(tr, i),
      }, "\t")
    end
  end
  for _, e in ipairs(errors) do
    out[#out + 1] = "ERR\t" .. e[1] .. "\t" .. escape(e[2])
  end
  out[#out + 1] = "END " .. state_n
  return table.concat(out, "\n") .. "\n"
end

-- ------------------------------------------------------------- boucle
local function tick()
  local now = reaper.time_precise()
  local changed = process_commands()
  -- Analyseurs remis en dernier après une commande (effet ajouté, déplacé…) et
  -- de temps en temps (piste créée, autre projet ouvert)
  if spectrum_channels and (changed or now - last_analyzer_t >= ANALYZER_PERIOD) then
    sync_analyzers()
    last_analyzer_t = now
  end
  if spectrum_channels and now - last_spectrum_t >= SPECTRUM_PERIOD then
    write_spectrum(now)
    last_spectrum_t = now
  end
  if changed or now - last_state_t >= STATE_PERIOD then
    write_file(STATE_PATH, build_state())
    last_state_t = now
  end
  if now - last_autosave_t >= AUTOSAVE_PERIOD then
    last_autosave_t = now
    if reaper.IsProjectDirty(0) ~= 0 then save_project() end
  end
end

local function loop()
  local ok, err = pcall(tick)
  if not ok then add_error(0, "pont : " .. tostring(err)) end
  reaper.defer(loop)
end

reaper.atexit(function() write_file(STATE_PATH, "CLOSED\n") end)
-- Analyseurs laissés par une session précédente (projet enregistré avec eux) : retirés
pcall(sync_analyzers)
loop()
