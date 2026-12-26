import {
  addDays,
  formatActionableDate,
  formatDate,
  formatDateTime,
  isPassiveItem,
  recurrenceLabel,
  relativeExpiry,
  reminderLabel,
  STATUS_LABELS,
} from "./expiry-tracker-helpers.mjs";
import { actionInfo } from "./expiry-tracker-workflow-helpers.mjs";
import {
  badge,
  button,
  deliveryView,
  esc,
  icon,
  itemIcon,
  options,
  shortDate,
} from "./expiry-tracker-ui.mjs";

const GROUPS = {
  attention: "Needs attention",
  acknowledged: "Dismissed · still outstanding",
  informational: "Expired · no action needed",
  comingUp: "Coming up",
  later: "Later and disabled",
};

export function header(admin, home) {
  return `<header><div class="brand"><ha-menu-button></ha-menu-button>
    <div><h1>Expiry Tracker</h1></div></div>
    ${admin && home ? button("add", "Add item", "plus", "primary") : ""}
  </header>`;
}

export function overviewView(settings, filters, mode) {
  return `<section class="overview" aria-label="Expiries">
    <div id="summary"></div>
    <div id="delivery">${deliveryView(settings)}</div>
    <div class="controls">
      <div class="toolbar">
        <label class="search">${icon("magnify")}<input type="search" aria-label="Search items" placeholder="${settings.is_admin ? "Name, alias or category" : "Name or category"}" data-filter="search" autocomplete="off"></label>
        ${button("filters", "Filters", "tune-variant", "secondary", 'aria-expanded="false" aria-controls="filters"')}
      </div>
      <div class="filters" id="filters" hidden>
        <label>Category<select data-filter="category">${categoryOptions(settings, filters)}</select></label>
        <label>Status<select data-filter="status">${options([["", "Any status"], ...Object.entries(STATUS_LABELS)], filters.status)}</select></label>
        <label>Tracking<select data-filter="enabled">${options(
          [
            ["", "All items"],
            ["true", "Enabled"],
            ["false", "Disabled"],
          ],
          filters.enabled,
        )}</select></label>
        <label>Sort by<select data-filter="sort">${options(
          [
            ["status", "Status"],
            ["expiry", "Expiry date"],
            ["name", "Name"],
            ["actionable", "Opening date"],
          ],
          filters.sort,
        )}</select></label>
        <label class="tick"><input data-filter="actionable" type="checkbox" ${filters.actionable ? "checked" : ""}>Needs attention</label>
        <label class="tick"><input data-filter="important" type="checkbox" ${filters.important ? "checked" : ""}>Important only</label>
        ${button("clear-filters", "Clear filters", "", "quiet")}
      </div>
      <div class="modes" role="group" aria-label="Display items">
        ${[
          ["cards", "Cards", "view-grid-outline"],
          ["timeline", "Timeline", "timeline-clock-outline"],
          ["archive", "Archive", "archive-outline"],
        ]
          .map(([value, label, symbol]) =>
            button("view-" + value, label, symbol, "quiet", `aria-pressed="${mode === value}"`),
          )
          .join("")}
      </div>
      <div id="list-meta"><span id="results-count" role="status" aria-live="polite"></span><span id="bulk"></span></div>
    </div>
    <div id="results" aria-busy="true"></div>
  </section>`;
}

export function categoryOptions(settings, filters) {
  // Moving the last matching item must not silently show "All categories"
  // while the list still filters on the previous category.
  const values = new Set(settings.categories);
  if (filters.category) values.add(filters.category);
  return options(
    [["", "All categories"], ...Array.from(values, (cat) => [cat, cat])],
    filters.category,
  );
}

export function summaryView(summary, locale, expanded = false) {
  const box = (
    row,
    heading,
    symbol,
    when,
  ) => `<button type="button" class="summary-item" ${row ? `data-open="${esc(row.id)}"` : "disabled"}>
    <span class="eyebrow">${icon(symbol)}${heading}</span>
    <strong>${esc(row?.name || "None scheduled")}</strong><span>${when || ""}</span>
  </button>`;
  const work = summary.next_actionable,
    next = summary.next;
  return `<div class="summary">
    <button type="button" class="metric" data-action="attention"><span>Needs attention</span><strong>${summary.attention}</strong></button>
    <button type="button" class="metric" data-action="urgent"><span>Urgent</span><strong>${summary.urgent}</strong></button>
    ${button("dates", "Next dates", "calendar-clock-outline", "quiet dates", `aria-expanded="${expanded}"`)}
    ${box(next, "Next expiry", "calendar-end", next && shortDate(next.expiry_date, locale))}
    ${box(work, "Next action", "calendar-start", work && (work.actionable ? "Ready now" : shortDate(work.actionable_date, locale)))}
  </div>`;
}

export function bulkView(count, visible, admin, mode) {
  if (!admin || mode === "archive" || !visible.length) return "";
  return `<div class="actions">
    ${button("select-visible", count === visible.length ? "Clear selection" : "Select shown", "checkbox-multiple-marked-outline", "quiet")}
    ${
      count
        ? `<strong>${count} selected</strong>
      ${button("bulk-enable", "Enable", "", "secondary")}
      ${button("bulk-disable", "Disable", "", "secondary")}
      ${button("bulk-close", "Archive", "archive-outline", "secondary")}`
        : ""
    }
  </div>`;
}

function quickAction(name, item, label, symbol, style = "secondary") {
  return `<button class="${style}" type="button" data-item-action="${name}" data-item-id="${esc(item.id)}" aria-label="${esc(label + " · " + item.name)}">${icon(symbol)}${esc(label)}</button>`;
}

function itemActive(item) {
  return item.enabled && !item.closed && !isPassiveItem(item);
}

function card(item, { admin, selected, mode, locale }) {
  const active = itemActive(item);
  const passive = isPassiveItem(item);
  const archive = mode === "archive";
  const timeline = mode === "timeline";
  const action = actionInfo(item);
  const select = admin && !archive;
  const when = relativeExpiry(item.days_until_expiry);
  const note = archive
    ? "Archived"
    : passive
      ? "Expiry only"
      : !item.enabled
        ? "Tracking paused"
        : !item.actionable && item.status === "urgent"
          ? "Urgent · opens " +
            formatActionableDate(item.actionable_mode, item.actionable_date, locale)
          : item.acknowledged
            ? "Still outstanding"
            : item.action_type === "custom"
              ? item.custom_action_label
              : action.label;
  return `<article class="item-card ${select ? "with-select" : ""} ${timeline ? "timeline-row" : ""} ${selected.has(item.id) ? "selected" : ""}" data-id="${esc(item.id)}">
    ${select ? `<label class="selection"><input type="checkbox" data-select-item="${esc(item.id)}" aria-label="Select ${esc(item.name)}" ${selected.has(item.id) ? "checked" : ""}></label>` : ""}
    <span class="category-icon">${itemIcon(item)}</span>
    <div class="item-content">
      <div class="item-title">${item.important ? `<span title="Important" aria-label="Important">${icon("star")}</span>` : ""}
        <button type="button" class="title-button" data-open="${esc(item.id)}">${esc(item.name)}</button>
      </div>
      <span class="meta">${esc(item.category)} · ${esc(note)}</span>
    </div>
    <div class="item-date">${badge(item)}<span>${shortDate(item.expiry_date, locale)}${item.days_until_expiry !== 0 ? " · " + esc(when) : ""}</span></div>
    ${
      admin && ((active && (item.requires_attention || item.acknowledged)) || archive)
        ? `<div class="quick-actions">
      ${
        archive
          ? quickAction("reopen", item, "Reopen", "archive-arrow-up-outline")
          : `${quickAction("renew", item, action.button, "check")}
        ${item.attention_stage ? quickAction("ack", item, item.acknowledged ? "Undo dismissal" : "Dismiss", "bell-off-outline", "quiet") : ""}`
      }
    </div>`
        : ""
    }
  </article>`;
}

export function resultView({
  model,
  collapsed,
  pagination,
  settings,
  summary,
  mode,
  locale,
  selected,
  filtered,
}) {
  const admin = settings.is_admin;
  const render = (item) => card(item, { admin, selected, mode, locale });
  if (!pagination.total) {
    const first = !summary.open && !summary.archived && !filtered && mode !== "archive";
    const title = first
      ? "Keep important dates in one place"
      : filtered
        ? "No items match these filters"
        : mode === "archive"
          ? "No archived items"
          : "No active items";
    const info = first
      ? "Track a document, subscription or warranty. Choose when you want to hear about it."
      : filtered
        ? "Try another search or clear the filters."
        : mode === "archive"
          ? "Items you archive will keep their dates and history here."
          : "Check the archive or return to cards to see disabled items.";
    return `<div class="empty surface">${icon(first ? "calendar-plus" : "calendar-search")}<h2>${title}</h2><p>${info}</p>
      ${filtered ? button("clear-filters", "Clear filters", "filter-off-outline", "secondary") : admin && first ? button("add", "Add your first item", "plus", "primary") : ""}</div>`;
  }
  const content =
    mode === "cards"
      ? Object.entries(model.groups)
          .map(([key, items]) => {
            if (!items.length) return "";
            const open = !collapsed.has(key);
            return `<section class="group ${key}">
      <h2><button type="button" class="group-title" data-group="${key}" aria-expanded="${open}">
        ${icon(open ? "chevron-down" : "chevron-right")}${GROUPS[key]}<span class="count">${items.length}</span>
      </button></h2>
      ${open ? items.map(render).join("") : ""}</section>`;
          })
          .join("")
      : `<section class="group ${mode}"><h2>${mode === "archive" ? "Archived items" : "Expiry timeline"}</h2>
    ${mode === "timeline" ? '<p class="hint">Enabled items in expiry order</p>' : ""}
    ${model.visible.map(render).join("")}</section>`;
  const pages =
    pagination.offset || pagination.has_more
      ? `<nav class="pagination" aria-label="Result pages">
    ${button("previous", "Previous", "chevron-left", "secondary", pagination.offset ? "" : "disabled")}
    <span>${pagination.offset + 1}–${pagination.offset + pagination.limit > pagination.total ? pagination.total : pagination.offset + pagination.limit} of ${pagination.total}</span>
    ${button("next", "Next", "chevron-right", "secondary", pagination.has_more ? "" : "disabled")}</nav>`
      : "";
  return content + pages;
}

function historyText(event, locale) {
  const at = (date) => formatDate(date, locale, true);
  switch (event.type) {
    case "renewed":
      return `${event.completion && event.completion !== "renew" ? "Completed" : "Renewed"} · ${at(event.previous_expiry_date)} → ${at(event.new_expiry_date)}`;
    case "closed":
      return event.completion === "cancel"
        ? "Cancelled and archived"
        : `Archived${event.reason ? " · " + event.reason : ""}`;
    case "reopened":
      return "Reopened";
    case "acknowledged":
      return `Dismissed ${event.stage || "current"} reminder`;
    case "acknowledgement_reset":
      return "Dismissal reset";
    default:
      return "Updated";
  }
}

export function detailView(item, settings, locale) {
  const active = itemActive(item);
  const admin = settings.is_admin;
  const passive = isPassiveItem(item);
  const action = actionInfo(item);
  const row = (name, value) => `<dt>${name}</dt><dd>${esc(value)}</dd>`;
  const warnings = (item.warning_thresholds || [])
    .map(
      (days) =>
        `<li>${esc(reminderLabel(days))} · ${shortDate(addDays(item.expiry_date, -days), locale)}</li>`,
    )
    .join("");
  return `<section class="detail">
    <div class="page-top">${button("back", "Back", "arrow-left", "quiet")}
      <div class="actions">
        ${admin && !item.closed ? button("edit", "Edit", "pencil-outline", "secondary") : ""}
        ${admin ? button("duplicate", "Duplicate", "content-copy", "quiet") : ""}
      </div>
    </div>
    <section class="surface">
      <div class="identity"><span class="category-icon">${itemIcon(item)}</span><div>${badge(item)}
        <h2>${esc(item.name)}</h2><span class="meta">${esc(item.category)}${item.important ? " · Important" : ""}</span></div></div>
      <dl>
        ${row("Expiry", formatDate(item.expiry_date, locale) + " · " + relativeExpiry(item.days_until_expiry))}
        ${item.closed ? row("Archived", formatDateTime(item.closed_at, locale)) + (item.closed_reason ? row("Reason", item.closed_reason) : "") : ""}
        ${
          passive
            ? row("Mode", "Expiry only")
            : row(
                "Action",
                item.action_type === "custom" ? item.custom_action_label : action.label,
              ) +
              row(
                "Opens",
                formatActionableDate(item.actionable_mode, item.actionable_date, locale),
              ) +
              row("Urgent from", formatDate(item.urgent_date, locale)) +
              (item.action_type === "cancel"
                ? ""
                : row("Renewal", recurrenceLabel(item.recurrence_months)))
        }
        ${item.acknowledged ? row("Reminder", "Dismissed for this stage. The action is still outstanding.") : ""}
        ${admin && item.aliases?.length ? row("Aliases", item.aliases.join("\n")) : ""}
        ${admin && item.notes ? row("Notes", item.notes) : ""}
      </dl>
      ${passive ? `<p class="hint">For reference only. Edit the item when the tracked expiry changes. No action or dismissal is needed.</p>` : ""}
      ${active && item.status === "urgent" && !item.actionable ? `<p class="caution preview">This item is urgent before its action window opens.</p>` : ""}
      ${
        admin
          ? `<div class="actions">
        ${active ? button("renew", action.button, "check", "primary") : ""}
        ${active && item.attention_stage ? button("ack", item.acknowledged ? "Undo dismissal" : "Dismiss", "bell-off-outline", "secondary") : ""}
        ${item.closed ? button("reopen", "Reopen", "archive-arrow-up-outline", "primary") : button("toggle", item.enabled ? "Disable" : "Enable", "", "secondary") + button("close", "Archive", "archive-outline", "secondary")}
        ${button("delete", "Delete", "delete-outline", "danger quiet")}</div>`
          : ""
      }
    </section>
    <section class="surface"><h3>${icon("bell-outline")}Tracking settings</h3>
      <dl>
        ${row("Tracking", item.closed ? "Archived" : item.enabled ? "Enabled" : "Disabled")}
        ${row("Expiry notification", item.notify_expiry ? "On" : "Off")}
        ${
          passive
            ? ""
            : row("Opening alert", item.notify_actionable ? "On" : "Off") +
              row("Urgent alert", item.notify_urgent ? "On" : "Off") +
              row(
                "Repeats",
                settings.capabilities.reminders_active
                  ? "Managed by Reminders"
                  : item.require_acknowledgement && item.repeat_until_acknowledged
                    ? `Every ${item.repeat_interval_hours} hours until dismissed`
                    : "Off",
              )
        }
        ${admin ? row("Assist", item.assist_shared ? (settings.capabilities.llm_read && item.enabled ? "Shared" : "Sharing paused") : "Private") + row("Individual sensor", item.expose_entity ? "On" : "Off") : ""}
      </dl>
      <h4>Advance warnings</h4>${warnings ? `<ul>${warnings}</ul>` : '<p class="hint">None</p>'}
      <div class="copy-id"><code>${esc(item.id)}</code>${button("copy-id", "Copy ID", "content-copy", "quiet")}</div>
    </section>
    ${
      admin
        ? `<section class="surface"><h3>${icon("history")}History</h3><ol class="history">
      ${[...(item.history || [])]
        .reverse()
        .map(
          (event) =>
            `<li><span>${esc(historyText(event, locale))}</span><time>${esc(formatDateTime(event.at, locale))}</time></li>`,
        )
        .join("")}
      <li><span>Created</span><time>${esc(formatDateTime(item.created_at, locale))}</time></li></ol></section>`
        : ""
    }
  </section>`;
}
