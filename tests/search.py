"""Compare b4b search and projection with the installed fzf executable.

Run python3 tests/search.py [./b4b] [--reference fzf].
"""

import argparse
import os
from pathlib import Path
import random
import re
import shutil
import subprocess


QUERIES = (
    "a", "b", "z", "ab", "abc", "aa", "a a", "abab", "acb", "bb", "a b", "!a",
    "!a | b", "a | !b", "^b", "$", "ab$", "^ab$", "a\t b", "'b", "'a'", "!'a'",
    "^^", "!'xy", "^$", "  ", "| a", "|a", "a |", "a | b", "a | b c", "éf",
    "ae", "ü", "🧪",
)
MATCH_OPTIONS = ("--exact", "--algo=v1", "--literal", "-i", "+i", "+x", "+s", "--tac")
SCHEMES = tuple("--scheme=" + scheme for scheme in ("default", "history", "path"))
TIEBREAKERS = ("index", "length", "begin", "end", "pathname", "chunk")

DELIMITERS = (
    "a|ab", "ab|a", "a*?", "a+?", "a{2,5}?", "a{01}", "a{3,2}", "(?:ab|a)b",
    "(?:|a)*", "(?:|a)+", "(?:a?)*?", r"\Qaa\E", "(?i)a", "(?U)a+",
    "(?i)(?-i:ab)a", r"\b", r"\B", r"\D+", r"[\w:]+", r"[^\W:]+",
    r"[[:lower:][:digit:]]+", r"[[:^lower:]]+", r"\p{Greek}+", r"\p{IsGreek}+",
    r"(?i)\p{Lu}", "(?i)[α-γ]+", r"\P{Latin}+", r"\p{Nd}+", r"\x{41}",
    r"\012", "[]a]+", "[^]]", r"\Q[-*]\E", "(?<name>a)", "(?P<name>a)",
    r"\Aa", r"\z", "(?m)$", "^|$", r"\s*",
)


def ranking_cases():
    randomizer = random.Random(735271)
    alphabet = "aabbBBacdf__ ///| \t_-.éáü🧪"
    rows = sorted({
        "".join(randomizer.choices(alphabet, k=randomizer.randrange(1, 32)))
        for _ in range(1200)
    })
    randomizer.shuffle(rows)
    data = ("\n".join(rows) + "\n").encode()
    for option in (*SCHEMES, *MATCH_OPTIONS):
        for criterion in TIEBREAKERS:
            for query in QUERIES:
                yield data, (option, "--tiebreak=" + criterion, "-f", query)


def field_cases():
    data = "abcde\nxaabb\naab\nÁaαβ\nBAAZ\nAAaB\n!X ! aba!\nbbab\naabbab\nＡéÉΩÆ\n\na: :b\na\\b\n\t\n\\.\n١١a123ß\n".encode()
    for delimiter in DELIMITERS:
        for fields in ("1", "2", "-1", "..", "1,2", "{1}:{n}"):
            yield data, ("--delimiter=" + delimiter, "--accept-nth=" + fields, "-f", "")
    data = b"mmxx:xx\nxx:mmxx\nxx:xx\nmmxx:mmxx\nzz:xx:z\nxx:zz:z\n"
    for fields in ("1,2", "2,1", "1..2"):
        for criterion in ("index", "begin", "end", "pathname"):
            for query in ("xx", "xx$", "^xx", "^xx:$", "^xx$", "!xx", "^mm xx", "xx !zz"):
                yield data, ("-d", ":", "--nth=" + fields, "--tiebreak=" + criterion, "-f", query)
    data = b"a\na \na::\na:a:\n :b|ba:aa \n aa \n"
    for delimiter in (r"\s+", "a*", "a$|:"):
        for projection in ("2,1", "2,1,3", "8,1", "{1}{2}"):
            yield data, ("-d", delimiter, "--accept-nth=" + projection, "-f", "")
        for projection in ("..", "1..", "..-1", "1..-1", "01..-01", "1", "1..1"):
            yield data, ("-d", delimiter, "--nth=" + projection, "-f", "^a$")
    data = b"a|b|c\na|b\na|b|\na|\n"
    for projection in ("2", "2,1", "{2}", "{2}q", "{2}, {1}"):
        for query in ("b$", "b|$", "bq$", "b|q$", "a|$", "a$"):
            yield data, ("-d", "|", "--with-nth=" + projection, "-f", query)


def boundary_cases():
    data = (
        "-A |\na :|\n\\$_\nbab!\na-b\nab\n a—b—: ⁉ß \n_b A$ẞ \n"
        "x/ / 7\nx/ x\\ 11\n// 6\n/a\n\\a\na\nx/a\nx\\a\n"
    ).encode()
    for scheme in SCHEMES:
        for criterion in TIEBREAKERS:
            for query in (
                "!'ab", "'\\$' | 'ab!", "^'\t | | 'a\\ ' | | !^⁵\\ ",
                "\\ a\t 'ß\t 'b'", "/", "\\", "/ a", "a/",
            ):
                yield data, (scheme, "--tiebreak=" + criterion, "-f", query)


def unicode_cases():
    data = "123.xyz\n１２３．ｘｙｚ\n｡\n꟎\n꟏\n𖺠\n𖺻\nⅰ\nⅠ\nⓐ\nⒶ\n".encode()
    for mode in ("--literal", "--exact", "--algo=v1", "--algo=v2"):
        for query in ("123.xyz", "1", ".", "꟏", "𖺻", "ⅰ", "ⓐ"):
            yield data, (mode, "-f", query)


def fast_path_cases():
    text = "alpha\nALPHA\nálpha\nalphá\nalpha \npha　\nbeta\n"
    for query in ("alpha", "ALPHA", "!alpha", "pha$", "pha$ | beta", "!pha$"):
        yield text.encode(), ("--no-sort", "--exact", "-f", query)
    rows = "id|||Alpha|tail\nid|Álpha||tail\nid||beta|text\n".encode()
    for delimiter in ("[|]+", "[|]+?"):
        yield rows, ("--delimiter=" + delimiter, "--nth=2", "--accept-nth=1,2", "-f", "alpha")


def parallel_cases():
    rows = (
        f"{index % 17}/{value}/{index}"
        for index, value in enumerate(("alpha", "alpaca", "alaska", "beta", "gamma") * 840)
    )
    data = ("head\n" + "\n".join(rows) + "\n").encode()
    for count in (0, 1, 2, 7):
        for flags in ((), ("--tac",), ("--tiebreak=begin,end",), ("--no-sort",)):
            yield data, (
                f"--threads={count}", "--header-lines=1", "--delimiter=[/]",
                "--nth=2", "-f", "aa", *flags,
            )


def benchmark_cases():
    for data, options in (
        (b"alpha\nbeta\n", ("-f", "alpha")),
        (b"alpha\nbeta\n", ("-f", "missing", "--no-sort")),
        (b"alpha\0beta\0", ("-f", "alpha", "--read0", "--print0", "--print-query")),
        (b"", ("-f", "alpha")),
    ):
        yield data, ("--bench=.002s", *options)
    for flags in (
        ("--bench=0",), ("--bench=-1ms",), ("--bench=.1ns",),
        ("--bench=1.2.3s",), ("--bench=9223372036854775808ns",),
        ("--threads=-1",), ("--threads=bad",),
    ):
        yield b"alpha\nbeta\n", (*flags, "-f", "alpha")


def run(binary, flags, data, environment):
    result = subprocess.run(
        [binary, *flags], input=data, capture_output=True, env=environment, timeout=10
    )
    output = re.sub(
        rb"  \d+ iterations  avg: \d+\.\d+ms  min: \d+\.\d+ms  max: \d+\.\d+ms  total: \d+\.\d+s",
        b"  iterations",
        result.stdout,
    )
    output = re.sub(rb"  ingestion: \d+\.\d+ms", b"  ingestion: (elapsed)", output)
    return result.returncode, output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", default="./b4b")
    parser.add_argument("--reference", default="fzf")
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if binary is None and Path(args.binary).is_file():
        binary = str(Path(args.binary).resolve())
    reference = shutil.which(args.reference)
    if binary is None or reference is None:
        parser.error("both the b4b binary and the fzf reference must be executable")
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("FZF_")
    }
    total = failures = 0
    for data, flags in (
        *ranking_cases(), *field_cases(), *boundary_cases(), *unicode_cases(),
        *fast_path_cases(), *parallel_cases(), *benchmark_cases(),
    ):
        total += 1
        expected = run(reference, flags, data, environment)
        actual = run(binary, flags, data, environment)
        if actual != expected:
            failures += 1
            reference_lines = expected[1].split(b"\n")
            actual_lines = actual[1].split(b"\n")
            first = next(
                (n for n, (a, b) in enumerate(zip(reference_lines, actual_lines)) if a != b),
                min(len(reference_lines), len(actual_lines)),
            )
            print(f"Mismatch for {flags!r} at row {first + 1}")
            print(f"  fzf ({expected[0]}): {reference_lines[first:first + 2]!r}")
            print(f"  b4b ({actual[0]}): {actual_lines[first:first + 2]!r}")
    print(f"{total - failures}/{total} search oracle cases passed")
    return int(failures != 0)


if __name__ == "__main__":
    raise SystemExit(main())
