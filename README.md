# AtmoGraph

**Supply Chain Ripple Effect Predictor**

AtmoGraph is a focused semiconductor supply-chain risk analysis project. The current project scope uses monthly UN Comtrade observations for electronic integrated circuits (HS 8542), enriched with semiconductor supplier and production-stage context from the ETO Semiconductor Supply Chain dataset.

See [\`docs/PROJECT_SCOPE.md\`](docs/PROJECT_SCOPE.md) for the project boundary, data choices, prediction target, architecture, team split, and mentor-approval item.

## First data-engineering step: validate ETO source tables

The ETO source is maintained by Georgetown CSET in [\`georgetown-cset/eto-chip-explorer\`](https://github.com/georgetown-cset/eto-chip-explorer). AtmoGraph pins the five CSV downloads to upstream commit [\`98dcb78\`](https://github.com/georgetown-cset/eto-chip-explorer/commit/98dcb7821ff96d723a2ca4ff0feed77e591b204e) so the same source snapshot can be retrieved again.

From the repository root, download the source CSVs and validate their schemas and cross-table IDs:

\`\`\`bash
python scripts/validate_eto_data.py --download
\`\`\`

The files are saved under \`data/eto/\` and are not intended to be committed. Existing files are preserved; pass \`--overwrite\` only when you deliberately want to replace them with the pinned upstream snapshot.

To validate files already downloaded:

\`\`\`bash
python scripts/validate_eto_data.py
\`\`\`

The command prints a JSON report and exits non-zero when required files, columns, IDs, references, years, or market-share values fail validation. Warnings identify source conditions that require care, including repeated identical provider rows. ETO market-share values are optional and rounded in the source; the validator does not enforce that supplier shares sum to 100%.

## Reproducible UN Comtrade extraction

The repository now includes a resumable monthly importer for the four in-scope HS6 codes. It uses the registered-account Data API, not the public preview endpoint (which is limited to 500 rows).

Set your subscription key in the current shell; do not put it in a command-line argument or commit it:

```powershell
$env:UN_COMTRADE_API_KEY = "your-key"
```

Preview the query plan first. The reporter code below is an India syntax example only; replace it with the mentor-approved UN M49 reporter codes:

```powershell
python scripts/download_comtrade.py --reporters 356 --classification H5 --start-period 201701 --end-period 201712 --dry-run
python scripts/download_comtrade.py --reporters 356 --classification H5 --start-period 201701 --end-period 201712
```

Choose one classification for a panel: `H5` (HS 2017) or `H6` (HS 2022). The script makes one request per reporter-month, asks for all partners, removes the World aggregate (partner code `0`) to avoid double counting, and writes raw JSON snapshots, per-query normalized CSVs, a combined `ic_imports_monthly.csv`, and a resumable manifest under `data/comtrade/`. It records query parameters and retrieval timestamps, keeps quantity-estimation and classification flags, and never fills missing months or quantities with zero.

The Free API plan allows up to 100,000 records per Data API call, 500 calls per day, and one call per second. The script enforces those limits in a single output directory, waits between requests, and skips completed reporter-months on rerun. Run only one downloader process at a time against that output directory. A 9-year monthly series is 108 calls per reporter, so a multi-reporter panel may need several days. If a response reaches the record cap or is inconsistent, the script stops instead of saving a possibly truncated result.

See [`docs/COMTRADE_DATA_CONTRACT.md`](docs/COMTRADE_DATA_CONTRACT.md) for the normalization and provenance rules. The API key and downloaded data are not committed.

## Comtrade normalized-data contract check

The trade graph expects a cleaned, import-only monthly HS 8542 CSV. The contract and validation rules are documented in [\`docs/COMTRADE_DATA_CONTRACT.md\`](docs/COMTRADE_DATA_CONTRACT.md). Once the team has produced that normalized file, validate it with:

\`\`\`bash
python scripts/validate_trade_data.py data/comtrade/ic_imports_monthly.csv
\`\`\`

This check validates the standardized CSV; it does **not** fetch Comtrade data. Missing months and blank quantities remain unknown, not zero.


## Audit Comtrade coverage before selecting reporters

After downloading and validating a panel, produce a coverage report for the candidate reporter set:

```bash
python scripts/audit_comtrade_coverage.py data/comtrade/ic_imports_monthly.csv --start-period 201701 --end-period 202512 --manifest data/comtrade/manifest.json --output data/comtrade/coverage_report.json
```

The report shows reporter-month and reporter-by-HS6 coverage, exact missing months, partner counts, quantity completeness, monthly row counts, duplicate observation keys, and the classification revision. It rejects mixed H5/H6 panels and the UN Comtrade World aggregate (code `0`) so neither can silently inflate bilateral coverage. Narrow the start/end period for a shorter pilot. Use observed coverage to choose reporters; missing observations remain unknown, not zero. This is a coverage audit, not a data downloader or a claim that every absent month means zero trade.

## Tests

Run the offline unit tests with:

\`\`\`bash
python -m unittest discover -s tests -v
\`\`\`

The ETO and Comtrade validators use only the Python standard library. They do not synthesize records, fill missing trade values, or change upstream source data.
