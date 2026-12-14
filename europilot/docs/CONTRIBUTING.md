# Contributing to Europilot

Upstream's own guide is [`docs/CONTRIBUTING.md`](../../docs/CONTRIBUTING.md); this one covers
what is different here.

## Where code goes

1. **New behaviour goes in `europilot/`** (device), `gateway/` (tiles/data) or `server/api/`
   (backend). A new file is never a merge conflict.
2. **Need to change an upstream file?** Add the smallest possible hook (ideally one line that
   calls into `europilot/`), put it next to a line upstream rarely changes, and mark it
   `# europilot`.
3. **Add the file to `europilot/UPSTREAM_TOUCHPOINTS.md`** in the same PR, with the reason and
   the story. The `upstream budget` check fails otherwise.
4. **Never reformat or refactor upstream code.** It buys nothing and guarantees a conflict.
5. New cereal message? Rename a free `CustomReservedN` slot (struct in `custom.capnp`, field in
   `log.capnp`); never add a field or change an `@` number.

## Driving behaviour

Anything that changes how the car drives follows the safety rules in
[ARCHITECTURE.md](ARCHITECTURE.md#safety-rules-every-feature-follows): only lower, opt-in,
fail to stock, the driver wins. Say in the PR title that it touches the planner, and state what
was **not** tested (a drive, the screen).

## Before you open a PR

```
PYTHONPATH=. python -m pytest -q europilot gateway --noconftest
ruff check europilot/ gateway/
git fetch --depth=1 origin "$(cat europilot/UPSTREAM_BASE)"
python3 europilot/tools/upstream_touchpoints.py      # 0 = within budget
python3 europilot/tools/capnp_reserved_check.py      # 0 = only renames in log.capnp
(cd server/api && pytest -q tests)                   # when you touched the backend
```

Write a test that fails without your change (revert it, run, see it fail, restore). Logic that
needs numpy or the full openpilot environment is not run in our CI: keep it in a pure module
so it can be tested.

## Process

- One story, one branch, one PR against `master`; the story code (`EUROPILOT-<n>`) opens the
  commit message.
- CI must be green before merge; merges need the maintainer's go.
- Translations: regenerate with `openpilot/selfdrive/ui/translations/update_translations.py`,
  commit `app.pot` and `app_nl.po`, leave the other languages to upstream.
