# SARIF export

`migrivex ci --format sarif` (or `--sarif FILE`) emits a **SARIF 2.1.0** log for
the findings observed in the change set. The export is produced locally; nothing
is uploaded unless your workflow chooses to.

## Shape

```json
{
  "version": "2.1.0",
  "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
  "runs": [
    {
      "tool": {
        "driver": {
          "name": "Migrivex",
          "version": "0.2.0",
          "rules": [{"id": "PREFLIGHT-DATA-001", "...": "..."}]
        }
      },
      "results": [
        {
          "ruleId": "PREFLIGHT-DATA-001",
          "ruleIndex": 0,
          "level": "error",
          "message": {"text": "The candidate declares DROP_TABLE ..."},
          "locations": [
            {
              "physicalLocation": {
                "artifactLocation": {"uri": "db/migrations/0002_x.sql",
                                     "uriBaseId": "%SRCROOT%"},
                "region": {"startLine": 1, "startColumn": 1}
              }
            }
          ],
          "partialFingerprints": {"migrivexFinding/v1": "PF-..."},
          "properties": {"severity": "CRITICAL", "confidence": "STATIC_EVIDENCE"}
        }
      ]
    }
  ]
}
```

## Guarantees

- **Schema:** `version` is `2.1.0` and `$schema` points at the SARIF 2.1.0
  schema.
- **Rule identity:** one `rule` per distinct `rule_id`; every result carries the
  matching `ruleIndex` and `ruleId`.
- **Locations:** a result has a `physicalLocation` **only** when the finding has
  a real line. A finding without a line is exported without `locations` — a
  line is never invented.
- **Severity:** mapped to SARIF levels — `CRITICAL`/`HIGH` → `error`, `MEDIUM`
  → `warning`, `LOW`/`INFO` → `note`. `properties["security-severity"]` carries
  the conventional numeric score (`9.0`/`7.0`/`5.0`/`3.0`/`0.0`).
- **Identity:** each result carries a `partialFingerprints` entry derived from
  the engine's deterministic `finding_id`, so a finding keeps its identity
  across runs.
- **Provenance:** `run.properties` and the invocation record the base and head
  revisions and the Migrivex version.
- **Determinism:** rules are sorted by id and results by
  `(rule_id, path, line, fingerprint)`, so the same input yields byte-identical
  output.

## Uploading to Code Scanning (optional)

The action does not upload. To upload, add a step and grant the permission:

```yaml
permissions:
  contents: read
  security-events: write

steps:
  - uses: Mathues56/migrivex@<verified-ref>
    with:
      format: sarif
      output: migrivex.sarif

  - uses: github/codeql-action/upload-sarif@v3
    with:
      sarif_file: migrivex.sarif
    if: always()
```

The upload is gated on `security-events: write`, which a fork often does not
hold; the local SARIF file is produced regardless, so the report is never lost.
