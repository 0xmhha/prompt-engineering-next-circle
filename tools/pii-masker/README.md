# pii-masker

Shared personal-data detection, generalization, and small-cell suppression library (Python 3.11+ standard library only).

## What it does and does not do

**Does:**
- Define canonical column classes (`ColumnClass`: `hard_drop`, `identifier`, `audit_only`, `aggregate_only`, `feature`, `label`).
- Detect `hard_drop` columns by normalized Korean/English header aliases and text-cell value patterns (Korean RRN with valid calendar date and 7th digit `1–8`, alien registration number, passport, driver's licence, phone, email, street address) using a `>= 50%` non-empty text-cell threshold while excluding numeric, boolean, and date/datetime cells.
- Scan rendered HTML/text for embedded `hard_drop` values (`scan_text_for_hard_drop`).
- Generalize age/birth dates into age bands, Korean provinces/metros into region names, and tenure years into tenure bands (`<1`, `1-3`, `3-5`, `5-8`, `8+`).
- Compute primary and fixed-point complementary small-cell suppression for 1D counts, band counts (`c < k` or `n - c < k`), 2D tables, and parent/child hierarchies.
- Sync a clean copy of `pii_masker/` and its `VENDOR.sha256` manifest into `plugins/hr-insight/engine/vendor/`.

**Does not do:**
- Make any network calls (100% local, zero external services).
- Use any third-party Python packages (standard library only).
- Store or manage pseudonym lookup tables (HR Insight v1 writes no pseudonym lookup table).

## How to install and run

Requires Python 3.11 or newer. No external installation step is required.

Sync into `plugins/hr-insight/engine/vendor/`:

```bash
python3 tools/pii-masker/scripts/sync_to_plugin.py
```

Verify exact SHA-256 parity between `tools/pii-masker/pii_masker/` and `plugins/hr-insight/engine/vendor/`:

```bash
python3 tools/pii-masker/scripts/sync_to_plugin.py --verify
```

## Network calls

None. This tool never opens sockets or makes any network request.

## How to run tests

```bash
python3 -m unittest discover -s tools/pii-masker/tests -v
```
