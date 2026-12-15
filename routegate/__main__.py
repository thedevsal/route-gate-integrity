"""python -m routegate build ROOT --pins F --out M | check ROOT M   (exit 0 ok, 1 check failed, 2 refused)"""

import argparse
import json
import sys
from pathlib import Path

from . import integrity


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="routegate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write the manifest; refuses if file counts differ from the pins")
    b.add_argument("root")
    b.add_argument("--pins", required=True)
    b.add_argument("--out", required=True)
    c = sub.add_parser("check", help="compare a deployed tree with its manifest")
    c.add_argument("root")
    c.add_argument("manifest")
    args = ap.parse_args(argv)
    if args.cmd == "build":
        try:
            manifest = integrity.build(Path(args.root), integrity.load_pins(Path(args.pins)))
        except (integrity.PinMismatch, ValueError) as e:
            print(f"REFUSED: {e}")
            return 2
        integrity.write_manifest(manifest, Path(args.out))
        print(f"manifest: {len(manifest['files'])} files, pins {manifest['pins']}")
        return 0
    result = integrity.check(Path(args.root), json.loads(Path(args.manifest).read_text(encoding="utf-8")))
    print("\n".join(result.lines()))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
