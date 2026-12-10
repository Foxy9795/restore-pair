"""Backward-compatible checkout entry point for the synthetic demo."""
from restore_pair_cli import main

if __name__ == "__main__":
    raise SystemExit(main(["demo", "--format", "json"]))
