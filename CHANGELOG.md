# Changelog

## 0.1.0 — public preview

- Provide one installable command for Immich scans, Paperless scans, and
  Immich staging.
- Print a count-only pairing matrix by default and support private JSON.
- Provide strict newest-database validation for automation.
- Report changed or absent records, originals and archives when Paperless
  recommends an older database, rather than reporting only missing IDs.
- Verify the command end to end, including JSON plan creation, staging to a
  new folder, and unchanged inputs. Keep the prior official-image evidence
  separate from the release's synthetic command tests.
