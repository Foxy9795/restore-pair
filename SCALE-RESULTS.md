# Larger synthetic recovery rehearsal
Source baseline: `124417cfe3fad49b3b2cad1cde8ab635a414ee31`.

Run `python bench_recovery.py` from the patched repository (about 1.5 GiB free scratch). Use `--scratch-parent PATH` to choose the filesystem. No running application, credentials, network, or real data is needed. Fixture data is deterministic random-looking content, written independently to each media copy. Finish checks include verifying all staged payloads with SHA-256, checking the source database/media fingerprints, and refusing to stage when a required original is absent from every copy.

The newest pair verified 4,017 of 4,096 originals. A better single pair verified all 4,096. After making every single copy incomplete, the newest-database mixed plan staged all 4,096 exactly and preserved 196 assets the available older-database fallback omitted. The newer CLI lists the mixed plan first rather than labeling the older safe pair the recommendation in its human-readable summary. When all copies lacked one original, the CLI refused strict recovery and the stager did not create an output directory.

The reported elapsed times are local, warm Linux tmpfs measurements, not throughput promises for actual disks, photo libraries, or network storage. Files in this fixture are 16–128 KiB byte payloads, not valid encoded images. This is an independent fixture run on the private candidate, not a real-world incident, another application-backed test, or a public release.

## Disk-backed rerun

Reused the same 4,096-original database/media layout on a Linux ext4 volume and a matched tmpfs control. The fixture checked about 429 MiB of independently written media per run (8–64 KiB payloads); the older fallback omitted 196 originals. For the disk runs, fixture data was flushed and the kernel received advisory requests to drop cached pages before each timed command. The disk commands registered nonzero block input; the tmpfs control did not. Reported command times omit fixture generation, cache advice, and independent output rehashing.

Reproduce the disk run with `python bench_recovery.py --scratch-parent /path/to/scratch --size-divisor 2 --advise-cold`; use a tmpfs scratch with no advice for the matched control. This is synthetic local disk evidence, not a guarantee of cold physical storage, a NAS benchmark, or a production incident.

| Timed CLI step | ext4 run 1 | ext4 run 2 | matched tmpfs |
| --- | ---: | ---: | ---: |
| Rank nine candidate pairs | 4.093 s | 4.182 s | 0.882 s |
| Rank and plan mixed recovery | 3.797 s | 3.651 s | 0.886 s |
| Stage and verify all originals | 1.542 s | 1.399 s | 0.676 s |
| Refuse incomplete newest recovery | 3.776 s | 3.902 s | 0.935 s |

In all three runs, exactly one original absent from all copies caused a nonzero exit and no staging directory. All 35 unit and CLI tests passed against the candidate.
