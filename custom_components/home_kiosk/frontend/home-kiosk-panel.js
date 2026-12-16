/* Home Kiosk Home Assistant admin panel. Plain ES module, no external dependencies or URLs. */

const API_VERSION = 1;

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

const DIET_LABELS = [
  ["not_set", "Not set"],
  ["vegetarian", "Vegetarian"],
  ["jain", "Jain"],
  ["eggetarian", "Eggetarian"],
  ["non_vegetarian", "Non-vegetarian"],
  ["vegan", "Vegan"],
];

const PHOTO_INTERVALS = [
  ["M5", "5 min"],
  ["M10", "10 min"],
  ["M30", "30 min"],
  ["H1", "1 hour"],
  ["H3", "3 hours"],
  ["DAILY", "Daily"],
];

const BACKGROUND_STYLES = [
  ["ATMOSPHERIC", "Atmospheric"],
  ["AURORA", "Ambient aurora"],
  ["MINIMAL", "Minimal gradient"],
];

const WEATHER_ENTITY_MAX = 80;

const PAIR_POLL_MS = 3000;
const PAIR_DEFAULT_NAME = "Living room TV";

const PAIR_ERRORS = {
  invalid_code: "That code is not waiting. Check the TV.",
  too_many_tvs: "This TV user already has 3 displays.",
  tv_user_inactive: "The Home Kiosk TV user is turned off in Home Assistant.",
  tv_user_not_read_only: "The Home Kiosk TV user must not be an admin or a writer.",
};

const MIC_CORNERS = [
  ["LEFT", "Bottom left"],
  ["RIGHT", "Bottom right"],
];

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function uuid4() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID().toLowerCase();
  }
  const bytes = new Uint8Array(16);
  globalThis.crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0"));
  return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex.slice(6, 8).join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10).join("")}`;
}

class HomeKioskPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._snapshot = null;
    this._users = [];
    this._writerIds = new Set();
    this._tvUserId = null;
    this._rejections = {};
    this._editingDateId = null;
    this._statusText = "";
    this._statusError = false;
    this._unsub = null;
    this._loading = false;
    this._mounted = false;
    this._pairCard = null;
    this._pairTimer = null;
    this._pairBusy = false;
    this._onVisibility = () => this._syncPairPolling();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first && this.isConnected) {
      this._bootstrap();
    }
  }

  connectedCallback() {
    if (!this._mounted) {
      this._mounted = true;
      this._buildShell();
    }
    if (this._hass && !this._snapshot && !this._loading) {
      this._bootstrap();
    }
    document.addEventListener("visibilitychange", this._onVisibility);
    this._syncPairPolling();
  }

  disconnectedCallback() {
    document.removeEventListener("visibilitychange", this._onVisibility);
    this._stopPairPolling();
    if (this._unsub) {
      this._unsub();
      this._unsub = null;
    }
  }

  _buildShell() {
    const style = document.createElement("style");
    style.textContent = `
      :host {
        display: block;
        min-height: 100vh;
        box-sizing: border-box;
        background: var(--primary-background-color, #111317);
        color: var(--primary-text-color, #eef1f5);
        font-family: var(--paper-font-body1_-_font-family, system-ui, sans-serif);
        padding: 20px;
      }
      .wrap {
        max-width: 1120px;
        margin: 0 auto;
        display: grid;
        gap: 16px;
      }
      .header {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
      }
      h1 {
        margin: 0;
        font-size: 1.6rem;
        font-weight: 600;
      }
      h2 {
        margin: 0 0 12px;
        font-size: 1.15rem;
        font-weight: 600;
      }
      .banner {
        padding: 10px 14px;
        border-radius: 8px;
        border: 1px solid var(--divider-color, #2f3542);
        background: var(--secondary-background-color, #1a1f28);
        font-size: 0.95rem;
      }
      .banner.error {
        border-color: var(--error-color, #db4437);
        color: var(--error-color, #ff8a80);
      }
      .banner[hidden] { display: none; }
      .grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
        gap: 16px;
        align-items: start;
      }
      ha-card, .card {
        display: block;
        background: var(--card-background-color, #1b2029);
        border: 1px solid var(--divider-color, #2d3442);
        border-radius: var(--ha-card-border-radius, 12px);
        padding: 16px;
      }
      .card.wide {
        grid-column: 1 / -1;
      }
      .muted {
        color: var(--secondary-text-color, #9aa4b2);
        font-size: 0.92rem;
      }
      .row {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        align-items: center;
      }
      .list {
        display: grid;
        gap: 8px;
        margin-top: 10px;
      }
      .item {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 10px 12px;
        border: 1px solid var(--divider-color, #2d3442);
        border-radius: 8px;
        background: var(--primary-background-color, rgba(255, 255, 255, 0.02));
      }
      .item-main {
        flex: 1 1 200px;
        min-width: 0;
      }
      .item-title {
        font-weight: 600;
        word-break: break-word;
      }
      .item-sub {
        font-size: 0.88rem;
        color: var(--secondary-text-color, #9aa4b2);
      }
      input, select {
        font: inherit;
        color: inherit;
        background: var(--primary-background-color, #111419);
        border: 1px solid var(--divider-color, #384152);
        border-radius: 6px;
        padding: 7px 10px;
        min-height: 36px;
        box-sizing: border-box;
      }
      button {
        font: inherit;
        font-weight: 600;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 7px 13px;
        min-height: 36px;
        cursor: pointer;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #ffffff);
      }
      button.secondary {
        background: transparent;
        color: var(--primary-text-color, #eef1f5);
        border-color: var(--divider-color, #384152);
      }
      button.danger {
        background: var(--error-color, #c93b37);
        color: #ffffff;
      }
      label.check {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        min-height: 36px;
        cursor: pointer;
      }
      label.field {
        display: grid;
        gap: 4px;
        font-size: 0.9rem;
      }
      .form-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
        gap: 8px;
        margin-bottom: 10px;
      }
      .device-card {
        display: grid;
        gap: 10px;
        padding: 12px;
        border: 1px solid var(--divider-color, #2d3442);
        border-radius: 10px;
      }
      .badge {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        border: 1px solid var(--divider-color, #384152);
        color: var(--secondary-text-color, #9aa4b2);
      }
    `;
    const root = el("div", "wrap");
    const header = el("div", "header");
    header.appendChild(el("h1", null, "Home Kiosk"));
    const refreshBtn = el("button", "secondary", "Refresh");
    refreshBtn.type = "button";
    refreshBtn.addEventListener("click", () => this._bootstrap());
    header.appendChild(refreshBtn);
    root.appendChild(header);

    this._banner = el("div", "banner");
    this._banner.setAttribute("role", "status");
    this._banner.hidden = true;
    root.appendChild(this._banner);

    this._grid = el("div", "grid");
    root.appendChild(this._grid);

    this.shadowRoot.replaceChildren(style, root);
  }

  _setStatus(text, isError = false) {
    this._statusText = text;
    this._statusError = isError;
    if (!this._banner) return;
    if (!text) {
      this._banner.hidden = true;
      this._banner.textContent = "";
      this._banner.className = "banner";
    } else {
      this._banner.hidden = false;
      this._banner.textContent = text;
      this._banner.className = isError ? "banner error" : "banner";
    }
  }

  async _send(msg) {
    return this._hass.connection.sendMessagePromise(msg);
  }

  async _bootstrap() {
    if (!this._hass || this._loading) return;
    this._loading = true;
    try {
      await this._loadAll();
      await this._subscribe();
    } catch (err) {
      this._setStatus(err && err.message ? err.message : "Could not load Home Kiosk.", true);
    } finally {
      this._loading = false;
    }
  }

  async _loadAll() {
    const [snap, status, writers, users] = await Promise.all([
      this._send({ type: "home_kiosk/snapshot", api_version: API_VERSION }),
      this._send({ type: "home_kiosk/sync_status" }),
      this._send({ type: "home_kiosk/writers" }).catch(() => ({ user_ids: [] })),
      this._send({ type: "config/auth/list" }).catch(() => []),
    ]);
    this._snapshot = snap;
    this._rejections = (status && status.rejections) || {};
    this._writerIds = new Set((writers && writers.user_ids) || []);
    this._tvUserId = (writers && typeof writers.tv_user_id === "string") ? writers.tv_user_id : null;
    this._users = Array.isArray(users) ? users : [];
    this._render();
  }

  async _subscribe() {
    if (this._unsub) {
      this._unsub();
      this._unsub = null;
    }
    if (!this._snapshot) return;
    this._unsub = await this._hass.connection.subscribeMessage(
      (event) => {
        if (event && event.ended) {
          this._setStatus("Home Kiosk reloaded; click Refresh.", false);
          return;
        }
        if (event && event.resync) {
          this._loadAll().catch(() => {});
          return;
        }
        if (event && Array.isArray(event.changes)) {
          this._applyChanges(event.revision, event.changes);
        }
      },
      {
        type: "home_kiosk/subscribe",
        api_version: API_VERSION,
        after_revision: this._snapshot.revision,
        epoch: this._snapshot.epoch,
      },
    );
  }

  _applyChanges(revision, changes) {
    if (!this._snapshot) return;
    if (revision <= this._snapshot.revision) return;
    this._snapshot.revision = revision;
    for (const c of changes) {
      if (c.type === "family_date" && c.item) {
        const idx = this._snapshot.family_dates.findIndex((d) => d.id === c.item.id);
        if (idx >= 0) this._snapshot.family_dates[idx] = c.item;
        else this._snapshot.family_dates.push(c.item);
      } else if (c.type === "toggle") {
        if (c.scope === "art_all") {
          this._snapshot.toggles.art_all = { on: c.on, updated_at: c.updated_at };
        } else {
          if (!this._snapshot.toggles[c.scope]) this._snapshot.toggles[c.scope] = {};
          this._snapshot.toggles[c.scope][c.id] = { on: c.on, updated_at: c.updated_at };
        }
      } else if (c.type === "diet") {
        this._snapshot.diet = { value: c.value, updated_at: c.updated_at };
      } else if (c.type === "catalogue") {
        this._snapshot.catalogue = c.items || [];
      } else if (c.type === "device" && c.device) {
        const idx = this._snapshot.devices.findIndex((d) => d.device_id === c.device.device_id);
        if (idx >= 0) this._snapshot.devices[idx] = c.device;
        else this._snapshot.devices.push(c.device);
      } else if (c.type === "device_removed") {
        this._snapshot.devices = this._snapshot.devices.filter((d) => d.device_id !== c.device_id);
      }
    }
    this._render();
  }

  async _applyEdits(edits, okMessage) {
    try {
      const res = await this._send({
        type: "home_kiosk/apply",
        api_version: API_VERSION,
        edits,
      });
      if (res && res.rejected && res.rejected.length > 0) {
        this._setStatus(`Refused: ${res.rejected[0].reason}`, true);
        await this._loadAll();
        return false;
      }
      if (okMessage) this._setStatus(okMessage, false);
      return true;
    } catch (err) {
      this._setStatus(err && err.message ? err.message : "Update failed.", true);
      return false;
    }
  }

  _card(title, wide = false) {
    const card = el("ha-card", wide ? "card wide" : "card");
    card.appendChild(el("h2", null, title));
    return card;
  }

  _render() {
    if (!this._snapshot || !this._grid) return;
    const cards = [
      this._renderDatesCard(),
      this._renderFestivalsCard(),
      this._renderDietCard(),
      this._renderDevicesCard(),
      this._renderWritersCard(),
      this._renderSyncCard(),
      this._getPairCard(),
    ];
    this._grid.replaceChildren(...cards);
    this._syncPairPolling();
  }

  _pairErrorText(err) {
    const code = err && err.code;
    if (code && PAIR_ERRORS[code]) return PAIR_ERRORS[code];
    return err && err.message ? err.message : "Pairing failed.";
  }

  _syncPairPolling() {
    const visible = !document.hidden;
    if (this.isConnected && this._hass && this._pairCard && visible) {
      if (!this._pairTimer) {
        this._pairTimer = setInterval(() => this._refreshPending(), PAIR_POLL_MS);
        this._refreshPending();
      }
    } else {
      this._stopPairPolling();
    }
  }

  _stopPairPolling() {
    if (this._pairTimer) {
      clearInterval(this._pairTimer);
      this._pairTimer = null;
    }
  }

  async _refreshPending() {
    if (!this._hass || !this._pairList || this._pairBusy) return;
    this._pairBusy = true;
    try {
      const res = await this._send({ type: "home_kiosk/pair_pending" });
      const pending = (res && res.pending) || [];
      this._pairCount.textContent =
        pending.length === 0
          ? "No displays are waiting."
          : `${pending.length} display${pending.length === 1 ? " is" : "s are"} waiting.`;
      const rows = pending.map((p) => {
        const row = el("div", "item");
        row.appendChild(el("span", "item-title", String(p.remote)));
        row.appendChild(el("span", "item-sub", `${Number(p.age_s)} s ago`));
        return row;
      });
      this._pairList.replaceChildren(...rows);
    } catch (err) {
      this._pairCount.textContent = this._pairErrorText(err);
    } finally {
      this._pairBusy = false;
    }
  }

  _getPairCard() {
    if (this._pairCard) return this._pairCard;
    const card = this._card("Pair a display");
    card.appendChild(
      el("p", "muted", "Open Home Kiosk on the TV, then type the 6-digit code it shows. The TV must be on this network."),
    );
    this._pairCount = el("p", "muted", "Checking for waiting displays...");
    this._pairList = el("div", "list");
    card.append(this._pairCount, this._pairList);

    const form = el("div", "form-grid");
    form.style.marginTop = "12px";
    const codeLbl = el("label", "field", "Code");
    const code = el("input");
    code.type = "text";
    code.setAttribute("inputmode", "numeric");
    code.setAttribute("pattern", "[0-9]{6}");
    code.maxLength = 6;
    code.autocomplete = "off";
    codeLbl.appendChild(code);
    const nameLbl = el("label", "field", "Name");
    const name = el("input");
    name.type = "text";
    name.maxLength = 40;
    name.value = PAIR_DEFAULT_NAME;
    nameLbl.appendChild(name);
    form.append(codeLbl, nameLbl);
    card.appendChild(form);

    const actions = el("div", "row");
    const pairBtn = el("button", null, "Pair");
    pairBtn.type = "button";
    pairBtn.addEventListener("click", async () => {
      const value = code.value.trim();
      const label = name.value.trim();
      if (!/^[0-9]{6}$/.test(value)) {
        this._setStatus("Enter the 6-digit code shown on the TV.", true);
        return;
      }
      if (label.length < 1 || label.length > 40) {
        this._setStatus("Give the display a name of 1 to 40 characters.", true);
        return;
      }
      code.value = "";
      try {
        const res = await this._send({ type: "home_kiosk/pair_approve", code: value, name: label });
        this._setStatus(`Paired ${(res && res.name) || label}.`, false);
        name.value = PAIR_DEFAULT_NAME;
        this._refreshPending();
      } catch (err) {
        this._setStatus(this._pairErrorText(err), true);
      }
    });
    const cancelBtn = el("button", "secondary", "Cancel all");
    cancelBtn.type = "button";
    cancelBtn.addEventListener("click", async () => {
      try {
        await this._send({ type: "home_kiosk/pair_cancel_all" });
        this._setStatus("All waiting displays cancelled.", false);
        this._refreshPending();
      } catch (err) {
        this._setStatus(this._pairErrorText(err), true);
      }
    });
    actions.append(pairBtn, cancelBtn);
    card.appendChild(actions);
    this._pairCard = card;
    return card;
  }

  _renderDatesCard() {
    const card = this._card("Family dates", true);
    const live = (this._snapshot.family_dates || [])
      .filter((d) => !d.deleted)
      .slice()
      .sort((a, b) => a.month - b.month || a.day - b.day || a.name.localeCompare(b.name));

    const addForm = document.createElement("form");
    const fields = el("div", "form-grid");
    const nameIn = el("input");
    nameIn.placeholder = "Name";
    nameIn.maxLength = 60;
    nameIn.required = true;
    const kindSel = el("select");
    for (const [k, label] of [["birthday", "Birthday"], ["anniversary", "Anniversary"], ["other", "Other"]]) {
      const opt = el("option", null, label);
      opt.value = k;
      kindSel.appendChild(opt);
    }
    const monthSel = el("select");
    MONTHS.forEach((m, i) => {
      const opt = el("option", null, m);
      opt.value = String(i + 1);
      monthSel.appendChild(opt);
    });
    const dayIn = el("input");
    dayIn.type = "number";
    dayIn.min = "1";
    dayIn.max = "31";
    dayIn.placeholder = "Day";
    dayIn.required = true;
    const yearIn = el("input");
    yearIn.type = "number";
    yearIn.min = "1900";
    yearIn.max = "2100";
    yearIn.placeholder = "Year (opt)";
    const addBtn = el("button", null, "Add date");
    addBtn.type = "submit";
    fields.append(nameIn, kindSel, monthSel, dayIn, yearIn, addBtn);
    addForm.appendChild(fields);
    addForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const dateObj = {
        id: uuid4(),
        name: nameIn.value.trim(),
        kind: kindSel.value,
        month: Number(monthSel.value),
        day: Number(dayIn.value),
        year: yearIn.value.trim() ? Number(yearIn.value) : null,
      };
      if (await this._applyEdits([{ op: "upsert_date", date: dateObj }], "Date added.")) {
        addForm.reset();
      }
    });
    card.appendChild(addForm);

    const list = el("div", "list");
    if (live.length === 0) {
      list.appendChild(el("p", "muted", "No family dates yet."));
    }
    for (const d of live) {
      const row = el("div", "item");
      if (this._editingDateId === d.id) {
        const editRow = el("div", "form-grid");
        editRow.style.width = "100%";
        const en = el("input");
        en.value = d.name;
        en.maxLength = 60;
        const ek = el("select");
        for (const [k, label] of [["birthday", "Birthday"], ["anniversary", "Anniversary"], ["other", "Other"]]) {
          const opt = el("option", null, label);
          opt.value = k;
          ek.appendChild(opt);
        }
        ek.value = d.kind;
        const em = el("select");
        MONTHS.forEach((m, i) => {
          const opt = el("option", null, m);
          opt.value = String(i + 1);
          em.appendChild(opt);
        });
        em.value = String(d.month);
        const ed = el("input");
        ed.type = "number";
        ed.min = "1";
        ed.max = "31";
        ed.value = String(d.day);
        const ey = el("input");
        ey.type = "number";
        ey.min = "1900";
        ey.max = "2100";
        ey.placeholder = "Year (opt)";
        ey.value = d.year ? String(d.year) : "";
        const saveBtn = el("button", null, "Save");
        saveBtn.type = "button";
        saveBtn.addEventListener("click", async () => {
          const ok = await this._applyEdits([
            {
              op: "upsert_date",
              date: {
                id: d.id,
                name: en.value.trim(),
                kind: ek.value,
                month: Number(em.value),
                day: Number(ed.value),
                year: ey.value.trim() ? Number(ey.value) : null,
              },
            },
          ], "Date updated.");
          if (ok) {
            this._editingDateId = null;
            this._render();
          }
        });
        const cancelBtn = el("button", "secondary", "Cancel");
        cancelBtn.type = "button";
        cancelBtn.addEventListener("click", () => {
          this._editingDateId = null;
          this._render();
        });
        editRow.append(en, ek, em, ed, ey, saveBtn, cancelBtn);
        row.appendChild(editRow);
      } else {
        const main = el("div", "item-main");
        main.appendChild(el("div", "item-title", d.name));
        const yearPart = d.year ? ` ${d.year}` : "";
        const sub = `${d.day} ${MONTHS[d.month - 1] || d.month}${yearPart} · ${d.kind}`;
        main.appendChild(el("div", "item-sub", sub));
        const actions = el("div", "row");
        const editBtn = el("button", "secondary", "Edit");
        editBtn.type = "button";
        editBtn.addEventListener("click", () => {
          this._editingDateId = d.id;
          this._render();
        });
        const delBtn = el("button", "danger", "Delete");
        delBtn.type = "button";
        delBtn.addEventListener("click", async () => {
          if (!globalThis.confirm(`Delete "${d.name}"?`)) return;
          await this._applyEdits([{ op: "delete_date", id: d.id }], "Date deleted.");
        });
        actions.append(editBtn, delBtn);
        row.append(main, actions);
      }
      list.appendChild(row);
    }
    card.appendChild(list);
    return card;
  }

  _toggleValue(scope, id, fallback) {
    const toggles = this._snapshot.toggles || {};
    if (scope === "art_all") {
      return toggles.art_all ? Boolean(toggles.art_all.on) : fallback;
    }
    const bucket = toggles[scope] || {};
    return id in bucket ? Boolean(bucket[id].on) : fallback;
  }

  _renderFestivalsCard() {
    const card = this._card("Festivals and holidays");
    const globalLabel = el("label", "check");
    const globalCheck = el("input");
    globalCheck.type = "checkbox";
    globalCheck.checked = this._toggleValue("art_all", null, true);
    globalCheck.addEventListener("change", () => {
      this._applyEdits([{ op: "set_toggle", scope: "art_all", on: globalCheck.checked }]);
    });
    globalLabel.append(globalCheck, el("span", null, "Festival art on Home"));
    card.appendChild(globalLabel);

    const catalogue = this._snapshot.catalogue || [];
    const list = el("div", "list");
    if (catalogue.length === 0) {
      list.appendChild(el("p", "muted", "No festivals published yet. They appear after a kiosk connects."));
    }
    for (const item of catalogue) {
      const row = el("div", "item");
      const info = el("div", "item-main");
      info.appendChild(el("div", "item-title", item.label_en));
      info.appendChild(el("div", "item-sub", item.kind));

      const controls = el("div", "row");
      const showLbl = el("label", "check");
      const showCb = el("input");
      showCb.type = "checkbox";
      showCb.checked = this._toggleValue(item.kind, item.id, Boolean(item.default_on));
      showCb.addEventListener("change", () => {
        this._applyEdits([{ op: "set_toggle", scope: item.kind, id: item.id, on: showCb.checked }]);
      });
      showLbl.append(showCb, el("span", null, "Show on Home"));

      const artLbl = el("label", "check");
      const artCb = el("input");
      artCb.type = "checkbox";
      artCb.checked = this._toggleValue("art", item.id, true);
      artCb.addEventListener("change", () => {
        this._applyEdits([{ op: "set_toggle", scope: "art", id: item.id, on: artCb.checked }]);
      });
      artLbl.append(artCb, el("span", null, "Art"));

      controls.append(showLbl, artLbl);
      row.append(info, controls);
      list.appendChild(row);
    }
    card.appendChild(list);
    return card;
  }

  _renderDietCard() {
    const card = this._card("Diet");
    const field = el("label", "field");
    field.appendChild(el("span", null, "Household diet preference"));
    const select = el("select");
    for (const [val, label] of DIET_LABELS) {
      const opt = el("option", null, label);
      opt.value = val;
      select.appendChild(opt);
    }
    select.value = (this._snapshot.diet && this._snapshot.diet.value) || "not_set";
    select.addEventListener("change", () => {
      this._applyEdits([{ op: "set_diet", value: select.value }], "Diet updated.");
    });
    field.appendChild(select);
    card.appendChild(field);
    return card;
  }

  _renderDevicesCard() {
    const card = this._card("Devices", true);
    const devices = this._snapshot.devices || [];
    const list = el("div", "list");
    if (devices.length === 0) {
      list.appendChild(el("p", "muted", "No displays registered yet."));
    }
    for (const d of devices) {
      const box = el("div", "device-card");
      const top = el("div", "row");
      const nameIn = el("input");
      nameIn.value = d.name;
      nameIn.maxLength = 40;
      const renameBtn = el("button", "secondary", "Rename");
      renameBtn.type = "button";
      renameBtn.addEventListener("click", async () => {
        try {
          await this._send({
            type: "home_kiosk/rename_device",
            device_id: d.device_id,
            name: nameIn.value.trim(),
          });
          this._setStatus("Device renamed.", false);
        } catch (err) {
          this._setStatus(err && err.message ? err.message : "Rename failed.", true);
        }
      });
      const kindBadge = el("span", "badge", d.kind === "kiosk" ? "Kiosk" : "TV");
      const verBadge = el("span", "badge", d.app_version ? `v${d.app_version}` : "no version");
      const seenText = d.last_seen ? `Last seen: ${new Date(d.last_seen).toLocaleString()}` : "Never seen";
      const removeBtn = el("button", "danger", "Remove");
      removeBtn.type = "button";
      removeBtn.addEventListener("click", async () => {
        if (!globalThis.confirm(`Remove "${d.name}"?`)) return;
        try {
          await this._send({ type: "home_kiosk/remove_device", device_id: d.device_id });
          this._setStatus("Device removed.", false);
        } catch (err) {
          this._setStatus(err && err.message ? err.message : "Remove failed.", true);
        }
      });
      top.append(nameIn, renameBtn, kindBadge, verBadge, removeBtn);
      box.append(top, el("div", "item-sub", seenText));

      const settings = d.settings || {};
      const controls = el("div", "form-grid");
      if (d.kind === "kiosk") {
        const intField = el("label", "field");
        intField.appendChild(el("span", null, "Photo interval"));
        const intSel = el("select");
        for (const [val, label] of PHOTO_INTERVALS) {
          const opt = el("option", null, label);
          opt.value = val;
          intSel.appendChild(opt);
        }
        intSel.value = settings.photo_interval || "DAILY";
        intSel.addEventListener("change", () => {
          this._saveDeviceSetting(d.device_id, { photo_interval: intSel.value });
        });
        intField.appendChild(intSel);
        controls.appendChild(intField);

        const startField = el("label", "field");
        startField.appendChild(el("span", null, "Night starts"));
        const startIn = el("input");
        startIn.type = "time";
        startIn.value = settings.night_start || "23:00";
        startIn.addEventListener("change", () => {
          this._saveDeviceSetting(d.device_id, { night_start: startIn.value });
        });
        startField.appendChild(startIn);

        const endField = el("label", "field");
        endField.appendChild(el("span", null, "Night ends"));
        const endIn = el("input");
        endIn.type = "time";
        endIn.value = settings.night_end || "06:00";
        endIn.addEventListener("change", () => {
          this._saveDeviceSetting(d.device_id, { night_end: endIn.value });
        });
        endField.appendChild(endIn);

        const cornerField = el("label", "field");
        cornerField.appendChild(el("span", null, "Mic corner"));
        const cornerSel = el("select");
        for (const [val, label] of MIC_CORNERS) {
          const opt = el("option", null, label);
          opt.value = val;
          cornerSel.appendChild(opt);
        }
        cornerSel.value = settings.mic_corner || "RIGHT";
        cornerSel.addEventListener("change", () => {
          this._saveDeviceSetting(d.device_id, { mic_corner: cornerSel.value });
        });
        cornerField.appendChild(cornerSel);

        const voiceLbl = el("label", "check");
        const voiceCb = el("input");
        voiceCb.type = "checkbox";
        voiceCb.checked = Boolean(settings.voice_enabled);
        voiceCb.addEventListener("change", () => {
          this._saveDeviceSetting(d.device_id, { voice_enabled: voiceCb.checked });
        });
        voiceLbl.append(voiceCb, el("span", null, "Voice assistant"));

        controls.append(startField, endField, cornerField, voiceLbl);
      } else if (d.kind === "tv") {
        const styleField = el("label", "field");
        styleField.appendChild(el("span", null, "Background style"));
        const styleSel = el("select");
        for (const [val, label] of BACKGROUND_STYLES) {
          const opt = el("option", null, label);
          opt.value = val;
          styleSel.appendChild(opt);
        }
        styleSel.value = settings.background_style || "ATMOSPHERIC";
        styleSel.addEventListener("change", () => {
          this._saveDeviceSetting(d.device_id, { background_style: styleSel.value });
        });
        styleField.appendChild(styleSel);

        const weatherField = el("label", "field");
        weatherField.appendChild(el("span", null, "Weather entity"));
        const weatherIn = el("input");
        weatherIn.type = "text";
        weatherIn.maxLength = WEATHER_ENTITY_MAX;
        weatherIn.placeholder = "weather.home";
        weatherIn.value = typeof settings.weather_entity === "string" ? settings.weather_entity : "weather.home";
        weatherIn.addEventListener("change", () => {
          this._saveDeviceSetting(d.device_id, { weather_entity: weatherIn.value.trim() });
        });
        weatherField.appendChild(weatherIn);
        controls.append(styleField, weatherField);
      }

      box.appendChild(controls);
      list.appendChild(box);
    }
    card.appendChild(list);
    return card;
  }

  async _saveDeviceSetting(deviceId, partial) {
    try {
      await this._send({
        type: "home_kiosk/device_settings",
        api_version: API_VERSION,
        device_id: deviceId,
        settings: partial,
      });
      this._setStatus("Device settings updated.", false);
    } catch (err) {
      this._setStatus(err && err.message ? err.message : "Could not update device setting.", true);
      await this._loadAll();
    }
  }

  _renderWritersCard() {
    const card = this._card("Writers");
    card.appendChild(el("p", "muted", "Administrators can always edit. Pick other active users allowed to change shared data."));
    // The Home Kiosk TV user can never be a writer (set_writers refuses it).
    const activeUsers = this._users.filter(
      (u) => u && u.is_active && !u.system_generated && u.id !== this._tvUserId,
    );
    const selected = new Set([...this._writerIds].filter((id) => id !== this._tvUserId));
    const list = el("div", "list");
    if (activeUsers.length === 0) {
      list.appendChild(el("p", "muted", "No user list returned."));
    }
    for (const user of activeUsers) {
      const lbl = el("label", "check");
      const cb = el("input");
      cb.type = "checkbox";
      cb.checked = selected.has(user.id);
      cb.addEventListener("change", () => {
        if (cb.checked) selected.add(user.id);
        else selected.delete(user.id);
      });
      const labelText = user.name ? `${user.name} (${user.id})` : user.id;
      lbl.append(cb, el("span", null, labelText));
      list.appendChild(lbl);
    }
    card.appendChild(list);
    const saveBtn = el("button", null, "Save writers");
    saveBtn.type = "button";
    saveBtn.style.marginTop = "12px";
    saveBtn.addEventListener("click", async () => {
      try {
        const res = await this._send({
          type: "home_kiosk/set_writers",
          user_ids: Array.from(selected),
        });
        this._writerIds = new Set((res && res.user_ids) || []);
        this._setStatus("Writers saved.", false);
      } catch (err) {
        this._setStatus(err && err.message ? err.message : "Saving writers failed.", true);
      }
    });
    card.appendChild(saveBtn);
    return card;
  }

  _renderSyncCard() {
    const card = this._card("Sync status");
    const entries = Object.entries(this._rejections || {});
    const list = el("div", "list");
    if (entries.length === 0) {
      list.appendChild(el("p", "muted", "No refused edits recorded."));
    } else {
      const userMap = new Map(this._users.map((u) => [u.id, u.name]));
      for (const [uid, count] of entries) {
        const row = el("div", "item");
        const displayName = userMap.get(uid) ? `${userMap.get(uid)} (${uid})` : uid;
        row.appendChild(el("span", "item-title", displayName));
        row.appendChild(el("span", "badge", `${count} refused`));
        list.appendChild(row);
      }
    }
    card.appendChild(list);
    return card;
  }
}

if (!customElements.get("home-kiosk-panel")) {
  customElements.define("home-kiosk-panel", HomeKioskPanel);
}
