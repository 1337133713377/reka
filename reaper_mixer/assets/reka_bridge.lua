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
    chain.txt     écrit par le pont : effets d'une strip, réglages compris, sur demande
    load_*.txt    écrit par l'app   : effets à charger (effacé par le pont une fois lu)
  Une ligne par enregistrement, champs séparés par des tabulations,
  « \ », tabulation et retour à la ligne échappés en \\, \t, \n.
  Chaque fichier se termine par « END <n> » : un fichier lu pendant son
  écriture est simplement ignoré jusqu'au tour suivant.

  Une strip de l'app est désignée par son premier canal d'insert Voicemeeter :
  sa piste est la première piste REAPER dont l'entrée commence sur ce canal.
  Le câblage des pistes existantes n'est jamais modifié ; une piste n'est
  créée que lorsqu'on ajoute un effet à une strip qui n'en a pas.

  Surnom et couleur d'un plugin (commande « label_fx ») : une étiquette d'un seul
  mot, écrite et relue par l'app (core/fx_label.py), rangée dans le projet sous
  l'identifiant du plugin (GUID). Elle part donc avec le .rpp.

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
local CHAIN_PATH = DIR .. "/chain.txt"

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

-- ------------------------------------------- surnom et couleur d'un plugin
local LABELS = "REKA_FX"     -- section du projet : GUID du plugin → étiquette

local function fx_guid(tr, i)
  if not (reaper.TrackFX_GetFXGUID and reaper.SetProjExtState) then return nil end
  return reaper.TrackFX_GetFXGUID(tr, i)
end

local function get_label(tr, i)
  local guid = fx_guid(tr, i)
  if not guid then return "" end
  local _, label = reaper.GetProjExtState(0, LABELS, guid)
  return (label or ""):match("^%x*_%x*$") or ""
end

-- Étiquette vide : la clé est effacée du projet
local function set_label(tr, i, label)
  local guid = fx_guid(tr, i)
  if guid then reaper.SetProjExtState(0, LABELS, guid, (label or ""):match("^%x*_%x*$") or "") end
end

local function delete_fx(tr, i)
  set_label(tr, i, "")
  reaper.TrackFX_Delete(tr, i)
end

local function guids(tr)
  local set = {}
  for i = 0, reaper.TrackFX_GetCount(tr) - 1 do set[fx_guid(tr, i) or ""] = true end
  return set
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

-- ------------------------------------------- chaîne d'effets à partager
-- Bloc <FXCHAIN …> d'un état de piste, et ce qui l'entoure ; nil s'il n'y en a pas.
-- Les données des plugins sont en base64 : une ligne qui commence par « < » ouvre
-- toujours un bloc, une ligne « > » en ferme toujours un.
local function split_chain(chunk)
  local before, chain, after = {}, {}, {}
  local depth, state = 0, "before"
  for line in (chunk .. "\n"):gmatch("([^\n]*)\n") do
    local text = line:match("^%s*(.-)%s*$")
    if state == "before" and text:match("^<FXCHAIN%f[%s\0]") then state = "in" end
    if state == "in" then
      chain[#chain + 1] = text
      if text:sub(1, 1) == "<" then
        depth = depth + 1
      elseif text == ">" then
        depth = depth - 1
        if depth == 0 then state = "after" end
      end
    elseif state == "before" then
      before[#before + 1] = line
    elseif text ~= "" then
      after[#after + 1] = line
    end
  end
  if state ~= "after" then return nil end
  return table.concat(before, "\n"), table.concat(chain, "\n"), table.concat(after, "\n")
end

-- Fichier déposé par l'app : lu une fois, puis effacé
local function take_file(name)
  if not name:match("^load_[%w_]+%.txt$") then return nil end
  local path = DIR .. "/" .. name
  local data = read_file(path)
  os.remove(path)
  return data
end

local function write_chain(channel, request)
  local body
  local tr = find_track(channel)
  if tr then
    local ok, chunk = reaper.GetTrackStateChunk(tr, "", false)
    if ok then
      local _, chain = split_chain(chunk)
      local lines = {}
      for i = 0, reaper.TrackFX_GetCount(tr) - 1 do
        local label = get_label(tr, i)
        if label ~= "" then lines[#lines + 1] = "FXLABEL " .. fx_guid(tr, i) .. " " .. label end
      end
      lines[#lines + 1] = chain or "<FXCHAIN\n>"
      body = table.concat(lines, "\n")
    end
  end
  write_file(CHAIN_PATH, "CHAIN " .. request .. "\n" .. (body or "ERROR") .. "\nEND " .. request .. "\n")
end

-- Effets d'un bloc <FXCHAIN …>, chargés sur une piste provisoire puis déplacés un par un
-- à la fin de la piste de la strip : ses effets, son câblage et ses envois ne bougent pas.
-- `labels` : étiquette de chaque effet, dans l'ordre (vide : aucune à poser).
local function load_chain(channel, name, create, chain, labels)
  if not reaper.TrackFX_CopyToTrack then
    error("cette version de REAPER ne sait pas déplacer un effet (5.95 ou plus récent)", 0)
  end
  local tr = find_track(channel)
  if not tr and create ~= "1" then strip_track(channel) end   -- lève l'erreur explicite
  local index = reaper.CountTracks(0)
  reaper.InsertTrackAtIndex(index, false)
  local tmp = reaper.GetTrack(0, index)
  reaper.SetMediaTrackInfo_Value(tmp, "I_RECARM", 0)
  reaper.SetMediaTrackInfo_Value(tmp, "B_MAINSEND", 0)
  local loaded = 0
  local ok, err = pcall(function()
    local got, chunk = reaper.GetTrackStateChunk(tmp, "", false)
    if not got then error("REAPER n'a pas donné l'état de la piste", 0) end
    local before, _, after = split_chain(chunk)
    if not before then                              -- piste neuve, sans effet : avant le « > » final
      before, after = chunk:match("^(.*)\n(%s*>%s*)$")
      if not before then error("état de piste inattendu", 0) end
    end
    reaper.SetTrackStateChunk(tmp, before .. "\n" .. chain .. "\n" .. after, false)
    loaded = reaper.TrackFX_GetCount(tmp)
    if loaded == 0 then error("REAPER n'a chargé aucun effet de cette chaîne", 0) end
    tr = tr or create_track(channel, name)
    for n = 1, loaded do
      reaper.TrackFX_CopyToTrack(tmp, 0, tr, reaper.TrackFX_GetCount(tr), true)
      if #labels == loaded and labels[n] ~= "" then
        set_label(tr, reaper.TrackFX_GetCount(tr) - 1, labels[n])
      end
    end
  end)
  reaper.DeleteTrack(tmp)
  if not ok then error(err, 0) end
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
  -- canal, nom de la strip, création autorisée (1/0), plugin ; et pour un effet venu
  -- d'une chaîne partagée : actif (1/0), fichier de ses réglages (« vst_chunk »), étiquette
  add_fx = function(a)
    local settings = a[6] and a[6] ~= "" and take_file(a[6]) or nil
    local tr = find_track(a[1])
    if not tr then
      if a[3] ~= "1" then strip_track(a[1]) end  -- lève l'erreur explicite
      tr = create_track(a[1], a[2])
    end
    local fx = reaper.TrackFX_AddByName(tr, a[4], false, -1)
    if fx < 0 then
      error("REAPER ne trouve pas le plugin « " .. a[4] .. " »", 0)
    end
    local applied = true
    if settings then
      applied = reaper.TrackFX_SetNamedConfigParm ~= nil
                and reaper.TrackFX_SetNamedConfigParm(tr, fx, "vst_chunk", settings)
    end
    if a[5] == "0" then reaper.TrackFX_SetEnabled(tr, fx, false) end
    if a[7] and a[7] ~= "" then set_label(tr, fx, a[7]) end
    save_project()
    if not applied then
      error("« " .. a[4] .. " » est chargé avec ses réglages par défaut : REAPER n'a pas repris "
            .. "ceux de la chaîne", 0)
    end
  end,
  -- Chaîne partagée : effets d'une strip écrits dans chain.txt (canal, numéro de demande)
  export_chain = function(a) write_chain(a[1], a[2]) end,
  -- … et chargés à la suite des siens : canal, nom de la strip, création autorisée (1/0),
  -- fichier, puis l'étiquette de chaque effet si l'un d'eux en a une
  load_chain = function(a)
    local chain = take_file(a[4])
    if not chain or not chain:match("^<FXCHAIN") then
      error("la chaîne d'effets à charger est illisible", 0)
    end
    load_chain(a[1], a[2], a[3], (chain:gsub("%s+$", "")), { table.unpack(a, 5) })
    save_project()
  end,
  -- Chaîne remplacée : retire les `a[2]` premiers effets, seulement si d'autres ont suivi
  drop_fx = function(a)
    local tr, count = strip_track(a[1]), tonumber(a[2]) or 0
    local user_fx = {}
    for i = 0, reaper.TrackFX_GetCount(tr) - 1 do
      if not is_analyzer(tr, i) then user_fx[#user_fx + 1] = i end
    end
    if #user_fx <= count then error("rien n'a été chargé : tes effets sont gardés", 0) end
    for n = count, 1, -1 do delete_fx(tr, user_fx[n]) end
    save_project()
  end,
  remove_fx = function(a)
    delete_fx(strip_track(a[1]), tonumber(a[2]))
    save_project()
  end,
  -- Déplace (ou copie) un effet, dans sa chaîne ou vers la piste d'une autre strip :
  -- canal source, index, canal cible, nom de la strip cible, création autorisée
  -- (1/0), index d'arrivée, copie (1/0). Les réglages et l'étiquette du plugin suivent.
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
    local label, known = get_label(src, from), guids(dst)
    reaper.TrackFX_CopyToTrack(src, from, dst, to, not copy)
    if label ~= "" then            -- posée sur le plugin arrivé, s'il a changé d'identifiant
      for i = 0, reaper.TrackFX_GetCount(dst) - 1 do
        if not known[fx_guid(dst, i)] then set_label(dst, i, label) end
      end
    end
    save_project()
  end,
  fx_enabled = function(a)
    reaper.TrackFX_SetEnabled(strip_track(a[1]), tonumber(a[2]), a[3] == "1")
    save_project()
  end,
  -- Surnom et couleur d'un effet : canal, index, étiquette (vide : retirée)
  label_fx = function(a)
    local tr, fx = strip_track(a[1]), tonumber(a[2])
    if not (reaper.TrackFX_GetFXGUID and reaper.SetProjExtState) then
      error("cette version de REAPER ne sait pas garder le surnom d'un effet (5.95 ou plus récent)", 0)
    end
    if not fx or fx < 0 or fx >= reaper.TrackFX_GetCount(tr) then error("effet introuvable", 0) end
    set_label(tr, fx, a[3])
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
        get_label(tr, i),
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
