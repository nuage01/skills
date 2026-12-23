# Setup and calibration

Every company's Saviom looks a little different, so the script locates the fields with selectors stored in `~/.saviom-timesheet/config.json`. This guide covers the first-time setup and what to do when the page changes. `PY` is the Python with Playwright and `SKILL` is the skill folder.

## 1. Install Playwright (once)

```bash
python3 -m venv ~/.saviom-timesheet/venv
~/.saviom-timesheet/venv/bin/pip install playwright
~/.saviom-timesheet/venv/bin/python -m playwright install chromium
```

If `playwright install` says the OS is not supported (recent Playwright dropped Ubuntu 20.04), pin an older release that still supports it: `pip install playwright==1.62.0`, then run the install command again.

If the company requires its managed Chrome or Edge, set `"browser_channel": "chrome"` or `"msedge"` in the config instead of installing Chromium.

## 2. Create the config

Copy `SKILL/config.example.json` to `~/.saviom-timesheet/config.json`. Ask the user for:
- the URL of their Saviom timesheet page (`timesheet_url`). If the URL carries the week's date, set `week_url_template` with `{week_start}` (2026-12-21) or `{week_start_fmt}` (formatted with `date_format`);
- their default manager, written exactly as Saviom lists the name (`default_manager`);
- the exact labels Saviom shows for Opex, Capex and holiday/leave (`categories.*.category`). If leave is a separate project or task rather than a category, set `project` or `task` on that category.

Leave the selectors for step 4.

## 3. Sign in once

```bash
PY SKILL/scripts/saviom.py login        # run in the background; it waits for the window to close
```

The user signs in (SSO, MFA), opens the timesheet once, and closes the window. The session cookies stay in `~/.saviom-timesheet/profile`, so later runs start signed in until the company's SSO session expires. Never ask for or store the user's password: the user always types it into the browser.

## 4. Inspect the page and write the selectors

```bash
PY SKILL/scripts/saviom.py inspect
```

This command writes `page.png`, `elements.json` (each input, select, button and row, with id, name, aria-label, label, text, options and a CSS path) and the HTML of each frame. Read the screenshot to understand the layout, then find each element in `elements.json`. Fill in `selectors`:

| Key | What to point at | Notes |
|---|---|---|
| `frame` | iframe holding the timesheet | Only if `elements.json` shows the fields in a frame other than index 0, e.g. `iframe#mainFrame` |
| `ready` | something visible only once the timesheet has loaded | e.g. the grid or the Save button. Lets the script tell "not signed in" apart from "page changed" |
| `week_field` / `week_label` | week picker / text showing the current week | optional |
| `row` | every timesheet line | the script uses `.nth(i)` on it |
| `add_row_button` | the "Add line" button | |
| `project_field`, `category_field`, `task_field`, `comment_field` | the field **inside a row** | object `{selector, kind}` |
| `day_hours` | the hours input **inside a row** for one day | tokens: `{day_index}` 0=Mon, `{day_number}` 1=Mon, `{day}` mon, `{date}` ISO, `{date_fmt}` |
| `manager_field` | the manager / approver field | object `{selector, kind}` |
| `save_button` | Save / Save as draft | **never** Submit |
| `save_confirmation`, `error_message` | toast or banner after saving | optional, makes the result more reliable |

Field `kind`:
- `select` for a native `<select>`: the script picks the option by its visible label.
- `text` for a plain input.
- `combobox` for a custom dropdown. The script clicks it, types the value (or types into `search_input` if that is set), then clicks `option`, a selector that may contain `{value}`, e.g. `li[role=option]:has-text("{value}")`. Set `"option_in_page": true` when the option list renders outside the frame or row. Without `option`, the script presses Enter.

Prefer stable hooks: `id`, `name`, `aria-label`, `data-*` and visible text through `:has-text("…")`. Avoid generated class names and long `nth-of-type` chains, because they change with every Saviom release. Playwright selectors such as `button:has-text("Save")`, `role=button[name="Save"]` and `xpath=…` all work.

## 5. Dry run

```bash
PY SKILL/scripts/saviom.py fill PLAN.json --no-save --keep-open     # run in the background
```

This fills the page without saving and leaves the window open. Look at `filled.png` in the run folder, and ask the user to check the window. Then close it, fix the selectors and repeat until every field lands in the right place. After that, the normal `fill` (with Save) is safe to run.

## Repair after a failure

`FILL_FAILED at step [...]` names the step that failed (for example `row 2 category = 'Capex'` or `row 1 hours on wed`), and `error.png` shows the page at that moment. Run `inspect` again, compare the element with the selector in the config, update only that selector, and redo the dry run.

Common causes:
- an option label was renamed, e.g. `Capex` became `CAPEX - Development`. Update `categories`, not the selector;
- a new confirmation dialog, which needs its own click step. Tell the user, because adding a click is a code change and the guard against Submit must stay intact;
- an expired session showing a sign-in page. Run `login` again;
- the page is slow. Raise `timeout_ms` or add `wait_ms` on a combobox field.

If the Save button really is labelled with a forbidden word, such as "Valider" in French, don't loosen `forbidden_click_pattern` to the point where it no longer catches the real Submit button. Narrow the pattern so it still matches the submit button's exact label. Check that label in `elements.json` and show the user the change.
