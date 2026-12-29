"""Run CLI regression tests against a built b4b binary.

Build with `blood build -o b4b`, then run `python3 tests/smoke.py`.
Add `--reference` to check the same fixtures against fzf on PATH.
"""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class Case:
    name: str
    args: tuple[str, ...]
    stdin: bytes
    stdout: bytes
    status: int = 0
    diagnostic: bytes = b""
    defaults: str = ""
    defaults_file: str = ""


CASES = (
    Case(
        "explicit empty delimiter splits Unicode scalars",
        ("--delimiter=", "--accept-nth=2,-1", "-f", ""),
        "é水a\n🙂λz\n".encode(),
        "水a\nλz\n".encode(),
    ),
    Case(
        "regex delimiter skips empty match adjacent to a consuming match",
        ("--delimiter=a*", "--accept-nth=2,-1", "-f", ""),
        b"abc\naaaaa\n",
        b"bc\n\n",
    ),
    Case(
        "regex delimiter accepts case flags, noncapturing groups and whitespace classes",
        ("--delimiter=(?i)(?:[\\s:]|x)+", "--accept-nth=-1", "-f", ""),
        b"firstX: SECOND\t\nleft x right\n",
        b"SECOND\nright\n",
    ),
    Case(
        "terminal delimiter strips only one suffix from a full projection",
        ("--delimiter=:", "--accept-nth=..", "-f", ""),
        b"a:b:\na:::\n",
        b"a:b\na::\n",
    ),
    Case(
        "negative range start with positive end is rejected",
        ("--accept-nth=-2..2", "-f", ""),
        b"a b c\n",
        b"",
        status=2,
        diagnostic=b"invalid format",
    ),
    Case(
        "long option and score ordering",
        ("--filter=abc", "--print-query"),
        b"a_b_c\nabc\nabz\nxabcx\n",
        b"abc\nabc\na_b_c\nxabcx\n",
    ),
    Case(
        "attached short operand and unsorted input",
        ("-fabc", "+s"),
        b"a_b_c\nabc\nabz\nxabcx\n",
        b"a_b_c\nabc\nxabcx\n",
    ),
    Case(
        "extended OR, inverse, and prefix",
        ("--filter", "^foo | ^baz !bar", "--no-sort"),
        b"foo first\nfoo bar\nbaz\nbaz bar\nquux\n",
        b"foo first\nbaz\n",
    ),
    Case(
        "case override",
        ("-f", "ABC", "-i", "--no-sort"),
        b"abc\nABC\nanother\n",
        b"abc\nABC\n",
    ),
    Case(
        "accent normalization",
        ("-f", "cafe", "--no-sort"),
        "café\ncafe\nfoo\n".encode(),
        "café\ncafe\n".encode(),
    ),
    Case(
        "literal mode",
        ("-f", "cafe", "--literal", "--no-sort"),
        "café\ncafe\nfoo\n".encode(),
        b"cafe\n",
    ),
    Case(
        "NUL records, embedded newline, and query",
        ("-f", "ab", "--read0", "--print0", "--print-query", "--no-sort"),
        b"a\nb\0ab\0junk\0",
        b"ab\0a\nb\0ab\0",
    ),
    Case(
        "ANSI removal",
        ("--filter=foo", "--ansi", "--print-query"),
        b"\x1b[31mfoo\x1b[0m\n\x1b[32mfood\x1b[0m\n",
        b"foo\nfoo\nfood\n",
    ),
    Case(
        "ANSI input preserves a truncated sequence's text and handles backspace",
        ("--filter=", "--ansi"),
        b"abc\x08def\nprefix\x1b[31\nend\x1b\n",
        b"abdef\nprefix31\nend\x1b\n",
    ),
    Case(
        "field template and tail preserve original ordinal",
        ("-f", "", "--accept-nth={n}:{2},{1}", "-d", "|", "--tail=1"),
        b"A|B|C\nD|E|F\n",
        b"1:E,D\n",
    ),
    Case(
        "ordinal with reversed input and a reserved header",
        ("-f", "", "--accept-nth={n}:{2},{1}", "-d", "|", "--tac", "--header-lines=1"),
        b"Head|top\nA|B\nC|D\n",
        b"2:D,C\n1:B,A\n",
    ),
    Case(
        "tail counts the header against the input limit",
        ("-f", "", "--header-lines=1", "--tail=3", "--accept-nth={n}", "--tac"),
        b"header\none\ntwo\nthree\nfour\n",
        b"4\n3\n",
    ),
    Case(
        "invalid UTF-8 replacement in NUL records",
        ("-f", "", "--read0", "--print0"),
        b"\xffone\0two\0",
        "�one\0two\0".encode(),
    ),
    Case(
        "field projection with regex delimiter",
        ("-f", "", "--accept-nth=2,1", "-d", "[ ,]+"),
        b"left,right\nfirst second\n",
        b"rightleft\nsecondfirst\n",
    ),
    Case(
        "default option file, environment, and CLI precedence",
        ("--filter=abc",),
        b"a_b_c\nabc\nfile words\nenv words\n",
        b"abc\nabc\na_b_c\n",
        defaults="--filter 'env words' --sort --print-query",
        defaults_file="--no-sort --filter 'file words' # first layer\n",
    ),
    Case(
        "argument beginning with a dash",
        ("-f", "--"),
        b"-\n--\n---\n",
        b"--\n---\n",
    ),
    Case(
        "no match still prints the query",
        ("--filter=none", "--print-query"),
        b"apples\n",
        b"none\n",
        status=1,
    ),
    Case("empty input", ("--filter=",), b"", b"", status=1),
    Case(
        "automatic selection with expect and query",
        ("-q", "target", "-1", "--print-query", "--expect=ctrl-j"),
        b"target\nmiss\n",
        b"target\n\ntarget\n",
    ),
    Case("automatic exit", ("-q", "target", "-0"), b"nope\n", b"", status=1),
    Case(
        "missing operand",
        ("-f",),
        b"",
        b"",
        status=2,
        diagnostic=b"query string required",
    ),
    Case(
        "unknown option",
        ("--b4b-unknown-option",),
        b"",
        b"",
        status=2,
        diagnostic=b"unknown option: --b4b-unknown-option",
    ),
)


def check_case(program: str, case: Case, directory: Path) -> bool:
    env = {name: value for name, value in os.environ.items() if not name.startswith("FZF_")}
    if case.defaults:
        env["FZF_DEFAULT_OPTS"] = case.defaults
    if case.defaults_file:
        defaults_path = directory / "defaults"
        defaults_path.write_text(case.defaults_file, encoding="utf-8")
        env["FZF_DEFAULT_OPTS_FILE"] = str(defaults_path)

    try:
        result = subprocess.run(
            [program, *case.args],
            input=case.stdin,
            capture_output=True,
            env=env,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"{program}: {case.name}: {error}", file=sys.stderr)
        return False

    expected = (case.status, case.stdout)
    actual = (result.returncode, result.stdout)
    diagnostic_matches = (
        case.diagnostic in result.stderr if case.diagnostic else not result.stderr
    )
    if actual == expected and diagnostic_matches:
        return True

    print(
        f"{program}: {case.name}\n"
        f"  expected status and stdout {expected!r}\n"
        f"  received status and stdout {actual!r}\n"
        f"  stderr {result.stderr!r}",
        file=sys.stderr,
    )
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", default="./b4b", help="path to built b4b")
    parser.add_argument(
        "--reference",
        nargs="?",
        const="fzf",
        metavar="PROGRAM",
        help="also run the fixtures against fzf or a given executable",
    )
    args = parser.parse_args()

    programs = [str(Path(args.binary).resolve())]
    if args.reference:
        reference = shutil.which(args.reference)
        if reference is None:
            parser.error(f"cannot find reference executable {args.reference!r}")
        programs.append(reference)

    failed = 0
    with TemporaryDirectory(prefix="b4b-smoke-") as temp:
        directory = Path(temp)
        for program in programs:
            for case in CASES:
                if not check_case(program, case, directory):
                    failed += 1

    total = len(programs) * len(CASES)
    print(f"{total - failed}/{total} CLI checks passed")
    return int(failed != 0)


if __name__ == "__main__":
    sys.exit(main())
