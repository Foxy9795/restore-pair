# Changelog

## 0.3.0rc2 — prerelease candidate

- Bring the installed synthetic demo and experimental single-file Forgejo LFS
  check into the same candidate as read-only Immich and Paperless verification.
- Require complete cluster framing for supported PostgreSQL cluster dumps and
  retain opt-in standalone trailer checks; neither proves SQL restorability.
- Include the Arkive operator recipe and its no-install regression test, a K8up
  export guide, and evidence-based contributor instructions.
- Retain existing comparison and staging interfaces. Separate snapshot checks
  from application-level recovery claims; no live NAS restore is certified.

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
