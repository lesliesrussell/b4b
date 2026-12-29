#!/usr/bin/env python3
"""Exercise a built b4b through a POSIX controlling terminal.

Run with python3 tests/terminal.py PATH_TO_B4B.
"""

import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import signal
import socket
import struct
import sys
import tempfile
import termios
import time
import unittest


class TerminalSession:
    def __init__(self, binary, options, candidates=b"alpha\nbeta\ngamma\n"):
        self.writer = None
        self.output = tempfile.TemporaryFile()
        if candidates is None:
            reader, self.writer = os.pipe()
            self.input = os.fdopen(reader, "rb")
        else:
            self.input = tempfile.TemporaryFile()
            self.input.write(candidates)
            self.input.seek(0)
        self.screen = bytearray()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            self.close_candidates()
            os.dup2(self.input.fileno(), 0)
            os.dup2(self.output.fileno(), 1)
            env = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("FZF_")
            }
            env["TERM"] = "xterm-256color"
            os.execve(binary, [binary, *options], env)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 20, 72, 0, 0))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.pid is not None:
            try:
                os.kill(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(self.pid, 0)
        os.close(self.fd)
        self.close_candidates()
        self.input.close()
        self.output.close()

    def read(self, timeout):
        if not select.select([self.fd], [], [], timeout)[0]:
            return False
        try:
            data = os.read(self.fd, 65536)
        except OSError as error:
            if error.errno == errno.EIO:
                return True
            raise
        self.screen.extend(data)
        return not data

    def see(self, text):
        deadline = time.monotonic() + 5
        while text not in self.screen:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self.read(remaining):
                raise AssertionError(f"Terminal did not show {text!r}: {self.screen[-400:]!r}")

    def send(self, data):
        os.write(self.fd, data)

    def feed(self, data):
        os.write(self.writer, data)

    def close_candidates(self):
        if self.writer is not None:
            os.close(self.writer)
            self.writer = None

    def finish(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.read(0.025)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.pid = None
                self.output.seek(0)
                return os.waitstatus_to_exitcode(status), self.output.read()
        raise AssertionError("Finder did not exit")

    def test_pty_restored(self):
        mode = termios.tcgetattr(self.fd)
        assert mode[3] & termios.ICANON, "Terminal did not return to canonical mode"
        assert mode[3] & termios.ECHO, "Terminal echo remained disabled"


def unix_http(path, method="GET", target="/", body=b""):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5)
        connection.connect(str(path))
        request = (
            f"{method} {target} HTTP/1.1\r\nHost: localhost\r\n"
            f"Connection: close\r\nContent-Length: {len(body)}\r\n\r\n"
        )
        connection.sendall(request.encode() + body)
        chunks = []
        while chunk := connection.recv(65536):
            chunks.append(chunk)
    head, response = b"".join(chunks).split(b"\r\n\r\n", 1)
    return int(head.split(b" ", 2)[1]), response


class TerminalTests(unittest.TestCase):
    def session(self, *options):
        return TerminalSession(self.binary, options)

    def test_accept_before_candidate_pipe_eof(self):
        with TerminalSession(self.binary, [], candidates=None) as terminal:
            terminal.feed(b"early record\n")
            terminal.see(b"early record")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"early record\n"))

    def test_tail_updates_while_candidate_pipe_is_open(self):
        options = ["--tail=2", "--header-lines=1", "--accept-nth={n}:{1}"]
        with TerminalSession(self.binary, options, candidates=None) as terminal:
            terminal.feed(b"header\nfirst\n")
            terminal.see(b"first")
            terminal.feed(b"second\n")
            terminal.see(b"second")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"2:second\n"))

    def test_sync_waits_for_candidate_pipe_eof(self):
        with TerminalSession(self.binary, ["--sync"], candidates=None) as terminal:
            terminal.feed(b"early record\n")
            deadline = time.monotonic() + 0.15
            while time.monotonic() < deadline:
                terminal.read(max(0, deadline - time.monotonic()))
            self.assertNotIn(b"early record", terminal.screen)
            terminal.close_candidates()
            terminal.see(b"early record")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"early record\n"))

    def test_query_and_print(self):
        with self.session("--print-query", "--height=60%", "--border") as terminal:
            terminal.see(b"3/3")
            terminal.send(b"ga")
            terminal.see(b"1/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"ga\ngamma\n"))
            terminal.test_pty_restored()

    def test_style_label_color_and_gap(self):
        with self.session(
            "--style=full:double",
            "--border-label=picker",
            "--border-label-pos=-4:bottom",
            "--color=prompt:#f0f0f0",
            "--gap=2",
            "--gap-line=.",
        ) as terminal:
            terminal.see("╔".encode())
            terminal.see(b"picker")
            terminal.see(b"\x1b[38;2;240;240;240m")
            terminal.see(b".....")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_multiple_selection(self):
        with self.session("--multi") as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\x1b[Z\x1b[Z")
            terminal.see(b"3/3 (2)")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\nbeta\n"))

    def test_escape(self):
        with self.session() as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\x1b")
            self.assertEqual(terminal.finish(), (130, b""))
            terminal.test_pty_restored()

    def test_cancel_clears_query_before_exiting(self):
        with self.session("--query=gamma", "--bind=esc:cancel") as terminal:
            terminal.see(b"1/3")
            terminal.send(b"\x1b")
            terminal.see(b"3/3")
            terminal.send(b"\x1b")
            self.assertEqual(terminal.finish(), (130, b""))

    def test_query_transform_and_one_event(self):
        with self.session(
            "--bind=ctrl-t:transform-query:printf gamma",
            "--bind=one:accept",
        ) as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\x14")
            self.assertEqual(terminal.finish(), (0, b"gamma\n"))

    def test_accept_or_print_query(self):
        with self.session(
            "--query=missing", "--print-query", "--print0",
            "--expect=ctrl-a", "--bind=enter:accept-or-print-query",
        ) as terminal:
            terminal.see(b"0/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"missing\0"))

    def test_raw_mode_keeps_input_order(self):
        with self.session("--raw", "--query=beta") as terminal:
            terminal.see(b"1/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_start_reload_and_preview(self):
        with self.session(
            '--bind=start:reload(printf "new\\nsecond\\n")',
            '--preview=printf "Preview: %s" {}',
        ) as terminal:
            terminal.see(b"Preview: new")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"new\n"))

    def test_listener(self):
        with tempfile.TemporaryDirectory(prefix="b4b-test-", dir="/tmp") as directory:
            path = Path(directory) / "control.sock"
            with self.session(f"--listen={path}") as terminal:
                terminal.see(b"3/3")
                status, body = unix_http(path, target="/?limit=1&offset=1")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["matches"][0]["text"], "beta")
                status, _ = unix_http(path, "POST", body=b"change-query(gamma)")
                self.assertEqual(status, 200)
                terminal.see(b"1/3")
                terminal.send(b"\r")
                self.assertEqual(terminal.finish(), (0, b"gamma\n"))
            self.assertFalse(path.exists())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    TerminalTests.binary = str(Path(sys.argv.pop()).resolve())
    unittest.main()
