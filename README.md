# Expiry Tracker

Expiry Tracker is a Home Assistant custom integration for keeping track of things that expire or need renewing.

It can be used for things such as:

- Passports and driving licences
- Insurance policies
- Medical or GP cards
- Professional registrations
- Pet licences
- Certificates
- Warranties
- Domains and subscriptions
- Almost anything else with an expiry or renewal date

Expiry Tracker does more than tell you **what expires next**. It can also tell you **what actually needs your attention now**.

For example, your passport might expire in nine months, but if you can renew it now, Expiry Tracker can already treat it as something you can deal with. Another item might expire sooner but not be renewable yet.

Everything is stored locally in Home Assistant. Expiry Tracker does not require an account or external cloud service.

## Features

- Dedicated **Expiry Tracker** page in the Home Assistant sidebar
- Warning, actionable, urgent and expiry dates
- **Needs attention**, **Coming up** and **Later and disabled** groups
- Search, filtering and sorting
- Completion and renewal history
- Optional Home Assistant notifications
- Optional repeating reminders until you dismiss them
- Home Assistant sensors and calendar
- Optional sensor for each individual item
- Actions for use in automations
- Opt-in item sharing with Assist, renewal previews and optional administrator tools to add, edit and remove items
- Local storage with no telemetry or external network access

---

## Installation

### HACS

Expiry Tracker can be installed as a custom repository in HACS.

1. Open **HACS** in Home Assistant.
2. Open the **⋮** menu in the top-right corner.
3. Select **Custom repositories**.
4. Enter:

   `https://github.com/conorod1992/expiry_tracker`

5. Select **Integration** as the repository type.
6. Select **Add**.
7. Find **Expiry Tracker** in HACS and install it.
8. Restart Home Assistant when prompted.
9. Go to **Settings → Devices & services**.
10. Select **Add integration**.
11. Search for **Expiry Tracker** and add it.

Expiry Tracker will then appear in the Home Assistant sidebar.

> If Expiry Tracker does not appear when searching for it after installation, first make sure Home Assistant has been restarted. Refreshing or clearing your browser cache can also help after installing a new custom integration.

### Manual installation

Download or copy the `expiry_tracker` integration folder into:

```text
config/custom_components/expiry_tracker
```

The final folder should therefore contain files such as:

```text
config/
└── custom_components/
    └── expiry_tracker/
        ├── __init__.py
        ├── manifest.json
        └── ...
```

Restart Home Assistant, then go to:

**Settings → Devices & services → Add integration**

Search for **Expiry Tracker** and add it.

---

# Getting started

Once installed, open **Expiry Tracker** from the Home Assistant sidebar and select the option to add your first item.

For most items, you only need to decide:

1. **What is it?**
2. **When does it expire?**
3. **When would you like advance warning?**
4. **When can you actually do something about it?**
5. **When should it become urgent?**

The last two are optional, but they are what allow Expiry Tracker to distinguish between something that is simply approaching its expiry date and something that genuinely needs attention.

## A simple example

Suppose a passport expires on **30 November**.

You might configure:

- **Expiry:** 30 November
- **Actionable:** 9 months before expiry
- **Warning:** 12 months before expiry
- **Urgent:** 3 months before expiry

Expiry Tracker can then distinguish between:

**Warning**  
> Your passport is getting closer to expiry, but you may not need to do anything yet.

**Ready to deal with**  
> Renewal is now possible, so this is something you can act on.

**Urgent**  
> The expiry is getting close and should receive higher priority.

**Expired**  
> The expiry date has passed.

You do not have to use every stage. The settings can be as simple or detailed as you need.

---

# Understanding statuses

Every enabled item has one current status.

| Status | What it means |
|---|---|
| **All good** | Nothing needs attention yet. |
| **Coming up** | A warning period has begun, but you cannot or do not need to act yet. |
| **Ready to deal with** | The item has reached the date from which you can take action. |
| **Urgent** | The item is close enough to expiry to be treated as higher priority. |
| **Expired** | The expiry date has passed. |

Internally these correspond to `valid`, `warning`, `actionable`, `urgent` and `expired`.

### Expiry date

The expiry date is the **last date on which the item is still valid**.

For example, something with an expiry date of 30 November becomes expired on 1 December.

### Warning

Warnings give you advance notice.

You can have several warning points, such as:

- 180 days
- 90 days
- 30 days
- 7 days
- 1 day

A warning does **not** necessarily mean that action can already be taken.

### Actionable

The actionable date answers:

> **When can I actually start dealing with this?**

You can configure this as:

- Immediately
- A number of days before expiry
- A number of months before expiry
- A specific date

For example, if an insurance company only provides renewal quotes 30 days before expiry, you could make the policy actionable 30 days before its expiry date.

### Urgent

The urgent date is when an outstanding item should move to a higher level of priority.

Urgent takes precedence over actionable.

---

# The sidebar

**Cards** groups the current page by what needs attention. **Timeline** shows enabled items by expiry. **Archive** shows retained items, including their dates and reasons in the detail view. Select a title to see the details. On a small screen, use **Next dates** to expand the summary and **Filters** to reveal more controls.

The summary covers the whole collection. Search, category, status and other filters apply before paging in groups of 100. The result count shows which rows you are viewing. Custom categories appear alongside the built-in ones. Administrators can search aliases too.

| Group | What belongs here |
| --- | --- |
| Needs attention | An open, urgent or expired stage you haven't dismissed. An item can be urgent before you can act. |
| Dismissed · still outstanding | You've silenced this stage. A later stage can ask for attention again. |
| Expired · no action needed | An expiry-only item whose date has passed. |
| Coming up | Items approaching a warning or expiry, including important dates. |
| Later and disabled | More distant dates and items you have paused. |

Administrators can use **Select shown** to work on the visible rows on this page. Collapsed groups, other pages and filtered-out items stay untouched. Check the names and count in the confirmation dialog. **Undo** reverses successful changes if the records still match. If part of the batch fails, review the reported items before trying again.

Archiving retains the item and history, and stops its active reminders, sensors and calendar events. Open its details to review it or choose **Reopen**. **Delete** permanently removes the item and its history.

---

# Adding and editing items

Choose **Add item** or open an item and select **Edit**. Choose **Track expiry only** for a date you just want to monitor. For an item that needs work, select a completion action and when you can start.

## Dates and reminders

- Enter a name, category and expiry. Choose an existing category or type your own.
- The action window can be open at any time, start on a fixed date or open a number of days or calendar months before expiry. For instance, a passport might be renewable nine months ahead and a policy might open for quotes 30 days ahead.
- Set an urgent threshold in days. An urgent item can still have a future opening date.
- Advance warnings use fixed days. A 180-day warning is approximately six months. The editor previews the actual dates. Enter comma-separated days or use the presets. Zero means the expiry day.
- With built-in notifications, repeat reminders can continue until you dismiss that stage. With Reminders, use its snooze, dismissal and escalation controls.

## Completion, sharing and edits

Choose renew, replace, review, re-test, re-register, check or a custom action. Pick a renewal interval, use **Custom months** for 1 to 1,200 months, or enter a date each time. **Cancel / end** archives the item when you complete it.

Enter one alias per line. Commas within an alias and line breaks in notes are preserved. **Create an individual sensor** and **Share this item with Assist** are separate choices. See [Assist and LLM access](#assist-and-llm-access) before sharing.

The editor saves only changed fields. A concurrent renewal can coexist with a notes edit. For competing changes, **Review latest** compares the current record with your draft. You can apply your draft to that version for review or discard your draft. If someone deletes the record, **Keep as new item** starts a separate draft with sharing and individual sensor creation turned off.

A rejected save leaves the draft in the editor. If Home Assistant times out, check the current item before trying again. A request may have finished even if its response was lost. Save or discard your draft before leaving the panel.

---

# Example setups

These are examples rather than rules. Actual renewal periods and requirements vary, so configure dates to suit the item you are tracking.

## Passport

Example:

- **Category:** Identity/document
- **Expiry:** Date printed on the passport
- **Actionable:** 9 months before expiry
- **Warnings:** 365, 270, 180, 90 and 30 days
- **Urgent:** 90 days
- **Renewal period:** Manual, or 10 years if that reliably matches the passport concerned

Using an earlier actionable date can be useful where you want to preserve a travel-validity margin rather than waiting until the passport is close to expiry.

## Car insurance

Example:

- **Category:** Insurance
- **Expiry:** Current policy end date
- **Actionable:** 30 days before expiry
- **Warnings:** 60, 30, 14, 7 and 1 days
- **Urgent:** 7 days
- **Renewal period:** 12 months, if appropriate

## GP or medical card

Example:

- **Category:** Medical
- **Expiry:** Card expiry date
- **Actionable:** The date renewal applications open, if known
- **Warnings:** 90, 30 and 7 days
- **Urgent:** 7 days

## Professional registration

Example:

- **Category:** Professional
- **Actionable:** Immediately, or from the date the renewal portal opens
- **Warnings:** 180, 90, 30 and 7 days
- **Urgent:** 30 days
- **High priority:** Enabled if appropriate

---

# Dismissing and completing

These actions deliberately mean different things.

### Dismiss reminder

Use this when:

> “I know about this. Stop reminding me about this stage for now.”

The expiry date is unchanged and the real-world task is **not** recorded as complete.

Dismissal applies only to the current stage.

For example, dismissing the actionable reminder does not prevent the item from becoming urgent later.

### Complete the configured action

Use the completion action only when the real-world task has actually been completed—for example, when an item has been renewed, replaced, reviewed or checked.

For actions that continue tracking the item, Expiry Tracker will:

- Record the previous expiry in the item's history
- Ask you to confirm the next expiry date
- Reset its reminder/dismissal state
- Begin tracking the new expiry

For recurring items the suggestion advances by whole intervals to the first future date. A fixed opening date keeps the same lead time unless you change it in the preview. Check the next opening, urgent and warning dates before confirming. To record a missed renewal, enter a date after the previous expiry and explicitly confirm if that date is today or earlier.

A **Cancel / end** action archives the item and records the cancellation. It needs no new date.

---

# Notifications

Open **Settings → Devices & services → Expiry Tracker** and choose the **Configure** gear beside the integration entry. You can also reach this page from **Open settings** in the sidebar's delivery section. Defaults apply to new items. Enter warning offsets such as `90, 30, 7` in days, from 0 to 36,500. Leave the field blank for no advance warnings.

For built-in notifications, enter a Home Assistant `notify` action such as `notify.mobile_app_my_phone`. If using `notify.send_message`, enter an existing notify entity such as `notify.my_phone` as the target. Missing or unavailable entities are shown in the status and do not consume pending alerts. For other notify actions, use the optional target supported by that action. Leave the action blank to turn off built-in delivery.

Administrators can expand the delivery status in the sidebar and choose **Send test** or **Test built-in fallback**. The test uses a fixed message and the saved destination. A successful call means Home Assistant accepted it. Check the receiving device too.

Expiry Tracker checks at startup and hourly. It sends the most relevant enabled milestone, including warning, opening, urgent and expiry notifications. Dismissing a stage suppresses its first and repeating alerts. **Undo dismissal** rearms that stage. A new stage or renewal can notify again.

Delivery receipts are saved in groups of up to 25 successful sends and at the end of each sweep. Failed calls remain eligible for retry while the event is current. If a restart or storage fault interrupts a batch, alerts already sent in that batch may repeat. Notification providers and Home Assistant storage do not share a transaction.

---

# Optional Reminders integration

If you use [Reminders](https://github.com/conorod1992/reminders-ha) (tested with 3.0.0), enable **Use Reminders** in the sidebar or integration options. Configure a built-in destination as well if you want fallback delivery.

Expiry Tracker keeps its own milestones synchronised with Reminders. On overlapping dates, the action or urgency milestone takes priority over a duplicate warning. Warning reminders are informational. Dismissal of the current stage works from either side. Snoozes remain in Reminders. A verified renewal request opens a review in the administrator's panel or waits while a draft is open. It leaves the expiry unchanged until confirmation. For **Cancel / end**, selecting **Cancelled** on the current reminder records the cancellation and archives the item directly.

Check the status if a service is unavailable or individual records fail. Recovery retries every five minutes and rechecks the collection daily. Delivery status changes refresh an open list on the periodic check. Edits made during reconnection are synchronised after the initial comparison. A failed record can fall back to built-in alerts after its remote reminders have been cleared. Other records keep using Reminders. Pending cleanup means previous reminders may still arrive.

---

# Home Assistant entities

You do not need to use these entities to use Expiry Tracker. They are provided for dashboards, templates and automations.

The following are example entity IDs from a fresh installation. Renames and existing entity registries can change these. Find yours under **Settings → Devices & services → Expiry Tracker → Entities**.

| Entity | Purpose |
|---|---|
| `sensor.next_expiry` | The next enabled item to expire |
| `sensor.next_actionable_expiry` | Earliest expiry currently needing attention, including urgent items before their opening date |
| `sensor.actionable` | Number of items requiring attention |
| `sensor.urgent` | Number of urgent items |
| `sensor.expired` | Number of expired items |
| `calendar.expiries` | Calendar containing enabled expiry dates |

## Per-item sensors

When **Create an individual sensor** is enabled, Expiry Tracker also creates a date sensor for that particular item.

Its attributes include information such as:

- Expiry
- Days remaining
- Current status
- Actionable date
- Urgent date
- Dismissal state
- Category
- Importance

The item's internal ID remains the same if you rename it, so renaming an item does not make Expiry Tracker treat it as a completely new record.

---

# Using Expiry Tracker in automations

This section is optional and intended for users who want to integrate Expiry Tracker more deeply with Home Assistant.

Expiry Tracker provides actions for creating and changing items:

```text
expiry_tracker.create_item
expiry_tracker.update_item
expiry_tracker.delete_item
expiry_tracker.renew_item
expiry_tracker.complete_item
expiry_tracker.close_item
expiry_tracker.reopen_item
expiry_tracker.acknowledge_item
expiry_tracker.reset_acknowledgement
```

`close_item` archives an item without deleting its history. `reopen_item` returns it to active tracking.

It also provides actions which return information:

```text
expiry_tracker.search_items
expiry_tracker.get_upcoming
expiry_tracker.get_actionable
expiry_tracker.get_urgent
expiry_tracker.get_expired
expiry_tracker.get_between
```

For example, an automation or script can retrieve all currently actionable items:

```yaml
action: expiry_tracker.get_actionable
data:
  important_only: false
  limit: 50
response_variable: admin_due
```

The returned data can then be used later in the automation or script.

Use **Copy ID** in the item details for a known record. For a lookup by name, this example stops when the search returns zero or multiple matches. It uses the returned revision so a concurrent edit causes the action to fail safely. Review the current item before trying again.

```yaml
sequence:
  - action: expiry_tracker.search_items
    data:
      query: "Vehicle insurance"
      limit: 2
    response_variable: matches
  - condition: template
    value_template: "{{ matches['count'] == 1 }}"
  - action: expiry_tracker.update_item
    data:
      item_id: "{{ matches['items'][0]['id'] }}"
      expected_revision: "{{ matches['items'][0]['revision'] }}"
      important: true
```

`get_actionable` returns items requiring attention. `get_upcoming` includes today and skips overdue items. `get_between` uses inclusive local dates. User-initiated writes require an administrator. Home Assistant's own automations can also call these actions.

For changes to an existing record, `expected_revision` is optional for compatibility. Send the latest `revision` when possible. `complete_item` follows the configured action. It archives a cancellation and records completion. For continuing items, provide `new_expiry_date` or configure recurrence. You can also supply `new_actionable_from` for a fixed opening date. `renew_item` rejects cancellations. A simple `close_item` archives without recording completion.

---

# Assist and LLM access

## Choose what to share

1. Open **Settings → Devices & services → Expiry Tracker → Configure**. **Allow Assist to read shared items** is on by default. Turn it off to disable all Expiry Tracker tools.
2. As an administrator, edit each item you want Assist to see and tick **Share this item with Assist**. This defaults to off for existing items on upgrade and for new items created in the panel. An empty result after upgrading may mean you haven't shared anything yet.
3. Select the **Assist** API in a compatible conversation agent. Start a fresh conversation if the agent caches its tool list. Ask “Which of my shared items expire in the next six months?”

Queries require an active signed-in user and apply to the shared collection. Any such user with access to the agent can ask about enabled shared records. Searches can match aliases. Tool results include names, IDs, categories, dates, status and action information. Notes, alias lists, event history and delivery records stay out of these results. Completion queries use the latest completion for each item and can include a completed cancellation in the archive.

**Sharing controls these integration tools only.** Check your other Home Assistant settings too. Entity exposure, calendar access, automations, the sidebar and notification destinations are independent. For instance, a summary sensor may identify an item even when it is unshared. A hosted conversation agent can receive the prompts and tool results.

## Available tools

| Tool | Purpose and example input |
| --- | --- |
| `expiry_tracker__query_expiry_items` | Search the shared collection. `{}` lists the first page. `{"query":"vehicle","due_within_months":6}` uses calendar months. |
| `expiry_tracker__get_item` | Explain dates, dismissal and next action for one result. Pass its exact `item_id`. |
| `expiry_tracker__preview_renewal` | Preview the next expiry, opening, urgency and warnings, or show that cancellation would archive the item. Pass `item_id` and, if needed, `new_expiry_date` and `new_actionable_from`. Nothing is saved. |
| `expiry_tracker__add_item` | Propose an enabled **shared** item, for example `{"name":"Travel pass","expiry_date":"2028-08-31","recurrence_months":12}`. |
| `expiry_tracker__edit_item` | Propose changes by `item_id`. Supply just the fields to change. Setting `recurrence_months` to 0 clears the interval. Changing the expiry here is a correction and records no completion. |
| `expiry_tracker__remove_item` | Propose permanent deletion by `item_id`, including history. For a reversible archive, use the panel. |

The first three are read-only. The other three require additional configuration and administrator approval. Edits and removal apply only to open, enabled, shared items. Tools can set basic details, importance, action, opening window, urgent threshold and recurrence. Use the editor for notes, aliases, sharing, entity exposure and notification settings.

## Asking precise questions

Use `view` to select `all`, `next_expiry`, `next_actionable`, `expiring_this_year`, `recently_completed` or `dismissed_outstanding`. Filters apply before ranking. Recent completions default to a 90-day lookback. The response includes `as_of`, `timezone`, `total`, `count`, `has_more` and `next_offset`. Follow `next_offset` with the same filters and `offset` for the next page. The default `limit` is 25 with a maximum of 100.

- Use `due_within_days` or `due_within_months` for an expiry horizon starting today. Add `include_overdue: true` to include older expiries. Use one horizon or an explicit range.
- For a local date range, choose `date_field` of `expiry`, `actionable` or `completed`. Both endpoints are inclusive. For example, “What becomes actionable in January 2027?” uses the request below. Add `include_already_open: true` to include existing windows, including any-time items.
- `actionable_only` means the item needs attention. `window_open_only` means you can act now. `urgent_before_open` explains why an item can be urgent while you still have to wait. `next_actionable` skips dismissed stages by default. Use `include_dismissed` to override it.

```json
{
  "date_field": "actionable",
  "start": "2027-01-01",
  "end": "2027-01-31",
  "include_dismissed": false,
  "limit": 10
}
```

## Enable administrator changes

**Writes are off by default.** Enable both the read option and **Allow administrators to add, edit and remove shared items with LLM tools**. In the conversation agent select the **Home Assistant** management API on Core 2026.12, or **Expiry Tracker management** on tested earlier versions (2026.8 and 2026.10). The management API includes the read tools. Select it on its own on earlier Core versions to avoid duplicate, namespaced read tools. Check the other powers granted by your selected API before enabling it for a trusted agent.

1. For an edit or removal, search first. If several records match, ask which one to use. Supply the returned `id` as `item_id`.
2. The first call creates a proposal. Review the exact item, proposed changes and any permanent deletion. Creating an item through Assist shares it with Assist.
3. The same administrator can open `review_path` when the panel is enabled and approve or cancel there. **Decline** and **Escape** both cancel the proposal. Alternatively, after explicit approval in a later conversation turn, the agent can call the **same tool** with only `{"confirmation_id":"<value from proposal>"}`.
4. Only a successful confirmation saves the change. The proposal expires after five minutes, is single-use, and is invalidated on reload. If the record changed, request a new preview.

A different Home Assistant context is required for conversational confirmation. The integration cannot independently prove what a person said to an agent. Only enable changes for an agent you trust to ask and wait for approval. Keep writes disabled if you need all changes to be made manually.

---

# Dates and month offsets

When you configure an actionable or other date using calendar months, Expiry Tracker handles shorter months automatically.

For example:

**1 month before 31 March → 28 February**

or 29 February in a leap year.

This avoids invalid dates when moving between months of different lengths.

---

# Storage, backups and privacy

Expiry Tracker stores its information locally using Home Assistant's `.storage` system.

Its data is therefore included in normal Home Assistant backups.

Expiry Tracker does not require:

- An online account
- A separate cloud service
- Telemetry
- External network access

Diagnostics deliberately exclude personal item details such as:

- Names
- Aliases
- Expiry dates
- Notes
- History
- Custom category names
- Notification service and target identifiers

Diagnostics contain aggregate counts, counts for the built-in categories, integration/storage versions and non-sensitive collection-wide options. Notification identifiers are redacted, and custom categories are reported only as anonymous counts.

Signed-in household users can see the shared human collection in the panel, including unshared Assist items. Only administrators can change it through the panel. Viewer details and ordinary user queries omit notes, alias lists, history, archive reasons and delivery logs. Panel and automation searches by signed-in non-administrators skip aliases. Assist can match aliases on records explicitly shared with it. Trusted automations and administrators can access the full records.

History is limited to 50 entries per item. The latest known completion is retained separately.

Expiry Tracker validates stored records before setup, writes atomically and checks that Home Assistant can read back the saved data. When setup detects damaged or quarantined data, keep the original files and restore a known good Home Assistant backup before re-enabling tracking. If the panel reports an unverified write, check free space, permissions and the Home Assistant logs. Review the latest item before retrying.

---

# Troubleshooting

## Expiry Tracker does not appear under Add integration

Make sure:

1. Expiry Tracker has been installed successfully through HACS or manually.
2. Home Assistant has been restarted.
3. The folder exists at:

```text
config/custom_components/expiry_tracker
```

If it was installed correctly but still does not appear in the integration search, refresh Home Assistant in your browser or clear the browser cache.

## The sidebar page does not appear

Try refreshing the Home Assistant frontend after installing and setting up the integration.

If necessary, restart Home Assistant and reload the browser.

## Notifications are not being sent

Check that the configured notification service exists in Home Assistant and is entered in the same form you would use in an automation, for example:

```text
notify.mobile_app_my_phone
```

Expand the delivery status in the sidebar. Use **Send test** for built-in delivery or **Test built-in fallback** if you use Reminders. Check the configured target and receiving device. For events managed by Reminders, check its delivery settings as well.

## I dismissed something but it is still shown

This is intentional.

**Dismiss reminder** means that the current reminder stage has been acknowledged. It does not mean that the underlying task has been completed.

The item remains outstanding until you complete its configured action, archive it or otherwise change it.

---

# Bugs and feature requests

If you find a problem or have an idea for Expiry Tracker, please open an issue on the GitHub repository:

https://github.com/conorod1992/expiry_tracker/issues

When reporting a bug, including the Home Assistant version, Expiry Tracker version and relevant logs or diagnostics can make the problem easier to investigate.

Please avoid including sensitive personal information in screenshots or logs.

---

# Development

Use Linux with Python 3.14.2 or newer in the 3.14 series and Node 24.19.0. Create a separate virtual environment for each Core version. For the standard October development environment run these commands from the repository root.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements/ha-2026.10.txt
python -m pip install -e '.[dev]'
python -m pip check
python -m pytest --cov=custom_components.expiry_tracker --cov-report=term
ruff format --check .
ruff check .
mypy custom_components/expiry_tracker
node --test tests/*.test.mjs
```

For the companion suite check out [Reminders 3.0.0](https://github.com/conorod1992/reminders-ha/tree/2aab1dbe207d63d10c94a2a88dcf8da23f939819) in a sibling `reminders-ha` directory, then run `PYTHONPATH=../reminders-ha python -m pytest tests_interop`. The tests use its real service validators and manager.

The [validation workflow](.github/workflows/validate.yml) installs separate pinned environments and checks the integration with HACS and Hassfest.

| Core | Checks |
| --- | --- |
| 2026.8.0 | Minimum supported Core with the full fixture-based test suite |
| 2026.10.4 | Full suite, static checks, Node behaviour tests and Reminders compatibility |
| 2026.12.3 | Tests independent of the older fixture plugin, static checks and live Home Assistant with Chromium |

For the live suite, use a fresh environment with `requirements/ha-2026.12.txt`. Run `python -m playwright install --with-deps chromium --only-shell` and then `python tests_live/smoke.py`. Optionally pass a screenshot output directory. It uses a temporary local configuration and synthetic users. The suite tests the actual Configure dialog, injects a write failure and verifies that a bad migration, empty file or quarantined file blocks reconciliation until the backup is restored.

Keep each Core, matching frontend and compatible fixture dependencies together when refreshing the pins. Resolve upgrades in a clean environment, run `pip check` and repeat the corresponding workflow jobs.

## Releases

For hand-written release notes, commit `.github/releases/vX.Y.Z.md` with the changes before merging to `main`. With no matching file, GitHub generates the notes.

Dispatch **Release** from `main` with the target version in `X.Y.Z` form. The workflow validates the staged candidate before publishing. If publication stops after the metadata commit or tag, rerun with the same version while that exact release commit is still at the tip of `main`. Conflicting tags, unexpected file changes or existing releases require inspection. The tests simulate publishing in temporary Git histories.
