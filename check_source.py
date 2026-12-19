"""Find and minimize disagreements between Python validation and the checker."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import io
import multiprocessing
import os
import sqlite3
import sys
import tokenize
import warnings
from concurrent.futures import FIRST_COMPLETED
from concurrent.futures import Future
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures import wait
from pathlib import Path
from time import monotonic
from typing import Callable
from collections.abc import Iterator

from rich.console import Console
from rich.progress import BarColumn
from rich.progress import MofNCompleteColumn
from rich.progress import Progress
from rich.progress import SpinnerColumn
from rich.progress import TextColumn
from rich.progress import TimeElapsedColumn
from rich.progress import TimeRemainingColumn

from pysource_codegen._codegen import is_valid_ast
from pysource_minimize import CouldNotMinimize
from pysource_minimize import minimize
from tests._compiler import CRASHES, parse_source
from tests._pypy import PYPY_ISSUES, sample_directory
from tests._validation import is_valid_python


def source_outcomes(source: str) -> tuple[bool, bool] | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            tree = parse_source(source)
        except SyntaxError:
            # There is no AST for the checker to replay.
            return None
        valid = is_valid_python(tree)
        if valid is None:
            return None
        return valid, is_valid_ast(tree)


def minimize_source_issue(
    source: str,
    *,
    original: tuple[bool, bool] | None = None,
    progress_callback: Callable[[int, int], None] = lambda current, total: None,
) -> str | None:
    if original is None:
        original = source_outcomes(source)
    if original is None:
        return None
    valid_python, checker_accepts = original
    if valid_python == checker_accepts:
        return None

    # Parseable source may still fail compilation. Preserve both outcomes,
    # rather than allowing minimization to switch to the opposite mismatch.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            return minimize(
                source,
                lambda candidate: source_outcomes(candidate) == original,
                compilable=False,
                progress_callback=progress_callback,
            )
        except CouldNotMinimize:
            # An unparser bug can erase the mismatch before minimization
            # starts. Keep the shortest reproducing statement as written,
            # including escapes and indentation inside multiline strings.
            lines = source.split("\n")
            best = source
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.stmt) and node.end_lineno is not None:
                    text = "\n".join(lines[node.lineno - 1 : node.end_lineno]).lstrip()
                    if len(text) < len(best) and source_outcomes(text) == original:
                        best = text
            return best


def cache_context() -> str:
    """Invalidate cached results when the compiler or validation code changes."""
    digest = hashlib.sha256()
    interpreter = Path(sys.executable).stat()
    digest.update(
        repr(
            (
                sys.implementation.name,
                sys.version,
                sys.flags.optimize,
                interpreter.st_size,
                interpreter.st_mtime_ns,
            )
        ).encode()
    )
    tests = Path(__file__).parent / "tests"
    for file in (Path(__file__), tests / "_validation.py", tests / "_compiler.py"):
        digest.update(file.read_bytes())
    for package in ("pysource_codegen", "pysource_minimize", "ast_decompiler"):
        spec = importlib.util.find_spec(package)
        if spec is None or spec.origin is None:
            continue
        root = Path(spec.origin).parent
        digest.update(package.encode())
        for file in sorted(root.rglob("*.py")):
            digest.update(str(file.relative_to(root)).encode())
            digest.update(file.read_bytes())
    return digest.hexdigest()


def python_files(root: Path) -> Iterator[Path]:
    # os.walk does not descend into directory symlinks. Resolve the root
    # once and only resolve individual files when they are symlinks.
    for directory, subdirs, names in os.walk(root.resolve()):
        parent = Path(directory)
        if parent.is_relative_to(CRASHES) or parent.is_relative_to(PYPY_ISSUES):
            subdirs.clear()
            continue
        for name in names:
            if os.path.normcase(name).endswith(".py"):
                file = parent / name
                if file.is_file():
                    yield file.resolve() if file.is_symlink() else file


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths", nargs="+", type=Path, help="Files or directories to scan"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=sample_directory("valid_source"),
        help="Directory for minimized samples (default: %(default)s)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Continue after a finding (default: stop at first)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=os.cpu_count() or 1,
        help="Number of parallel checking processes (default: CPU count)",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(__file__).parent / ".check_source_cache.sqlite3",
        help="Persistent content-hash cache",
    )
    parser.add_argument(
        "--no-cache", action="store_true", help="Ignore the persistent cache"
    )
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1")

    console = Console()
    files: set[Path] = set()
    with console.status("Collecting Python files..."):
        for path in args.paths:
            if path.is_file():
                files.add(path.resolve())
            elif path.is_dir():
                files.update(python_files(path))
            else:
                parser.error(f"Path does not exist: {path}")

    context = cache_context()
    connection = None
    if not args.no_cache:
        args.cache.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(args.cache, timeout=30)
    cache_batch: list[str] = []
    last_cache_flush = monotonic()

    def flush_cache(*, force: bool = False) -> None:
        nonlocal last_cache_flush
        if connection is None or not cache_batch:
            return
        if not force and len(cache_batch) < 100 and monotonic() - last_cache_flush < 1:
            return
        with connection:
            connection.executemany(
                "INSERT OR IGNORE INTO checked VALUES (?, ?)",
                ((context, digest) for digest in cache_batch),
            )
        cache_batch.clear()
        last_cache_flush = monotonic()

    try:
        # Skip both previous checks and duplicates already submitted in this run.
        # Only completed checks are persisted.
        seen: set[str] = set()
        if connection is not None:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS checked "
                "(context TEXT, digest TEXT, PRIMARY KEY (context, digest))"
            )
            seen.update(
                row[0]
                for row in connection.execute(
                    "SELECT digest FROM checked WHERE context = ?", (context,)
                )
            )

        def remember(digest: str) -> None:
            if connection is not None:
                cache_batch.append(digest)
                flush_cache()

        findings = checked = cache_hits = skipped = 0
        # A separate server avoids forking Rich's refresh thread on POSIX.
        start_method = (
            "forkserver"
            if "forkserver" in multiprocessing.get_all_start_methods()
            else "spawn"
        )
        worker_count = min(args.workers, max(len(files), 1))
        executor = ProcessPoolExecutor(
            max_workers=worker_count,
            mp_context=multiprocessing.get_context(start_method),
        )
        pending: dict[Future[tuple[bool, bool] | None], tuple[Path, str, str]] = {}
        interrupted = False
        try:
            with Progress(
                SpinnerColumn(),
                TextColumn("{task.description}", markup=False),
                BarColumn(),
                MofNCompleteColumn(),
                TimeElapsedColumn(),
                TimeRemainingColumn(),
                TextColumn(
                    "{task.fields[pending]} pending / {task.fields[workers]} workers"
                ),
                TextColumn("{task.fields[cached]} cached"),
                TextColumn("{task.fields[findings]} found"),
                console=console,
            ) as progress:
                task = progress.add_task(
                    "check-source",
                    total=len(files),
                    pending=0,
                    workers=worker_count,
                    cached=0,
                    findings=0,
                )
                remaining = iter(sorted(files))

                def fill_workers() -> None:
                    nonlocal cache_hits, skipped
                    # Keep another task ready per worker while results are
                    # processed and cache batches are committed.
                    while len(pending) < 2 * worker_count:
                        file = next(remaining, None)
                        if file is None:
                            break
                        try:
                            data = file.read_bytes()
                            digest = hashlib.sha256(data).hexdigest()
                            if digest in seen:
                                cache_hits += 1
                                progress.update(task, advance=1, cached=cache_hits)
                                continue
                            encoding, _ = tokenize.detect_encoding(
                                io.BytesIO(data).readline
                            )
                            source = data.decode(encoding)
                        except (
                            OSError,
                            UnicodeError,
                            SyntaxError,
                            LookupError,
                        ) as error:
                            console.print(f"Skipping {file}: {error}", markup=False)
                            skipped += 1
                            progress.advance(task)
                            continue
                        seen.add(digest)
                        future = executor.submit(source_outcomes, source)
                        pending[future] = (file, digest, source)
                    progress.update(task, pending=len(pending))

                def minimizing(current: int, total: int) -> None:
                    progress.update(
                        task, description=f"minimize: {current}/{total} nodes"
                    )

                fill_workers()
                stop = False
                while pending and not stop:
                    done, _ = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
                    flush_cache()
                    for future in done:
                        file, digest, source = pending.pop(future)
                        try:
                            outcomes = future.result()
                        except RecursionError:
                            # A deep tree can exceed the parser/replay stack.
                            # This is no verdict on the represented program.
                            console.print(
                                f"Skipping {file}: Python recursion limit exceeded",
                                markup=False,
                            )
                            outcomes = None
                        except Exception:
                            console.print(
                                f"Worker failed while checking {file}", markup=False
                            )
                            raise
                        progress.update(task, advance=1, pending=len(pending))
                        if outcomes is None:
                            skipped += 1
                            remember(digest)
                            continue
                        checked += 1
                        if outcomes[0] != outcomes[1]:
                            valid_python, checker_accepts = outcomes
                            console.print(
                                f"Mismatch in {file}: valid_python={valid_python}, "
                                f"checker_accepts={checker_accepts}",
                                markup=False,
                            )
                            progress.update(task, description="minimize")
                            flush_cache(force=True)
                            minimized = minimize_source_issue(
                                source, original=outcomes, progress_callback=minimizing
                            )
                            assert minimized is not None
                            args.output.mkdir(parents=True, exist_ok=True)
                            sample = (
                                args.output
                                / f"{hashlib.sha256(minimized.encode('utf-8')).hexdigest()}.py"
                            )
                            sample.write_text(minimized, encoding="utf-8")
                            console.print(f"Saved sample: {sample}", markup=False)
                            findings += 1
                            progress.update(
                                task, description="check-source", findings=findings
                            )
                            stop = not args.all
                        remember(digest)
                        if stop:
                            break
                    if not stop:
                        fill_workers()
                progress.update(task, pending=0)
        except KeyboardInterrupt:
            interrupted = True
            console.print("Interrupted; completed checks are cached.")
        finally:
            for future in pending:
                future.cancel()
            try:
                # Flush before waiting for workers, including on Ctrl+C or errors.
                flush_cache(force=True)
            finally:
                if pending and hasattr(executor, "terminate_workers"):
                    executor.terminate_workers()
                else:
                    executor.shutdown(wait=True, cancel_futures=True)
        console.print(
            f"Checked {checked} file(s), {cache_hits} cached/duplicate, "
            f"{skipped} skipped. Found {findings} sample(s)."
        )
        if interrupted:
            raise SystemExit(130)
    finally:
        if connection is not None:
            try:
                flush_cache(force=True)
            finally:
                connection.close()


if __name__ == "__main__":
    main()
