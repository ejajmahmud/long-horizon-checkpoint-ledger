"""CLI for Long-Horizon Checkpoint Ledger."""
import argparse
import json
from .core import CheckpointLedger


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect or verify a checkpoint ledger")
    parser.add_argument("--dir", required=True, help="Ledger directory")
    parser.add_argument("--run-id", required=True, help="Run identifier")
    args = parser.parse_args()

    ledger = CheckpointLedger(args.dir, args.run_id)
    print(json.dumps({"resume": ledger.resume_state(), "integrity": ledger.verify_artifacts().__dict__}, indent=2))


if __name__ == "__main__":
    main()
