"use strict";

/**
 * Configuración pública de Supabase.
 * Solo usar la publishable key (nunca service_role ni secret keys en el navegador).
 */
const SUPABASE_CONFIG = {
  url: "https://rfllxksunrefbleynaum.supabase.co",
  publishableKey: "sb_publishable_SMFIqucRYJZhHSIfTKiASQ_Vt43GQqZ",
  table: "registros",
  devicesTable: "estado_dispositivos",
  autoRefreshMs: 3_000,
};

/**
 * Decodifica la clave en base64 (UTF-8) guardada en public.registros.
 * Si está vacía queda vacía; si no es base64 válido se muestra tal cual.
 */
function decodeClave(raw) {
  const value = String(raw ?? "");
  if (!value) return "";
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(value)) return value;
  try {
    const bytes = Uint8Array.from(atob(value), (byte) => byte.charCodeAt(0));
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return value;
  }
}

const STORAGE_KEYS = {
  aliases: "experimento.userAliases.v1",
  knownUsers: "experimento.knownUsers.v1",
  deviceLocations: "experimento.deviceLocations.v1",
  deviceAliases: "experimento.deviceAliases.v1",
  hideAllClaves: "experimento.hideAllClaves.v1",
  colorScheme: "experimento.colorScheme",
};

const FIIS_FLOORS = {
  1: {
    corridor: "Piso 1 · Salones 1, 2 y Auditorio",
    rooms: [
      { id: "fiis-p1-salon1", code: "P1-S1", type: "Salón", name: "Salón 1", wide: false },
      { id: "fiis-p1-salon2", code: "P1-S2", type: "Salón", name: "Salón 2", wide: false },
      { id: "fiis-p1-auditorio", code: "P1-AUD", type: "Auditorio", name: "Auditorio", wide: true },
    ],
  },
  2: {
    corridor: "Piso 2 · Laboratorios A, B, C y D",
    rooms: [
      { id: "fiis-p2-laba", code: "LAB-A", type: "Laboratorio", name: "Laboratorio A", wide: false },
      { id: "fiis-p2-labb", code: "LAB-B", type: "Laboratorio", name: "Laboratorio B", wide: false },
      { id: "fiis-p2-labc", code: "LAB-C", type: "Laboratorio", name: "Laboratorio C", wide: false },
      { id: "fiis-p2-labd", code: "LAB-D", type: "Laboratorio", name: "Laboratorio D", wide: false },
    ],
  },
  3: {
    corridor: "Piso 3 · Salones 301–304",
    rooms: [
      { id: "fiis-p3-301", code: "P3-301", type: "Salón", name: "Salón 301", wide: false },
      { id: "fiis-p3-302", code: "P3-302", type: "Salón", name: "Salón 302", wide: false },
      { id: "fiis-p3-303", code: "P3-303", type: "Salón", name: "Salón 303", wide: false },
      { id: "fiis-p3-304", code: "P3-304", type: "Salón", name: "Salón 304", wide: false },
    ],
  },
  4: {
    corridor: "Piso 4 · Salones 401–404",
    rooms: [
      { id: "fiis-p4-401", code: "P4-401", type: "Salón", name: "Salón 401", wide: false },
      { id: "fiis-p4-402", code: "P4-402", type: "Salón", name: "Salón 402", wide: false },
      { id: "fiis-p4-403", code: "P4-403", type: "Salón", name: "Salón 403", wide: false },
      { id: "fiis-p4-404", code: "P4-404", type: "Salón", name: "Salón 404", wide: false },
    ],
  },
  5: {
    corridor: "Piso 5 · Salones 501–504",
    rooms: [
      { id: "fiis-p5-501", code: "P5-501", type: "Salón", name: "Salón 501", wide: false },
      { id: "fiis-p5-502", code: "P5-502", type: "Salón", name: "Salón 502", wide: false },
      { id: "fiis-p5-503", code: "P5-503", type: "Salón", name: "Salón 503", wide: false },
      { id: "fiis-p5-504", code: "P5-504", type: "Salón", name: "Salón 504", wide: false },
    ],
  },
};

const FIIS_ROOM_INDEX = new Map();
for (const [floorNum, floor] of Object.entries(FIIS_FLOORS)) {
  for (const room of floor.rooms) {
    FIIS_ROOM_INDEX.set(room.id, { ...room, floor: Number(floorNum) });
  }
}

const LOCATION_META = {
  casa: { label: "Casa", className: "badge--casa" },
  facultad: { label: "FIIS UNAC", className: "badge--facultad" },
};

const TAG_META = {
  mine: { label: "Mío", className: "badge--mine" },
  known: { label: "Conocido", className: "badge--known" },
  watch: { label: "Observado", className: "badge--watch" },
  none: { label: "", className: "" },
};

const collator = new Intl.Collator("es", { numeric: true, sensitivity: "base" });
const dateTimeFormatter = new Intl.DateTimeFormat("es-PE", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
const clockFormatter = new Intl.DateTimeFormat("es-PE", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

const elements = {
  colorSchemeMeta: document.querySelector('meta[name="color-scheme"]'),
  themeToggle: document.getElementById("theme-toggle"),
  badge: document.getElementById("connection-badge"),
  badgeText: document.getElementById("connection-text"),
  aliasCountPill: document.getElementById("alias-count-pill"),
  manageAliasesBtn: document.getElementById("manage-aliases-btn"),

  statTotal: document.getElementById("stat-total"),
  statVisible: document.getElementById("stat-visible"),
  statUnnamed: document.getElementById("stat-unnamed"),
  statDevices: document.getElementById("stat-devices"),
  statUpdated: document.getElementById("stat-updated"),

  searchInput: document.getElementById("search-input"),
  filterPills: document.querySelectorAll(".pill-btn[data-filter]"),
  toggleClavesBtn: document.getElementById("toggle-claves-btn"),
  toggleClavesLabel: document.getElementById("toggle-claves-label"),
  autoRefresh: document.getElementById("auto-refresh"),
  refreshBtn: document.getElementById("refresh-btn"),
  errorBanner: document.getElementById("error-banner"),
  errorMessage: document.getElementById("error-message"),
  loadingBar: document.getElementById("loading-bar"),

  tableRegion: document.getElementById("table-region"),
  table: document.getElementById("registros-table"),
  tbody: document.getElementById("registros-body"),
  emptyState: document.getElementById("empty-state"),
  emptyTitle: document.getElementById("empty-title"),
  emptyDescription: document.getElementById("empty-description"),

  estadoBody: document.getElementById("estado-body"),
  estadoVacio: document.getElementById("estado-vacio"),
  unassignedSection: document.getElementById("unassigned-devices-section"),
  unassignedBody: document.getElementById("unassigned-body"),
  unassignedCountPill: document.getElementById("unassigned-count-pill"),
  zonePickerGrid: document.getElementById("zone-picker-grid"),
  zoneCardCasa: document.getElementById("zone-card-casa"),
  zoneCardFiis: document.getElementById("zone-card-fiis"),
  zoneCountCasa: document.getElementById("zone-count-casa"),
  zoneCountFiis: document.getElementById("zone-count-fiis"),
  casaStage: document.getElementById("casa-stage"),
  fiisStage: document.getElementById("fiis-stage"),
  casaBackBtn: document.getElementById("casa-back-btn"),
  fiisBackBtn: document.getElementById("fiis-back-btn"),
  fiisStageTitle: document.getElementById("fiis-stage-title"),
  fiisFacadeView: document.getElementById("fiis-facade-view"),
  casaZoneCount: document.getElementById("casa-zone-count"),
  casaHudLabel: document.getElementById("casa-hud-label"),
  casaRoomNodes: document.getElementById("casa-room-nodes"),
  fiisBuildingFloors: document.querySelectorAll(".photo-floor-band[data-floor]"),
  fiisFloorplan: document.getElementById("fiis-floorplan"),
  navLinks: document.querySelectorAll(".nav-link[data-view]"),
  viewRegistros: document.getElementById("view-registros"),
  viewDispositivos: document.getElementById("view-dispositivos"),
  liveStatus: document.getElementById("live-status"),

  aliasDialog: document.getElementById("alias-dialog"),
  aliasForm: document.getElementById("alias-form"),
  aliasTargetRaw: document.getElementById("alias-target-raw"),
  aliasNameInput: document.getElementById("alias-name-input"),
  aliasTagSelect: document.getElementById("alias-tag-select"),
  aliasNoteInput: document.getElementById("alias-note-input"),
  aliasDeleteBtn: document.getElementById("alias-delete-btn"),
  aliasCancelBtn: document.getElementById("alias-cancel-btn"),
  aliasCloseBtn: document.getElementById("alias-close-btn"),

  aliasesDialog: document.getElementById("aliases-dialog"),
  aliasesList: document.getElementById("aliases-list"),
  aliasesEmpty: document.getElementById("aliases-empty"),
  aliasesCloseBtn: document.getElementById("aliases-close-btn"),
  aliasesDoneBtn: document.getElementById("aliases-done-btn"),
  exportAliasesBtn: document.getElementById("export-aliases-btn"),
  importAliasesInput: document.getElementById("import-aliases-input"),

  deviceAliasDialog: document.getElementById("device-alias-dialog"),
  deviceAliasForm: document.getElementById("device-alias-form"),
  deviceAliasTargetRaw: document.getElementById("device-alias-target-raw"),
  deviceAliasNameInput: document.getElementById("device-alias-name-input"),
  deviceAliasDeleteBtn: document.getElementById("device-alias-delete-btn"),
  deviceAliasCancelBtn: document.getElementById("device-alias-cancel-btn"),
  deviceAliasCloseBtn: document.getElementById("device-alias-close-btn"),
};

const state = {
  records: [],
  devices: [],
  aliases: loadJsonStorage(STORAGE_KEYS.aliases, {}),
  knownUsers: new Set(loadJsonStorage(STORAGE_KEYS.knownUsers, [])),
  deviceLocations: loadJsonStorage(STORAGE_KEYS.deviceLocations, {}),
  deviceAliases: loadJsonStorage(STORAGE_KEYS.deviceAliases, {}),
  sortColumnIndex: 4,
  sortDirection: "descending",
  query: "",
  filter: "all",
  deviceFilter: "all",
  activeZone: "casa",
  activeFloor: null,
  lastRenderedFloor: null,
  selectedDeviceId: null,
  hideAllClaves: loadJsonStorage(STORAGE_KEYS.hideAllClaves, false) === true,
  claveOverrides: new Map(),
  editingUserKey: null,
  editingDeviceId: null,
  timerId: null,
  inFlight: false,
};

function loadJsonStorage(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw);
    return parsed ?? fallback;
  } catch {
    return fallback;
  }
}

function saveJsonStorage(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignorar errores de cuota o modo privado
  }
}

function normalizeUserKey(rawUser) {
  return String(rawUser ?? "").trim();
}

function getAliasEntry(rawUser) {
  const key = normalizeUserKey(rawUser);
  if (!key) return null;
  const entry = state.aliases[key];
  return entry && typeof entry === "object" ? entry : null;
}

function getDisplayUserName(rawUser) {
  const key = normalizeUserKey(rawUser);
  const alias = getAliasEntry(key);
  const name = typeof alias?.name === "string" ? alias.name.trim() : "";
  return name || key || "—";
}

function getDeviceBaseName(deviceId) {
  const raw = String(deviceId || "").trim();
  const idx = raw.indexOf("#");
  return idx > 0 ? raw.slice(0, idx) : raw;
}

function hasHostnameCollision(deviceId) {
  const base = getDeviceBaseName(deviceId);
  if (!base) return false;
  const matching = new Set();
  for (const row of groupDevices(state.devices)) {
    const id = String(row.dispositivo_id || "").trim();
    if (id && getDeviceBaseName(id) === base) {
      matching.add(id);
    }
  }
  return matching.size > 1;
}

function getDeviceRealName(deviceId) {
  const raw = String(deviceId || "").trim();
  if (!raw) return "—";
  return hasHostnameCollision(raw) ? raw : getDeviceBaseName(raw);
}

const DEVICE_STALE_MS = 150 * 1000;

function isDeviceOnline(row) {
  if (!row?.estado?.activo) return false;
  const updatedMs = Date.parse(row.fecha_actualizacion || row.estado?.ultima_senal || "");
  if (Number.isNaN(updatedMs)) return false;
  return Date.now() - updatedMs <= DEVICE_STALE_MS;
}

function resolveDeviceMapValue(mapObj, deviceId) {
  const key = String(deviceId ?? "").trim();
  if (!key || !mapObj || typeof mapObj !== "object") return undefined;
  if (Object.prototype.hasOwnProperty.call(mapObj, key)) {
    return mapObj[key];
  }
  if (!hasHostnameCollision(key)) {
    const base = getDeviceBaseName(key);
    if (base !== key && Object.prototype.hasOwnProperty.call(mapObj, base)) {
      return mapObj[base];
    }
    const prefix = `${base}#`;
    for (const [k, v] of Object.entries(mapObj)) {
      if (k.startsWith(prefix)) return v;
    }
  }
  return undefined;
}

function getDeviceAlias(deviceId) {
  const val = resolveDeviceMapValue(state.deviceAliases, deviceId);
  return typeof val === "string" ? val.trim() : "";
}

function getDeviceDisplayName(deviceId) {
  const key = String(deviceId || "").trim();
  return getDeviceAlias(key) || getDeviceRealName(key);
}

function setDeviceAlias(deviceId, aliasName) {
  const key = String(deviceId || "").trim();
  if (!key) return;
  const clean = String(aliasName || "").trim();
  if (clean) {
    state.deviceAliases[key] = clean;
  } else {
    delete state.deviceAliases[key];
    if (!hasHostnameCollision(key)) {
      const base = getDeviceBaseName(key);
      if (base !== key) delete state.deviceAliases[base];
    }
  }
  saveJsonStorage(STORAGE_KEYS.deviceAliases, state.deviceAliases);
  renderDevices(state.devices);
  renderRecords();
}

function openDeviceAliasDialog(deviceId, rawHost) {
  const key = String(deviceId || "").trim();
  if (!key || !elements.deviceAliasDialog) return;
  state.editingDeviceId = key;
  const hostInfo = rawHost && rawHost !== key ? `${key} (${rawHost})` : key;
  elements.deviceAliasTargetRaw.textContent = hostInfo;
  const current = getDeviceAlias(key);
  elements.deviceAliasNameInput.value = current;
  elements.deviceAliasDeleteBtn.hidden = !current;
  elements.deviceAliasDialog.showModal();
  window.setTimeout(() => {
    elements.deviceAliasNameInput.focus();
    elements.deviceAliasNameInput.select();
  }, 40);
}

function closeDeviceAliasDialog() {
  state.editingDeviceId = null;
  if (elements.deviceAliasDialog?.open) {
    elements.deviceAliasDialog.close();
  }
}

function setConnectionState(kind, label) {
  elements.badge.dataset.state = kind;
  elements.badgeText.textContent = label;
}

function setLoading(isLoading) {
  state.inFlight = isLoading;
  elements.loadingBar.hidden = !isLoading;
  elements.refreshBtn.disabled = isLoading;
}

function showError(message) {
  elements.errorMessage.textContent = message;
  elements.errorBanner.hidden = false;
}

function clearError() {
  elements.errorBanner.hidden = true;
}

function formatTimestamp(isoString) {
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return { text: String(isoString ?? "—"), ms: 0, iso: "" };
  }
  return {
    text: dateTimeFormatter.format(parsed),
    ms: parsed.getTime(),
    iso: parsed.toISOString(),
  };
}

function createBadge(text, className) {
  const span = document.createElement("span");
  span.className = `badge ${className}`;
  span.textContent = text;
  return span;
}

function createRecordRow(record) {
  const tr = document.createElement("tr");
  tr.dataset.id = String(record.id);

  const rawUser = normalizeUserKey(record.usuario_sga);
  const alias = getAliasEntry(rawUser);
  const isMine = alias?.tag === "mine";
  const isNew = rawUser && !alias && !state.knownUsers.has(rawUser);

  if (isMine) {
    tr.classList.add("row--mine");
  }

  const thId = document.createElement("th");
  thId.scope = "row";
  thId.dataset.value = String(record.id);
  thId.textContent = String(record.id);

  const tdDispositivo = document.createElement("td");
  const rawDevId = record.dispositivo_id ?? "";
  const devAlias = getDeviceAlias(rawDevId);
  const devDisplay = getDeviceDisplayName(rawDevId);
  tdDispositivo.dataset.value = devDisplay;
  const deviceLoc = getDeviceLocation(rawDevId);
  const category = getLocationCategory(deviceLoc);
  if (category && LOCATION_META[category] || devAlias) {
    const devWrap = document.createElement("div");
    devWrap.className = "device-cell";
    const devName = document.createElement("span");
    devName.textContent = devDisplay;
    devWrap.appendChild(devName);
    if (devAlias && rawDevId) {
      const rawDev = document.createElement("span");
      rawDev.className = "user-raw";
      rawDev.textContent = getDeviceRealName(rawDevId);
      devWrap.appendChild(rawDev);
    }
    if (category && LOCATION_META[category]) {
      const badgeText = FIIS_ROOM_INDEX.has(deviceLoc)
        ? `FIIS · ${FIIS_ROOM_INDEX.get(deviceLoc).code}`
        : LOCATION_META[category].label;
      devWrap.appendChild(createBadge(badgeText, LOCATION_META[category].className));
    }
    tdDispositivo.appendChild(devWrap);
  } else {
    tdDispositivo.textContent = devDisplay;
  }

  const tdUsuario = document.createElement("td");
  tdUsuario.dataset.value = getDisplayUserName(rawUser);

  const cellWrap = document.createElement("div");
  cellWrap.className = "user-cell";

  const identity = document.createElement("div");
  identity.className = "user-identity";

  const primaryLine = document.createElement("div");
  primaryLine.className = "user-primary";

  const nameSpan = document.createElement("span");
  nameSpan.textContent = getDisplayUserName(rawUser);
  primaryLine.appendChild(nameSpan);

  if (alias?.tag && TAG_META[alias.tag]?.label) {
    primaryLine.appendChild(createBadge(TAG_META[alias.tag].label, TAG_META[alias.tag].className));
  } else if (isNew) {
    primaryLine.appendChild(createBadge("Nuevo", "badge--new"));
  }

  identity.appendChild(primaryLine);

  if (alias?.name && rawUser && alias.name !== rawUser) {
    const rawSpan = document.createElement("span");
    rawSpan.className = "user-raw";
    rawSpan.textContent = rawUser;
    identity.appendChild(rawSpan);
  }

  if (alias?.note) {
    const noteSpan = document.createElement("span");
    noteSpan.className = "user-note";
    noteSpan.textContent = alias.note;
    identity.appendChild(noteSpan);
  }

  cellWrap.appendChild(identity);

  if (rawUser) {
    const renameBtn = document.createElement("button");
    renameBtn.type = "button";
    renameBtn.className = "btn-rename";
    renameBtn.textContent = alias ? "Editar" : "Nombrar";
    renameBtn.setAttribute("aria-label", `${alias ? "Editar alias de" : "Nombrar"} ${rawUser}`);
    renameBtn.addEventListener("click", () => openAliasDialog(rawUser));
    cellWrap.appendChild(renameBtn);
  }

  tdUsuario.appendChild(cellWrap);

  const decodedClave = decodeClave(record.clave_sga);
  const tdClave = document.createElement("td");
  tdClave.className = "cell-clave";
  tdClave.dataset.value = decodedClave;

  if (!decodedClave) {
    tdClave.textContent = "—";
  } else {
    const isMasked = isRecordClaveMasked(record.id);
    const claveWrap = document.createElement("div");
    claveWrap.className = "clave-wrap";

    const claveSpan = document.createElement("span");
    claveSpan.className = isMasked ? "clave-value clave-value--masked" : "clave-value";
    claveSpan.textContent = isMasked ? "••••••••" : decodedClave;

    const eyeBtn = document.createElement("button");
    eyeBtn.type = "button";
    eyeBtn.className = "btn-eye";
    eyeBtn.setAttribute("aria-pressed", String(isMasked));
    eyeBtn.setAttribute("aria-label", isMasked ? "Mostrar clave" : "Ocultar clave");
    eyeBtn.title = isMasked ? "Mostrar clave" : "Ocultar clave";
    eyeBtn.innerHTML = isMasked ? EYE_CLOSED_SVG : EYE_OPEN_SVG;

    eyeBtn.addEventListener("click", () => {
      const nextMasked = !isRecordClaveMasked(record.id);
      state.claveOverrides.set(record.id, nextMasked);
      claveSpan.className = nextMasked ? "clave-value clave-value--masked" : "clave-value";
      claveSpan.textContent = nextMasked ? "••••••••" : decodedClave;
      eyeBtn.setAttribute("aria-pressed", String(nextMasked));
      eyeBtn.setAttribute("aria-label", nextMasked ? "Mostrar clave" : "Ocultar clave");
      eyeBtn.title = nextMasked ? "Mostrar clave" : "Ocultar clave";
      eyeBtn.innerHTML = nextMasked ? EYE_CLOSED_SVG : EYE_OPEN_SVG;
    });

    claveWrap.append(claveSpan, eyeBtn);
    tdClave.appendChild(claveWrap);
  }

  const ts = formatTimestamp(record.fecha_captura);
  const tdHora = document.createElement("td");
  tdHora.className = "cell-time";
  tdHora.dataset.value = String(ts.ms);
  const timeEl = document.createElement("time");
  if (ts.iso) {
    timeEl.dateTime = ts.iso;
  }
  timeEl.textContent = ts.text;
  tdHora.appendChild(timeEl);

  tr.append(thId, tdDispositivo, tdUsuario, tdClave, tdHora);
  return tr;
}

function getFilteredRecords() {
  const q = state.query.trim().toLowerCase();

  return state.records.filter((row) => {
    const rawUser = normalizeUserKey(row.usuario_sga);
    const alias = getAliasEntry(rawUser);

    if (state.filter === "mine" && alias?.tag !== "mine") return false;
    if (state.filter === "unnamed" && Boolean(alias)) return false;
    if (state.filter === "named" && !alias) return false;

    if (!q) return true;

    const idStr = String(row.id ?? "").toLowerCase();
    const dispositivoStr = String(row.dispositivo_id ?? "").toLowerCase();
    const dispositivoDisplayStr = getDeviceDisplayName(row.dispositivo_id).toLowerCase();
    const usuarioStr = rawUser.toLowerCase();
    const claveStr = decodeClave(row.clave_sga).toLowerCase();
    const aliasStr = String(alias?.name ?? "").toLowerCase();
    const noteStr = String(alias?.note ?? "").toLowerCase();

    return (
      idStr.includes(q) ||
      dispositivoStr.includes(q) ||
      dispositivoDisplayStr.includes(q) ||
      usuarioStr.includes(q) ||
      claveStr.includes(q) ||
      aliasStr.includes(q) ||
      noteStr.includes(q)
    );
  });
}

function getSortValue(record, columnIndex) {
  if (columnIndex === 0) return Number(record.id) || 0;
  if (columnIndex === 1) return getDeviceDisplayName(record.dispositivo_id);
  if (columnIndex === 2) return getDisplayUserName(record.usuario_sga);
  if (columnIndex === 3) return decodeClave(record.clave_sga);
  return new Date(record.fecha_captura).getTime() || 0;
}

function compareRecords(a, b, columnIndex, type, direction) {
  const factor = direction === "ascending" ? 1 : -1;
  const valA = getSortValue(a, columnIndex);
  const valB = getSortValue(b, columnIndex);
  if (type === "number") {
    return factor * (valA - valB);
  }
  return factor * collator.compare(valA, valB);
}

function reorderNodes(container, orderedRows) {
  const move = Object.hasOwn(Element.prototype, "moveBefore")
    ? (node) => container.moveBefore(node, null)
    : (node) => container.append(node);

  for (const row of orderedRows) {
    move(row);
  }
}

function sortExistingRows(columnIndex, type, direction) {
  const rows = [...elements.tbody.rows];
  const factor = direction === "ascending" ? 1 : -1;
  const getValue = (row) => row.cells[columnIndex].dataset.value ?? row.cells[columnIndex].textContent.trim();

  rows.sort((a, b) => {
    const valA = getValue(a);
    const valB = getValue(b);
    if (type === "number") {
      return factor * (Number(valA) - Number(valB));
    }
    return factor * collator.compare(valA, valB);
  });

  const applyOrder = () => reorderNodes(elements.tbody, rows);

  if (typeof elements.table.startViewTransition === "function") {
    elements.table.startViewTransition(applyOrder);
  } else if (typeof document.startViewTransition === "function") {
    document.startViewTransition(applyOrder);
  } else {
    applyOrder();
  }
}

function updateEmptyState(totalCount, visibleCount) {
  const isEmpty = visibleCount === 0;
  elements.emptyState.hidden = !isEmpty;
  elements.tableRegion.hidden = isEmpty;

  if (!isEmpty) return;

  if (totalCount === 0) {
    elements.emptyTitle.textContent = "Sin registros todavía";
    elements.emptyDescription.textContent =
      "La tabla public.registros está conectada, pero aún no tiene filas.";
  } else {
    elements.emptyTitle.textContent = "Sin coincidencias";
    elements.emptyDescription.textContent =
      "Ningún registro coincide con el filtro o búsqueda actual. Probá limpiar los filtros.";
  }
}

function updateStats(visibleCount) {
  const uniqueUsers = new Set(
    state.records.map((r) => normalizeUserKey(r.usuario_sga)).filter(Boolean)
  );
  let unnamedCount = 0;
  for (const user of uniqueUsers) {
    if (!getAliasEntry(user)) {
      unnamedCount += 1;
    }
  }

  elements.statTotal.textContent = String(state.records.length);
  elements.statVisible.textContent = String(visibleCount);
  elements.statUnnamed.textContent = String(unnamedCount);
  elements.aliasCountPill.textContent = String(Object.keys(state.aliases).length);
}

function renderRecords() {
  const headers = elements.table.tHead.rows[0].cells;
  const activeHeader = headers[state.sortColumnIndex];
  const sortType = activeHeader?.dataset.type ?? "number";

  const filtered = getFilteredRecords().slice().sort((a, b) =>
    compareRecords(a, b, state.sortColumnIndex, sortType, state.sortDirection)
  );

  const fragment = document.createDocumentFragment();
  for (const record of filtered) {
    fragment.appendChild(createRecordRow(record));
  }
  elements.tbody.replaceChildren(fragment);

  updateStats(filtered.length);
  updateEmptyState(state.records.length, filtered.length);
}

function handleSort(button) {
  const th = button.closest("th");
  if (!th) return;

  const isSameColumn = th.cellIndex === state.sortColumnIndex;
  const nextDirection =
    isSameColumn && th.getAttribute("aria-sort") === "ascending"
      ? "descending"
      : isSameColumn && th.getAttribute("aria-sort") === "descending"
        ? "ascending"
        : "ascending";

  for (const header of elements.table.tHead.rows[0].cells) {
    header.removeAttribute("aria-sort");
  }
  th.setAttribute("aria-sort", nextDirection);

  state.sortColumnIndex = th.cellIndex;
  state.sortDirection = nextDirection;

  sortExistingRows(th.cellIndex, th.dataset.type ?? "text", nextDirection);

  const label = button.textContent.trim();
  const dirLabel = nextDirection === "ascending" ? "ascendente" : "descendente";
  elements.liveStatus.textContent = `Ordenado por ${label}, ${dirLabel}, ${elements.tbody.rows.length} registros.`;
}

function rememberSeenUsers(records) {
  let changed = false;
  for (const row of records) {
    const key = normalizeUserKey(row.usuario_sga);
    if (key && !state.knownUsers.has(key)) {
      state.knownUsers.add(key);
      changed = true;
    }
  }
  if (changed) {
    saveJsonStorage(STORAGE_KEYS.knownUsers, [...state.knownUsers]);
  }
}

/* --- Gestión de alias --- */
function openAliasDialog(rawUser) {
  const key = normalizeUserKey(rawUser);
  if (!key) return;

  state.editingUserKey = key;
  const existing = getAliasEntry(key);

  elements.aliasTargetRaw.textContent = key;
  elements.aliasNameInput.value = existing?.name ?? "";
  elements.aliasTagSelect.value = existing?.tag ?? "mine";
  elements.aliasNoteInput.value = existing?.note ?? "";
  elements.aliasDeleteBtn.hidden = !existing;

  elements.aliasDialog.showModal();
  elements.aliasNameInput.focus();
}

function saveAliasFromForm() {
  const key = state.editingUserKey;
  if (!key) return;

  const name = elements.aliasNameInput.value.trim();
  if (!name) return;

  state.aliases[key] = {
    name,
    tag: elements.aliasTagSelect.value,
    note: elements.aliasNoteInput.value.trim(),
    updatedAt: new Date().toISOString(),
  };
  saveJsonStorage(STORAGE_KEYS.aliases, state.aliases);
  renderRecords();
  renderAliasesList();
}

function deleteCurrentAlias() {
  const key = state.editingUserKey;
  if (!key) return;

  delete state.aliases[key];
  saveJsonStorage(STORAGE_KEYS.aliases, state.aliases);
  elements.aliasDialog.close();
  renderRecords();
  renderAliasesList();
}

function renderAliasesList() {
  const entries = Object.entries(state.aliases).sort((a, b) =>
    collator.compare(a[1]?.name ?? a[0], b[1]?.name ?? b[0])
  );

  elements.aliasesList.replaceChildren();
  elements.aliasesEmpty.hidden = entries.length > 0;

  for (const [rawKey, entry] of entries) {
    const li = document.createElement("li");
    li.className = "alias-item";

    const info = document.createElement("div");
    info.className = "alias-item-info";

    const title = document.createElement("div");
    title.className = "user-primary";
    const nameEl = document.createElement("strong");
    nameEl.textContent = entry?.name || rawKey;
    title.appendChild(nameEl);

    if (entry?.tag && TAG_META[entry.tag]?.label) {
      title.appendChild(createBadge(TAG_META[entry.tag].label, TAG_META[entry.tag].className));
    }

    const rawEl = document.createElement("span");
    rawEl.className = "user-raw";
    rawEl.textContent = rawKey;

    info.append(title, rawEl);

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "btn-rename";
    editBtn.textContent = "Editar";
    editBtn.addEventListener("click", () => {
      elements.aliasesDialog.close();
      openAliasDialog(rawKey);
    });

    li.append(info, editBtn);
    elements.aliasesList.appendChild(li);
  }
}

function exportAliases() {
  const blob = new Blob([JSON.stringify(state.aliases, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "experimento-aliases.json";
  anchor.click();
  URL.revokeObjectURL(url);
}

async function importAliases(file) {
  if (!file) return;
  try {
    const text = await file.text();
    const parsed = JSON.parse(text);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("Formato JSON inválido.");
    }
    const sanitized = Object.fromEntries(
      Object.entries(parsed).filter(
        ([, v]) => v && typeof v === "object" && !Array.isArray(v) && typeof v.name === "string"
      )
    );
    state.aliases = { ...state.aliases, ...sanitized };
    saveJsonStorage(STORAGE_KEYS.aliases, state.aliases);
    renderRecords();
    renderAliasesList();
  } catch (error) {
    showError(
      error instanceof Error ? `No se pudo importar el archivo: ${error.message}` : "Archivo inválido."
    );
  }
}

/* --- Fallback light-dismiss para navegadores sin <dialog closedby> --- */
function attachLightDismissFallback(dialog) {
  if ("closedBy" in HTMLDialogElement.prototype) return;

  dialog.addEventListener("click", (event) => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    const isContent =
      rect.top <= event.clientY &&
      event.clientY <= rect.top + rect.height &&
      rect.left <= event.clientX &&
      event.clientX <= rect.left + rect.width;
    if (!isContent) {
      dialog.close();
    }
  });
}

/* --- Tema claro / oscuro --- */
function getSystemScheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function getRenderedScheme() {
  const content = elements.colorSchemeMeta?.content;
  if (content === "light" || content === "dark") return content;
  return getSystemScheme();
}

function toggleTheme() {
  const current = getRenderedScheme();
  const target = current === "dark" ? "light" : "dark";
  const system = getSystemScheme();

  try {
    if (target === system) {
      localStorage.removeItem(STORAGE_KEYS.colorScheme);
      elements.colorSchemeMeta.content = "light dark";
    } else {
      localStorage.setItem(STORAGE_KEYS.colorScheme, target);
      elements.colorSchemeMeta.content = target;
    }
  } catch {
    elements.colorSchemeMeta.content = target;
  }
}

/* --- Ubicación y estado de dispositivos --- */
function getDeviceLocation(deviceId) {
  const loc = resolveDeviceMapValue(state.deviceLocations, deviceId);
  if (loc === "casa" || loc === "facultad" || FIIS_ROOM_INDEX.has(loc)) {
    return loc;
  }
  return "";
}

function getLocationCategory(loc) {
  if (!loc) return "";
  if (loc === "casa") return "casa";
  if (loc === "facultad" || FIIS_ROOM_INDEX.has(loc)) return "facultad";
  return "";
}

function formatLocationLabel(loc) {
  if (!loc) return "Sin asignar";
  if (loc === "casa") return "Casa";
  if (loc === "facultad") return "FIIS UNAC (General)";
  const room = FIIS_ROOM_INDEX.get(loc);
  return room ? `FIIS P${room.floor} · ${room.name}` : "Sin asignar";
}

function setDeviceLocation(deviceId, location) {
  const key = String(deviceId ?? "").trim();
  if (!key) return;
  const cleanLoc = (location === "casa" || location === "facultad" || FIIS_ROOM_INDEX.has(location))
    ? location
    : "";
  if (!hasHostnameCollision(key)) {
    const base = getDeviceBaseName(key);
    const prefix = `${base}#`;
    delete state.deviceLocations[base];
    for (const k of Object.keys(state.deviceLocations)) {
      if (k.startsWith(prefix)) delete state.deviceLocations[k];
    }
  }
  if (cleanLoc) {
    state.deviceLocations[key] = cleanLoc;
  } else {
    delete state.deviceLocations[key];
  }
  saveJsonStorage(STORAGE_KEYS.deviceLocations, state.deviceLocations);
  renderDevices(state.devices);
  renderRecords();
  elements.liveStatus.textContent = `Dispositivo ${key} asignado a ${formatLocationLabel(cleanLoc)}.`;
}

function setActiveHeroView(view) {
  const showCasa = view === "casa";
  const showFiis = view === "fiis";
  const showPicker = !showCasa && !showFiis;
  if (elements.zonePickerGrid) elements.zonePickerGrid.hidden = !showPicker;
  if (elements.casaStage) elements.casaStage.hidden = !showCasa;
  if (elements.fiisStage) elements.fiisStage.hidden = !showFiis;
  if (showFiis) {
    setActiveFloor(null);
  }
}

function setActiveFloor(floorNum) {
  state.activeFloor = floorNum;
  const showingFloor = floorNum !== null && floorNum !== undefined;
  if (elements.fiisFacadeView) elements.fiisFacadeView.hidden = showingFloor;
  if (elements.fiisFloorplan) elements.fiisFloorplan.hidden = !showingFloor;
  if (elements.fiisStageTitle) {
    elements.fiisStageTitle.textContent = showingFloor
      ? (FIIS_FLOORS[floorNum]?.corridor || `FIIS · Piso ${floorNum}`)
      : "FIIS UNAC · Seleccioná un piso";
  }
  if (elements.fiisBackBtn) {
    elements.fiisBackBtn.textContent = showingFloor ? "← Volver a pisos" : "← Volver";
  }
  renderDevices(state.devices);
}

function buildLocationSelect(deviceId, currentLoc, currentCat) {
  const locSelect = document.createElement("select");
  locSelect.className = "location-select";
  locSelect.dataset.location = currentCat || "none";
  locSelect.setAttribute("aria-label", `Ubicación de ${deviceId || "dispositivo"}`);

  const baseOpt = document.createElement("option");
  baseOpt.value = "";
  baseOpt.textContent = "Sin asignar";
  locSelect.appendChild(baseOpt);

  const casaOpt = document.createElement("option");
  casaOpt.value = "casa";
  casaOpt.textContent = "Casa";
  if (currentLoc === "casa") casaOpt.selected = true;
  locSelect.appendChild(casaOpt);

  const facOpt = document.createElement("option");
  facOpt.value = "facultad";
  facOpt.textContent = "FIIS UNAC (General)";
  if (currentLoc === "facultad") facOpt.selected = true;
  locSelect.appendChild(facOpt);

  for (const [floorNum, floorData] of Object.entries(FIIS_FLOORS)) {
    const group = document.createElement("optgroup");
    group.label = `FIIS UNAC · Piso ${floorNum}`;
    for (const room of floorData.rooms) {
      const opt = document.createElement("option");
      opt.value = room.id;
      opt.textContent = `${room.code} · ${room.name}`;
      if (currentLoc === room.id) opt.selected = true;
      group.appendChild(opt);
    }
    locSelect.appendChild(group);
  }

  locSelect.addEventListener("change", () => {
    setDeviceLocation(deviceId, locSelect.value);
  });
  return locSelect;
}

function buildClassroomMap(room, roomDevices) {
  const floorplan = document.createElement("div");
  floorplan.className = "classroom-floorplan";

  const isLab = room.type === "Laboratorio";
  const isAud = room.type === "Auditorio";
  const rows = isAud ? 5 : isLab ? 4 : 7;
  const cols = isAud ? 9 : isLab ? 6 : 8;

  const desksGrid = document.createElement("div");
  desksGrid.className = `classroom-desks ${isLab ? "classroom-desks--lab" : ""} ${isAud ? "classroom-desks--aud" : ""}`.trim();
  desksGrid.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
  desksGrid.style.gridTemplateRows = `repeat(${rows}, minmax(0, 1fr))`;
  const totalDesks = rows * cols;
  for (let i = 0; i < totalDesks; i += 1) {
    const desk = document.createElement("span");
    desk.className = "desk-unit";
    desksGrid.appendChild(desk);
  }

  const frontWall = document.createElement("div");
  frontWall.className = "classroom-front-wall";

  const hasDevice = roomDevices.length > 0;
  const anyOnline = roomDevices.some((d) => isDeviceOnline(d));
  const pcStation = document.createElement("div");
  pcStation.className = [
    "teacher-pc-station",
    hasDevice ? "is-occupied" : "",
    anyOnline ? "is-online" : "",
  ]
    .filter(Boolean)
    .join(" ");
  pcStation.title = hasDevice
    ? roomDevices.map((d) => getDeviceDisplayName(d.dispositivo_id)).join(", ")
    : "PC del aula (sin equipo asignado)";

  const monitor = document.createElement("span");
  monitor.className = "pc-monitor";
  const keyboard = document.createElement("span");
  keyboard.className = "pc-keyboard";
  const mouse = document.createElement("span");
  mouse.className = "pc-mouse";
  const chair = document.createElement("span");
  chair.className = "pc-chair";
  pcStation.append(monitor, keyboard, mouse, chair);

  const whiteboard = document.createElement("div");
  whiteboard.className = "whiteboard-strip";
  whiteboard.title = "Pizarra";

  frontWall.append(pcStation, whiteboard);
  floorplan.append(desksGrid, frontWall);
  return floorplan;
}
const LAPTOP_ICON_SVG = `<svg class="device-gfx-svg" viewBox="0 0 64 48" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="12" y="7" width="40" height="26" rx="3" fill="rgba(15,23,42,0.75)"/><rect x="16" y="11" width="32" height="18" rx="1.5" class="gfx-screen"/><path d="M6 36h52l-3 5H9l-3-5Z" fill="rgba(15,23,42,0.85)"/><line x1="27" y1="38.5" x2="37" y2="38.5"/></svg>`;
const DESKTOP_ICON_SVG = `<svg class="device-gfx-svg" viewBox="0 0 64 48" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="7" width="36" height="24" rx="2.5" fill="rgba(15,23,42,0.75)"/><rect x="8.5" y="10.5" width="29" height="17" rx="1" class="gfx-screen"/><path d="M23 31v6M15 37h16"/><rect x="45" y="9" width="14" height="30" rx="2.5" fill="rgba(15,23,42,0.85)"/><line x1="49" y1="15" x2="55" y2="15"/><circle cx="52" cy="32" r="1.8" class="gfx-led"/></svg>`;

function isLaptopDevice(deviceRow) {
  const id = String(deviceRow?.dispositivo_id || "");
  const label = `${getDeviceDisplayName(id)} ${getDeviceRealName(id)}`;
  return /laptop|notebook|portatil|portátil|adrian/i.test(label);
}

function createGraphicalDeviceCard(deviceRow, compact = false) {
  const estado = deviceRow.estado || {};
  const devId = deviceRow.dispositivo_id || "";
  const online = isDeviceOnline(deviceRow);
  const ver = formatDeviceVersion(deviceRow.version, estado.sha_repo);
  const updatedText = deviceRow.fecha_actualizacion
    ? formatTimestamp(deviceRow.fecha_actualizacion).text
    : "—";

  const card = document.createElement("div");
  card.className = [
    "gfx-device-card",
    compact ? "gfx-device-card--compact" : "",
    online ? "is-online" : "is-offline",
  ]
    .filter(Boolean)
    .join(" ");

  const iconWrap = document.createElement("div");
  iconWrap.className = "gfx-device-icon";
  iconWrap.innerHTML = isLaptopDevice(deviceRow) ? LAPTOP_ICON_SVG : DESKTOP_ICON_SVG;

  const nameEl = document.createElement("strong");
  nameEl.className = "gfx-device-name";
  nameEl.textContent = getDeviceDisplayName(devId);
  if (getDeviceAlias(devId)) {
    card.title = `Nombre real: ${getDeviceRealName(devId)}`;
  }

  const metaRow = document.createElement("div");
  metaRow.className = "gfx-device-meta";

  const verSpan = document.createElement("span");
  verSpan.className = "gfx-device-version";
  verSpan.textContent = ver;

  const statusPill = document.createElement("span");
  statusPill.className = `status-pill ${online ? "status-pill--active" : "status-pill--inactive"}`;
  statusPill.textContent = online ? "Activo" : "Inactivo";

  metaRow.append(verSpan, statusPill);

  const timeEl = document.createElement("span");
  timeEl.className = "gfx-device-updated";
  timeEl.textContent = updatedText;

  card.append(iconWrap, nameEl, metaRow, timeEl);
  return card;
}

function createRoomNodePill(deviceRow) {
  return createGraphicalDeviceCard(deviceRow, true);
}

function renderGraphicalMap(grouped) {
  const casaDevices = grouped.filter((r) => getDeviceLocation(r.dispositivo_id) === "casa");
  const fiisDevices = grouped.filter((r) => getLocationCategory(getDeviceLocation(r.dispositivo_id)) === "facultad");

  if (elements.zoneCountCasa) elements.zoneCountCasa.textContent = String(casaDevices.length);
  if (elements.zoneCountFiis) elements.zoneCountFiis.textContent = String(fiisDevices.length);
  if (elements.casaZoneCount) elements.casaZoneCount.textContent = String(casaDevices.length);
  if (elements.casaHudLabel) {
    elements.casaHudLabel.textContent = casaDevices.length === 1 ? "dispositivo en Casa" : "dispositivos en Casa";
  }

  // Vista gráfica Casa (íconos centrados en toda la zona superior)
  if (elements.casaRoomNodes) {
    elements.casaRoomNodes.replaceChildren();
    if (casaDevices.length === 0) {
      const emptyCasa = document.createElement("div");
      emptyCasa.className = "casa-empty-badge";
      emptyCasa.textContent = "Sin dispositivos en Casa";
      elements.casaRoomNodes.appendChild(emptyCasa);
    } else {
      for (const dev of casaDevices) {
        elements.casaRoomNodes.appendChild(createGraphicalDeviceCard(dev, false));
      }
    }
  }

  // Contadores por piso en imagen FIIS
  const floorCounts = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
  for (const r of fiisDevices) {
    const room = FIIS_ROOM_INDEX.get(getDeviceLocation(r.dispositivo_id));
    if (room && floorCounts[room.floor] !== undefined) {
      floorCounts[room.floor] += 1;
    }
  }
  for (const floorEl of elements.fiisBuildingFloors) {
    const f = Number(floorEl.dataset.floor);
    const active = f === state.activeFloor;
    floorEl.classList.toggle("is-active", active);
    floorEl.setAttribute("aria-pressed", String(active));
    const countNode = document.getElementById(`svg-floor-count-${f}`);
    if (countNode) countNode.textContent = String(floorCounts[f] ?? 0);
  }

  // Ambientes del piso elegido en FIIS (vista panorámica en fila de izquierda a derecha)
  if (elements.fiisFloorplan && state.activeFloor) {
    const floorData = FIIS_FLOORS[state.activeFloor] || FIIS_FLOORS[1];
    const shouldAnimateRooms = state.lastRenderedFloor !== state.activeFloor;
    state.lastRenderedFloor = state.activeFloor;
    elements.fiisFloorplan.replaceChildren();

    const rowWrap = document.createElement("div");
    rowWrap.className = "panoramic-rooms-row";
    rowWrap.style.gridTemplateColumns = `repeat(${floorData.rooms.length}, minmax(0, 1fr))`;

    floorData.rooms.forEach((room, idx) => {
      const roomDevices = fiisDevices.filter((r) => getDeviceLocation(r.dispositivo_id) === room.id);
      const card = document.createElement("div");
      card.style.setProperty("--item-index", String(idx));
      card.className = [
        "panoramic-room",
        shouldAnimateRooms ? "panoramic-room--animate" : "",
        roomDevices.length > 0 ? "blueprint-room--occupied" : "",
      ]
        .filter(Boolean)
        .join(" ");

      const head = document.createElement("div");
      head.className = "room-head";
      const codeSpan = document.createElement("span");
      codeSpan.className = "room-code";
      codeSpan.textContent = room.code;
      const countBadge = document.createElement("span");
      countBadge.className = "zone-count-badge panoramic-room-count";
      countBadge.textContent = String(roomDevices.length);
      head.append(codeSpan, countBadge);

      const nameSpan = document.createElement("span");
      nameSpan.className = "room-name";
      nameSpan.textContent = room.name;

      const blueprintDecor = buildClassroomMap(room, roomDevices);

      const nodesWrap = document.createElement("div");
      nodesWrap.className = "room-nodes";
      if (roomDevices.length === 0) {
        const emptyRoom = document.createElement("span");
        emptyRoom.className = "room-empty-hint";
        emptyRoom.textContent = "Sin equipos";
        nodesWrap.appendChild(emptyRoom);
      } else {
        for (const dev of roomDevices) {
          nodesWrap.appendChild(createRoomNodePill(dev));
        }
      }

      card.append(head, nameSpan, blueprintDecor, nodesWrap);
      rowWrap.appendChild(card);
    });

    const corridorStrip = document.createElement("div");
    corridorStrip.className = "panoramic-corridor-strip";
    const nFloor = floorCounts[state.activeFloor] ?? 0;
    corridorStrip.textContent = `PASADIZO · PISO ${state.activeFloor} — ${nFloor} ${nFloor === 1 ? "dispositivo" : "dispositivos"}`;

    elements.fiisFloorplan.append(rowWrap, corridorStrip);
  }
}

function groupDevices(rows) {
  const byDevice = new Map();
  for (const row of rows) {
    const id = row.dispositivo_id || "";
    if (!id) continue;
    const prev = byDevice.get(id);
    if (!prev) {
      byDevice.set(id, row);
      continue;
    }
    const nextTime = Date.parse(row.fecha_actualizacion || "") || 0;
    const prevTime = Date.parse(prev.fecha_actualizacion || "") || 0;
    if (nextTime > prevTime) {
      byDevice.set(id, row);
    }
  }
  // Si ya existe una fila nueva con huella (HOST#xxxx), oculta la fila legada (HOST)
  // y migra su ubicacion/alias si la nueva aun no tenia.
  for (const [id, row] of byDevice.entries()) {
    if (!id.includes("#")) continue;
    const legacyId = row.estado?.nombre_host || id.split("#")[0];
    if (legacyId && legacyId !== id && byDevice.has(legacyId)) {
      if (!state.deviceLocations[id] && state.deviceLocations[legacyId]) {
        state.deviceLocations[id] = state.deviceLocations[legacyId];
        delete state.deviceLocations[legacyId];
        saveJsonStorage(STORAGE_KEYS.deviceLocations, state.deviceLocations);
      }
      if (!state.deviceAliases[id] && state.deviceAliases[legacyId]) {
        state.deviceAliases[id] = state.deviceAliases[legacyId];
        delete state.deviceAliases[legacyId];
        saveJsonStorage(STORAGE_KEYS.deviceAliases, state.deviceAliases);
      }
      byDevice.delete(legacyId);
    }
  }
  return [...byDevice.values()];
}

function formatDeviceVersion(versionRaw, shaRepo) {
  const ver = String(versionRaw || "").trim();
  const sha = String(shaRepo || "").trim().slice(0, 7);
  if (!ver) return sha || "—";
  if (/^[0-9a-f]{12,}$/i.test(ver)) return ver.slice(0, 7);
  return ver.split("+")[0];
}

function createDeviceTableRow(row) {
  const estado = row.estado || {};
  const deviceId = row.dispositivo_id || "";
  const currentLoc = getDeviceLocation(deviceId);
  const currentCat = getLocationCategory(currentLoc);
  const tr = document.createElement("tr");

    const thDevice = document.createElement("th");
    thDevice.scope = "row";
    const devWrap = document.createElement("div");
    devWrap.className = "user-cell";
    const devIdentity = document.createElement("div");
    devIdentity.className = "user-identity";
    const devPrimary = document.createElement("span");
    devPrimary.className = "user-primary";
    devPrimary.textContent = getDeviceDisplayName(deviceId);
    devIdentity.appendChild(devPrimary);
    const devAlias = getDeviceAlias(deviceId);
    const rawHost = String(estado.nombre_host || "").trim();
    if (devAlias && deviceId) {
      const rawSpan = document.createElement("span");
      rawSpan.className = "user-raw";
      rawSpan.textContent = getDeviceRealName(deviceId);
      devIdentity.appendChild(rawSpan);
    }
    const renameDevBtn = document.createElement("button");
    renameDevBtn.type = "button";
    renameDevBtn.className = "btn-device-rename";
    renameDevBtn.title = devAlias ? "Editar nombre del dispositivo" : "Cambiar nombre del dispositivo";
    renameDevBtn.setAttribute("aria-label", `${devAlias ? "Editar nombre de" : "Cambiar nombre de"} ${getDeviceRealName(deviceId)}`);
    renameDevBtn.innerHTML = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>`;
    renameDevBtn.addEventListener("click", () => {
      openDeviceAliasDialog(deviceId, rawHost);
    });
    devWrap.append(devIdentity, renameDevBtn);
    thDevice.appendChild(devWrap);

    const tdLocation = document.createElement("td");
    const locSelect = document.createElement("select");
    locSelect.className = "location-select";
    locSelect.dataset.location = currentCat || "none";
    locSelect.setAttribute("aria-label", `Ubicación de ${deviceId || "dispositivo"}`);

    const baseOpt = document.createElement("option");
    baseOpt.value = "";
    baseOpt.textContent = "Sin asignar";
    locSelect.appendChild(baseOpt);

    const casaOpt = document.createElement("option");
    casaOpt.value = "casa";
    casaOpt.textContent = "Casa";
    if (currentLoc === "casa") casaOpt.selected = true;
    locSelect.appendChild(casaOpt);

    const facOpt = document.createElement("option");
    facOpt.value = "facultad";
    facOpt.textContent = "FIIS UNAC (General)";
    if (currentLoc === "facultad") facOpt.selected = true;
    locSelect.appendChild(facOpt);

    for (const [floorNum, floor] of Object.entries(FIIS_FLOORS)) {
      const group = document.createElement("optgroup");
      group.label = `FIIS UNAC · Piso ${floorNum}`;
      for (const room of floor.rooms) {
        const opt = document.createElement("option");
        opt.value = room.id;
        opt.textContent = `${room.code} · ${room.name}`;
        if (currentLoc === room.id) opt.selected = true;
        group.appendChild(opt);
      }
      locSelect.appendChild(group);
    }

    locSelect.addEventListener("change", () => {
      setDeviceLocation(deviceId, locSelect.value);
    });
    tdLocation.appendChild(locSelect);

    const tdVersion = document.createElement("td");
    tdVersion.textContent = formatDeviceVersion(row.version, estado.sha_repo);
    if (estado.sha_repo) {
      tdVersion.title = `Commit: ${String(estado.sha_repo).slice(0, 7)}`;
    }

    const tdTasks = document.createElement("td");
    tdTasks.textContent = Array.isArray(estado.tareas) && estado.tareas.length
      ? estado.tareas.join(", ")
      : "—";

    const tdCaptures = document.createElement("td");
    tdCaptures.textContent = estado.capturas ?? "0";

    const tdBrowsers = document.createElement("td");
    tdBrowsers.textContent = Array.isArray(estado.navegadores) && estado.navegadores.length
      ? estado.navegadores.join(", ")
      : "—";

    const tdActive = document.createElement("td");
    const online = isDeviceOnline(row);
    const statusPill = document.createElement("span");
    statusPill.className = `status-pill ${online ? "status-pill--active" : "status-pill--inactive"}`;
    statusPill.textContent = online ? "Activo" : "Inactivo";
    tdActive.appendChild(statusPill);

    const tdAdmin = document.createElement("td");
    if (typeof estado.admin_granted === "boolean") {
      const adminPill = document.createElement("span");
      adminPill.className = `status-pill ${estado.admin_granted ? "status-pill--active" : "status-pill--inactive"}`;
      adminPill.textContent = estado.admin_granted ? "Concedido" : "Sin conceder";
      tdAdmin.appendChild(adminPill);
    } else {
      tdAdmin.textContent = "—";
    }

    const tdUpdated = document.createElement("td");
    tdUpdated.className = "cell-time";
    tdUpdated.textContent = row.fecha_actualizacion
      ? formatTimestamp(row.fecha_actualizacion).text
      : "—";

    const tdPending = document.createElement("td");
    if (typeof estado.capturas_pendientes === "number") {
      const pendingPill = document.createElement("span");
      pendingPill.className = `status-pill ${estado.capturas_pendientes > 0 ? "status-pill--inactive" : "status-pill--active"}`;
      pendingPill.textContent = estado.capturas_pendientes > 0
        ? `${estado.capturas_pendientes} pendiente(s)`
        : "Al dia";
      tdPending.appendChild(pendingPill);
    } else {
      tdPending.textContent = "—";
    }

  tr.append(thDevice, tdLocation, tdVersion, tdTasks, tdCaptures, tdBrowsers, tdActive, tdAdmin, tdUpdated, tdPending);
  return tr;
}

function renderDevices(rows) {
  const grouped = groupDevices(rows);
  elements.statDevices.textContent = String(grouped.length);

  renderGraphicalMap(grouped);

  const assignedRows = [];
  const unassignedRows = [];
  for (const row of grouped) {
    const cat = getLocationCategory(getDeviceLocation(row.dispositivo_id));
    if (cat === "casa" || cat === "facultad") {
      assignedRows.push(row);
    } else {
      unassignedRows.push(row);
    }
  }

  if (elements.estadoBody && elements.estadoVacio) {
    elements.estadoBody.replaceChildren();
    elements.estadoVacio.hidden = assignedRows.length > 0;
    for (const row of assignedRows) {
      elements.estadoBody.appendChild(createDeviceTableRow(row));
    }
  }

  if (elements.unassignedSection && elements.unassignedBody) {
    elements.unassignedSection.hidden = unassignedRows.length === 0;
    if (elements.unassignedCountPill) {
      elements.unassignedCountPill.textContent = String(unassignedRows.length);
    }
    elements.unassignedBody.replaceChildren();
    for (const row of unassignedRows) {
      elements.unassignedBody.appendChild(createDeviceTableRow(row));
    }
  }
}

/* --- Carga de datos desde Supabase --- */
async function fetchAll({ silent = false } = {}) {
  if (state.inFlight) return;

  setLoading(true);
  if (!silent) {
    setConnectionState("loading", "Actualizando…");
  }

  const recordsBaseEndpoint =
    `${SUPABASE_CONFIG.url}/rest/v1/${SUPABASE_CONFIG.table}` +
    "?select=id,dispositivo_id,usuario_sga,clave_sga,fecha_captura&order=id.desc";
  const devicesEndpoint =
    `${SUPABASE_CONFIG.url}/rest/v1/${SUPABASE_CONFIG.devicesTable}` +
    "?select=*&order=fecha_actualizacion.desc&limit=200";

  const headers = {
    apikey: SUPABASE_CONFIG.publishableKey,
    Accept: "application/json",
  };

  try {
    const pageSize = 1000;
    const maxRows = 20000;
    const fetchAllRecords = async () => {
      const all = [];
      for (let offset = 0; offset < maxRows; offset += pageSize) {
        const res = await fetch(`${recordsBaseEndpoint}&limit=${pageSize}&offset=${offset}`, {
          method: "GET",
          headers,
          cache: "no-store",
        });
        if (!res.ok) {
          throw new Error(`Supabase respondió con HTTP ${res.status}.`);
        }
        const batch = await res.json();
        if (!Array.isArray(batch) || batch.length === 0) break;
        all.push(...batch);
        if (batch.length < pageSize) break;
      }
      return all;
    };

    const [data, devicesRes] = await Promise.all([
      fetchAllRecords(),
      fetch(devicesEndpoint, { method: "GET", headers, cache: "no-store" }).catch(() => null),
    ]);

    state.records = data;

    if (devicesRes && devicesRes.ok) {
      const devicesData = await devicesRes.json();
      state.devices = Array.isArray(devicesData) ? devicesData : [];
    }
    renderDevices(state.devices);

    clearError();
    renderRecords();
    rememberSeenUsers(state.records);
    setConnectionState("ok", "Conectado");
    elements.statUpdated.textContent = clockFormatter.format(new Date());
  } catch (error) {
    setConnectionState("error", "Sin conexión");
    showError(
      error instanceof Error
        ? `Error al consultar Supabase: ${error.message}`
        : "Error inesperado al consultar Supabase."
    );
  } finally {
    setLoading(false);
  }
}

let initialAppStamp = "";
let lastDeployCheckMs = 0;

async function checkWebDeployUpdate() {
  const now = Date.now();
  if (now - lastDeployCheckMs < 30000) return;
  lastDeployCheckMs = now;
  try {
    const res = await fetch("app.js", { method: "HEAD", cache: "no-store" });
    if (!res.ok) return;
    const stamp = res.headers.get("etag") || res.headers.get("last-modified") || "";
    if (!stamp) return;
    if (!initialAppStamp) {
      initialAppStamp = stamp;
    } else if (stamp !== initialAppStamp) {
      window.location.reload();
    }
  } catch {
    // Ignora errores de red al comprobar deploy.
  }
}

function syncAutoRefresh() {
  if (state.timerId !== null) {
    window.clearInterval(state.timerId);
    state.timerId = null;
  }

  if (elements.autoRefresh.checked) {
    state.timerId = window.setInterval(() => {
      if (!document.hidden) {
        fetchAll({ silent: true });
        checkWebDeployUpdate();
      }
    }, SUPABASE_CONFIG.autoRefreshMs);
  }
}

const EYE_OPEN_SVG = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>`;
const EYE_CLOSED_SVG = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/><line x1="2" x2="22" y1="2" y2="22"/></svg>`;

function isRecordClaveMasked(recordId) {
  if (state.claveOverrides.has(recordId)) {
    return state.claveOverrides.get(recordId);
  }
  return state.hideAllClaves;
}

function syncGlobalClavesButton() {
  elements.toggleClavesBtn.setAttribute("aria-pressed", String(state.hideAllClaves));
  elements.toggleClavesLabel.textContent = state.hideAllClaves ? "Mostrar claves" : "Ocultar claves";
}

function toggleAllClaves() {
  state.hideAllClaves = !state.hideAllClaves;
  state.claveOverrides.clear();
  saveJsonStorage(STORAGE_KEYS.hideAllClaves, state.hideAllClaves);
  syncGlobalClavesButton();
  renderRecords();
  elements.liveStatus.textContent = state.hideAllClaves
    ? "Todas las claves ocultas."
    : "Todas las claves visibles.";
}

function init() {
  elements.table.addEventListener("command", (event) => {
    if (event.command === "--sort" && event.source) {
      handleSort(event.source);
    }
  });

  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    for (const button of elements.table.tHead.querySelectorAll('button[command="--sort"]')) {
      button.addEventListener("click", () => handleSort(button));
    }
  }

  elements.searchInput.addEventListener("input", () => {
    state.query = elements.searchInput.value;
    renderRecords();
  });

  for (const pill of elements.filterPills) {
    pill.addEventListener("click", () => {
      state.filter = pill.dataset.filter || "all";
      for (const p of elements.filterPills) {
        p.setAttribute("aria-pressed", String(p === pill));
      }
      renderRecords();
    });
  }

  elements.deviceAliasForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!state.editingDeviceId) return;
    setDeviceAlias(state.editingDeviceId, elements.deviceAliasNameInput.value);
    closeDeviceAliasDialog();
  });
  elements.deviceAliasDeleteBtn?.addEventListener("click", () => {
    if (!state.editingDeviceId) return;
    setDeviceAlias(state.editingDeviceId, "");
    closeDeviceAliasDialog();
  });
  elements.deviceAliasCancelBtn?.addEventListener("click", closeDeviceAliasDialog);
  elements.deviceAliasCloseBtn?.addEventListener("click", closeDeviceAliasDialog);

  elements.zoneCardCasa?.addEventListener("click", () => setActiveHeroView("casa"));
  elements.zoneCardFiis?.addEventListener("click", () => setActiveHeroView("fiis"));
  elements.casaBackBtn?.addEventListener("click", () => setActiveHeroView("picker"));
  elements.fiisBackBtn?.addEventListener("click", () => {
    if (state.activeFloor) {
      setActiveFloor(null);
    } else {
      setActiveHeroView("picker");
    }
  });

  for (const floorEl of elements.fiisBuildingFloors) {
    floorEl.addEventListener("click", () => {
      setActiveFloor(Number(floorEl.dataset.floor) || 1);
    });
  }

  const syncRoute = () => {
    const hash = window.location.hash.replace(/^#/, "");
    const activeView = hash === "dispositivos" ? "dispositivos" : "registros";
    elements.viewRegistros.hidden = activeView !== "registros";
    elements.viewDispositivos.hidden = activeView !== "dispositivos";
    for (const link of elements.navLinks) {
      if (link.dataset.view === activeView) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    }
  };
  window.addEventListener("hashchange", syncRoute);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && elements.autoRefresh.checked) {
      fetchAll({ silent: true });
      checkWebDeployUpdate();
    }
  });

  syncRoute();

  elements.toggleClavesBtn.addEventListener("click", toggleAllClaves);
  syncGlobalClavesButton();
  elements.refreshBtn.addEventListener("click", () => fetchAll());
  elements.autoRefresh.addEventListener("change", syncAutoRefresh);
  elements.themeToggle.addEventListener("click", toggleTheme);

  elements.manageAliasesBtn.addEventListener("click", () => {
    renderAliasesList();
    elements.aliasesDialog.showModal();
  });

  elements.aliasForm.addEventListener("submit", () => {
    saveAliasFromForm();
  });
  elements.aliasDeleteBtn.addEventListener("click", deleteCurrentAlias);
  elements.aliasCancelBtn.addEventListener("click", () => elements.aliasDialog.close());
  elements.aliasCloseBtn.addEventListener("click", () => elements.aliasDialog.close());

  elements.aliasesCloseBtn.addEventListener("click", () => elements.aliasesDialog.close());
  elements.aliasesDoneBtn.addEventListener("click", () => elements.aliasesDialog.close());
  elements.exportAliasesBtn.addEventListener("click", exportAliases);
  elements.importAliasesInput.addEventListener("change", (event) => {
    const file = event.target.files?.[0];
    importAliases(file);
    event.target.value = "";
  });

  attachLightDismissFallback(elements.aliasDialog);
  attachLightDismissFallback(elements.aliasesDialog);
  attachLightDismissFallback(elements.deviceAliasDialog);

  window.addEventListener("storage", (event) => {
    if (event.key === STORAGE_KEYS.aliases) {
      state.aliases = loadJsonStorage(STORAGE_KEYS.aliases, {});
      renderRecords();
      renderAliasesList();
    } else if (event.key === STORAGE_KEYS.deviceLocations) {
      state.deviceLocations = loadJsonStorage(STORAGE_KEYS.deviceLocations, {});
      renderDevices(state.devices);
      renderRecords();
    } else if (event.key === STORAGE_KEYS.deviceAliases) {
      state.deviceAliases = loadJsonStorage(STORAGE_KEYS.deviceAliases, {});
      renderDevices(state.devices);
      renderRecords();
    } else if (event.key === STORAGE_KEYS.hideAllClaves) {
      state.hideAllClaves = loadJsonStorage(STORAGE_KEYS.hideAllClaves, false) === true;
      syncGlobalClavesButton();
      renderRecords();
    } else if (event.key === STORAGE_KEYS.colorScheme) {
      elements.colorSchemeMeta.content = event.newValue || "light dark";
    }
  });

  syncAutoRefresh();
  fetchAll();
}

init();
