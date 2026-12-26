import { formatDate, STATUS_LABELS } from "./expiry-tracker-helpers.mjs";

const ICONS = {
  "Identity/document": "passport",
  Vehicle: "car",
  Insurance: "shield-check",
  Medical: "medical-bag",
  Professional: "certificate",
  Pet: "paw",
  Financial: "cash-clock",
  Home: "home-clock",
  "Subscription/service": "web-clock",
  Warranty: "tools",
};

export const esc = (value) =>
  String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");

export const icon = (name) => `<ha-icon aria-hidden="true" icon="mdi:${esc(name)}"></ha-icon>`;
export const itemIcon = (item) =>
  icon(Object.hasOwn(ICONS, item.category) ? ICONS[item.category] : "calendar-clock");
export const button = (action, label, symbol = "", style = "", extra = "") =>
  `<button type="button" class="${style}" data-action="${action}" ${extra}>${symbol ? icon(symbol) : ""}${esc(label)}</button>`;

export const options = (entries, current) =>
  entries
    .map(
      ([value, label]) =>
        `<option value="${esc(value)}" ${String(value) === String(current) ? "selected" : ""}>${esc(label)}</option>`,
    )
    .join("");

export function badge(item) {
  const label = item.closed
    ? "Archived"
    : !item.enabled
      ? "Disabled"
      : item.acknowledged
        ? "Dismissed"
        : item.days_until_expiry === 0
          ? "Expires today"
          : STATUS_LABELS[item.status] || "Tracked";
  const tone = item.closed || !item.enabled || item.acknowledged ? "muted" : item.status;
  return `<span class="badge ${esc(tone)}">${esc(label)}</span>`;
}

export function shortDate(value, locale) {
  return esc(formatDate(value, locale, true));
}

const NATIVE = {
  unconfigured: "No notification service configured",
  unavailable: "The notification service is unavailable",
  missing_target: "Choose a notify entity in Options",
  target_unavailable: "The notify entity is missing or unavailable",
  failed: "Last notification failed. Check the service and target",
  ready: "Built-in notifications ready",
};

export function delivery(settings) {
  const caps = settings.capabilities || {};
  const native = NATIVE[caps.native_status] || "Checking delivery";
  const requested = settings.options?.use_reminders;
  if (caps.cleanup_pending)
    return {
      warning: true,
      title: "Retrying Reminders cleanup",
      info: "Some previously scheduled alerts may still arrive until cleanup succeeds.",
    };
  if (caps.reminders_active && caps.reminders_failed)
    return {
      warning: true,
      title: `Retrying ${caps.reminders_failed} item(s) in Reminders`,
      info: `Other items still use Reminders. Fallback status — ${native.toLowerCase()}.`,
    };
  if (caps.reminders_active)
    return {
      warning: false,
      title: "Delivered by Reminders",
      info: `Reminders manages delivery and escalation. Built-in fallback — ${native.toLowerCase()}.`,
    };
  if (requested)
    return {
      warning: true,
      title: "Retrying Reminders",
      info: `Built-in fallback — ${native.toLowerCase()}. Recovery runs every five minutes.`,
    };
  return {
    warning: caps.native_status !== "ready",
    title: native,
    info:
      caps.native_status === "ready"
        ? "Hourly checks send alerts to the destination saved in Options."
        : "Open Expiry Tracker in Settings → Devices & services to configure delivery.",
  };
}

export function deliveryView(settings) {
  if (!settings.is_admin) return "";
  const caps = settings.capabilities;
  const { warning, title, info } = delivery(settings);
  const requested = Boolean(settings.options.use_reminders);
  const test = ["ready", "failed"].includes(caps.native_status);
  return `${caps.storage_error ? `<p class="caution preview" role="alert">The last save could not be verified. Check free space and Home Assistant logs, then review the item before retrying.</p>` : ""}
  <details class="delivery ${warning ? "caution" : ""}">
    <summary>${icon(warning ? "bell-alert-outline" : "bell-check-outline")}<strong>${esc(title)}</strong>${icon("chevron-down")}</summary>
    <div class="delivery-body">
      <span>${esc(info)}</span>
      <div class="actions">
        ${caps.reminders_available || requested ? `<label class="tick"><input type="checkbox" data-use-reminders ${requested ? "checked" : ""}>Use Reminders</label>` : ""}
        ${test ? button("test-delivery", requested ? "Test built-in fallback" : "Send test", "send-outline", "quiet") : ""}
        <a href="/config/integrations/integration/expiry_tracker">Open settings ${icon("open-in-new")}</a>
      </div>
    </div>
  </details>`;
}
