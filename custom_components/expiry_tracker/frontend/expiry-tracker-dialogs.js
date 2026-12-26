import { formatDate, formatActionableDate } from "./expiry-tracker-helpers.mjs";
import { actionInfo } from "./expiry-tracker-workflow-helpers.mjs";
import { button, esc, icon } from "./expiry-tracker-ui.mjs";

const names = (items) =>
  `<ul class="affected">${items.map((item) => `<li>${esc(item.name)} <span class="hint">${esc(item.expiry_date)}</span></li>`).join("")}</ul>`;

function proposalView(proposal) {
  const change = proposal.action;
  const name = proposal.before?.name || proposal.after?.name;
  const label = {
    add_item: "Add item",
    edit_item: "Save changes",
    remove_item: "Delete permanently",
  }[change];
  const record = proposal.before || proposal.after;
  const previous = proposal.previous || {};
  const display = (value) => {
    if (typeof value === "boolean") return value ? "Yes" : "No";
    if (Array.isArray(value)) return value.length ? esc(value.join(", ")) : "None";
    return esc(value ?? "None");
  };
  const fields = Object.entries(proposal.changes)
    .map(
      ([field, value]) =>
        `<dt>${esc(field.replaceAll("_", " "))}</dt><dd>${Object.hasOwn(previous, field) ? `${display(previous[field])} → ` : ""}${display(value)}</dd>`,
    )
    .join("");
  return {
    title: "Review Assist request",
    label,
    danger: proposal.permanent,
    content: `<p><strong>${esc(name)}</strong> · ${esc(record.category)} · ${esc(record.expiry_date)}</p>
      ${proposal.before ? `<code>${esc(record.id)}</code>` : ""}
      ${proposal.resets_dismissal ? "<p>This change will reset the current dismissal. You may receive another reminder.</p>" : ""}
      ${proposal.permanent ? "<p>This permanently removes the item and all its history.</p>" : `<dl>${fields}</dl>`}
      ${change === "add_item" ? "<p>This item will be shared with Assist.</p>" : ""}
      <p class="hint">Only approve this if you requested the change. The preview expires after five minutes.</p>`,
  };
}

function dialogContent(modal, locale) {
  const item = modal.item;
  const title = item?.name;
  const label = { enable: "Enable", disable: "Disable", close: "Archive", reopen: "Reopen" }[
    modal.operation
  ];
  switch (modal.type) {
    case "renew": {
      const action = actionInfo(item);
      if (item.action_type === "cancel")
        return {
          title: "Confirm cancellation",
          label: "Mark as cancelled",
          content: `<p>Archive <strong>${esc(title)}</strong> and record this cancellation as completed?</p>`,
        };
      return {
        title: action.button,
        label: "Confirm new date",
        renewal: true,
        content: `<p><strong>${esc(title)}</strong> · Current expiry ${esc(formatDate(item.expiry_date, locale))}</p>
          <label>New expiry date<input type="date" name="new_expiry_date" required max="9999-12-30" min="0001-01-01"></label>
          ${
            item.actionable_mode === "date"
              ? `<label>New opening date <span class="hint">Leave blank to keep the current number of days before expiry.</span>
            <input type="date" min="0001-01-01" name="new_actionable_from"></label>`
              : ""
          }
          <div class="preview" data-renew-preview aria-live="polite">Choose a date to preview the next cycle.</div>
          <label class="tick caution" data-historical hidden><input type="checkbox" name="historical">This date is today or earlier. Record it anyway.</label>`,
      };
    }
    case "ack":
      return {
        title: item.acknowledged ? "Undo dismissal" : "Dismiss this reminder?",
        label: item.acknowledged ? "Undo dismissal" : "Dismiss",
        content: `<p>${esc(title)} · ${esc(item.attention_stage)}</p>
        <p>${item.acknowledged ? "Restore attention for this stage." : "Silence only this stage. A later stage can alert you again. This does not complete the action."}</p>`,
      };
    case "delete":
      return {
        title: "Delete permanently?",
        label: "Delete permanently",
        danger: true,
        content: `<p>Remove <strong>${esc(title)}</strong> and its entire history? This cannot be undone.</p>`,
      };
    case "close":
      return {
        title: "Archive item?",
        label: "Archive",
        content: `<p>Stop tracking <strong>${esc(title)}</strong> but keep its history. You can reopen it later.</p><label>Reason (optional)<textarea name="reason" maxlength="4000" rows="2"></textarea></label>`,
      };
    case "bulk":
      return {
        title: `${label} ${modal.items.length} item${modal.items.length === 1 ? "" : "s"}?`,
        label,
        content: `${names(modal.items)}<p>${modal.operation === "enable" ? "These items will be tracked again." : "These items will stop sending reminders."}</p>`,
      };
    case "discard":
      return {
        title: "Discard unsaved changes?",
        label: "Discard changes",
        danger: true,
        content: "<p>Your draft will be lost.</p>",
        cancel: "Keep editing",
      };
    case "proposal":
      return proposalView(modal.proposal);
    default:
      throw new Error("Unrecognized action");
  }
}

export function dialogView(modal, locale) {
  const { title, content, label, danger, cancel, renewal } = dialogContent(modal, locale);
  return `<dialog data-dialog aria-labelledby="modal-heading">
    <form id="modal-form">
      <h2 id="modal-heading">${esc(title)}</h2>
      ${content}
      <div role="alert" class="inline-error" hidden></div>
      <div class="actions">
        ${button("close-modal", cancel || (modal.type === "proposal" ? "Decline" : "Cancel"), "", "secondary")}
        <button type="submit" class="primary ${danger ? "destructive" : ""}" ${renewal ? "disabled" : ""} data-action="confirm-${modal.type}">${icon("check")}${esc(label)}</button>
      </div>
    </form>
  </dialog>`;
}

export function renewalSummary(item, preview, locale) {
  const dates = [
    `Opens ${formatActionableDate(item.actionable_mode, preview.actionable_date, locale)}`,
    `Urgent ${formatDate(preview.urgent_date, locale, true)}`,
  ];
  if (preview.warning_dates.length)
    dates.push(
      "Warnings · " + preview.warning_dates.map((day) => formatDate(day, locale, true)).join(", "),
    );
  if (preview.historical) dates.push("This cycle will not have a future expiry.");
  return dates.join("\n");
}
