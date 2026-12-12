"""Plan a read-only recovery of supported application backup copies."""
from __future__ import annotations

import argparse
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import sqlite3
import sys

from forgejo_lfs import check_lfs, summarize_lfs
from paperless_probe import (CheckpointMismatch, checkpoint_identity, choose,
                             ensure_checkpoint_identity, read_checkpoint,
                             verify_checkpoint_database)
from restore_pair import run
from restore_pair_demo import scenario
from stage_recovery import stage


def preferred_recovery(result, require_newest=False):
    """Do not promote an older database if a complete newest-DB plan exists."""
    newest, selected = result["newest_pair"], result["recommendation"]
    if selected and selected["db"] == newest["db"]:
        return {"kind": "single_pair", "db": selected["db"], "media": selected["media"]}
    if result.get("newest_db_mixed_plan", {}).get("complete", False):
        return {"kind": "stage_newest", "db": newest["db"]}
    if selected and not require_newest:
        return {"kind": "older_database", "db": selected["db"], "media": selected["media"]}
    return {"kind": "none"}


def summarize(result, adapter):
    """Render an operator/shareable summary without file names, IDs, or paths."""
    total_key = "asset_count" if adapter == "immich" else "total"
    newest, selected = result["newest_pair"], result["recommendation"]
    lines = [
        f"Restore Pair | {adapter}",
        "Backup indexes refer to the supplied oldest-first input order.",
        "",
        "Database  Media  Verified  Status",
    ]
    for row in result["pairs"]:
        label = "compatible" if row["verified"] == row[total_key] else "incomplete"
        lines.append(f"{row['db']:>8}  {row['media']:>5}  {row['verified']:>4}/{row[total_key]:<4} {label}")
    if "checkpoint" in result:
        lines.append("Pinned checkpoint matched the database and the supplied Restic snapshot ID.")
    lines += ["", f"Newest pair: {newest['verified']}/{newest[total_key]} verified."]
    preferred = result["preferred_recovery"]["kind"]
    if preferred == "stage_newest":
        lines.append("Preferred recovery: keep the newest database and stage originals from multiple media copies.")
    elif preferred == "none" and selected:
        lines.append("No allowed recovery under --require-newest.")
    if selected:
        label = "Recommended pair" if preferred in ("single_pair", "older_database") else "Older database fallback (not preferred)"
        lines.append(f"{label}: database {selected['db']}, media {selected['media']} "
                     f"({selected['verified']}/{selected[total_key]} verified).")
        if selected["db"] != newest["db"]:
            absent = selected.get("newest_database_ids_absent", selected.get("newer_ids_absent", []))
            changed = selected.get("newest_ids_with_different_original", [])
            archive = selected.get("newest_ids_with_different_archive", [])
            moved = selected.get("newest_ids_with_different_path", [])
            unknown = selected.get("newest_ids_with_unverifiable_comparison", [])
            lines.append("WARNING: Using an older database can lose newer application metadata.")
            lines.append(f"Newer IDs absent: {len(absent)}; changed original checksums: {len(changed)}; "
                         f"changed archive checksums: {len(archive)}; changed paths: {len(moved)}; "
                         f"uncertain comparisons: {len(unknown)}.")
    else:
        lines.append("No compatible single pair found.")
    if (plan := result.get("newest_db_mixed_plan")) is not None:
        lines.append(f"Newest Immich database, combined snapshots: {plan['verified']}/{newest[total_key]} verified.")
        if plan["complete"] and preferred == "stage_newest":
            lines.append("Use private JSON output to stage verified originals into a new directory.")
    if (plan := result.get("newest_database_content_plan")) is not None:
        lines.append(f"Newest Paperless database, content search: {plan['documents_fully_verified']}/"
                     f"{plan['documents']} verified (advisory only).")
    lines += ["", "Scope: referenced file bytes only. Rehearse the application restore separately."]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="restore-pair", description=__doc__)
    try:
        installed_release = version("restore-pair")
    except PackageNotFoundError:
        installed_release = "uninstalled source checkout"
    parser.add_argument("--version", action="version", version=f"%(prog)s {installed_release}")
    commands = parser.add_subparsers(dest="command", required=True)
    for adapter in ("immich", "paperless"):
        scan = commands.add_parser(adapter, help=f"compare {adapter} backups without writing to them")
        scan.add_argument("--db", type=Path, action="append", required=True, help="database backup, oldest first")
        scan.add_argument("--media", type=Path, action="append", required=True, help="media directory, oldest first")
        scan.add_argument("--format", choices=("summary", "json"), default="summary",
                          help="JSON includes private paths/IDs; summary does not")
        scan.add_argument("--require-newest", action="store_true",
                          help="exit 3 unless the newest database has a valid recovery")
        if adapter == "immich":
            scan.add_argument("--strict-standalone-dump", action="store_true",
                              help="require native terminal framing for standalone PostgreSQL dumps")
            scan.add_argument("--plan-mixed", action="store_true", help="plan newest DB recovery using multiple media copies")
        else:
            scan.add_argument("--plan-relocated", action="store_true", help="look for renamed original/archive contents")
            scan.add_argument("--checkpoint-receipt", type=Path, metavar="JSON",
                              help="check exactly one Restic generation against an independently pinned receipt")
            scan.add_argument("--checkpoint-sha256", help="independently recorded SHA-256 of the receipt bytes")
            scan.add_argument("--restic-snapshot-id", help="full ID used for the native Restic restore (not latest)")
    demo = commands.add_parser("demo", help="try a synthetic recovery without your own files")
    demo.add_argument("--format", choices=("summary", "json"), default="summary")
    forgejo = commands.add_parser("forgejo-lfs", help="check one pinned Forgejo LFS file without restoring")
    forgejo.add_argument("--db", type=Path, required=True, help="standalone SQLite backup")
    forgejo.add_argument("--repo", type=Path, required=True, help="bare OWNER/REPO.git directory from a backup")
    forgejo.add_argument("--lfs", type=Path, action="append", required=True, help="local LFS storage root, oldest first")
    forgejo.add_argument("--commit", required=True, help="full pinned SHA-1 commit from an independent record")
    forgejo.add_argument("--member", required=True, help="path of a regular LFS-pointer file in the commit")
    forgejo.add_argument("--format", choices=("summary", "json"), default="summary")
    stager = commands.add_parser("stage-immich", help="copy verified originals to a new scratch folder only")
    stager.add_argument("--plan", type=Path, required=True, help="private JSON emitted by immich --plan-mixed --format json")
    stager.add_argument("--db", type=Path, required=True, help="the newest database used to create the plan")
    stager.add_argument("--media", type=Path, action="append", required=True, help="same media directories in the original order")
    stager.add_argument("--destination", type=Path, required=True, help="new scratch folder; must not exist")
    args = parser.parse_args(argv)
    exact = args.command == "paperless" and any(x is not None for x in (
        args.checkpoint_receipt, args.checkpoint_sha256, args.restic_snapshot_id))
    if exact and (not all((args.checkpoint_receipt, args.checkpoint_sha256, args.restic_snapshot_id))
                  or len(args.db) != 1 or len(args.media) != 1 or args.plan_relocated):
        parser.error("checkpoint mode requires all three checkpoint arguments, one --db, "
                     "one --media and no --plan-relocated")
    try:
        if args.command == "demo":
            output = scenario()
            output["preferred_recovery"] = preferred_recovery(output)
            if args.format == "json":
                print(json.dumps({key: output[key] for key in ("newest_pair", "recommendation")}, indent=2))
            else:
                print("Synthetic demo only. No application files were used.\n")
                print(summarize(output, "immich"))
            return 0 if output["preferred_recovery"]["kind"] == "single_pair" else 3
        if args.command == "forgejo-lfs":
            output = check_lfs(args.db, args.repo, args.lfs, args.commit, args.member)
            print(json.dumps(output, indent=2) if args.format == "json" else summarize_lfs(output))
            return 0 if output["recommended_storage"] is not None else 3
        if args.command == "stage-immich":
            manifest = json.loads(args.plan.read_text(encoding="utf-8"))
            print(json.dumps(stage(manifest, args.media, args.destination, args.db), indent=2))
            return 0
        if args.command == "immich":
            output = run(args.db, args.media, include_mixed=args.plan_mixed,
                         strict_standalone=args.strict_standalone_dump)
        else:
            checkpoint = None
            if exact:
                identity = checkpoint_identity(args.db[0])
                checkpoint = read_checkpoint(args.checkpoint_receipt, args.checkpoint_sha256,
                                             args.restic_snapshot_id, args.db[0])
                ensure_checkpoint_identity(args.db[0], identity)
            output = choose(args.db, args.media, plan_relocated=args.plan_relocated, checkpoint=checkpoint)
            if exact:
                verify_checkpoint_database(args.db[0], checkpoint)
                ensure_checkpoint_identity(args.db[0], identity)
                output["checkpoint"] = {"status": "match",
                                        "scope": "pinned receipt, asserted Restic ID, database bytes and catalog IDs"}
    except CheckpointMismatch as exc:
        if args.format == "json":
            print(json.dumps({"checkpoint": {"status": "mismatch", "reason": str(exc)},
                              "recommendation": None, "preferred_recovery": {"kind": "none"}}, indent=2))
        else:
            print(f"Checkpoint rejected: {exc}. No recovery recommendation.")
        return 3
    except (OSError, ValueError, EOFError, sqlite3.Error, TypeError, AttributeError, KeyError) as exc:
        if getattr(args, "format", "") == "summary":
            print("Could not check the backups. Verify that inputs are supported and readable; "
                  "use --format json locally for private diagnostic detail.", file=sys.stderr)
        else:
            print(f"Restore Pair could not finish: {exc}", file=sys.stderr)
        return 2
    output["preferred_recovery"] = preferred_recovery(output, args.require_newest or exact)
    print(json.dumps(output, indent=2) if args.format == "json" else summarize(output, args.command))
    return 0 if output["preferred_recovery"]["kind"] != "none" else 3


if __name__ == "__main__":
    sys.exit(main())
