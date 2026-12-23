---
name: saviom-timesheet
description: Fill the user's weekly Saviom timesheet in a browser from a one-line summary of their week, splitting hours into Opex (research), Capex (new features, maintaining our projects) and holiday/leave, setting the approving manager, and saving it as a draft that the user submits themselves. Use this skill whenever the user describes what they did during a week and wants it logged, e.g. "holiday Monday Tuesday, research Wednesday, the rest new feature", "fill my timesheet", "do my Saviom", "log my hours", "feuille de temps", "CRA", even if Saviom is not named. Also use it to set up or repair the Saviom automation (sign-in, selectors).
compatibility: Python 3.9+ with Playwright (Chromium). Needs a display for the visible browser.
---

# Saviom timesheet

Turn a short description of the week into a Saviom timesheet, fill it with a Playwright script, click **Save**, and stop. The user reviews the draft and clicks **Submit** themselves. The submission goes to a manager and is hard to take back, so the script refuses to click anything that looks like Submit, Send or Approve. Don't work around that guard, even if asked: the user wants the final click to stay theirs.

Files:
- `scripts/saviom.py`: `validate`, `fill`, `login`, `inspect` (run with `--help` for the options).
- `config.example.json`: template for the user's config.
- `references/calibration.md`: first-time setup and repair when Saviom's page changes. Read it only when setting up or when `fill` fails on a selector.

The user's data lives in `~/.saviom-timesheet/` (override with `$SAVIOM_HOME`): `config.json`, the signed-in browser profile, and one folder per run under `runs/` with the plan and screenshots. Keep it out of the skill folder, because the config holds a manager's name and a company URL.

## Before the first fill

Check for `~/.saviom-timesheet/config.json` and a Python that can `import playwright`; prefer `~/.saviom-timesheet/venv/bin/python` when it exists. If the config is missing, still holds `YOUR-COMPANY` / `CSS OF` placeholders, or Playwright is missing, follow `references/calibration.md` before filling anything. Below, `PY` stands for that Python and `SKILL` for this skill's folder.

## Weekly workflow

### 1. Work out the week

The default week is the current one, Monday to Sunday; today's date is in your context. "Last week" means the previous Monday. If the user names dates, use them. `week_start` is always a Monday in ISO form.

### 2. Map each activity to a category

The categories are the keys of `categories` in the config. Out of the box they are:

| Category | What the user did |
|---|---|
| `opex` | Research, R&D, exploration, proofs of concept, tech watch, training |
| `capex` | Developing new features, maintaining or improving our existing projects, bug fixing on them |
| `holiday` | Holiday, vacation, leave, public holiday, day off, congé, RTT |

`activity_rules` in the config lists the words that map to each category. The user may add their own there; when they do, their rules win over the table above.

When an activity fits no category (for example "meetings", "support" or "recruiting"), ask which category it goes to rather than guessing. A wrong cost category on a timesheet is a finance error the user has to explain later. Offer to add their answer to `activity_rules` so you don't have to ask again next week.

### 3. Spread the hours

A work day is `hours_per_day` (7.5 by default) on Monday to Friday.
- A holiday day gets the full day on the `holiday` line.
- A day with one activity gets the full day on that category.
- A day with several activities is split evenly unless the user gives hours or proportions ("mostly research" means ask, or use a split they confirm). Round to 0.25h and make the day add up exactly, e.g. 3.75 + 3.75, or 2.5 + 2.5 + 2.5.
- "The rest of the week" covers every work day not yet assigned.
- If some work days are not mentioned and nothing like "the rest" covers them, ask. Don't make up a day of work.
- Half a day off means 3.75h `holiday` plus 3.75h of the day's work.

### 4. Pick the manager

Use the manager the user names ("manager is Jane", "send to Paul Martin"); otherwise leave `manager` out and the script uses `default_manager` from the config. Use the name exactly as it should appear in Saviom's list.

### 5. Write and validate the plan

Write the plan to `~/.saviom-timesheet/runs/plan-<week_start>.json`. Put one line per category (per category and project, if projects are configured), with the hours per day:

```json
{
  "week_start": "2026-12-21",
  "manager": "Jane Doe",
  "lines": [
    {"category": "holiday", "hours": {"mon": 7.5, "tue": 7.5}},
    {"category": "opex",    "hours": {"wed": 7.5}},
    {"category": "capex",   "hours": {"thu": 7.5, "fri": 7.5}}
  ]
}
```

Each line may also carry `project`, `task` and `comment`. They are used only when the config has a selector for that field.

Then run:

```bash
PY SKILL/scripts/saviom.py validate ~/.saviom-timesheet/runs/plan-2026-12-21.json
```

The script checks that every work day adds up to exactly `hours_per_day`, that the categories exist, and that the week starts on Monday, then prints the week as a table. Fix any `ERROR` and validate again. Use `--allow-partial` only when the user says a short week is intended, such as their first day at the company.

### 6. Show the table, then fill

Show the user the table from `validate`. If the user's sentence settled every day and the plan follows it directly, go on and fill: it is only a draft and the user reviews it before submitting. If you had to assume anything (a split, an unmentioned day, the category of an activity), say so in one line and ask before filling.

```bash
PY SKILL/scripts/saviom.py fill ~/.saviom-timesheet/runs/plan-2026-12-21.json
```

A Chromium window opens with the user's saved Saviom session, fills the lines, sets the manager, clicks Save, takes screenshots and closes. Add `--keep-open` if the user wants to review and submit in that same window; then run the command in the background, because it waits until they close the window.

### 7. Report

Read the output, then look at the `saved.png` screenshot named in `RESULT:` before you report anything, so you can confirm what the page shows.
- `SAVED`: say it is saved as a draft and **not submitted**, give the week, manager and hours per category, and tell the user to open Saviom and click Submit. Mention any `page_errors` or a `WEEK_SHOWN` that doesn't match the planned week.
- `PAGE_NOT_READY` (exit code 3): the session has probably expired. Run `login` in the background (see the calibration guide), let the user sign in and close the window, then run `fill` again.
- `FILL_FAILED` (exit code 4): the step and selector are named, with an `error.png`. The page probably changed. Look at the screenshot and follow the repair section of `references/calibration.md`. Don't retry blindly: a half-filled timesheet may already be on screen, but nothing was saved unless the failure came after the save step.
- `PLAN_INVALID` (exit code 2): nothing was opened. Fix the plan.

## Examples

**"holiday monday, tuesday. research wednesday, rest is the new export feature"** (week of 2026-12-21, default manager)
→ holiday: mon, tue 7.5 · opex: wed 7.5 · capex: thu, fri 7.5. Everything is explicit, so fill directly.

**"mon-wed maintaining our billing app, thursday half research half dev, friday off, manager Paul Martin"**
→ capex: mon, tue, wed 7.5, thu 3.75 · opex: thu 3.75 · holiday: fri 7.5 · manager "Paul Martin".

**"research all week except a client workshop on tuesday"**
→ The workshop fits no category: ask whether it is Opex or Capex, then build the plan.
