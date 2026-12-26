import {
  groupItems,
  normalizeReminderThresholds,
  parseLocalDate,
} from "./expiry-tracker-helpers.mjs";
import { selectedItems, timelineRows } from "./expiry-tracker-dashboard-helpers.mjs";

export const PAGE_SIZE = 100;
export const FILTERS = Object.freeze({
  search: "",
  category: "",
  status: "",
  enabled: "",
  actionable: false,
  important: false,
  sort: "status",
});

export function listRequest(filters, view, offset) {
  const timeline = view === "timeline";
  return {
    closed: view === "archive",
    limit: PAGE_SIZE,
    offset,
    sort: timeline ? "expiry" : filters.sort,
    actionable_only: filters.actionable,
    important_only: filters.important,
    ...(filters.category && { category: filters.category }),
    ...(filters.status && { status: filters.status }),
    ...(filters.search.trim() && { search: filters.search.trim() }),
    ...(timeline
      ? { enabled: true }
      : filters.enabled
        ? { enabled: filters.enabled === "true" }
        : {}),
  };
}

// Rendering, selection and execution all use the same ordered set.
export function display(items, view, collapsed) {
  if (view === "timeline") return { visible: timelineRows(items) };
  if (view === "archive") return { visible: items.filter((item) => item.closed) };
  const groups = groupItems(items);
  const visible = Object.entries(groups).flatMap(([group, rows]) =>
    collapsed.has(group) ? [] : rows,
  );
  return { groups, visible };
}

export function pruneSelection(visible, selected) {
  return new Set(selectedItems(visible, selected).map((item) => item.id));
}

export function blankItem(options = {}) {
  return {
    name: "",
    expiry_date: "",
    aliases: [],
    category: "Other",
    notes: null,
    enabled: true,
    important: false,
    requires_action: true,
    action_type: "renew",
    custom_action_label: null,
    actionable_mode: "offset",
    actionable_offset_value: 30,
    actionable_offset_unit: "days",
    actionable_from: null,
    warning_thresholds: options.default_warning_thresholds ?? [180, 90, 30, 7, 1],
    urgent_days_before: options.default_urgent_days ?? 7,
    notify_actionable: true,
    notify_urgent: true,
    notify_expiry: true,
    require_acknowledgement: false,
    repeat_until_acknowledged: false,
    repeat_interval_hours: 24,
    recurrence_months: null,
    expose_entity: false,
    assist_shared: false,
  };
}

export const PERIODS = [1, 3, 6, 12, 24, 36, 60, 120];

export function draftFor(item) {
  const draft = Object.fromEntries(Object.keys(blankItem()).map((key) => [key, item[key] ?? ""]));
  draft.aliases = (item.aliases || []).join("\n");
  draft.warning_thresholds = (item.warning_thresholds || []).join(", ");
  draft.recurrence = !item.recurrence_months
    ? ""
    : PERIODS.includes(item.recurrence_months)
      ? String(item.recurrence_months)
      : "custom";
  draft.repeat = Boolean(item.require_acknowledgement && item.repeat_until_acknowledged);
  return draft;
}

export function fieldError(field, message) {
  return Object.assign(new Error(message), { field });
}

function integer(draft, field, min, max) {
  const raw = String(draft[field]).trim();
  const number = Number(raw);
  if (!/^\d+$/.test(raw) || number < min || number > max) {
    throw fieldError(field, `Enter a whole number between ${min} and ${max}.`);
  }
  return number;
}

export function thresholds(value) {
  const values = value.trim() ? value.split(",").map((part) => part.trim()) : [];
  if (values.some((v) => !/^\d+$/.test(v) || Number(v) > 36500)) {
    throw fieldError(
      "warning_thresholds",
      "Enter whole days from 0 to 36500, separated by commas.",
    );
  }
  return normalizeReminderThresholds(values);
}

export function formValues(draft, original, native = true) {
  if (!draft.name.trim()) throw fieldError("name", "Enter an item name.");
  if (!parseLocalDate(draft.expiry_date) || draft.expiry_date >= "9999-12-31") {
    throw fieldError("expiry_date", "Choose an expiry date before 31 December 9999.");
  }
  if (!draft.category.trim()) throw fieldError("category", "Choose or enter a category.");
  const value = {
    name: draft.name.trim(),
    expiry_date: draft.expiry_date,
    category: draft.category.trim(),
    aliases: draft.aliases
      .split(/\r?\n/)
      .map((v) => v.trim())
      .filter(Boolean),
    notes: draft.notes.trim() || null,
    enabled: draft.enabled,
    important: draft.important,
    requires_action: draft.requires_action,
    assist_shared: draft.assist_shared,
    expose_entity: draft.expose_entity,
    notify_expiry: draft.notify_expiry,
    warning_thresholds: thresholds(draft.warning_thresholds),
  };
  if (!draft.requires_action) {
    if (
      original?.actionable_mode === "date" &&
      (original.requires_action || draft.expiry_date < original.actionable_from)
    ) {
      Object.assign(value, { actionable_mode: "offset", actionable_from: null });
    }
    return value;
  }
  value.action_type = draft.action_type;
  if (value.action_type === "custom") {
    if (!draft.custom_action_label.trim())
      throw fieldError("custom_action_label", "Enter the custom action label.");
    value.custom_action_label = draft.custom_action_label.trim();
  }
  value.actionable_mode = draft.actionable_mode;
  if (draft.actionable_mode === "date") {
    if (!parseLocalDate(draft.actionable_from))
      throw fieldError("actionable_from", "Choose the date you can start dealing with this item.");
    if (draft.actionable_from > draft.expiry_date)
      throw fieldError("actionable_from", "Choose an opening date on or before the expiry.");
    value.actionable_from = draft.actionable_from;
  } else {
    if (original?.actionable_from) value.actionable_from = null;
    if (draft.actionable_mode === "offset") {
      value.actionable_offset_value = integer(draft, "actionable_offset_value", 0, 36500);
      value.actionable_offset_unit = draft.actionable_offset_unit;
    }
  }
  value.urgent_days_before = integer(draft, "urgent_days_before", 0, 36500);
  value.notify_actionable = draft.notify_actionable;
  value.notify_urgent = draft.notify_urgent;
  if (draft.action_type !== "cancel") {
    value.recurrence_months =
      draft.recurrence === "custom"
        ? integer(draft, "recurrence_months", 1, 1200)
        : Number(draft.recurrence) || null;
  }
  if (native) {
    // Preserve inconsistent legacy flags unless the user deliberately changes this control.
    const wasRepeating = Boolean(
      original?.require_acknowledgement && original?.repeat_until_acknowledged,
    );
    if (!original || draft.repeat !== wasRepeating) {
      value.require_acknowledgement = draft.repeat;
      value.repeat_until_acknowledged = draft.repeat;
    }
    if (draft.repeat)
      value.repeat_interval_hours = integer(draft, "repeat_interval_hours", 1, 8760);
  }
  return value;
}

const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export function changedFields(original, value) {
  return Object.fromEntries(
    Object.entries(value).filter(([key, val]) => !equal(original[key], val)),
  );
}

const RELATED = [
  [
    "expiry_date",
    "requires_action",
    "actionable_mode",
    "actionable_offset_value",
    "actionable_offset_unit",
    "actionable_from",
    "recurrence_months",
    "urgent_days_before",
    "action_type",
  ],
  ["action_type", "custom_action_label"],
  ["require_acknowledgement", "repeat_until_acknowledged", "repeat_interval_hours"],
];

export function canRebase(base, patch, latest) {
  if (!latest || base.id !== latest.id || base.closed !== latest.closed || latest.closed)
    return false;
  const keys = new Set(Object.keys(patch));
  for (const fields of RELATED) {
    if (fields.some((key) => keys.has(key))) fields.forEach((key) => keys.add(key));
  }
  return [...keys].every(
    (key) => equal(base[key], latest[key]) || (key in patch && equal(patch[key], latest[key])),
  );
}

export async function savePatch(call, base, changes) {
  if (!Object.keys(changes).length) return call("get", { item_id: base.id });
  const apply = (revision) =>
    call("update", { item_id: base.id, expected_revision: revision, ...changes });
  try {
    return await apply(base.revision);
  } catch (error) {
    if (error.code !== "conflict") throw error;
    const latest = await call("get", { item_id: base.id });
    if (!canRebase(base, changes, latest))
      throw Object.assign(new Error(error.message), { code: "conflict", latest });
    return apply(latest.revision);
  }
}

export function batchTargets(visible, selected, action) {
  return selectedItems(visible, selected).filter(
    (item) => !item.closed && (action === "close" || item.enabled !== (action === "enable")),
  );
}

export async function runBatch(call, items, action) {
  const succeeded = [],
    failed = [];
  for (const item of items) {
    const target = { item_id: item.id, expected_revision: item.revision };
    try {
      const updated =
        action === "close" || action === "reopen"
          ? await call(action, target)
          : await call("update", { ...target, enabled: action === "enable" });
      succeeded.push(updated);
    } catch (error) {
      failed.push({ item, error });
    }
  }
  return { succeeded, failed };
}

export async function waitForDelivery(
  call,
  requested,
  { now = () => Date.now(), wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms)) } = {},
) {
  const deadline = now() + 30000;
  let delay = 200,
    lastError;
  while (now() < deadline) {
    try {
      const settings = await call("settings");
      const active =
        settings.capabilities?.delivery_backend === (requested ? "reminders" : "native");
      if (Boolean(settings.options.use_reminders) === requested && active) return settings;
      lastError = null;
    } catch (error) {
      lastError = error;
    }
    await wait(delay);
    delay = Math.min(Math.round(delay * 1.5), 1500);
  }
  throw (
    lastError ||
    new Error(
      "The new setting is saved. Delivery is still reconnecting. Check its status before retrying.",
    )
  );
}
