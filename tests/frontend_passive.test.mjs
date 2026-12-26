import assert from "node:assert/strict";
import test from "node:test";

import {
  detailView,
  resultView,
} from "../custom_components/expiry_tracker/frontend/expiry-tracker-panel.js";
import {
  display,
  blankItem,
} from "../custom_components/expiry_tracker/frontend/expiry-tracker-state.mjs";

const settings = { is_admin: true, capabilities: {} };
const sample = {
  ...blankItem(),
  id: "abc",
  name: "Travel pass",
  expiry_date: "2026-01-01",
  requires_action: false,
  days_until_expiry: -1,
  status: "expired",
  closed: false,
};

test("passive cards and timeline avoid renewal or dismissal language", () => {
  for (const mode of ["cards", "timeline"]) {
    const collapsed = new Set();
    const model = display([sample], mode, collapsed);
    const html = resultView({
      model,
      collapsed,
      pagination: { total: 1 },
      settings,
      mode,
      locale: "en",
      selected: new Set(),
    });
    assert.match(html, /Expiry only/);
    assert.doesNotMatch(html, /Renew|Dismiss|data-item-action=/);
    if (mode === "cards") assert.match(html, /Expired · no action needed/);
  }
});

test("passive details suppress action dates, repeat controls and completion buttons", () => {
  const html = detailView(sample, settings, "en");
  assert.match(html, /Expiry only/);
  assert.match(html, /No action or dismissal is needed/);
  assert.match(html, /Tracking settings/);
  assert.doesNotMatch(html, /data-action="(renew|ack)"|Urgent from|Repeats|Opening alert/);
});

test("future items and viewers cannot dismiss without an active authorized stage", () => {
  const future = { ...sample, requires_action: true, status: "valid", days_until_expiry: 300 };
  assert.doesNotMatch(detailView(future, settings, "en"), /data-action="ack"/);
  const due = { ...future, status: "urgent", attention_stage: "urgent" };
  assert.match(detailView(due, settings, "en"), /data-action="ack"/);
  assert.doesNotMatch(
    detailView(due, { ...settings, is_admin: false }, "en"),
    /data-action="(ack|renew|edit|delete)"/,
  );
});

test("archive shows dates relative to today, history, and reopen", () => {
  const html = detailView({ ...sample, closed: true, days_until_expiry: 83 }, settings, "en");
  assert.match(html, /83 days left/);
  assert.doesNotMatch(html, /Expired/);
  assert.match(html, /History/);
  assert.match(html, /data-action="reopen"/);
});
