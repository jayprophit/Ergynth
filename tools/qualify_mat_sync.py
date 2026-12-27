"""Run from repo root with python -m tools.qualify_mat_sync [MAT:0001 ...]."""
import argparse
import json

from server.mat import MatAdapter


def main():
    parser = argparse.ArgumentParser(description="Verify up to 12 records against the pinned MAT snapshot")
    parser.add_argument("records", nargs="*", default=["MAT:0001", "MAT:0079"])
    args = parser.parse_args()
    if not 1 <= len(args.records) <= 12 or len(set(args.records)) != len(args.records):
        parser.error("provide 1–12 distinct MAT identifiers")
    adapter = MatAdapter()
    for key in args.records:
        adapter.get(key)
    for key in args.records:
        remote = adapter.sync_record(key)
        if remote["record"] != adapter.get(key)["record"] or not remote["validation"]["valid"]:
            raise SystemExit("MAT validation failed for " + key)
        print(json.dumps({"schema": "ergynth.mat.sync/1", "mat_id": key,
                          "provenance": remote["provenance"], "validation": remote["validation"]},
                         sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
