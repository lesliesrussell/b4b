#!/usr/bin/env python3
"""Compare filter-mode wall time and verify byte-for-byte output against fzf."""

import argparse
import hashlib
import os
from pathlib import Path
import random
import statistics
import subprocess
import tempfile
import time


def fixture(path, count):
    names = ["auth", "api", "cache", "client", "config", "dispatch", "index", "logger", "server", "worker"]
    with path.open("wb") as output:
        for index in range(count):
            area = names[index % len(names)]
            leaf = names[(index // len(names)) % len(names)]
            extension = "md" if index % 7 == 0 else "py"
            output.write(f"{index:07d}|services/{area}/module_{index % 257:03d}/{leaf}_{index:07d}.{extension}|{area} {leaf}\n".encode())


def run(binary, args, input_path, env, output):
    with input_path.open("rb") as source:
        started = time.perf_counter()
        result = subprocess.run([binary, *args], stdin=source, stdout=output,
                                stderr=subprocess.PIPE, env=env, check=False, timeout=90)
        elapsed = (time.perf_counter() - started) * 1000
    if result.returncode not in (0, 1) or result.stderr:
        raise SystemExit(f"{binary} {args}: exit {result.returncode}: {result.stderr!r}")
    return result, elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("b4b", type=lambda path: str(Path(path).resolve()))
    parser.add_argument("--fzf", default="fzf")
    parser.add_argument("--runs", type=int, default=15)
    args = parser.parse_args()
    if args.runs < 3:
        parser.error("--runs must be at least 3")
    env = {key: val for key, val in os.environ.items() if not key.startswith("FZF_")}
    binaries = [args.b4b, args.fzf]
    for binary in binaries:
        print(subprocess.check_output([binary, "--version"], env=env, text=True).strip())
    cases = [
        ("Empty input", 0, ["-f", "auth"]),
        ("Small fuzzy", 1_000, ["-f", "srvauth"]),
        ("Fuzzy path", 100_000, ["--scheme=path", "-f", "srvauth"]),
        ("Fuzzy path, one worker", 100_000, ["--scheme=path", "--threads=1", "-f", "srvauth"]),
        ("Extended query, matches", 100_000, ["-f", "auth !cache .py"]),
        ("Extended query, zero matches", 100_000, ["-f", "auth !cache .py$"]),
        ("Regex-delimited fields", 100_000, ["-d", "[|]+", "--nth=2", "-f", "srvauth"]),
        ("Unsorted exact stream", 100_000, ["--no-sort", "-e", "-f", "auth"]),
        ("Dense sorted match", 100_000, ["-f", "services"]),
        ("Million-row fuzzy", 1_000_000, ["--scheme=path", "-f", "srvauth"]),
    ]
    order = random.Random(74)
    print("| Workload | Rows | Matches | b4b median | fzf median | b4b / fzf | b4b p90 | fzf p90 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    with tempfile.TemporaryDirectory(prefix="b4b-bench-") as directory:
        for label, count, options in cases:
            data = Path(directory, str(count))
            if not data.exists():
                fixture(data, count)
            expected = []
            for binary in binaries:
                result, _ = run(binary, options, data, env, subprocess.PIPE)
                expected.append((result.returncode, result.stdout.count(b"\n"),
                                 hashlib.sha256(result.stdout).digest()))
            if expected[0] != expected[1]:
                raise SystemExit(f"{label}: output bytes or exit status differ: {expected!r}")
            samples = [[], []]
            for _ in range(args.runs):
                pair = [0, 1]
                order.shuffle(pair)
                for slot in pair:
                    result, elapsed = run(binaries[slot], options, data, env, subprocess.DEVNULL)
                    if result.returncode != expected[slot][0]:
                        raise SystemExit(f"{label}: exit status changed during timing")
                    samples[slot].append(elapsed)
            first, second = (statistics.median(values) for values in samples)
            p90 = [statistics.quantiles(values, n=10, method="inclusive")[8] for values in samples]
            print(f"| {label} | {count:,} | {expected[0][1]:,} | {first:.2f} ms | {second:.2f} ms | "
                  f"{first / second:.2f}× | {p90[0]:.2f} ms | {p90[1]:.2f} ms |", flush=True)


if __name__ == "__main__":
    main()
