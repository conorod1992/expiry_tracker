import {
  addDays,
  calculateActionDate,
  formatDate,
  parseLocalDate,
  recurrenceLabel,
  reminderLabel,
} from "./expiry-tracker-helpers.mjs";
import { configurationWarnings } from "./expiry-tracker-dashboard-helpers.mjs";
import { ACTION_TYPES } from "./expiry-tracker-workflow-helpers.mjs";
import { button, delivery, esc, icon, options } from "./expiry-tracker-ui.mjs";
import { PERIODS, thresholds } from "./expiry-tracker-state.mjs";

const presets = [365, 180, 90, 60, 30, 14, 7, 3, 1, 0];
const tick = (name, label) =>
  `<label class="tick"><input name="${name}" type="checkbox">${label}</label>`;
const num = (name, label, min = 0, max = 36500) =>
  `<label>${label}<input type="number" inputmode="numeric" name="${name}" min="${min}" max="${max}" step="1"></label>`;
const select = (name, label, values) =>
  `<label>${label}<select name="${name}">${options(values)}</select></label>`;
const openingModes = [
  ["offset", "Before expiry"],
  ["date", "On a specific date"],
  ["immediate", "Any time"],
];
const recurrence = [
  ["", "Enter a date each time"],
  ...PERIODS.map((n) => [n, recurrenceLabel(n)]),
  ["custom", "Custom months"],
];

export function editorView(settings, editing) {
  const active = settings.capabilities.reminders_active;
  const sharing = settings.capabilities.llm_read;
  return `<form id="item-form" class="editor" novalidate>
    <div class="page-top">
      ${button("back", "Back", "arrow-left", "quiet")}
      <h2>${editing ? "Edit item" : "Add item"}</h2>
    </div>
    <div class="editor-banner" hidden role="status"></div>
    <section class="surface">
      <h3>${icon("calendar-blank-outline")}What are you tracking?</h3>
      <div class="fields">
        <label class="wide">Name<input required name="name" maxlength="120" autocomplete="off" placeholder="e.g. Driving licence"></label>
        <label>Expiry date<input required name="expiry_date" type="date" min="0001-01-01" max="9999-12-30"></label>
        <label>Category<input required list="categories" name="category" maxlength="120" autocomplete="off"></label>
        <datalist id="categories">${settings.categories.map((cat) => `<option value="${esc(cat)}"></option>`).join("")}</datalist>
        <label class="wide">Tracking mode
          <select name="requires_action">
            <option value="true">Track expiry and an action</option>
            <option value="false">Track expiry only</option>
          </select>
        </label>
        <div class="wide inline-options">${tick("important", "Important")}${tick("enabled", "Enabled")}</div>
        <label class="wide">Notes <span class="hint">Only administrators can view these in the panel.</span>
          <textarea name="notes" rows="3" maxlength="4000"></textarea></label>
      </div>
    </section>
    <section class="surface" data-when="active">
      <h3>${icon("calendar-start")}Action and renewal</h3>
      <div class="fields">
        ${select("action_type", "Action", ACTION_TYPES)}
        <label data-when="custom">Custom action label<input name="custom_action_label" maxlength="80" placeholder="e.g. Inspected"></label>
        ${select("actionable_mode", "When can you start?", openingModes)}
        <label data-when="fixed">Opening date<input type="date" name="actionable_from" min="0001-01-01"></label>
        <div class="fields wide" data-when="offset">
          ${num("actionable_offset_value", "Start this long before expiry")}
          ${select("actionable_offset_unit", "Unit", [
            ["days", "Days"],
            ["months", "Calendar months"],
          ])}
        </div>
        ${num("urgent_days_before", "Days before expiry to mark urgent")}
        <div data-when="renewal">${select("recurrence", "Suggested renewal interval", recurrence)}</div>
        <div data-when="months">${num("recurrence_months", "Custom months", 1, 1200)}</div>
      </div>
      <p class="hint" data-when="renewal">You confirm each new expiry. A suggested interval never renews the item automatically.</p>
      <p class="hint" data-when="cancel">Marking a cancellation complete will archive this item.</p>
      <div class="preview" data-action-preview aria-live="polite"></div>
    </section>
    <section class="surface">
      <h3>${icon("bell-outline")}Reminders</h3>
      <p class="hint">${esc(delivery(settings).title)}. Change delivery on the dashboard.</p>
      <label>Advance warning days
        <span class="hint">Use a comma-separated list or the shortcuts below. Clear the list to turn off warnings.</span>
        <input name="warning_thresholds" placeholder="30, 7, 1" autocomplete="off">
      </label>
      <div class="presets">${presets.map((n) => `<button type="button" class="quiet" data-preset="${n}" aria-pressed="false" title="${esc(reminderLabel(n))}">${n ? n + (n === 1 ? " day" : " days") : "Expiry day"}</button>`).join("")}</div>
      <div data-warning-preview class="hint warning-dates"></div>
      <div class="inline-options" data-when="active">
        ${tick("notify_actionable", "When action opens")}
        ${tick("notify_urgent", "When urgent")}
      </div>
      ${tick("notify_expiry", "On the expiry date")}
      <div data-when="active">
        ${
          active
            ? `<p class="hint">Reminders manages repeats and dismissals.</p>`
            : `<div class="native-controls">${tick("repeat", "Repeat until dismissed")}
            <div data-when="repeat">${num("repeat_interval_hours", "Hours between repeats", 1, 8760)}</div>
          </div>`
        }
      </div>
      <p class="hint" data-when="passive">Track the expiry with warnings and a final notification. No action or dismissal is needed.</p>
    </section>
    <section class="surface">
      <h3>${icon("share-variant-outline")}Search and sharing</h3>
      <label>Aliases <span class="hint">Enter one per line. Commas stay part of the alias.</span><textarea rows="2" name="aliases"></textarea></label>
      ${tick("expose_entity", "Create an individual sensor")}
      ${tick("assist_shared", "Share this item with Assist")}
      <p class="hint">${sharing ? "Assist can search this item by name, category and aliases. Signed-in users can ask about its dates and status. Notes and history stay private." : "Assist access is off in Options. This choice takes effect if it is enabled later."}</p>
      ${settings.capabilities.llm_mutation ? `<p class="hint">Administrators can also propose changes to shared items through the management API.</p>` : ""}
    </section>
    <div class="form-actions"><div class="inline-error" hidden role="alert"></div>
      <div class="actions">${button("back", "Cancel", "", "quiet")}
        <button class="primary" type="submit">${icon("check")}${editing ? "Save changes" : "Save item"}</button></div>
    </div>
  </form>`;
}

// User-entered values are assigned to properties after creating the controls.
export function bindValues(form, draft) {
  for (const field of form.querySelectorAll("input,select,textarea")) {
    if (!field.name || !(field.name in draft)) continue;
    if (field.type === "checkbox") field.checked = Boolean(draft[field.name]);
    else field.value = String(draft[field.name] ?? "");
  }
}

export function updateDraft(draft, control) {
  if (!control.name) return;
  if (control.type === "checkbox") draft[control.name] = control.checked;
  else if (control.name === "requires_action") draft.requires_action = control.value === "true";
  else draft[control.name] = control.value;
}

export function updateConditions(form, draft, locale) {
  const active = draft.requires_action;
  const rules = {
    active,
    passive: !active,
    offset: draft.actionable_mode === "offset",
    fixed: draft.actionable_mode === "date",
    custom: draft.action_type === "custom",
    renewal: draft.action_type !== "cancel",
    cancel: draft.action_type === "cancel",
    months: draft.recurrence === "custom" && draft.action_type !== "cancel",
    repeat: draft.repeat,
  };
  for (const section of form.querySelectorAll("[data-when]"))
    section.hidden = !rules[section.dataset.when];
  for (const control of form.querySelectorAll("input,select,textarea"))
    control.disabled = Boolean(control.closest("[hidden]"));
  form.querySelector("[name=actionable_from]").max = draft.expiry_date || "9999-12-30";
  const expiry = parseLocalDate(draft.expiry_date) && draft.expiry_date;
  const opening = calculateActionDate(
    expiry,
    draft.actionable_mode,
    draft.actionable_offset_value,
    draft.actionable_offset_unit,
    draft.actionable_from,
  );
  const urgent = expiry && addDays(expiry, -Number(draft.urgent_days_before));
  const banner = form.querySelector("[data-action-preview]");
  const warnings = configurationWarnings({
    expiryDate: expiry,
    actionableDate: opening === "anytime" ? "" : opening,
    urgentDate: urgent,
  });
  banner.classList.toggle("caution", Boolean(warnings.length));
  banner.textContent = expiry
    ? [
        `Opens ${opening === "anytime" ? "any time" : formatDate(opening, locale, true)}`,
        `Urgent ${formatDate(urgent, locale, true)}`,
        ...warnings,
      ].join(" · ")
    : "Choose the expiry date to preview your schedule.";
  const warningPreview = form.querySelector("[data-warning-preview]");
  let days = [];
  try {
    days = thresholds(draft.warning_thresholds);
    warningPreview.innerHTML = days.length
      ? days
          .map(
            (d) =>
              `<span>${esc(reminderLabel(d))}${expiry ? " · " + esc(formatDate(addDays(expiry, -d), locale, true)) : ""}</span>`,
          )
          .join("")
      : "No advance warnings";
  } catch (error) {
    warningPreview.textContent = error.message;
  }
  for (const button of form.querySelectorAll("[data-preset]")) {
    button.setAttribute("aria-pressed", String(days.includes(Number(button.dataset.preset))));
  }
}
