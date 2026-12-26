import assert from "node:assert/strict";
import test from "node:test";

import {
  delivery,
  deliveryView,
} from "../custom_components/expiry_tracker/frontend/expiry-tracker-ui.mjs";
import { editorView } from "../custom_components/expiry_tracker/frontend/expiry-tracker-editor.js";
import { waitForDelivery } from "../custom_components/expiry_tracker/frontend/expiry-tracker-state.mjs";

function settings(caps = {}, admin = true, reminders = false) {
  return {
    categories: [],
    is_admin: admin,
    options: { use_reminders: reminders },
    capabilities: {
      reminders_available: true,
      native_status: "ready",
      reminders_active: reminders,
      delivery_backend: reminders ? "reminders" : "native",
      ...caps,
    },
  };
}

test("delivery view is admin-only and only offers available actions", () => {
  assert.equal(deliveryView(settings({}, false)), "");
  assert.doesNotMatch(deliveryView(settings({ reminders_available: false })), /data-use-reminders/);
  const inactive = deliveryView(settings({ native_status: "unconfigured" }));
  assert.match(inactive, /No notification service configured/);
  assert.doesNotMatch(inactive, /test-delivery/);
  assert.match(deliveryView(settings()), /test-delivery/);
  assert.match(deliveryView(settings({ storage_error: true })), /last save could not be verified/);
  assert.match(deliveryView(settings({}, true, true)), /Delivered by Reminders/);
  assert.equal(delivery(settings({ reminders_failed: 1 }, true, true)).warning, true);
  assert.match(delivery(settings({ cleanup_pending: true })).title, /cleanup/);
  for (const native_status of ["unavailable", "missing_target", "failed"]) {
    assert.equal(delivery(settings({ native_status })).warning, true);
  }
});

test("global controls stay out of forms, Reminders retains milestones and hides native repeats", () => {
  const native = editorView(settings(), true);
  const companion = editorView(settings({}, true, true), true);
  for (const form of [native, companion]) {
    assert.doesNotMatch(form, /data-use-reminders/);
    for (const field of [
      "warning_thresholds",
      "notify_actionable",
      "notify_urgent",
      "notify_expiry",
      "urgent_days_before",
    ]) {
      assert.ok(form.includes(`name="${field}"`));
    }
  }
  assert.match(companion, /Delivered by Reminders/);
  assert.match(native, /Built-in notifications ready/);
  assert.match(native, /repeat_interval_hours/);
  assert.doesNotMatch(companion, /repeat_interval_hours/);
});

test("switch waits for both the saved setting and a working backend, tolerating reload", async () => {
  let t = 0,
    step = 0;
  const delays = [];
  const result = await waitForDelivery(
    async (command) => {
      assert.equal(command, "settings");
      if (step++ === 0) throw new Error("reloading");
      if (step === 2) return settings();
      if (step === 3) return settings({ delivery_backend: "native" }, true, true);
      return settings({}, true, true);
    },
    true,
    {
      now: () => t,
      wait: (ms) => {
        t += ms;
        delays.push(ms);
      },
    },
  );
  assert.equal(result.capabilities.delivery_backend, "reminders");
  assert.deepEqual(delays, [200, 300, 450]);
});

test("a missing backend times out with a clear recovery message", async () => {
  let t = 0;
  await assert.rejects(
    waitForDelivery(async () => settings(), true, {
      now: () => t,
      wait: (ms) => {
        assert.ok(ms <= 1500);
        t += ms;
      },
    }),
    /still reconnecting/,
  );
  assert.ok(t >= 30000);
});
