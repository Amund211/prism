# tabcap-train

Training code for the tabcap row reader model. Own uv project. For now: the
synthetic tab-list generator (`synth/`) and its calibration against real
pairs.

## Setup

```
uv sync
uv run pytest           # synth/ unit tests
uv run pytest --synth   # + calibration against real pairs (downloads)
```

## Inputs (env vars)

| Var | What | Needed by |
|---|---|---|
| `TABCAP_RESOURCE_PACKS` | Font bank dir: `fonts/`, `README.md`, `vanilla/1.8.9/assets/minecraft/textures/{font/ascii.png,gui/icons.png}`. **Private** (font licences) | pack-font bursts of `pytest --synth` |
| `PRISM_TEST_FIXTURES_DIR` | Fixture root (same as the prism tests; default `../tests/data/fixtures`): `tabcap_synth_calib_2026-11-21/` (fetched by `calib.py`), `mojang/` (1.8.9 jar) | `pytest --synth` |

Private inputs live in a private store, never in this repo.

## Modules

| Module | What |
|---|---|
| `synth/` | Synthetic tab-list generator: canvas, 1.8.9 font render, tab layout + render, random variety. Tests in `tests/` |
| `calib.py` | Calibration pairs + backgrounds (`calib.json` pins version + sha256); `python calib.py` prefetches |
| `paths.py` | The env vars above |
