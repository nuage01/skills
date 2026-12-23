#!/usr/bin/env python3
"""Fill a Saviom timesheet from a weekly plan, save it as a draft, never submit.

Subcommands:
  login     Open a browser on the timesheet with the persistent profile so the
            user can sign in once (SSO, MFA...). Waits until the window closes.
  inspect   Open the timesheet and dump its form fields, buttons, HTML and a
            screenshot, to calibrate the selectors in config.json.
  validate  Check a plan against the config and print the week as a table.
  fill      Validate, open the timesheet, fill every line, set the manager,
            click Save, screenshot. Never clicks Submit / Send.

Everything personal lives in $SAVIOM_HOME (default ~/.saviom-timesheet):
config.json, the browser profile, and the run/inspect output.

Exit codes: 0 ok, 1 usage/config error, 2 plan invalid, 3 page not ready
(not signed in, wrong URL), 4 a selector did not match or an action failed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import sys

HOME = pathlib.Path(os.environ.get("SAVIOM_HOME", "~/.saviom-timesheet")).expanduser()
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DEFAULT_FORBIDDEN = r"\b(submit|send|soumettre|envoyer|approve|valider)\b"


# --------------------------------------------------------------------------- config / plan

def load_json(path: pathlib.Path, what: str) -> dict:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        sys.exit(f"ERROR: {what} not found: {path}")
    except json.JSONDecodeError as e:
        sys.exit(f"ERROR: {what} is not valid JSON ({path}): {e}")


def load_config(path: str | None) -> dict:
    cfg = load_json(pathlib.Path(path).expanduser() if path else HOME / "config.json", "config")
    cfg.setdefault("hours_per_day", 7.5)
    cfg.setdefault("work_days", DAYS[:5])
    cfg.setdefault("selectors", {})
    cfg.setdefault("categories", {})
    return cfg


def fmt_hours(h: float) -> str:
    return ("%g" % h) if h else ""


def validate(plan: dict, cfg: dict, allow_partial: bool = False):
    """Return (errors, warnings, normalized_plan)."""
    errors, warnings = [], []
    hpd = float(cfg["hours_per_day"])
    work_days = [d.lower()[:3] for d in cfg["work_days"]]

    try:
        week_start = dt.date.fromisoformat(str(plan.get("week_start")))
    except ValueError:
        errors.append(f"week_start must be an ISO date (YYYY-MM-DD), got {plan.get('week_start')!r}")
        week_start = None
    if week_start and week_start.weekday() != 0:
        monday = week_start - dt.timedelta(days=week_start.weekday())
        errors.append(f"week_start {week_start} is a {week_start:%A}; the week starts on Monday {monday}")

    manager = (plan.get("manager") or cfg.get("default_manager") or "").strip()
    if cfg["selectors"].get("manager_field") and not manager:
        errors.append("no manager: give one in the plan or set default_manager in config.json")

    lines = plan.get("lines") or []
    if not lines:
        errors.append("plan has no lines")

    totals = {d: 0.0 for d in DAYS}
    seen = set()
    norm_lines = []
    for n, line in enumerate(lines, 1):
        cat = line.get("category")
        if cat not in cfg["categories"]:
            errors.append(f"line {n}: unknown category {cat!r}; known: {', '.join(cfg['categories'])}")
            continue
        base = cfg["categories"][cat]
        base = {"category": base} if isinstance(base, str) else dict(base)
        project = line.get("project", base.get("project"))
        task = line.get("task", base.get("task"))
        key = (cat, project, task)
        if key in seen:
            errors.append(f"line {n}: a second {cat} line for the same project/task; merge their hours into one line")
        seen.add(key)

        hours = {}
        for day, h in (line.get("hours") or {}).items():
            d = day.lower()[:3]
            if d not in DAYS:
                errors.append(f"line {n}: unknown day {day!r}")
                continue
            try:
                h = float(h)
            except (TypeError, ValueError):
                errors.append(f"line {n}: hours for {day} must be a number, got {h!r}")
                continue
            if h < 0:
                errors.append(f"line {n}: negative hours on {day}")
            if round(h * 4) != h * 4:
                warnings.append(f"line {n}: {h}h on {day} is not a multiple of 0.25")
            if d not in work_days and h:
                warnings.append(f"line {n}: {h}h on {day}, which is not a work day")
            hours[d] = hours.get(d, 0.0) + h
            totals[d] += h
        if not any(hours.values()):
            warnings.append(f"line {n} ({cat}) has no hours")
        norm_lines.append({
            "category": cat,
            "category_label": base.get("category", cat),
            "project": project,
            "task": task,
            "comment": line.get("comment"),
            "hours": hours,
        })

    for d in work_days:
        t = round(totals[d], 2)
        if t > hpd:
            errors.append(f"{d}: {t}h booked, more than the {hpd}h day")
        elif t < hpd:
            msg = f"{d}: {t}h booked, the day has {hpd}h"
            (warnings if allow_partial else errors).append(msg)

    normalized = {
        "week_start": week_start.isoformat() if week_start else None,
        "manager": manager,
        "lines": norm_lines,
        "totals": totals,
    }
    return errors, warnings, normalized


def print_table(norm: dict, cfg: dict) -> None:
    days = [d.lower()[:3] for d in cfg["work_days"]]
    extra = [d for d in DAYS if d not in days and norm["totals"].get(d)]
    days += extra
    start = dt.date.fromisoformat(norm["week_start"]) if norm["week_start"] else None
    head = []
    for d in days:
        date = start + dt.timedelta(days=DAYS.index(d)) if start else None
        head.append(f"{d.title()} {date:%d/%m}" if date else d.title())
    name_w = max([len(_line_name(l)) for l in norm["lines"]] + [10])
    print(f"Week of {norm['week_start']}   manager: {norm['manager'] or '-'}")
    print("  " + "Line".ljust(name_w) + "".join(h.rjust(11) for h in head) + "      Total")
    for l in norm["lines"]:
        cells = [fmt_hours(l["hours"].get(d, 0)) or "." for d in days]
        print("  " + _line_name(l).ljust(name_w) + "".join(c.rjust(11) for c in cells)
              + fmt_hours(sum(l["hours"].values())).rjust(11))
    print("  " + "Total".ljust(name_w) + "".join(fmt_hours(norm["totals"][d]).rjust(11) for d in days)
          + fmt_hours(sum(norm["totals"].values())).rjust(11))


def _line_name(l: dict) -> str:
    name = l["category_label"]
    if l.get("project"):
        name += f" / {l['project']}"
    if l.get("task"):
        name += f" / {l['task']}"
    return name


# --------------------------------------------------------------------------- browser helpers

def open_browser(p, cfg: dict, headless: bool):
    HOME.mkdir(parents=True, exist_ok=True)
    ctx = p.chromium.launch_persistent_context(
        str(HOME / "profile"),
        headless=headless,
        viewport=None if not headless else {"width": 1600, "height": 1000},
        slow_mo=cfg.get("slow_mo_ms", 80),
        channel=cfg.get("browser_channel") or None,
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(cfg.get("timeout_ms", 15000))
    return ctx, page


def timesheet_url(cfg: dict, week_start: str | None) -> str:
    tpl = cfg.get("week_url_template")
    if tpl and week_start:
        d = dt.date.fromisoformat(week_start)
        return tpl.replace("{week_start}", week_start).replace(
            "{week_start_fmt}", d.strftime(cfg.get("date_format", "%d/%m/%Y")))
    url = cfg.get("timesheet_url")
    if not url:
        sys.exit("ERROR: timesheet_url is empty in config.json")
    return url


def subst(template: str, **tokens) -> str:
    for k, v in tokens.items():
        template = template.replace("{" + k + "}", str(v))
    return template


class Filler:
    def __init__(self, page, cfg: dict, run_dir: pathlib.Path):
        self.page = page
        self.cfg = cfg
        self.sel = cfg["selectors"]
        self.run_dir = run_dir
        self.forbidden = re.compile(cfg.get("forbidden_click_pattern", DEFAULT_FORBIDDEN), re.I)
        fs = self.sel.get("frame")
        self.root = page.frame_locator(fs) if fs else page
        self.step = "start"

    # every click goes through here so nothing that looks like Submit is ever pressed
    def click(self, locator, what: str):
        loc = locator.first
        loc.wait_for(state="visible")
        label = " ".join(filter(None, [
            loc.inner_text() if loc.evaluate("e => e.tagName") != "INPUT" else "",
            loc.get_attribute("value") or "",
            loc.get_attribute("aria-label") or "",
            loc.get_attribute("title") or "",
            loc.get_attribute("id") or "",
        ]))
        if self.forbidden.search(label):
            raise RuntimeError(f"refused to click {what}: it looks like a submit button ({label.strip()!r})")
        loc.click()

    def set_field(self, scope, spec, value: str, what: str, **tokens):
        if not spec or value in (None, ""):
            return
        if isinstance(spec, str):
            spec = {"selector": spec, "kind": "text"}
        loc = scope.locator(subst(spec["selector"], value=value, **tokens)).first
        kind = spec.get("kind", "text")
        self.step = f"{what} = {value!r}"
        if kind == "select":
            loc.select_option(label=value)
        elif kind == "text":
            loc.fill(value)
        elif kind == "combobox":
            self.click(loc, what)
            if spec.get("search_input"):
                self.root.locator(spec["search_input"]).first.fill(value)
            elif spec.get("type_value", True):
                try:
                    loc.fill(value)
                except Exception:
                    self.page.keyboard.type(value)
            if spec.get("option"):
                opt_scope = self.page if spec.get("option_in_page") else self.root
                self.click(opt_scope.locator(subst(spec["option"], value=value)), f"{what} option")
            else:
                self.page.keyboard.press("Enter")
        else:
            raise RuntimeError(f"unknown field kind {kind!r} for {what}")
        if spec.get("wait_ms"):
            self.page.wait_for_timeout(spec["wait_ms"])

    def shot(self, name: str) -> pathlib.Path:
        path = self.run_dir / f"{name}.png"
        self.page.screenshot(path=str(path), full_page=True)
        return path

    def fill(self, plan: dict, save: bool) -> dict:
        sel, cfg = self.sel, self.cfg
        page = self.page
        page.goto(timesheet_url(cfg, plan["week_start"]))
        page.wait_for_load_state(cfg.get("load_state", "networkidle"))

        self.step = "waiting for the timesheet"
        if sel.get("ready"):
            try:
                self.root.locator(sel["ready"]).first.wait_for(state="visible", timeout=cfg.get("ready_timeout_ms", 30000))
            except Exception:
                path = self.shot("not-ready")
                print(f"PAGE_NOT_READY: {sel['ready']!r} never appeared. Not signed in, or the page changed. "
                      f"Screenshot: {path}")
                sys.exit(3)

        start = dt.date.fromisoformat(plan["week_start"])
        if sel.get("week_field"):
            self.set_field(self.root, sel["week_field"], start.strftime(cfg.get("date_format", "%d/%m/%Y")), "week")
            page.wait_for_load_state(cfg.get("load_state", "networkidle"))
        week_label = None
        if sel.get("week_label"):
            week_label = self.root.locator(sel["week_label"]).first.inner_text().strip()
            print(f"WEEK_SHOWN: {week_label}")

        rows = self.root.locator(sel["row"])
        offset = rows.count() if cfg.get("row_mode", "reuse") == "append" else 0
        work_days = [d.lower()[:3] for d in cfg["work_days"]]

        for i, line in enumerate(plan["lines"]):
            r = offset + i
            self.step = f"row {r + 1} ({line['category']})"
            if rows.count() <= r:
                if not sel.get("add_row_button"):
                    raise RuntimeError(f"need row {r + 1} but only {rows.count()} exist and no add_row_button is configured")
                self.click(self.root.locator(sel["add_row_button"]), "add row")
                rows.nth(r).wait_for(state="visible")
            row = rows.nth(r)
            self.set_field(row, sel.get("project_field"), line.get("project"), f"row {r + 1} project")
            self.set_field(row, sel.get("category_field"), line["category_label"], f"row {r + 1} category")
            self.set_field(row, sel.get("task_field"), line.get("task"), f"row {r + 1} task")
            self.set_field(row, sel.get("comment_field"), line.get("comment"), f"row {r + 1} comment")
            for d in work_days + [d for d in DAYS if d not in work_days and line["hours"].get(d)]:
                idx = DAYS.index(d)
                date = start + dt.timedelta(days=idx)
                self.step = f"row {r + 1} hours on {d}"
                cell = row.locator(subst(sel["day_hours"], day=d, day_index=idx, day_number=idx + 1,
                                         date=date.isoformat(),
                                         date_fmt=date.strftime(cfg.get("date_format", "%d/%m/%Y")))).first
                cell.fill(fmt_hours(line["hours"].get(d, 0)))
                if cfg.get("blur_after_cell", True):
                    cell.press("Tab")

        self.set_field(self.root, sel.get("manager_field"), plan["manager"], "manager")

        before = self.shot("filled")
        result = {"week_shown": week_label, "screenshot_filled": str(before), "saved": False}
        if not save:
            return result

        self.step = "save"
        if not sel.get("save_button"):
            raise RuntimeError("save_button is not configured")
        self.click(self.root.locator(sel["save_button"]), "Save")
        page.wait_for_load_state(cfg.get("load_state", "networkidle"))
        if sel.get("save_confirmation"):
            self.root.locator(sel["save_confirmation"]).first.wait_for(state="visible")
        if sel.get("error_message"):
            errs = self.root.locator(sel["error_message"])
            if errs.count():
                result["page_errors"] = [e.strip() for e in errs.all_inner_texts() if e.strip()]
        page.wait_for_timeout(cfg.get("after_save_ms", 1500))
        result["saved"] = True
        result["screenshot_saved"] = str(self.shot("saved"))
        return result


# --------------------------------------------------------------------------- subcommands

def cmd_validate(args) -> int:
    cfg = load_config(args.config)
    plan = load_json(pathlib.Path(args.plan), "plan")
    errors, warnings, norm = validate(plan, cfg, args.allow_partial)
    print_table(norm, cfg)
    for w in warnings:
        print(f"WARNING: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    print("PLAN_OK" if not errors else "PLAN_INVALID")
    return 0 if not errors else 2


def cmd_fill(args) -> int:
    from playwright.sync_api import sync_playwright

    cfg = load_config(args.config)
    plan = load_json(pathlib.Path(args.plan), "plan")
    errors, warnings, norm = validate(plan, cfg, args.allow_partial)
    print_table(norm, cfg)
    for w in warnings:
        print(f"WARNING: {w}")
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        print("PLAN_INVALID: nothing was filled")
        return 2

    run_dir = HOME / "runs" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "plan.json").write_text(json.dumps(norm, indent=2))

    with sync_playwright() as p:
        ctx, page = open_browser(p, cfg, args.headless)
        filler = Filler(page, cfg, run_dir)
        code = 0
        try:
            result = filler.fill(norm, save=not args.no_save)
            result["run_dir"] = str(run_dir)
            print("RESULT: " + json.dumps(result))
            print("SAVED: the draft is saved, NOT submitted. Review it and click Submit yourself."
                  if result["saved"] else "NOT_SAVED: filled only (--no-save).")
        except SystemExit:
            raise
        except Exception as e:  # selector mismatch, timeout, refused click
            path = filler.shot("error")
            print(f"FILL_FAILED at step [{filler.step}]: {e}\nScreenshot: {path}")
            code = 4
        if args.keep_open and not args.headless:
            print("Browser left open; close the window when you are done.", flush=True)
            try:
                page.wait_for_event("close", timeout=0)
            except Exception:
                pass
        ctx.close()
        return code


def cmd_login(args) -> int:
    from playwright.sync_api import sync_playwright

    cfg = load_config(args.config)
    with sync_playwright() as p:
        ctx, page = open_browser(p, cfg, headless=False)
        page.goto(timesheet_url(cfg, None))
        print("Sign in to Saviom in the browser window, open the timesheet once, then close the window.", flush=True)
        try:
            page.wait_for_event("close", timeout=0)
        except Exception:
            pass
        ctx.close()
    print(f"LOGIN_DONE: session kept in {HOME / 'profile'}")
    return 0


INSPECT_JS = r"""
() => {
  const sel = 'input, select, textarea, button, a[role=button], [role=button], [role=combobox], ' +
              '[role=listbox], [role=gridcell], [role=row], [contenteditable=true], table, tr';
  const out = [];
  const path = (el) => {
    const parts = [];
    while (el && el.nodeType === 1 && parts.length < 6) {
      let p = el.tagName.toLowerCase();
      if (el.id) { parts.unshift(p + '#' + el.id); break; }
      const cls = [...el.classList].slice(0, 2).join('.');
      if (cls) p += '.' + cls;
      const sib = el.parentElement ? [...el.parentElement.children].filter(c => c.tagName === el.tagName) : [];
      if (sib.length > 1) p += `:nth-of-type(${sib.indexOf(el) + 1})`;
      parts.unshift(p);
      el = el.parentElement;
    }
    return parts.join(' > ');
  };
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (el.tagName === 'TR' && out.filter(o => o.tag === 'tr').length > 40) continue;
    const label = el.labels && el.labels[0] ? el.labels[0].innerText : null;
    const data = {};
    for (const a of el.attributes) if (a.name.startsWith('data-')) data[a.name] = a.value.slice(0, 60);
    out.push({
      tag: el.tagName.toLowerCase(), type: el.type || null, id: el.id || null, name: el.getAttribute('name'),
      class: el.className && el.className.baseVal === undefined ? String(el.className).slice(0, 120) : null,
      role: el.getAttribute('role'), aria_label: el.getAttribute('aria-label'), title: el.getAttribute('title'),
      placeholder: el.getAttribute('placeholder'), label,
      text: (el.innerText || el.value || '').trim().replace(/\s+/g, ' ').slice(0, 80),
      options: el.tagName === 'SELECT' ? [...el.options].slice(0, 30).map(o => o.text) : undefined,
      data, visible: r.width > 0 && r.height > 0, css_path: path(el),
    });
  }
  return out;
}
"""


def cmd_inspect(args) -> int:
    from playwright.sync_api import sync_playwright

    cfg = load_config(args.config)
    out = HOME / "inspect" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx, page = open_browser(p, cfg, args.headless)
        page.goto(args.url or timesheet_url(cfg, None))
        page.wait_for_load_state(cfg.get("load_state", "networkidle"))
        page.wait_for_timeout(args.wait_ms)
        page.screenshot(path=str(out / "page.png"), full_page=True)
        frames = []
        for n, frame in enumerate(page.frames):
            try:
                elements = frame.evaluate(INSPECT_JS)
                (out / f"frame{n}.html").write_text(frame.content())
            except Exception as e:
                elements = [{"error": str(e)}]
            frames.append({"index": n, "url": frame.url, "name": frame.name, "elements": elements})
        (out / "elements.json").write_text(json.dumps(frames, indent=1))
        ctx.close()
    total = sum(len(f["elements"]) for f in frames)
    print(f"INSPECT_DONE: {len(frames)} frame(s), {total} elements -> {out}")
    print(f"  {out / 'page.png'}\n  {out / 'elements.json'}\n  {out}/frame*.html")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help=f"config file (default {HOME / 'config.json'})")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("validate", help="check a plan and print it as a table")
    s.add_argument("plan")
    s.add_argument("--allow-partial", action="store_true", help="accept work days under the daily hours")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("fill", help="fill and save the timesheet (never submits)")
    s.add_argument("plan")
    s.add_argument("--allow-partial", action="store_true")
    s.add_argument("--no-save", action="store_true", help="fill only, do not click Save")
    s.add_argument("--headless", action="store_true")
    s.add_argument("--keep-open", action="store_true", help="leave the browser open until the user closes it")
    s.set_defaults(func=cmd_fill)

    s = sub.add_parser("login", help="sign in once; the session is kept in the profile")
    s.set_defaults(func=cmd_login)

    s = sub.add_parser("inspect", help="dump the timesheet's fields to calibrate selectors")
    s.add_argument("--url", help="page to inspect (default: timesheet_url)")
    s.add_argument("--headless", action="store_true")
    s.add_argument("--wait-ms", type=int, default=3000)
    s.set_defaults(func=cmd_inspect)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
