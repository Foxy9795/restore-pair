"""Rehearse an ordered series of SQLite backups and select a verified fallback."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from restore_rehearsal import MAX_ASSERTIONS, parse_assertion, rehearse


MAX_CONTRACT_BYTES = 65536
MAX_CANDIDATES = 10
MAX_WITNESS_KEYS = 100
MIN_KEY, MAX_KEY = -(2**63), 2**63 - 1


def unique_keys(entries):
    obj = {}
    for key, value in entries:
        if key in obj:
            raise ValueError("Contract contains a duplicate key.")
        obj[key] = value
    return obj


def read_contract(path):
    with path.open("rb") as source:
        raw = source.read(MAX_CONTRACT_BYTES + 1)
    if len(raw) > MAX_CONTRACT_BYTES:
        raise ValueError("Contract exceeds 64 KiB.")
    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Contract must be a UTF-8 JSON object.") from None
    version = obj.get("version") if isinstance(obj, dict) else None
    if type(version) is int and version == 2:
        if set(obj) != {"version", "min_rows", "required_integer_keys"}:
            raise ValueError("Version 2 requires exactly version, min_rows and required_integer_keys.")
        witnesses = parse_witnesses(obj["required_integer_keys"])
    elif type(version) is int and version == 1 and set(obj) == {"version", "min_rows"}:
        witnesses = []
    else:
        raise ValueError("Contract requires exactly 'version': 1 and 'min_rows'.")
    minima = obj["min_rows"]
    if not isinstance(minima, dict) or not 1 <= len(minima) <= MAX_ASSERTIONS:
        raise ValueError("min_rows requires 1 to 100 distinct table thresholds.")
    checks = []
    for table, threshold in minima.items():
        if type(threshold) is not int or not 0 <= threshold < 10**18:
            raise ValueError("Every threshold must be an integer from 0 to 999999999999999999.")
        try:
            checks.append(parse_assertion(f"{table}={threshold}"))
        except argparse.ArgumentTypeError as error:
            raise ValueError(str(error)) from None
    return sorted(checks), witnesses, hashlib.sha256(raw).hexdigest()


def parse_witnesses(value):
    if not isinstance(value, dict) or not 1 <= len(value) <= MAX_WITNESS_KEYS:
        raise ValueError("required_integer_keys requires 1 to 100 table entries.")
    witnesses = []
    total = 0
    for table, spec in value.items():
        if not isinstance(spec, dict) or set(spec) != {"column", "values"}:
            raise ValueError("Each integer witness requires exactly column and values.")
        column, values = spec["column"], spec["values"]
        if not isinstance(column, str):
            raise ValueError("Integer witness identifiers must be supported names.")
        try:
            for identifier in (table, column):
                parse_assertion(f"{identifier}=0")
                identifier.encode("utf-8")
        except (argparse.ArgumentTypeError, UnicodeError):
            raise ValueError("Integer witness identifiers must be supported names.") from None
        if not isinstance(values, list) or not 1 <= len(values) <= MAX_WITNESS_KEYS - total:
            raise ValueError("Specify 1 to 100 integer witness values across all tables.")
        if any(type(key) is not int or not MIN_KEY <= key <= MAX_KEY for key in values):
            raise ValueError("Witness values must be signed 64-bit integers.")
        if len(set(values)) != len(values):
            raise ValueError("Duplicate witness values for a table are not allowed.")
        total += len(values)
        witnesses.append((table, column, tuple(values)))
    return sorted(witnesses)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path, help="versioned JSON assertions")
    parser.add_argument("backups", type=Path, nargs="+", help="ordered backups, preferred first")
    parser.add_argument("--max-mib", type=int, default=1024, help="maximum size of each backup")
    parser.add_argument("--timeout", type=int, default=120, help="cooperative seconds per candidate")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable recovery receipt")
    args = parser.parse_args(argv)
    if not 1 <= args.max_mib <= 1024**2 or not 1 <= args.timeout <= 86400:
        parser.error("size or timeout is outside the supported range")
    if len(args.backups) > MAX_CANDIDATES:
        parser.error("at most 10 backup candidates per run")
    try:
        checks, witnesses, contract_digest = read_contract(args.contract)
    except (OSError, ValueError) as error:
        detail = "Could not read contract." if isinstance(error, OSError) else str(error)
        if args.json:
            print(json.dumps({"receipt_version": 1, "status": "invalid_contract", "error": detail}))
            return 2
        parser.error(detail)

    receipt = {"receipt_version": 1, "contract_sha256": contract_digest,
               "selection_policy": "first passing candidate in supplied order",
               "selected_index": None, "candidates": []}
    for number, backup in enumerate(args.backups, start=1):
        config = argparse.Namespace(backup=backup, max_mib=args.max_mib,
                                    timeout=args.timeout, min_rows=checks, integer_witnesses=witnesses)
        evidence, code = rehearse(config)
        receipt["candidates"].append({"index": number, "filename": backup.name,
                                      "check_exit_code": code, "evidence": evidence})
        if code == 0 and receipt["selected_index"] is None:
            receipt["selected_index"] = number

    selected = receipt["selected_index"]
    code = 0 if selected == 1 else (2 if selected is None else 1)
    receipt["status"] = {0: "preferred_verified", 1: "fallback_verified", 2: "none_verified"}[code]
    if args.json:
        print(json.dumps(receipt, ensure_ascii=True, indent=2))
    else:
        print("Recovery: " + receipt["status"].replace("_", " "))
        for option in receipt["candidates"]:
            evidence = option["evidence"]
            failing = [c["check"] + (":" + ascii(c["table"]) if "table" in c else "")
                       for c in evidence["checks"] if not c["passed"]]
            detail = evidence.get("error") or (", ".join(failing) if failing else "")
            print(f"#{option['index']} {ascii(option['filename'])}: {evidence['status']}"
                  + (f" ({detail})" if detail else ""))
        if selected is not None:
            print(f"Candidate #{selected} passed, but no production restore was performed.")
    return code


if __name__ == "__main__":
    sys.exit(main())
