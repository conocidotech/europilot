<div align="center">

# Europilot

**openpilot, optimized for European driving.**

A fork of [comma.ai's openpilot](https://github.com/commaai/openpilot) that adds EU-specific
driving context while staying close enough to upstream to follow its releases.

[Website](https://europilot.eu) · [Upstream openpilot](https://github.com/commaai/openpilot) · [Upstream docs](https://docs.comma.ai)

</div>

---

## What is Europilot?

Europilot runs on a **comma four** and adds what North-American defaults miss on European roads:

- **Speed limits** fused from NDW matrix signs, the car's own sign recognition (RSA) and OSM.
- **Advisory cruise easing**, opt-in per feature: speed cameras and average-speed sections,
  roundabouts, sharp bends, speed bumps, and a calm comfort speed on residential streets,
  woonerven and fietsstraten.
- **Heads-ups** on the screen for stop / give-way signs and closed lanes.
- **Dutch UI**, including the driving alerts.
- Its own backend (`app.europilot.eu`): device heartbeat, signed map tiles, feature flags.

Every driving feature **only ever lowers** the cruise target, is **off by default**, and falls
back to stock openpilot behaviour when its data is missing, stale or invalid.

## How it stays mergeable

Europilot does modify upstream files, but as few as possible and each one on purpose:

- Our code lives in `europilot/`, `gateway/` and `server/`; upstream files carry a **hook**
  (usually one line) that calls into it.
- Every modified upstream file is listed, with its reason, in
  [`europilot/UPSTREAM_TOUCHPOINTS.md`](europilot/UPSTREAM_TOUCHPOINTS.md). CI fails on an
  unlisted one.
- We track an upstream **release tag** (`europilot/UPSTREAM_BASE`), not master, and move it with
  `europilot/tools/upstream_sync.py`. A nightly canary tries our stack on upstream master.

Details: [architecture](europilot/docs/ARCHITECTURE.md) · [contributing](europilot/docs/CONTRIBUTING.md).

## Getting started

- **Put Europilot on a comma four:** [setup guide](europilot/docs/SETUP.md). There is no
  one-line installer yet; switching is done over SSH and is fully reversible.
- **Develop:** the same guide, section *Development*.

> Europilot is under active development and is driver-assistance software: you remain
> responsible for the car at all times.

## Project

Europilot is built by [Conocido](https://github.com/conocidotech).

## License

Europilot inherits the [MIT License](LICENSE) from openpilot.
