import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { dialogView } from "../custom_components/expiry_tracker/frontend/expiry-tracker-dialogs.js";
import { esc } from "../custom_components/expiry_tracker/frontend/expiry-tracker-ui.mjs";
import {
  blankItem,
  draftFor,
  formValues,
  changedFields,
  savePatch,
  canRebase,
  batchTargets,
  display,
  pruneSelection,
  runBatch,
  listRequest,
  FILTERS,
} from "../custom_components/expiry_tracker/frontend/expiry-tracker-state.mjs";

const record = {
  ...blankItem(),
  id: "test",
  revision: 5,
  name: 'A "quoted" & <tag> 緑',
  expiry_date: "2027-10-10",
  aliases: ["A, B", 'C "D"'],
  notes: "One\ntwo",
  recurrence_months: 17,
  action_type: "custom",
  custom_action_label: 'Check "quotes"',
};

test("frontend cache busting versions the static root used by every relative import", async () => {
  const base = new URL("../custom_components/expiry_tracker/", import.meta.url);
  const constSource = await readFile(new URL("const.py", base), "utf8");
  const setupSource = await readFile(new URL("__init__.py", base), "utf8");
  assert.match(constSource, /PANEL_STATIC_URL: Final = f"\/expiry_tracker_static\/\{VERSION\}"/);
  assert.match(setupSource, /StaticPathConfig\(PANEL_STATIC_URL, str\(path\), True\)/);
  assert.match(setupSource, /module_url=f"\{PANEL_STATIC_URL\}\/expiry-tracker-dashboard\.js"/);
});

test("quoting, commas, custom periods and defaults survive unrelated edits", () => {
  assert.equal(esc(record.name), "A &quot;quoted&quot; &amp; &lt;tag&gt; 緑");
  for (const recurrence_months of [null, 1, 6, 12, 17, 1200]) {
    const item = { ...record, recurrence_months };
    const draft = draftFor(item);
    assert.deepEqual(changedFields(item, formValues(draft, item)), {});
    draft.notes = "edited\nsecond line";
    assert.deepEqual(changedFields(item, formValues(draft, item)), { notes: draft.notes });
  }
  assert.deepEqual(blankItem({ default_warning_thresholds: [] }).warning_thresholds, []);
  assert.equal(blankItem({ default_urgent_days: 0 }).urgent_days_before, 0);
});

test("date mode validates inline and doesn't submit stale hidden dates", () => {
  const base = { ...record, actionable_mode: "date", actionable_from: "2027-10-05" };
  const draft = draftFor(base);
  draft.actionable_from = "";
  assert.throws(
    () => formValues(draft, base),
    (err) => err.field === "actionable_from",
  );
  draft.actionable_mode = "immediate";
  draft.actionable_from = "2080-01-01";
  assert.deepEqual(changedFields(base, formValues(draft, base)), {
    actionable_mode: "immediate",
    actionable_from: null,
  });
  draft.recurrence = "custom";
  draft.recurrence_months = "1201";
  assert.throws(
    () => formValues(draft, base),
    (err) => err.field === "recurrence_months",
  );
  draft.requires_action = false;
  assert.equal(formValues(draft, base).requires_action, false);
});

test("one repeat control synchronizes legacy fields only on intentional changes", () => {
  const item = { ...record, require_acknowledgement: true, repeat_until_acknowledged: false };
  const draft = draftFor(item);
  assert.deepEqual(changedFields(item, formValues(draft, item)), {});
  draft.repeat = true;
  const values = formValues(draft, item);
  assert.equal(values.require_acknowledgement, true);
  assert.equal(values.repeat_until_acknowledged, true);
  assert.ok(!("repeat_until_acknowledged" in formValues(draft, item, false)));
});

test("concurrent saves rebase disjoint fields only and check the new revision again", async () => {
  const latest = { ...record, expiry_date: "2029-01-01", revision: 6 };
  assert.equal(canRebase(record, { notes: "ok" }, latest), true);
  assert.equal(canRebase(record, { expiry_date: "2028-05-04" }, latest), false);
  assert.equal(canRebase(record, { actionable_from: "2028-05-04" }, latest), false);
  assert.equal(canRebase(record, { notes: "ok" }, { ...latest, closed: true }), false);
  assert.equal(canRebase(record, { notes: "ok" }, null), false);
  const sent = [];
  const request = async (command, args) => {
    sent.push([command, args]);
    if (command === "get") return latest;
    if (args.expected_revision === 5) throw { code: "conflict", message: "Changed" };
    return { ...latest, notes: args.notes };
  };
  const saved = await savePatch(request, record, { notes: "ok" });
  assert.equal(saved.expiry_date, latest.expiry_date);
  assert.deepEqual(sent[2], ["update", { item_id: "test", expected_revision: 6, notes: "ok" }]);
  await assert.rejects(
    savePatch(request, record, { expiry_date: "2028-05-04" }),
    (err) => err.latest === latest,
  );
});

test("timeline and collapsed groups cannot target hidden IDs", () => {
  const later = { ...record, status: "valid", days_until_expiry: 600 };
  const disabled = { ...record, id: "hidden", enabled: false };
  const ready = { ...record, id: "shown", status: "urgent", requires_attention: true };
  const all = [disabled, later, ready];
  const selection = new Set(all.map(({ id }) => id));
  for (const mode of ["cards", "timeline"]) {
    const model = display(all, mode, new Set(["later"]));
    const selected = pruneSelection(model.visible, selection);
    assert.ok(!selected.has("hidden"));
    if (mode === "cards") assert.deepEqual([...selected], ["shown"]);
    assert.equal(batchTargets(model.visible, selection, "close").length, selected.size);
  }
  assert.equal(listRequest(FILTERS, "timeline", 0).enabled, true);
  assert.equal(listRequest(FILTERS, "archive", 500).closed, true);
});

test("bulk updates continue after errors and undo targets successful revisions", async () => {
  const failedItem = { ...record, id: "failed" };
  const { succeeded, failed } = await runBatch(
    async (command, args) => {
      assert.equal(args.expected_revision, 5);
      if (args.item_id === "failed") throw new Error("changed");
      return { ...record, revision: 6, closed: true };
    },
    [failedItem, record],
    "close",
  );
  assert.deepEqual(
    failed.map(({ item }) => item),
    [failedItem],
  );
  assert.equal(succeeded.length, 1);
  const restored = await runBatch(
    async (command, args) => {
      assert.equal(command, "reopen");
      assert.equal(args.expected_revision, 6);
      return record;
    },
    succeeded,
    "reopen",
  );
  assert.deepEqual(restored.succeeded, [record]);
});

test("Assist approvals identify the exact record and show changed values and dismissal effects", () => {
  const before = { id: "example-id", name: "A & B", category: "Travel", expiry_date: "2028-07-12" };
  const proposal = {
    before,
    previous: { name: before.name },
    changes: { name: "<changed>" },
    action: "edit_item",
    resets_dismissal: true,
  };
  const review = dialogView({ type: "proposal", proposal }, "en");
  assert.match(review, /example-id/);
  assert.match(review, /A &amp; B → &lt;changed&gt;/);
  assert.match(review, /reset the current dismissal/);
  const deletion = dialogView(
    { type: "proposal", proposal: { before, changes: {}, permanent: true, action: "remove_item" } },
    "en",
  );
  assert.match(deletion, /example-id/);
  assert.match(deletion, /permanently removes the item and all its history/);
  assert.doesNotMatch(deletion, /<changed>/);
});
