"""Find and minimize existing Python source rejected by the generator's checker."""

from __future__ import annotations

import argparse
import hashlib
import sys
import tokenize
import warnings
from pathlib import Path

sys.path.insert(1, str(Path(__file__).parent.parent / "ast_decompiler"))

from tests.find_valid_source import minimize_if_valid


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths", nargs="+", type=Path, help="Files or directories to scan"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).parent / "tests" / "valid_source_samples",
        help="Directory for minimized samples (default: tests/valid_source_samples)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Continue after a finding (default: stop at first)",
    )
    args = parser.parse_args()

    files: set[Path] = set()
    for path in args.paths:
        if path.is_file():
            files.add(path.resolve())
        elif path.is_dir():
            files.update(
                file.resolve() for file in path.rglob("*.py") if file.is_file()
            )
        else:
            parser.error(f"Path does not exist: {path}")

    findings = 0
    for file in sorted(files):
        print(f"Checking {file}", flush=True)
        try:
            with tokenize.open(file) as source_file:
                source = source_file.read()
        except (OSError, UnicodeError, SyntaxError) as error:
            print(f"Skipping {file}: {error}", file=sys.stderr)
            continue

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            minimized = minimize_if_valid(source)
        if minimized is None:
            continue

        args.output.mkdir(parents=True, exist_ok=True)
        sample = (
            args.output / f"{hashlib.sha256(minimized.encode('utf-8')).hexdigest()}.py"
        )
        sample.write_text(minimized, encoding="utf-8")
        print(f"Saved sample: {sample}")
        findings += 1
        if not args.all:
            break

    print(f"Found {findings} sample(s).")


if __name__ == "__main__":
    main()
