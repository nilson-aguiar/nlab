/**
 * Toyota Trip Explorer Card
 * Self-contained Home Assistant Lovelace card backed by toyota_trip_logger WebSocket API.
 */
(() => {
  const CARD_TAG = "toyota-trip-explorer-card";
  const WS_TRIPS = "toyota_trip_logger/query_trips";
  const WS_ROUTES = "toyota_trip_logger/route_summary";
  const SUPPORTS_INVOKERS = "commandForElement" in HTMLButtonElement.prototype;
  const COLLATOR = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
  const DATE_FMT = new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });

  const STYLE_TEXT = `
    @layer base, theme;

    @layer base {
      :host {
        display: block;
        container-type: inline-size;
        --_card-bg: var(--ha-card-background, var(--card-background-color, #1c1c1c));
        --_surface-bg: var(--secondary-background-color, rgba(127, 127, 127, 0.08));
        --_text: var(--primary-text-color, #e1e1e1);
        --_text-muted: var(--secondary-text-color, #9b9b9b);
        --_accent: var(--primary-color, #03a9f4);
        --_divider: var(--divider-color, rgba(255, 255, 255, 0.12));
        --_radius: var(--ha-card-border-radius, 12px);
        --_border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--_divider));
        color: var(--_text);
      }

      *, *::before, *::after {
        box-sizing: border-box;
      }

      button, input, select {
        font: inherit;
        color: inherit;
      }

      .card {
        background: var(--_card-bg);
        border: var(--_border);
        border-radius: var(--_radius);
        padding: 16px;
        display: flex;
        flex-direction: column;
        gap: 14px;
      }

      .header {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
      }

      .title {
        margin: 0;
        font-size: 1.15rem;
        font-weight: 600;
      }

      .tabs {
        display: inline-flex;
        border: 1px solid var(--_divider);
        border-radius: 8px;
        overflow: hidden;
      }

      .tab-btn {
        background: transparent;
        border: none;
        padding: 6px 12px;
        cursor: pointer;
        font-size: 0.875rem;
        min-height: 32px;
      }

      .tab-btn[aria-selected="true"] {
        background: var(--_accent);
        color: #fff;
        font-weight: 500;
      }

      .tab-btn:focus-visible,
      .btn:focus-visible,
      .sort-btn:focus-visible,
      .row-toggle:focus-visible,
      .filter-input:focus-visible,
      .filter-select:focus-visible,
      .table-wrapper:focus-visible {
        outline: 2px solid var(--_accent);
        outline-offset: 2px;
      }

      .filters {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
        gap: 8px;
        align-items: end;
      }

      .filter-field {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: 0.78rem;
        color: var(--_text-muted);
      }

      .filter-field.search-field {
        grid-column: span 2;
      }

      @container (width < 520px) {
        .filter-field.search-field {
          grid-column: span 1;
        }
      }

      .filter-input,
      .filter-select {
        background: var(--_surface-bg);
        border: 1px solid var(--_divider);
        border-radius: 6px;
        padding: 6px 8px;
        min-height: 34px;
        color: var(--_text);
      }

      .btn {
        background: var(--_surface-bg);
        border: 1px solid var(--_divider);
        border-radius: 6px;
        padding: 6px 12px;
        min-height: 34px;
        cursor: pointer;
        white-space: nowrap;
      }

      .btn:disabled {
        opacity: 0.45;
        cursor: not-allowed;
      }

      .kpis {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(105px, 1fr));
        gap: 8px;
      }

      .kpi {
        background: var(--_surface-bg);
        border-radius: 8px;
        padding: 8px 10px;
      }

      .kpi-label {
        font-size: 0.72rem;
        color: var(--_text-muted);
        text-transform: uppercase;
        letter-spacing: 0.03em;
      }

      .kpi-value {
        font-size: 1.05rem;
        font-weight: 600;
        margin-top: 2px;
      }

      .table-wrapper {
        overflow: auto;
        max-inline-size: 100%;
        max-block-size: min(520px, 75vh);
        container-type: inline-size;
        border: 1px solid var(--_divider);
        border-radius: 8px;
      }

      table {
        width: 100%;
        min-inline-size: 640px;
        border-collapse: separate;
        border-spacing: 0;
        font-size: 0.85rem;
      }

      caption {
        text-align: left;
        font-size: 0.8rem;
        color: var(--_text-muted);
        padding: 8px 10px;
        border-bottom: 1px solid var(--_divider);
      }

      thead {
        position: sticky;
        inset-block-start: 0;
        z-index: 2;
        background: var(--_card-bg);
      }

      th, td {
        padding: 8px 10px;
        border-bottom: 1px solid var(--_divider);
        text-align: left;
        vertical-align: middle;
        white-space: nowrap;
      }

      th[data-type="number"],
      td[data-align="right"] {
        text-align: right;
      }

      thead th {
        font-weight: 600;
        color: var(--_text-muted);
        font-size: 0.78rem;
        background: var(--_card-bg);
      }

      thead th:has(> .sort-btn) {
        padding: 0;
      }

      .sort-btn {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 4px;
        width: 100%;
        min-height: 34px;
        padding: 8px 10px;
        background: transparent;
        border: none;
        cursor: pointer;
        text-align: left;
      }

      th[data-type="number"] .sort-btn {
        justify-content: flex-end;
      }

      .sort-icon {
        font-size: 0.7rem;
        opacity: 0.35;
      }

      th[aria-sort="ascending"] .sort-icon,
      th[aria-sort="descending"] .sort-icon {
        opacity: 1;
        color: var(--_accent);
      }

      th[aria-sort="ascending"] .sort-icon::before {
        content: "▲";
      }

      th[aria-sort="descending"] .sort-icon::before {
        content: "▼";
      }

      th:not([aria-sort]) .sort-icon::before {
        content: "⇅";
      }

      tbody th {
        position: sticky;
        inset-inline-start: 0;
        z-index: 1;
        background: var(--_card-bg);
        font-weight: 500;
      }

      tbody tr.selected td,
      tbody tr.selected th {
        background: color-mix(in srgb, var(--_accent) 14%, var(--_card-bg));
      }

      .row-toggle {
        background: transparent;
        border: none;
        padding: 0;
        cursor: pointer;
        text-align: left;
        color: var(--_accent);
        text-decoration: underline;
        text-underline-offset: 2px;
      }

      .route-cell {
        max-inline-size: 240px;
        overflow: hidden;
        text-overflow: ellipsis;
      }

      .detail-panel {
        background: var(--_surface-bg);
        border: 1px solid var(--_divider);
        border-radius: 8px;
        padding: 12px;
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
        gap: 10px;
        font-size: 0.85rem;
      }

      .detail-header {
        grid-column: 1 / -1;
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 8px;
        border-bottom: 1px solid var(--_divider);
        padding-bottom: 8px;
      }

      .detail-title {
        font-weight: 600;
        margin: 0;
      }

      .detail-label {
        font-size: 0.72rem;
        color: var(--_text-muted);
        text-transform: uppercase;
        margin-bottom: 2px;
      }

      .detail-links {
        display: flex;
        gap: 12px;
        flex-wrap: wrap;
        margin-top: 4px;
      }

      .detail-links a {
        color: var(--_accent);
      }

      .pagination {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        font-size: 0.82rem;
        color: var(--_text-muted);
      }

      .empty, .error {
        padding: 18px;
        text-align: center;
        color: var(--_text-muted);
        font-size: 0.9rem;
      }

      .error {
        color: var(--error-color, #ef5350);
      }

      .sr-only {
        position: absolute;
        width: 1px;
        height: 1px;
        overflow: hidden;
        clip-path: inset(50%);
        white-space: nowrap;
      }

      @container (width < 640px) {
        table {
          min-inline-size: 0;
        }

        table, thead, tbody, tr, th, td {
          display: block;
        }

        thead {
          display: none;
        }

        tbody tr {
          margin-block-end: 12px;
          border: 1px solid var(--_divider);
          border-radius: 8px;
          overflow: hidden;
        }

        tbody th {
          position: sticky;
          inset-block-start: 0;
          z-index: 2;
          background: var(--_surface-bg);
          white-space: normal;
        }

        tbody td {
          text-align: left !important;
          white-space: normal;
          display: flex;
          justify-content: space-between;
          gap: 12px;
        }

        tbody td::before {
          color: var(--_text-muted);
          font-size: 0.78rem;
          flex-shrink: 0;
        }

        table#trips-table {
          --label-1: "Date";
          --label-2: "Route";
          --label-3: "Distance";
          --label-4: "Duration";
          --label-5: "Fuel";
          --label-6: "Economy";
          --label-7: "EV %";
          --label-8: "Score";
        }

        table#routes-table {
          --label-1: "Route";
          --label-2: "Trips";
          --label-3: "Avg Dist";
          --label-4: "Avg Dur";
          --label-5: "Avg Econ";
          --label-6: "Avg EV %";
          --label-7: "Avg Score";
        }

        td:nth-child(2)::before { content: var(--label-2) ": "; }
        td:nth-child(3)::before { content: var(--label-3) ": "; }
        td:nth-child(4)::before { content: var(--label-4) ": "; }
        td:nth-child(5)::before { content: var(--label-5) ": "; }
        td:nth-child(6)::before { content: var(--label-6) ": "; }
        td:nth-child(7)::before { content: var(--label-7) ": "; }
        td:nth-child(8)::before { content: var(--label-8) ": "; }
      }
    }
  `;

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null) continue;
      if (k === "text") {
        node.textContent = String(v);
      } else if (k === "class") {
        node.className = v;
      } else {
        node.setAttribute(k, String(v));
      }
    }
    for (const child of children) {
      if (child !== null && child !== undefined) node.appendChild(child);
    }
    return node;
  }

  function fmt(val, suffix = "", fallback = "—") {
    if (val === null || val === undefined || Number.isNaN(val)) return fallback;
    return `${val}${suffix}`;
  }

  function fmtDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? String(iso) : DATE_FMT.format(d);
  }

  function mapUrl(lat, lon, provider) {
    if (lat === null || lon === null || lat === undefined || lon === undefined) return null;
    if (provider === "osm") {
      return `https://www.openstreetmap.org/?mlat=${encodeURIComponent(lat)}&mlon=${encodeURIComponent(lon)}#map=15/${encodeURIComponent(lat)}/${encodeURIComponent(lon)}`;
    }
    return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${lat},${lon}`)}`;
  }

  class ToyotaTripExplorerCard extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._hass = null;
      this._config = {};
      this._tab = "trips";
      this._days = 30;
      this._search = "";
      this._minDistance = "";
      this._limit = 25;
      this._offset = 0;
      this._trips = [];
      this._total = 0;
      this._summary = null;
      this._routes = [];
      this._selectedTripId = null;
      this._loading = false;
      this._error = null;
      this._searchTimer = null;
      this._initialized = false;
      this._loadedOnce = false;
    }

    setConfig(config) {
      this._config = {
        title: "Toyota Trip Explorer",
        default_days: 30,
        page_size: 25,
        ...(config || {}),
      };
      this._days = this._config.default_days;
      this._limit = this._config.page_size;
      if (this._initialized) {
        this._titleEl.textContent = this._config.title;
        this._daysSelect.value = String(this._days);
        this._loadData();
      }
    }

    set hass(hass) {
      this._hass = hass;
      if (this._initialized && !this._loadedOnce) {
        this._loadedOnce = true;
        this._loadData();
      }
    }

    getCardSize() {
      return 8;
    }

    connectedCallback() {
      if (!this._initialized) {
        this._buildShell();
        this._initialized = true;
      }
      if (this._hass && !this._loadedOnce) {
        this._loadedOnce = true;
        this._loadData();
      }
    }

    _buildShell() {
      const root = this.shadowRoot;
      root.appendChild(el("style", { text: STYLE_TEXT }));

      this._titleEl = el("h2", { class: "title", text: this._config.title || "Toyota Trip Explorer" });
      this._tabTripsBtn = el("button", {
        type: "button",
        class: "tab-btn",
        role: "tab",
        "aria-selected": "true",
        text: "Trip Log",
      });
      this._tabRoutesBtn = el("button", {
        type: "button",
        class: "tab-btn",
        role: "tab",
        "aria-selected": "false",
        text: "Top Routes",
      });
      this._tabTripsBtn.addEventListener("click", () => this._switchTab("trips"));
      this._tabRoutesBtn.addEventListener("click", () => this._switchTab("routes"));

      const header = el("div", { class: "header" }, [
        this._titleEl,
        el("div", { class: "tabs", role: "tablist", "aria-label": "View" }, [
          this._tabTripsBtn,
          this._tabRoutesBtn,
        ]),
      ]);

      this._daysSelect = el("select", { class: "filter-select", id: "days-filter" }, [
        el("option", { value: "7", text: "Last 7 days" }),
        el("option", { value: "30", text: "Last 30 days" }),
        el("option", { value: "90", text: "Last 90 days" }),
        el("option", { value: "365", text: "Last year" }),
        el("option", { value: "0", text: "All time" }),
      ]);
      this._daysSelect.value = String(this._days ?? 30);
      this._daysSelect.addEventListener("change", () => {
        this._days = Number(this._daysSelect.value);
        this._offset = 0;
        this._loadData();
      });

      this._searchInput = el("input", {
        type: "search",
        class: "filter-input",
        id: "search-filter",
        placeholder: "City, street, zone...",
      });
      this._searchInput.addEventListener("input", () => {
        clearTimeout(this._searchTimer);
        this._searchTimer = setTimeout(() => {
          this._search = this._searchInput.value.trim();
          this._offset = 0;
          this._loadData();
        }, 250);
      });

      this._minDistInput = el("input", {
        type: "number",
        class: "filter-input",
        id: "dist-filter",
        min: "0",
        step: "0.5",
        placeholder: "0",
      });
      this._minDistInput.addEventListener("change", () => {
        this._minDistance = this._minDistInput.value.trim();
        this._offset = 0;
        this._loadData();
      });

      const refreshBtn = el("button", { type: "button", class: "btn", text: "Refresh" });
      refreshBtn.addEventListener("click", () => this._loadData());

      const filters = el("div", { class: "filters" }, [
        el("label", { class: "filter-field", for: "days-filter", text: "Period" }, [this._daysSelect]),
        el("label", { class: "filter-field search-field", for: "search-filter", text: "Search From / To" }, [this._searchInput]),
        el("label", { class: "filter-field", for: "dist-filter", text: "Min km" }, [this._minDistInput]),
        refreshBtn,
      ]);

      this._kpiContainer = el("div", { class: "kpis" });
      this._statusEl = el("div", { class: "sr-only", role: "status", "aria-live": "polite" });
      this._contentEl = el("div");
      this._detailEl = el("div");
      this._paginationEl = el("div", { class: "pagination" });

      const card = el("ha-card", { class: "card" }, [
        header,
        filters,
        this._kpiContainer,
        this._statusEl,
        this._contentEl,
        this._detailEl,
        this._paginationEl,
      ]);
      root.appendChild(card);
    }

    _switchTab(tab) {
      if (this._tab === tab) return;
      this._tab = tab;
      this._tabTripsBtn.setAttribute("aria-selected", tab === "trips" ? "true" : "false");
      this._tabRoutesBtn.setAttribute("aria-selected", tab === "routes" ? "true" : "false");
      this._selectedTripId = null;
      this._renderDetail();
      this._loadData();
    }

    async _loadData() {
      if (!this._hass) return;
      this._loading = true;
      this._error = null;
      this._renderContent();

      const basePayload = {
        days: this._days > 0 ? this._days : null,
        search: this._search || null,
        min_distance_km: this._minDistance !== "" ? Number(this._minDistance) : null,
      };

      try {
        if (this._tab === "trips") {
          const resp = await this._hass.callWS({
            type: WS_TRIPS,
            ...basePayload,
            limit: this._limit,
            offset: this._offset,
          });
          this._trips = resp.trips || [];
          this._total = resp.total || 0;
          this._summary = resp.summary || null;
          if (
            this._selectedTripId &&
            !this._trips.some((t) => t.trip_id === this._selectedTripId)
          ) {
            this._selectedTripId = null;
          }
        } else {
          const [routesResp, summaryResp] = await Promise.all([
            this._hass.callWS({ type: WS_ROUTES, ...basePayload, limit: 50 }),
            this._hass.callWS({ type: WS_TRIPS, ...basePayload, limit: 1, offset: 0 }),
          ]);
          this._routes = routesResp.routes || [];
          this._summary = summaryResp.summary || null;
          this._total = summaryResp.total || 0;
        }
      } catch (err) {
        this._error = err?.message || "Failed to load trips from Toyota Trip Logger.";
      } finally {
        this._loading = false;
        this._renderKpis();
        this._renderContent();
        this._renderDetail();
        this._renderPagination();
      }
    }

    _renderKpis() {
      this._kpiContainer.replaceChildren();
      const s = this._summary;
      if (!s) return;
      const items = [
        ["Trips", fmt(s.trip_count)],
        ["Distance", fmt(s.total_distance_km, " km")],
        ["Fuel", fmt(s.total_fuel_l, " L")],
        ["Avg Econ", fmt(s.avg_fuel_economy_kml, " km/L")],
        ["Avg EV", fmt(s.avg_ev_ratio_pct, " %")],
        ["Avg Score", fmt(s.avg_score_global, " %")],
      ];
      for (const [label, value] of items) {
        this._kpiContainer.appendChild(
          el("div", { class: "kpi" }, [
            el("div", { class: "kpi-label", text: label }),
            el("div", { class: "kpi-value", text: value }),
          ])
        );
      }
    }

    _wireSortableTable(table, tbody) {
      const sortBy = (button) => {
        const th = button.closest("th");
        const direction =
          th.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
        for (const header of table.tHead.rows[0].cells) {
          header.removeAttribute("aria-sort");
        }
        th.setAttribute("aria-sort", direction);

        const idx = th.cellIndex;
        const type = th.dataset.type || "text";
        const factor = direction === "ascending" ? 1 : -1;
        const rows = [...tbody.rows];
        const keyed = rows.map((row) => {
          const cell = row.cells[idx];
          const raw = cell.dataset.value ?? cell.textContent.trim();
          return { row, raw };
        });

        keyed.sort((a, b) => {
          if (type === "number") {
            const an = Number(a.raw);
            const bn = Number(b.raw);
            const aValid = a.raw !== "" && !Number.isNaN(an);
            const bValid = b.raw !== "" && !Number.isNaN(bn);
            if (!aValid && !bValid) return 0;
            if (!aValid) return 1;
            if (!bValid) return -1;
            return factor * (an - bn);
          }
          return factor * COLLATOR.compare(a.raw, b.raw);
        });

        for (const { row } of keyed) {
          if (typeof tbody.moveBefore === "function") {
            tbody.moveBefore(row, null);
          } else {
            tbody.appendChild(row);
          }
        }
        this._statusEl.textContent = `Sorted by ${button.textContent.trim()}, ${direction}, ${keyed.length} rows`;
      };

      table.addEventListener("command", (event) => {
        if (event.command === "--sort" && event.source) {
          sortBy(event.source);
        }
      });

      if (!SUPPORTS_INVOKERS) {
        for (const button of table.tHead.querySelectorAll('button[command="--sort"]')) {
          button.addEventListener("click", () => sortBy(button));
        }
      }
    }

    _makeHeaderCell(tableId, label, type, initialSort = null) {
      const attrs = { scope: "col", "data-type": type };
      if (initialSort) attrs["aria-sort"] = initialSort;
      const btn = el(
        "button",
        {
          type: "button",
          class: "sort-btn",
          commandfor: tableId,
          command: "--sort",
          "aria-description": "Sortable",
        },
        [el("span", { text: label }), el("span", { class: "sort-icon", "aria-hidden": "true" })]
      );
      return el("th", attrs, [btn]);
    }

    _renderContent() {
      this._contentEl.replaceChildren();
      if (this._loading) {
        this._contentEl.appendChild(el("div", { class: "empty", text: "Loading trips..." }));
        return;
      }
      if (this._error) {
        this._contentEl.appendChild(el("div", { class: "error", text: this._error }));
        return;
      }

      if (this._tab === "trips") {
        this._renderTripsTable();
      } else {
        this._renderRoutesTable();
      }
    }

    _renderTripsTable() {
      if (!this._trips.length) {
        this._contentEl.appendChild(
          el("div", {
            class: "empty",
            text: "No trips match the current filters. If you just installed Toyota Trip Logger, run toyota_trip_logger.backfill to import recent trips.",
          })
        );
        return;
      }

      const tbody = el("tbody");
      for (const trip of this._trips) {
        const startMs = trip.start_ts ? Date.parse(trip.start_ts) : "";
        const dateBtn = el("button", {
          type: "button",
          class: "row-toggle",
          text: fmtDate(trip.start_ts),
        });
        dateBtn.addEventListener("click", () => {
          this._selectedTripId =
            this._selectedTripId === trip.trip_id ? null : trip.trip_id;
          for (const tr of tbody.rows) {
            tr.classList.toggle("selected", tr.dataset.tripId === this._selectedTripId);
          }
          this._renderDetail();
        });

        const row = el(
          "tr",
          {
            "data-trip-id": trip.trip_id,
            class: trip.trip_id === this._selectedTripId ? "selected" : "",
          },
          [
            el("th", { scope: "row", "data-value": startMs }, [dateBtn]),
            el("td", {
              class: "route-cell",
              title: trip.route_label || "",
              "data-value": trip.route_label || "",
              text: trip.route_label || "—",
            }),
            el("td", {
              "data-align": "right",
              "data-value": trip.distance_km ?? "",
              text: fmt(trip.distance_km, " km"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": trip.duration_min ?? "",
              text: fmt(trip.duration_min, " min"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": trip.fuel_l ?? "",
              text: fmt(trip.fuel_l, " L"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": trip.fuel_economy_kml ?? "",
              text: fmt(trip.fuel_economy_kml, " km/L"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": trip.ev_ratio_pct ?? "",
              text: fmt(trip.ev_ratio_pct, " %"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": trip.score_global ?? "",
              text: fmt(trip.score_global, " %"),
            }),
          ]
        );
        tbody.appendChild(row);
      }

      const table = el("table", { id: "trips-table" }, [
        el("caption", {
          id: "trips-table-caption",
          text: `Showing ${this._trips.length} of ${this._total} logged trips`,
        }),
        el("thead", {}, [
          el("tr", {}, [
            this._makeHeaderCell("trips-table", "Date", "number", "descending"),
            this._makeHeaderCell("trips-table", "Route", "text"),
            this._makeHeaderCell("trips-table", "Distance", "number"),
            this._makeHeaderCell("trips-table", "Duration", "number"),
            this._makeHeaderCell("trips-table", "Fuel", "number"),
            this._makeHeaderCell("trips-table", "Economy", "number"),
            this._makeHeaderCell("trips-table", "EV %", "number"),
            this._makeHeaderCell("trips-table", "Score", "number"),
          ]),
        ]),
        tbody,
      ]);

      this._wireSortableTable(table, tbody);
      this._contentEl.appendChild(
        el(
          "div",
          {
            tabindex: "0",
            role: "region",
            "aria-labelledby": "trips-table-caption",
            class: "table-wrapper",
          },
          [table]
        )
      );
    }

    _renderRoutesTable() {
      if (!this._routes.length) {
        this._contentEl.appendChild(
          el("div", { class: "empty", text: "No routes match the current filters." })
        );
        return;
      }

      const tbody = el("tbody");
      for (const route of this._routes) {
        tbody.appendChild(
          el("tr", {}, [
            el("th", {
              scope: "row",
              class: "route-cell",
              title: route.route_label || "",
              "data-value": route.route_label || "",
              text: route.route_label || "—",
            }),
            el("td", {
              "data-align": "right",
              "data-value": route.trip_count ?? "",
              text: fmt(route.trip_count),
            }),
            el("td", {
              "data-align": "right",
              "data-value": route.avg_distance_km ?? "",
              text: fmt(route.avg_distance_km, " km"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": route.avg_duration_min ?? "",
              text: fmt(route.avg_duration_min, " min"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": route.avg_fuel_economy_kml ?? "",
              text: fmt(route.avg_fuel_economy_kml, " km/L"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": route.avg_ev_ratio_pct ?? "",
              text: fmt(route.avg_ev_ratio_pct, " %"),
            }),
            el("td", {
              "data-align": "right",
              "data-value": route.avg_score_global ?? "",
              text: fmt(route.avg_score_global, " %"),
            }),
          ])
        );
      }

      const table = el("table", { id: "routes-table" }, [
        el("caption", {
          id: "routes-table-caption",
          text: `${this._routes.length} routes across ${this._total} logged trips`,
        }),
        el("thead", {}, [
          el("tr", {}, [
            this._makeHeaderCell("routes-table", "Route", "text"),
            this._makeHeaderCell("routes-table", "Trips", "number", "descending"),
            this._makeHeaderCell("routes-table", "Avg Dist", "number"),
            this._makeHeaderCell("routes-table", "Avg Dur", "number"),
            this._makeHeaderCell("routes-table", "Avg Econ", "number"),
            this._makeHeaderCell("routes-table", "Avg EV %", "number"),
            this._makeHeaderCell("routes-table", "Avg Score", "number"),
          ]),
        ]),
        tbody,
      ]);

      this._wireSortableTable(table, tbody);
      this._contentEl.appendChild(
        el(
          "div",
          {
            tabindex: "0",
            role: "region",
            "aria-labelledby": "routes-table-caption",
            class: "table-wrapper",
          },
          [table]
        )
      );
    }

    _renderDetail() {
      this._detailEl.replaceChildren();
      if (this._tab !== "trips" || !this._selectedTripId) return;
      const trip = this._trips.find((t) => t.trip_id === this._selectedTripId);
      if (!trip) return;

      const closeBtn = el("button", { type: "button", class: "btn", text: "Close" });
      closeBtn.addEventListener("click", () => {
        this._selectedTripId = null;
        this._renderDetail();
        this._renderContent();
      });

      const makeLinks = (lat, lon) => {
        const gUrl = mapUrl(lat, lon, "google");
        const oUrl = mapUrl(lat, lon, "osm");
        const links = el("div", { class: "detail-links" });
        if (gUrl) {
          links.appendChild(
            el("a", { href: gUrl, target: "_blank", rel: "noopener noreferrer", text: "Google Maps" })
          );
        }
        if (oUrl) {
          links.appendChild(
            el("a", { href: oUrl, target: "_blank", rel: "noopener noreferrer", text: "OpenStreetMap" })
          );
        }
        return links;
      };

      const panel = el("div", { class: "detail-panel" }, [
        el("div", { class: "detail-header" }, [
          el("h3", { class: "detail-title", text: trip.route_label || "Trip Details" }),
          closeBtn,
        ]),
        el("div", {}, [
          el("div", { class: "detail-label", text: "From" }),
          el("div", { text: trip.start_address || trip.start_place || trip.start_zone || `${trip.start_lat}, ${trip.start_lon}` }),
          el("div", { text: `Start: ${fmtDate(trip.start_ts)}` }),
          makeLinks(trip.start_lat, trip.start_lon),
        ]),
        el("div", {}, [
          el("div", { class: "detail-label", text: "To" }),
          el("div", { text: trip.end_address || trip.end_place || trip.end_zone || `${trip.end_lat}, ${trip.end_lon}` }),
          el("div", { text: `End: ${fmtDate(trip.end_ts)}` }),
          makeLinks(trip.end_lat, trip.end_lon),
        ]),
        el("div", {}, [
          el("div", { class: "detail-label", text: "Driving Scores" }),
          el("div", {
            text: `Global: ${fmt(trip.score_global, "%")} · Accel: ${fmt(trip.score_acceleration, "%")} · Braking: ${fmt(trip.score_braking, "%")} · Constant Speed: ${fmt(trip.score_constant_speed, "%")}`,
          }),
        ]),
        el("div", {}, [
          el("div", { class: "detail-label", text: "Hybrid & Telemetry" }),
          el("div", {
            text: `EV: ${fmt(trip.ev_distance_km, " km")} / ${fmt(trip.ev_time_min, " min")} (${fmt(trip.ev_ratio_pct, "%")}) · Avg Speed: ${fmt(trip.average_speed_kmh, " km/h")} · Coaching events: ${fmt(trip.behaviours_count, "")}`,
          }),
        ]),
      ]);
      this._detailEl.appendChild(panel);
    }

    _renderPagination() {
      this._paginationEl.replaceChildren();
      if (this._tab !== "trips" || this._total <= this._limit) return;

      const prevBtn = el("button", { type: "button", class: "btn", text: "Previous" });
      const nextBtn = el("button", { type: "button", class: "btn", text: "Next" });
      prevBtn.disabled = this._offset === 0;
      nextBtn.disabled = this._offset + this._limit >= this._total;

      prevBtn.addEventListener("click", () => {
        this._offset = Math.max(0, this._offset - this._limit);
        this._loadData();
      });
      nextBtn.addEventListener("click", () => {
        this._offset += this._limit;
        this._loadData();
      });

      const from = this._offset + 1;
      const to = Math.min(this._total, this._offset + this._trips.length);
      this._paginationEl.appendChild(prevBtn);
      this._paginationEl.appendChild(el("span", { text: `${from}–${to} of ${this._total}` }));
      this._paginationEl.appendChild(nextBtn);
    }
  }

  if (!customElements.get(CARD_TAG)) {
    customElements.define(CARD_TAG, ToyotaTripExplorerCard);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === CARD_TAG)) {
    window.customCards.push({
      type: CARD_TAG,
      name: "Toyota Trip Explorer",
      description: "Search, filter, and inspect permanently logged Toyota trips stored in PostgreSQL.",
    });
  }
})();
