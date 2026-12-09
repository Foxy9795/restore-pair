# OpenCloud backup check: a synthetic regular-file pilot

OpenCloud's native consistency command checks links, node records and blob references. This pilot shows a narrower, separate question: do known-path regular files still match an earlier verified copy byte for byte? It uses two independently generated sets of synthetic revision metadata and blobs, not an OpenCloud instance or a real backup.

## Run the pilot

From the Restore Pair repository root, with Python 3.10+ on Linux x86-64:

1. Download the executable `opencloud-9.3.0-linux-amd64` from the [official OpenCloud v9.3.0 release](https://github.com/opencloud-eu/opencloud/releases/tag/v9.3.0).
2. Mark the binary executable and run the example. The script verifies the official asset SHA-256 before executing it.

   ```sh
   chmod u+x /path/to/opencloud-9.3.0-linux-amd64
   python3 -B docs/examples/opencloud-regular-file-check/pilot.py /path/to/opencloud-9.3.0-linux-amd64
   ```

The script accepts no backup or destination paths. It generates its own scratch inputs, uses an isolated configuration directory, and runs neither an OpenCloud server nor Docker. It invokes the stock scanner as follows, with `--fail` so its exit status actually indicates findings:

```sh
opencloud backup consistency --basepath /absolute/disposable/synthetic/users --blobstore decomposed --fail
```

It captures manifests outside the source/suspect copies before assembling the two intentionally mismatched controls, then checks them with Restore Pair's existing Handoff Audit. The matched, crossed and altered inputs are read-only by file mode during verification. The harness checks that reference and input bytes stay unchanged.

| Synthetic case | Native consistency, with `--fail` | Handoff Audit against earlier reference |
| --- | --- | --- |
| Each matched generation | Pass (exit 0) | Pass, all 384 regular files match (exit 0) |
| Newer metadata with older blobs | One missing blob, one orphan (exit 1) | One missing path, one extra (exit 1) |
| One blob changed at the same path, size and mtime | No finding (exit 0) | One SHA-256 mismatch (exit 1) |

A separate link control demonstrates that Handoff Audit rejects symlinks (exit 2). Do not remove or ignore real OpenCloud links to make a full-tree audit pass. Neither this pilot nor Handoff Audit verifies an entire decomposedfs store, S3, ACLs or storage metadata, application semantics, or readiness to restore. This observation is specific to the pinned versions and fixtures; no speed or production support claim is made.

## What makes a manifest trustworthy?

The scratch test models separate storage only; file mode bits do not make the manifest externally trusted. For any independent regular-file verification, capture the manifest from a stationary, already verified source generation **before** suspected corruption, with an explicitly recorded scope, and keep it outside the backup and restore trust domain. Protect an immutable reference or independently authenticate/pin its digest. A manifest produced from the suspect restore, or one stored only next to it where both can change together, provides no independent comparison.

A matching Handoff Audit report means the included regular file bytes match the reference, not that the reference was correct or that the application is recoverable. Keep the native graph check and a proper restore rehearsal; this byte check is complementary.
