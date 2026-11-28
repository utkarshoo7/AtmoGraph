# UN Comtrade normalized CSV contract

## Purpose and boundary

This contract defines the **cleaned input file** consumed by AtmoGraph's trade-validation and graph-preparation steps. It is not the raw UN Comtrade API response and it does not claim that any trade data has already been downloaded.

The first panel is limited to monthly imports of finished electronic integrated circuits under HS6 codes \`854231\`, \`854232\`, \`854233\`, and \`854239\`, for January 2017 through December 2025. HS \`854290\` parts are outside this panel. Keep one documented HS classification revision across the panel.

The file is import-only: each row represents a reporting economy's import observation from a declared partner. Do not append mirror export records to the same file. A partner field is a customs-reported partner, not proof of original manufacturing origin or a physical shipping route.

## File and columns

Default path: \`data/comtrade/ic_imports_monthly.csv\`.

| Column | Required | Meaning and rules |
|---|---:|---|
| \`reporter\` | Yes | Positive 1-3 digit UN M49 reporter code for the importing/reporting economy. Keep it as text so leading zeros are not lost; country names belong in \`reporter_name\`. Code \`0\` (World aggregate) is not a bilateral country and is rejected. |
| \`partner\` | Yes | Positive 1-3 digit UN M49 partner code declared on the import observation. Keep it as text so leading zeros are not lost; country names belong in \`partner_name\`. Code \`0\` (World aggregate) is not a bilateral partner and is excluded. |
| \`period\` | Yes | Calendar month in \`YYYYMM\` form, within \`201701\`–\`202512\`. |
| \`hs_code\` | Yes | One of \`854231\`, \`854232\`, \`854233\`, or \`854239\`. A dotted source form such as \`8542.31\` is accepted by the validator and normalized for scope checking. |
| \`import_value_usd\` | Yes | Non-negative numeric import value already expressed in USD. Do not mix currencies or apply an undocumented conversion. |
| \`quantity_tonnes\` | No | Optional quantity normalized to metric tonnes. Leave blank when the source quantity is absent, non-mass, or cannot be converted reliably. Do not put a raw quantity in an unknown unit in this column. |

The validator allows additional source/provenance columns. Keep the raw API extract separately and preserve the source quantity, unit, classification revision, query parameters, retrieval timestamp, and observation/status fields in the raw or accompanying metadata. Do not replace raw extracts with this normalized file.

## Data-handling rules

- Missing months are **unknown**, not zero trade. Do not manufacture zero rows to complete the panel.
- A blank \`quantity_tonnes\` is missing information, not a zero quantity.
- Convert a source quantity only after confirming its unit. Never sum unlike units or HS6 series with incompatible units.
- Duplicate (\`reporter\`, \`partner\`, \`period\`, \`hs_code\`) keys require review. They may reflect additional source dimensions; aggregate them only after deciding what those dimensions mean. If only some duplicate rows have quantity, a summed quantity is partial and must not be treated as complete.
- Keep reporter/partner identifiers and display names in separate fields or lookup tables. Do not mix codes and names in the same identifier column. The validator and coverage audit require positive 1-3 digit numeric M49 codes; the downloader excludes partner code \`0\` (World aggregate).
- Preserve source provenance so every cleaned row can be traced to the raw extract and query that produced it.

## Reproducible API extraction

Use `scripts/download_comtrade.py` to retrieve the panel from the registered-account UN Comtrade Data API. The public preview API is not suitable for the full panel because its responses are limited to 500 rows. The Free Data API plan currently allows up to 100,000 records per call, 500 API calls per day, and one call per second. The downloader uses the subscription key in the `Ocp-Apim-Subscription-Key` request header; it never writes the key to the URL, manifest, raw response, or CSV.

Set `UN_COMTRADE_API_KEY` in the shell environment, then run a dry-run before downloading:

```powershell
$env:UN_COMTRADE_API_KEY = "your-key"
python scripts/download_comtrade.py --reporters 356 --classification H5 --start-period 201701 --end-period 201712 --dry-run
python scripts/download_comtrade.py --reporters 356 --classification H5 --start-period 201701 --end-period 201712
```

The `356` reporter is an India syntax example, not a recommended panel selection. Supply the mentor-approved UN M49 reporter codes. The supported window is `201701`–`202512`; each request covers one reporter, one month, the four in-scope HS6 codes, import flow `M`, and all partners (the `partnerCode` filter is omitted). The API's World aggregate row (`partnerCode=0`) is removed from the normalized bilateral panel to prevent double counting.

Select exactly one HS revision per output directory: `H5` is the 2017 edition and `H6` is the 2022 edition. Use a separate output directory if the team needs to compare revisions; the manifest refuses to mix them. The default output is:

- `data/comtrade/raw/{H5|H6}/reporter_{code}_{YYYYMM}.json`: source response snapshot.
- `data/comtrade/normalized/{H5|H6}/reporter_{code}_{YYYYMM}.csv`: normalized rows for one query.
- `data/comtrade/ic_imports_monthly.csv`: combined panel from all completed query files.
- `data/comtrade/manifest.json`: query parameters, completed query keys, row counts, retrieval timestamps, and API-call counts by Asia/Kolkata date.

The manifest is the resume checkpoint. Re-running the same request skips a completed reporter-month; if the Free daily quota is exhausted, rerun on a later day. The call counter is scoped to this output directory, so use one downloader process and one output directory for the panel. The script waits 1.05 seconds after each request to remain below the one-call-per-second limit. A failed request consumes a call from the daily budget, but is not marked complete.

Normalization is deliberately conservative:

- `primaryValue` becomes `import_value_usd` (UN Comtrade trade values are in US dollars).
- `netWgt` is in kilograms and becomes `quantity_tonnes = netWgt / 1000` only when it is positive. A missing or zero net weight stays blank in `quantity_tonnes`; the raw net-weight field is retained.
- Supplementary `qty` and `qtyUnitAbbr` are retained separately and are never assumed to be tonnes.
- `isnetWgtEstimated`, `isQtyEstimated`, `isReported`, `isAggregate`, and `isOriginalClassification` are retained for downstream quality decisions. UN Comtrade documents that quantity and weight may be standardized or estimated.
- No missing reporter-month, partner, or quantity observation is converted into a zero. A response that reaches the 100,000-record cap or whose returned count does not match its data array is rejected rather than silently truncated.

The automated tests use mocked API responses and do not make live network calls. After a real download, run the validator below on the combined CSV.

Official references: [API documentation](https://comtrade.un.org/en/api-docs), [Free and Premium subscription limits](https://comtrade.un.org/en/subscriptions), [HS 2017 reference table](https://comtrade.un.org/en/reference-tables?table=cmd:H5), [HS 2022 reference table](https://comtrade.un.org/en/reference-tables?table=cmd:H6), and [UNSD trade data processing and validation methodology](https://comtradeapi.un.org/files/v1/app/wiki/UNSD_Method_trade_data_processing_v6-17_Jun_2019.pdf).

## Validation

Run from the repository root:

\`\`\`bash
python scripts/validate_trade_data.py data/comtrade/ic_imports_monthly.csv
\`\`\`

Use strict mode when duplicate-key warnings should block a pipeline step:

\`\`\`bash
python scripts/validate_trade_data.py data/comtrade/ic_imports_monthly.csv --strict-warnings
\`\`\`

The standard-library validator checks required columns, non-empty identifiers, period format and scope, HS6 scope, finite non-negative import values, optional quantity values, empty datasets, and duplicate observation keys. It reports row counts, period range, HS6 codes, missing quantity rows, and warnings as JSON. It does not download data, validate the upstream API query, prove that the selected classification revision is consistent, or infer missing months as zero.

The downstream graph should use exporter/partner → importer/reporter direction for a \`REPORTED_IMPORT\` relationship, while retaining the reporter/partner semantics and period/HS6 provenance. This is a reported-partner exposure network, not a verified physical supply-chain map.


## Coverage audit and query-completion evidence

For a downloader-produced panel, pass the matching resume manifest to the coverage audit:

```bash
python scripts/audit_comtrade_coverage.py data/comtrade/ic_imports_monthly.csv \
  --start-period 201701 --end-period 202512 \
  --manifest data/comtrade/manifest.json \
  --output data/comtrade/coverage_report.json
```

The manifest lets the audit distinguish a completed reporter-month request with zero normalized bilateral rows from a month with no completion evidence. It also checks that the manifest's row counts and HS classification match the normalized CSV. A completed empty response is not interpreted as zero trade.

Without a manifest, the audit can only infer whether a month has rows in the CSV. In that mode, `missing_months` does not establish whether a request was never made or completed without bilateral rows. Use the matching manifest when assessing extraction completeness.
