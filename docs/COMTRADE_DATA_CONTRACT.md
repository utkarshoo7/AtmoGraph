# UN Comtrade normalized CSV contract

## Purpose and boundary

This contract defines the **cleaned input file** consumed by AtmoGraph's trade-validation and graph-preparation steps. It is not the raw UN Comtrade API response and it does not claim that any trade data has already been downloaded.

The first panel is limited to monthly imports of finished electronic integrated circuits under HS6 codes \`854231\`, \`854232\`, \`854233\`, and \`854239\`, for January 2017 through December 2025. HS \`854290\` parts are outside this panel. Keep one documented HS classification revision across the panel.

The file is import-only: each row represents a reporting economy's import observation from a declared partner. Do not append mirror export records to the same file. A partner field is a customs-reported partner, not proof of original manufacturing origin or a physical shipping route.

## File and columns

Default path: \`data/comtrade/ic_imports_monthly.csv\`.

| Column | Required | Meaning and rules |
|---|---:|---|
| \`reporter\` | Yes | Stable UN Comtrade reporter identifier for the importing/reporting economy. Keep it as text so leading zeros are not lost. |
| \`partner\` | Yes | Stable UN Comtrade partner identifier declared on the import observation. Keep it as text. |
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
- Keep reporter/partner identifiers and display names in separate fields or lookup tables. Do not mix codes and names in the same identifier column.
- Preserve source provenance so every cleaned row can be traced to the raw extract and query that produced it.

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
