import { editorView, bindValues, updateConditions, updateDraft } from "./expiry-tracker-editor.js";
import {
  header,
  overviewView,
  categoryOptions,
  summaryView,
  resultView,
  bulkView,
  detailView,
} from "./expiry-tracker-panel.js";
import { button, deliveryView, esc } from "./expiry-tracker-ui.mjs";
import { dialogView, renewalSummary } from "./expiry-tracker-dialogs.js";
import { styles } from "./expiry-tracker-styles.js";
import {
  PAGE_SIZE,
  FILTERS,
  listRequest,
  display,
  pruneSelection,
  blankItem,
  draftFor,
  thresholds,
  formValues,
  changedFields,
  savePatch,
  batchTargets,
  runBatch,
  waitForDelivery,
} from "./expiry-tracker-state.mjs";

const errorText = (error) => error?.message || String(error);
const editable = (item) => item?.requires_action && item.enabled && !item.closed;
const reversed = { enable: "disable", disable: "enable", close: "reopen" };

class ExpiryTrackerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.$ = (selector) => this.shadowRoot.querySelector(selector);
    this.call = this.call.bind(this);
    this.filters = { ...FILTERS };
    this.mode = "cards";
    this.view = "list";
    this.offset = 0;
    this.selected = new Set();
    this.collapsed = new Set();
    this.sequence = 0;
    this.previewSequence = 0;
    this.visible = [];
    this.items = [];
    this.busy = false;
    this.dirty = false;
    this.stale = true;
    this.shadowRoot.innerHTML = `<style>${styles}</style><div class="scroll"><main>
      <div id="heading"></div><div id="notice" role="alert" hidden></div>
      <div id="pending" hidden></div><div id="undo" role="status" hidden></div>
      <div id="screen"><div class="empty" role="status">Loading expiries…</div></div>
      </main></div><div id="toasts" role="status" aria-live="polite"></div><div id="dialogs"></div>`;
    this.shadowRoot.addEventListener("click", (event) => this.handleClick(event));
    this.shadowRoot.addEventListener("input", (event) => this.input(event));
    this.shadowRoot.addEventListener("change", (event) => this.change(event));
    this.shadowRoot.addEventListener("submit", (event) => {
      event.preventDefault();
      if (event.target.id === "item-form") this.perform(() => this.save());
      if (event.target.id === "modal-form") this.perform(() => this.confirm());
    });
    this.onFocus = () => {
      if (!document.hidden && this.settings && !this.busy && !this.modal && this.view !== "form")
        this.refreshClean();
    };
    this.onExit = (event) => {
      if (this.dirty) {
        event.preventDefault();
        event.returnValue = true;
      }
    };
  }

  set hass(value) {
    this._hass = value;
    this.updateMenu();
    if (this.isConnected) this.start();
  }

  set narrow(value) {
    this._narrow = value;
    this.updateMenu();
  }

  get locale() {
    return this._hass?.locale?.language || navigator.language;
  }
  get admin() {
    return Boolean(this.settings?.is_admin);
  }

  connectedCallback() {
    window.addEventListener("focus", this.onFocus);
    window.addEventListener("beforeunload", this.onExit);
    document.addEventListener("visibilitychange", this.onFocus);
    this.start();
  }

  disconnectedCallback() {
    window.removeEventListener("focus", this.onFocus);
    window.removeEventListener("beforeunload", this.onExit);
    document.removeEventListener("visibilitychange", this.onFocus);
    this.unsubscribe?.();
    this.unsubscribe = null;
    this.started = false;
    this.sequence++;
    clearTimeout(this.timer);
    clearTimeout(this.changeTimer);
    clearTimeout(this.toastTimer);
    clearInterval(this.dayTimer);
  }

  updateMenu() {
    const menu = this.$("ha-menu-button");
    if (menu) {
      menu.hass = this._hass;
      menu.narrow = this._narrow ?? matchMedia("(max-width: 870px)").matches;
    }
  }

  async start() {
    if (!this._hass || this.started) return;
    this.started = true;
    const connection = this._hass.connection;
    if (connection?.subscribeMessage) {
      connection
        .subscribeMessage((event) => this.onUpdate(event), { type: "expiry_tracker/subscribe" })
        .then((unsubscribe) => {
          if (!this.isConnected) unsubscribe();
          else this.unsubscribe = unsubscribe;
        })
        .catch(() => this.notice("Live updates are unavailable. Refresh to see changes.", true));
    }
    this.dayTimer = setInterval(() => {
      if (!this.settings || document.hidden) return;
      const parts = new Intl.DateTimeFormat("en-CA", {
        timeZone: this.settings.timezone,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).formatToParts(new Date());
      const value = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
      if (`${value.year}-${value.month}-${value.day}` !== this.settings.today)
        this.onUpdate({ type: "changed" });
    }, 60000);
    try {
      this.settings = await this.call("settings");
      if (!this.isConnected || this.dirty) return;
      await this.showList();
      const url = new URL(location.href);
      const renew = url.searchParams.get("renew"),
        token = url.searchParams.get("proposal");
      if (renew || token) {
        url.searchParams.delete("renew");
        url.searchParams.delete("proposal");
        history.replaceState(history.state, "", url);
        if (!this.admin) return this.notice("An administrator is required for this request.");
        if (token) await this.reviewProposal(token);
        else await this.itemAction("renew", renew);
      }
    } catch (error) {
      this.notice(errorText(error), true);
    }
  }

  async call(command, args = {}) {
    let timer;
    try {
      return await Promise.race([
        this._hass.callWS({ type: `expiry_tracker/${command}`, ...args }),
        new Promise((_, reject) => {
          timer = setTimeout(
            () =>
              reject(
                new Error("Home Assistant did not respond. Check the latest item before retrying."),
              ),
            20000,
          );
        }),
      ]);
    } finally {
      clearTimeout(timer);
    }
  }

  setScreen(html) {
    this.sequence++;
    clearTimeout(this.timer);
    this.$("#screen").innerHTML = html;
    this.$("#heading").innerHTML = header(this.admin, this.view === "list");
    this.$(".scroll").scrollTop = 0;
    this.updateMenu();
    this.notice("");
  }

  notice(message, retry = false) {
    const node = this.$("#notice");
    node.hidden = !message;
    node.innerHTML = message
      ? `<span>${esc(message)}</span>${retry ? button("retry", "Retry", "", "secondary") : ""}`
      : "";
  }

  toast(message) {
    const node = this.$("#toasts");
    node.textContent = message;
    clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => {
      node.textContent = "";
    }, 4000);
  }

  onUpdate(event) {
    if (event.type === "renew") {
      if (!this.admin) return;
      if (this.modal || this.view === "form" || this.busy) {
        this.requestedId = event.item_id;
        const node = this.$("#pending");
        node.hidden = false;
        node.innerHTML = `Renewal requested. ${button("requested", "Review renewal", "", "secondary")}`;
      } else {
        this.itemAction("renew", event.item_id).catch((err) => this.notice(errorText(err)));
      }
      return;
    }
    if (!this.settings || this.busy || this.modal) {
      this.pendingRefresh = true;
      return;
    }
    if (this.view === "form") {
      this.checkDraft();
      return;
    }
    clearTimeout(this.changeTimer);
    this.changeTimer = setTimeout(() => this.refreshClean(), 150);
  }

  async checkDraft() {
    const form = this.$("#item-form");
    if (!this.base || !form) return;
    try {
      const current = await this.call("get", { item_id: this.base.id });
      if (form.isConnected && current.revision !== this.base?.revision) {
        const node = form.querySelector(".editor-banner");
        node.hidden = false;
        node.textContent =
          "This item changed in another session. Your draft is here. Saving will check for conflicts.";
      }
    } catch (err) {
      if (form.isConnected) this.formError(err);
    }
  }

  async refreshClean() {
    if (this.modal || this.busy || this.view === "form") return;
    try {
      if (this.view === "detail") {
        const item = await this.getLatest(this.current.id);
        if (item) this.showDetail(item, true);
      } else if (this.view === "list") {
        await this.refresh(true);
      }
    } catch (err) {
      if (err.code === "not_found") await this.showList();
      this.notice(errorText(err), true);
    }
  }

  async showList(focusId) {
    this.view = "list";
    this.dirty = false;
    this.base = null;
    this.draft = null;
    this.selected.clear();
    this.setScreen(overviewView(this.settings, this.filters, this.mode));
    this.$("[data-filter=search]").value = this.filters.search;
    this.setFiltersOpen(Boolean(this.filterExpanded));
    await this.refresh(true);
    if (focusId && this.view === "list") {
      this.$(`[data-open="${CSS.escape(focusId)}"].title-button`)?.focus();
    }
  }

  setFiltersOpen(open) {
    this.filterExpanded = open;
    this.$("#filters").hidden = !open;
    this.$('[data-action="filters"]').setAttribute("aria-expanded", String(open));
  }

  markStale() {
    this.stale = true;
    this.sequence++;
    const results = this.$("#results");
    if (!results) return;
    results.inert = true;
    results.setAttribute("aria-busy", "true");
    this.$("#bulk").innerHTML = "";
    this.$("#results-count").textContent = "Updating…";
  }

  async refresh(settingsToo = false) {
    if (this.view !== "list") return;
    clearTimeout(this.timer);
    this.markStale();
    const seq = this.sequence;
    const request = listRequest(this.filters, this.mode, this.offset);
    try {
      const [data, settings] = await Promise.all([
        this.call("list", request),
        settingsToo ? this.call("settings") : Promise.resolve(this.settings),
      ]);
      if (seq !== this.sequence || !this.isConnected) return;
      this.settings = settings;
      this.settings.today = data.today;
      if (this.offset && this.offset >= data.pagination.total) {
        this.offset = Math.max(0, Math.floor((data.pagination.total - 1) / PAGE_SIZE) * PAGE_SIZE);
        return this.refresh();
      }
      this.items = data.items;
      this.summary = data.summary;
      this.pagination = data.pagination;
      this.stale = false;
      this.$("#summary").innerHTML = summaryView(data.summary, this.locale, this.datesExpanded);
      if (settingsToo) {
        const delivery = this.$("#delivery");
        const opened = delivery.querySelector("details")?.open;
        delivery.innerHTML = deliveryView(settings);
        if (opened !== undefined && delivery.querySelector("details"))
          delivery.querySelector("details").open = opened;
        this.$("[data-filter=category]").innerHTML = categoryOptions(settings, this.filters);
      }
      this.renderRows();
    } catch (err) {
      if (seq === this.sequence) {
        this.$("#results-count").textContent = "Could not load results";
        this.$("#results").setAttribute("aria-busy", "false");
        this.notice(errorText(err), true);
      }
    }
  }

  get filtered() {
    return Object.keys(FILTERS).some((k) => k !== "sort" && this.filters[k] !== FILTERS[k]);
  }

  renderRows() {
    if (this.stale || this.view !== "list") return;
    const model = display(this.items, this.mode, this.collapsed);
    this.visible = model.visible;
    this.selected = pruneSelection(this.visible, this.selected);
    const results = this.$("#results");
    const focus = this.shadowRoot.activeElement;
    const key = results.contains(focus)
      ? ["group", "open", "selectItem", "itemId"].find((n) => focus.dataset[n])
      : null;
    const data = key && focus.dataset[key],
      action = focus?.dataset?.itemAction;
    results.innerHTML = resultView({
      model,
      collapsed: this.collapsed,
      pagination: this.pagination,
      settings: this.settings,
      summary: this.summary,
      mode: this.mode,
      locale: this.locale,
      selected: this.selected,
      filtered: this.filtered,
    });
    results.inert = false;
    results.setAttribute("aria-busy", "false");
    if (key)
      [...results.querySelectorAll("button,input")]
        .find((el) => el.dataset[key] === data && el.dataset.itemAction === action)
        ?.focus({ preventScroll: true });
    const { total, offset } = this.pagination;
    this.$("#results-count").textContent =
      (total ? `${offset + 1}–${offset + this.items.length} of ` : "") +
      `${total} ${this.mode === "archive" ? "archived " : ""}item${total === 1 ? "" : "s"}`;
    for (const btn of this.shadowRoot.querySelectorAll(".modes button")) {
      btn.setAttribute("aria-pressed", String(btn.dataset.action === "view-" + this.mode));
    }
    for (const [key, fixed] of [["enabled", "true"], ["sort", "expiry"]]) {
      const field = this.$(`[data-filter="${key}"]`);
      field.disabled = this.mode === "timeline";
      field.value = field.disabled ? fixed : this.filters[key];
    }
    this.$("[data-filter=actionable]").disabled = this.mode === "archive";
    this.$("[data-action=filters]").classList.toggle("on", this.filtered);
    this.renderBulk();
  }

  renderBulk() {
    const bulk = this.$("#bulk");
    if (!bulk || this.stale) return;
    const focused = this.shadowRoot.activeElement;
    const action = bulk.contains(focused) ? focused.dataset.action : null;
    bulk.innerHTML = bulkView(this.selected.size, this.visible, this.admin, this.mode);
    if (action) bulk.querySelector(`[data-action="${action}"]`)?.focus({ preventScroll: true });
  }

  filterChanged(delay = 0) {
    this.offset = 0;
    this.selected.clear();
    this.collapsed.clear();
    this.markStale();
    clearTimeout(this.timer);
    if (!delay) return this.refresh();
    this.timer = setTimeout(() => this.refresh(), delay);
  }

  async getLatest(id) {
    const seq = ++this.sequence;
    const item = await this.call("get", { item_id: id });
    return seq === this.sequence && this.isConnected ? item : null;
  }

  showDetail(item, keepPosition = false) {
    const scroll = this.$(".scroll").scrollTop;
    const action = keepPosition ? this.shadowRoot.activeElement?.dataset?.action : null;
    this.view = "detail";
    this.current = item;
    this.dirty = false;
    this.draft = null;
    this.base = null;
    this.setScreen(detailView(item, this.settings, this.locale));
    if (keepPosition) this.$(".scroll").scrollTop = scroll;
    this.$(action ? `[data-action="${action}"]` : "[data-action=back]")?.focus({
      preventScroll: true,
    });
  }

  edit(item = null, duplicating = false, existingDraft = null) {
    this.view = "form";
    this.dirty = Boolean(existingDraft);
    this.base = duplicating ? null : item;
    const defaults = blankItem(this.settings.options);
    const values = duplicating
      ? {
          ...item,
          name: (item.name + " (copy)").slice(0, 120),
          assist_shared: false,
          expose_entity: false,
        }
      : item || defaults;
    this.draft = existingDraft || draftFor(values);
    this.setScreen(editorView(this.settings, Boolean(this.base)));
    const form = this.$("#item-form");
    bindValues(form, this.draft);
    updateConditions(form, this.draft, this.locale);
    form.querySelector("[name=name]").focus({ preventScroll: true });
  }

  formError(error) {
    const form = this.$("#item-form");
    if (!form) return;
    const node = form.querySelector(".inline-error");
    node.hidden = false;
    node.textContent = errorText(error);
    if (error.latest || error.code === "conflict") {
      node.insertAdjacentHTML(
        "beforeend",
        button("review-latest", "Review latest", "", "secondary"),
      );
    }
    if (error.code === "not_found")
      node.insertAdjacentHTML(
        "beforeend",
        button("save-copy", "Keep as new item", "", "secondary"),
      );
    if (error.field) {
      const field = form.querySelector(`[name="${CSS.escape(error.field)}"]`);
      field?.setAttribute("aria-invalid", "true");
      field?.focus();
    }
  }

  async save() {
    const patch = formValues(this.draft, this.base, !this.settings.capabilities.reminders_active);
    const form = this.$("#item-form");
    form.inert = true;
    try {
      const item = this.base
        ? await savePatch(this.call, this.base, changedFields(this.base, patch))
        : await this.call("create", patch);
      this.showDetail(item);
      this.toast("Item saved");
    } finally {
      form.inert = false;
    }
  }

  async reviewLatest() {
    const latest = await this.call("get", { item_id: this.base.id });
    const banner = this.$(".editor-banner");
    const changes = changedFields(
      this.base,
      formValues(this.draft, this.base, !this.settings.capabilities.reminders_active),
    );
    const affected = Object.keys(changes)
      .map(
        (key) =>
          `<dt>${esc(key.replaceAll("_", " "))}</dt><dd>${esc(latest[key] ?? "None")} → ${esc(changes[key] ?? "None")}</dd>`,
      )
      .join("");
    this.reviewed = { latest, changes };
    banner.hidden = false;
    banner.innerHTML = `<strong>${esc(latest.name)} · ${latest.closed ? "Archived" : "Expires " + esc(latest.expiry_date)}</strong>
      <p>Current values → your proposed changes</p><dl>${affected}</dl>
      ${latest.closed ? "This item was archived. Reopen it before editing." : button("rebase", "Apply draft to latest version", "", "secondary")}
      ${button("reload-item", "Discard draft and load latest", "", "quiet")}`;
    banner.scrollIntoView({ block: "start" });
  }

  input(event) {
    const field = event.target;
    if (field.dataset.filter === "search") {
      this.filters.search = field.value;
      this.filterChanged(220);
    } else if (field.form?.id === "item-form" && field.name) {
      this.dirty = true;
      this.reviewed = null;
      updateDraft(this.draft, field);
      field.removeAttribute("aria-invalid");
      this.$(".editor-banner").hidden = true;
      field.form.querySelector(".inline-error").hidden = true;
      updateConditions(field.form, this.draft, this.locale);
    } else if (field.form?.id === "modal-form" && field.name.startsWith("new_")) {
      this.preview(false);
    }
  }

  change(event) {
    const field = event.target;
    const key = field.dataset.filter;
    if (key && key !== "search") {
      this.filters[key] = field.type === "checkbox" ? field.checked : field.value;
      if (key === "category") field.innerHTML = categoryOptions(this.settings, this.filters);
      this.filterChanged();
    } else if (field.dataset.selectItem && !this.stale) {
      const id = field.dataset.selectItem;
      if (!this.visible.some((item) => item.id === id)) return;
      if (field.checked) this.selected.add(id);
      else this.selected.delete(id);
      field.closest("article").classList.toggle("selected", field.checked);
      this.renderBulk();
    } else if (field.hasAttribute("data-use-reminders")) {
      this.perform(() => this.toggleReminders(field));
    } else if (field.form?.id === "item-form" && field.name) {
      updateDraft(this.draft, field);
      updateConditions(field.form, this.draft, this.locale);
    }
  }

  handleClick(event) {
    const target = event.target.closest("button");
    if (!target || target.type === "submit" || target.disabled || this.busy) return;
    const { action, open, group, preset, itemAction, itemId } = target.dataset;
    if (group) {
      if (this.collapsed.has(group)) this.collapsed.delete(group);
      else this.collapsed.add(group);
      this.renderRows();
    } else if (preset !== undefined) {
      try {
        const days = new Set(thresholds(this.draft.warning_thresholds));
        if (days.has(Number(preset))) days.delete(Number(preset));
        else days.add(Number(preset));
        const input = this.$("[name=warning_thresholds]");
        input.value = [...days].sort((a, b) => b - a).join(", ");
        input.dispatchEvent(new Event("input", { bubbles: true }));
      } catch (error) {
        this.formError(error);
      }
    } else if (open || itemAction) {
      if (!this.stale) this.perform(() => this.itemAction(itemAction || "open", open || itemId));
    } else if (action) {
      this.perform(() => this.action(action));
    }
  }

  async perform(work) {
    if (this.busy) return;
    this.busy = true;
    const oldScreen = this.$("#screen");
    oldScreen.setAttribute("aria-busy", "true");
    this.notice("");
    try {
      await work();
    } catch (error) {
      if (this.modal) this.dialogError(error);
      else if (this.view === "form") this.formError(error);
      else {
        if (["conflict", "not_found"].includes(error.code)) await this.showList();
        this.notice(errorText(error), true);
      }
    } finally {
      this.busy = false;
      oldScreen.removeAttribute("aria-busy");
      if (this.pendingRefresh && !this.modal) {
        this.pendingRefresh = false;
        this.onUpdate({ type: "changed" });
      }
    }
  }

  async itemAction(action, id) {
    if (this.modal || this.view === "form") return;
    const item = await this.getLatest(id);
    if (!item) return;
    if (action === "open") return this.showDetail(item);
    if (!this.admin) return;
    if (action === "reopen") return this.reopen(item);
    if (!editable(item))
      throw new Error("This item has no active action. Check its tracking settings.");
    if (action === "ack") {
      const shown = this.view === "detail" ? this.current : this.items.find((row) => row.id === id);
      if (
        !item.attention_stage ||
        item.attention_stage !== shown?.attention_stage ||
        item.acknowledged !== shown?.acknowledged
      ) {
        this.showDetail(item);
        return this.notice(
          "The reminder stage changed. Review the current item before dismissing.",
        );
      }
    }
    this.openDialog({ type: action, item });
  }

  async action(name) {
    switch (name) {
      case "retry":
        this.settings = await this.call("settings");
        return this.showList();
      case "back":
        if (this.view === "form") {
          if (this.dirty) return this.openDialog({ type: "discard" });
          return this.leaveEditor();
        }
        return this.showList(this.current?.id);
      case "clear-filters":
      case "attention":
      case "urgent":
        this.filters = {
          ...FILTERS,
          actionable: name === "attention",
          status: name === "urgent" ? "urgent" : "",
          enabled: name === "clear-filters" ? "" : "true",
        };
        this.offset = 0;
        this.collapsed.clear();
        if (name !== "clear-filters") {
          this.mode = "cards";
          this.filterExpanded = true;
        }
        return this.showList();
      case "dates":
        this.datesExpanded = !this.datesExpanded;
        this.$("[data-action=dates]").setAttribute("aria-expanded", String(this.datesExpanded));
        return;
      case "filters":
        return this.setFiltersOpen(!this.filterExpanded);
      case "view-cards":
      case "view-timeline":
      case "view-archive":
        this.mode = name.slice(5);
        if (this.mode === "archive") this.filters.actionable = false;
        this.$("[data-filter=actionable]").checked = this.filters.actionable;
        return this.filterChanged();
      case "previous":
      case "next":
        if (this.stale) return;
        this.offset =
          name === "next" ? this.pagination.next_offset : Math.max(0, this.offset - PAGE_SIZE);
        this.selected.clear();
        this.collapsed.clear();
        await this.refresh();
        this.$(".scroll").scrollTop = 0;
        this.$("#results .title-button")?.focus({ preventScroll: true });
        return;
      case "copy-id":
        try {
          await navigator.clipboard.writeText(this.current.id);
          this.toast("Item ID copied");
        } catch {
          const range = document.createRange();
          range.selectNodeContents(this.$(".copy-id code"));
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          this.toast("ID selected. Use your device’s Copy command.");
        }
        return;
    }
    if (!this.admin) return;
    switch (name) {
      case "add":
        this.returnTo = null;
        return this.edit();
      case "edit":
      case "duplicate": {
        const latest = await this.getLatest(this.current.id);
        if (!latest) return;
        this.returnTo = latest.id;
        return this.edit(latest, name === "duplicate");
      }
      case "review-latest":
        return this.reviewLatest();
      case "rebase": {
        if (!this.reviewed) return;
        const { latest, changes } = this.reviewed;
        this.reviewed = null;
        this.edit(latest, false, draftFor({ ...latest, ...changes }));
        return this.toast("Review the updated draft before saving");
      }
      case "reload-item":
        return this.showDetail(await this.call("get", { item_id: this.base.id }));
      case "save-copy":
        this.returnTo = null;
        return this.edit(null, false, {
          ...this.draft,
          assist_shared: false,
          expose_entity: false,
        });
      case "requested":
        if (this.view === "form")
          return this.notice("Save or discard this draft before reviewing the requested renewal.");
        this.$("#pending").hidden = true;
        return this.itemAction("renew", this.requestedId);
      case "renew":
      case "ack":
        return this.itemAction(name, this.current.id);
      case "delete":
      case "close":
        return this.openDialog({ type: name, item: this.current });
      case "toggle": {
        const item = this.current;
        const updated = await this.call("update", {
          item_id: item.id,
          expected_revision: item.revision,
          enabled: !item.enabled,
        });
        this.showDetail(updated, true);
        return this.toast(updated.enabled ? "Tracking enabled" : "Tracking disabled");
      }
      case "reopen":
        return this.reopen(this.current);
      case "close-modal": {
        if (this.modal.type !== "proposal") return this.closeDialog();
        const token = this.modal.proposal.confirmation_id;
        try {
          await this.call("proposal", { action: "cancel", confirmation_id: token });
          this.toast("Assist request declined");
        } catch (error) {
          this.notice("Could not verify cancellation. " + errorText(error));
        } finally {
          this.closeDialog();
        }
        return;
      }
      case "select-visible":
        if (this.stale) return;
        this.selected =
          this.selected.size === this.visible.length
            ? new Set()
            : new Set(this.visible.map((row) => row.id));
        this.renderRows();
        return;
      case "bulk-close":
      case "bulk-enable":
      case "bulk-disable": {
        if (this.stale) return;
        const operation = name.slice(5);
        const items = batchTargets(this.visible, this.selected, operation);
        if (!items.length) return this.toast("Those items already have this setting");
        return this.openDialog({ type: "bulk", operation, items });
      }
      case "undo":
        return this.applyBatch(this.undo.items, this.undo.operation, true);
      case "dismiss-undo":
        return this.clearUndo();
      case "test-delivery":
        try {
          await this.call("test_notification");
          this.toast("Test notification sent to the configured destination");
        } finally {
          await this.refresh(true);
        }
        return;
    }
  }

  async leaveEditor() {
    this.dirty = false;
    if (this.returnTo) {
      try {
        const item = await this.call("get", { item_id: this.returnTo });
        return this.showDetail(item);
      } catch (err) {
        if (err.code !== "not_found") throw err;
      }
    }
    return this.showList();
  }

  async toggleReminders(field) {
    const requested = field.checked;
    field.disabled = true;
    this.toast(requested ? "Switching to Reminders…" : "Switching to built-in notifications…");
    try {
      await this.call("update_delivery", { use_reminders: requested });
      this.settings = await waitForDelivery(this.call, requested);
      this.toast("Delivery settings updated");
    } catch (err) {
      field.checked = !requested;
      throw err;
    } finally {
      field.disabled = false;
      await this.refresh(true);
    }
  }

  async reopen(item) {
    const updated = await this.call("reopen", {
      item_id: item.id,
      expected_revision: item.revision,
    });
    if (this.view === "detail") this.showDetail(updated);
    else await this.refresh();
    this.toast("Item reopened");
  }

  clearUndo() {
    this.undo = null;
    this.$("#undo").hidden = true;
  }

  async applyBatch(items, operation, undoing = false) {
    this.clearUndo();
    const { succeeded, failed } = await runBatch(this.call, items, operation);
    this.closeDialog();
    this.selected = new Set(failed.map(({ item }) => item.id));
    if (this.view === "list") await this.refresh();
    const result = `${succeeded.length} of ${items.length} items ${undoing ? "restored" : "updated"}.`;
    if (failed.length) {
      const failures = failed.map(({ item, error }) => `${item.name} — ${errorText(error)}`);
      this.notice(`${result} ${failed.length} failed. ${failures.join(" · ")}`);
    }
    if (succeeded.length && !undoing) {
      this.undo = { items: succeeded, operation: reversed[operation] };
      const undo = this.$("#undo");
      undo.innerHTML = `<span>${result}</span>${button("undo", "Undo", "undo", "secondary")}${button("dismiss-undo", "Dismiss", "", "quiet")}`;
      undo.hidden = false;
    } else if (!failed.length) this.toast(result);
  }

  async reviewProposal(token) {
    const proposal = await this.call("proposal", { action: "review", confirmation_id: token });
    this.openDialog({ type: "proposal", proposal });
  }

  openDialog(modal) {
    if (this.modal) return;
    this.modal = modal;
    this.$("#dialogs").innerHTML = dialogView(modal, this.locale);
    const dialog = this.$("dialog");
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      this.perform(() => this.action("close-modal"));
    });
    dialog.showModal();
    if (modal.type === "renew" && modal.item.action_type !== "cancel") {
      this.$("[name=new_expiry_date]").focus();
      if (modal.item.recurrence_months) this.preview(true);
    }
  }

  closeDialog() {
    this.previewSequence++;
    this.$("dialog")?.close();
    this.modal = null;
    this.$("#dialogs").innerHTML = "";
  }

  dialogError(error) {
    const node = this.$("dialog .inline-error");
    if (!node) return;
    node.hidden = false;
    node.textContent = errorText(error);
  }

  async preview(suggest) {
    const seq = ++this.previewSequence;
    const modal = this.modal;
    const item = modal.item;
    const form = this.$("#modal-form");
    const submit = form.querySelector("[type=submit]");
    const preview = form.querySelector("[data-renew-preview]");
    const historical = form.querySelector("[data-historical]");
    const input = form.querySelector("[name=new_expiry_date]");
    const opening = form.querySelector("[name=new_actionable_from]")?.value;
    submit.disabled = true;
    form.querySelector(".inline-error").hidden = true;
    historical.hidden = true;
    form.querySelector("[name=historical]").checked = false;
    modal.preview = null;
    if (!suggest && !input.value) {
      preview.textContent = "Choose a new expiry date.";
      return;
    }
    preview.textContent = "Checking the next cycle…";
    try {
      const args = { item_id: item.id, expected_revision: item.revision };
      if (!suggest) args.new_expiry_date = input.value;
      if (opening) args.new_actionable_from = opening;
      const result = await this.call("preview_renewal", args);
      if (seq !== this.previewSequence) return;
      if (suggest) input.value = result.new_expiry_date;
      preview.textContent = renewalSummary(item, result, this.locale);
      historical.hidden = !result.historical;
      modal.preview = result;
      submit.disabled = false;
    } catch (err) {
      if (seq !== this.previewSequence) return;
      preview.textContent = "";
      this.dialogError(err);
    }
  }

  async confirm() {
    const modal = this.modal;
    if (!modal) return;
    if (modal.type === "discard") {
      this.closeDialog();
      return this.leaveEditor();
    }
    if (modal.type === "bulk") {
      const ids = new Set(
        batchTargets(this.visible, this.selected, modal.operation).map((i) => i.id),
      );
      if (this.stale || modal.items.some((i) => !ids.has(i.id)))
        throw new Error("The visible items changed. Review the selection again.");
      return this.applyBatch(modal.items, modal.operation);
    }
    if (modal.type === "proposal") {
      const result = await this.call("proposal", {
        action: "approve",
        confirmation_id: modal.proposal.confirmation_id,
      });
      this.closeDialog();
      await this.showList(result.item?.id);
      return this.toast(result.deleted ? "Item removed" : "Assist change saved");
    }
    const { item, type } = modal;
    const args = { item_id: item.id, expected_revision: item.revision };
    const form = this.$("#modal-form");
    if (type === "renew" && item.action_type !== "cancel") {
      if (
        !modal.preview ||
        modal.preview.new_expiry_date !== form.querySelector("[name=new_expiry_date]").value
      )
        throw new Error("Wait for a valid date preview.");
      if (modal.preview.historical && !form.querySelector("[name=historical]").checked)
        throw new Error("Please confirm that you intend to record a historical date.");
      args.new_expiry_date = modal.preview.new_expiry_date;
      if (modal.preview.actionable_from) args.new_actionable_from = modal.preview.actionable_from;
    }
    if (type === "ack")
      Object.assign(args, { acknowledged: !item.acknowledged, stage: item.attention_stage });
    if (type === "close") args.reason = form.querySelector("[name=reason]").value;
    const command = { renew: "complete", ack: "acknowledge", delete: "delete", close: "close" }[
      type
    ];
    try {
      const updated = await this.call(command, args);
      this.closeDialog();
      if (type === "delete" || updated.closed) await this.showList();
      else if (this.view === "list") await this.refresh();
      else this.showDetail(updated);
      this.toast(
        type === "delete" ? "Item deleted" : updated.closed ? "Item archived" : "Item updated",
      );
    } catch (err) {
      if (err.code === "conflict" || err.code === "not_found" || type === "ack") {
        this.closeDialog();
        await this.showList(item.id);
        this.notice("The item or its stage may have changed. " + errorText(err));
        return;
      }
      throw err;
    }
  }
}

if (!customElements.get("expiry-tracker-panel")) {
  customElements.define("expiry-tracker-panel", ExpiryTrackerPanel);
}
