#!/usr/bin/env python3
"""Exercise a built b4b through a POSIX controlling terminal.

Run with python3 tests/terminal.py PATH_TO_B4B.
"""

import errno
import fcntl
import http.client
import json
import os
from pathlib import Path
import pty
import re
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
    def __init__(self, binary, options, candidates=b"alpha\nbeta\ngamma\n", *, terminal_stdin=False, env=None):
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
            if not terminal_stdin:
                os.dup2(self.input.fileno(), 0)
            os.dup2(self.output.fileno(), 1)
            environment = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("FZF_")
            }
            environment["TERM"] = "xterm-256color"
            if env:
                environment.update(env)
            os.execve(binary, [binary, *options], environment)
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

    def test_default_command_streams_from_terminal_before_exit(self):
        with TerminalSession(self.binary, [], terminal_stdin=True,
                             env={"FZF_DEFAULT_COMMAND": "printf 'from command\n'; sleep 10"}) as terminal:
            terminal.see(b"from command")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"from command\n"))

    def test_become_replaces_process_and_preserves_exit_status(self):
        with self.session('--bind=enter:become(printf "picked:%s\\n" {}; exit 7)') as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (7, b"picked:alpha\n"))
            terminal.test_pty_restored()

    def test_become_supports_query_fields_and_preserved_placeholder_whitespace(self):
        options = ["--query=aa z", "--delimiter=:", '--bind=enter:become(printf "<%s>[%s]%s" {2} {s2} {q:2})']
        with TerminalSession(self.binary, options, candidates=b"x: aa  :z\n") as terminal:
            terminal.see(b"1/1")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"<aa>[ aa  ]z"))

    def test_become_leaves_file_placeholder_available_to_replacement(self):
        with self.session("--print0", "--bind=enter:become(cat {f})") as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\0"))

    def test_select_one_enters_picker_when_two_matches_arrive_before_eof(self):
        with TerminalSession(self.binary, ["--select-1"], candidates=None) as terminal:
            terminal.feed(b"first\nsecond\n")
            terminal.see(b"2/2")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"first\n"))

    def test_exit_zero_enters_picker_once_a_match_arrives(self):
        with TerminalSession(self.binary, ["--exit-0"], candidates=None) as terminal:
            terminal.feed(b"first\n")
            terminal.see(b"1/1")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"first\n"))

    def test_print_queue_carries_across_chained_bindings(self):
        with self.session("--print-query", "--expect=ctrl-t",
                          "--bind=enter:print(first)", "--bind=enter:+print(second)+accept") as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"\n\nfirst\nsecond\nalpha\n"))

    def test_expect_prints_the_requested_alias(self):
        with self.session("--expect=ctrl-m") as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"ctrl-m\nalpha\n"))

    def test_wait_delays_action_chain_until_piped_input_finishes(self):
        with TerminalSession(self.binary, ["--bind=start:wait+last+accept"], candidates=None) as terminal:
            terminal.feed(b"first\n")
            terminal.see(b"first")
            terminal.feed(b"last\n")
            terminal.close_candidates()
            self.assertEqual(terminal.finish(), (0, b"last\n"))

    def test_background_transform_keeps_input_responsive(self):
        command = '--bind=ctrl-t:bg-transform-header(printf "background header\\n"; sleep 20)'
        with self.session(command) as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\x14\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_background_transform_executes_action_chain(self):
        command = '--bind=ctrl-t:bg-transform(printf "change-query(beta)+wait+accept\\n")'
        with self.session("--print-query", command) as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\x14")
            self.assertEqual(terminal.finish(), (0, b"beta\nbeta\n"))

    def test_chained_background_jobs_can_both_complete(self):
        command = (
            '--bind=ctrl-t:bg-transform-header(sleep 0.15; printf "header finished")'
            '+bg-transform-footer(printf "footer finished")'
        )
        with self.session(command) as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\x14")
            terminal.see(b"footer finished")
            terminal.see(b"header finished")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_query_word_movement_and_deletion(self):
        query = "camelCaseHTTP2_xyz/foo-bar abc"
        with self.session(
            "--disabled", "--print-query", f"--query={query}",
            "--bind=enter:beginning-of-line+forward-subword+kill-subword+put(!)+accept",
        ) as terminal:
            terminal.see(query.encode())
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"camel!HTTP2_xyz/foo-bar abc\nalpha\n"))

    def test_preview_environment_and_clear_with_no_matches(self):
        command = (
            '--preview=printf "visible-before-clear"; sleep 0.1; '
            'printf "\033[2Jquery=%s pane=%sx%s" {q} "$FZF_PREVIEW_COLUMNS" "$FZF_PREVIEW_LINES"'
        )
        with self.session("--query=missing", "--preview-window=down,25%", command) as terminal:
            terminal.see(b"visible-before-clear")
            previous = len(terminal.screen)
            terminal.see(b"query=missing pane=")
            self.assertNotIn(b"visible-before-clear", terminal.screen[previous:])
            terminal.send(b"\x1b")
            self.assertEqual(terminal.finish(), (130, b""))

    def test_zero_size_preview_can_still_execute(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "preview-result")
            options = ["--preview-window=0", f"--preview=printf %s {{}} > '{path}'"]
            with self.session(*options) as terminal:
                terminal.see(b"3/3")
                deadline = time.monotonic() + 3
                while not path.exists() and time.monotonic() < deadline:
                    terminal.read(0.02)
                self.assertEqual(path.read_text(), "alpha")
                terminal.send(b"\r")
                self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_focus_transform_updates_header(self):
        with self.session("--layout=reverse", '--bind=focus:transform-header(printf "focus:%s" {})') as terminal:
            terminal.see(b"focus:alpha")
            terminal.send(b"\x1b[B")
            terminal.see(b"focus:beta")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"beta\n"))

    def test_timer_timer_triggers_bound_action(self):
        with self.session("--bind=every(0.05):print(tick)+accept") as terminal:
            self.assertEqual(terminal.finish(), (0, b"tick\nalpha\n"))

    def test_wrap_keeps_candidate_intact(self):
        record = b"a" * 82 + b" tail-token"
        with TerminalSession(self.binary, ["--wrap=word", "--wrap-sign=>>"], candidates=record + b"\n") as terminal:
            terminal.see(b"tail-token")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, record + b"\n"))

    def test_multiline_zero_record_remains_one_selection(self):
        record = b"first-line\nsecond-line"
        with TerminalSession(self.binary, ["--read0", "--print0"], candidates=record + b"\0") as terminal:
            terminal.see(b"second-line")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, record + b"\0"))

    def test_configured_tabs_and_separator(self):
        options = ["--tabstop=4", "--separator=."]
        with TerminalSession(self.binary, options, candidates=b"ab\tcd\n") as terminal:
            terminal.see(b"ab  cd")
            terminal.see(b".....")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"ab\tcd\n"))

    def test_preview_streams_and_does_not_block_selection(self):
        options = ['--preview=printf "preview started\\n"; sleep 20']
        with self.session(*options) as terminal:
            terminal.see(b"preview started")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_reload_tracks_current_identity(self):
        options = [
            "--track", "--id-nth=1", "--delimiter=:", "--layout=reverse",
            '--bind=ctrl-r:reload(printf "2:new-two\\n1:new-one\\n")',
        ]
        with TerminalSession(self.binary, options, candidates=b"1:old-one\n2:old-two\n") as terminal:
            terminal.see(b"old-one")
            terminal.send(b"\x12")
            terminal.see(b"new-one")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"1:new-one\n"))

    def test_reload_sync_keeps_marked_identity(self):
        options = [
            "--track", "--multi", "--id-nth=1", "--delimiter=:", "--layout=reverse",
            '--bind=ctrl-r:reload-sync(printf "2:new-two\\n1:new-one\\n")',
        ]
        with TerminalSession(self.binary, options, candidates=b"1:old-one\n2:old-two\n") as terminal:
            terminal.see(b"old-one")
            terminal.send(b"\t")
            terminal.see(b"(1)")
            terminal.send(b"\x12")
            terminal.see(b"new-one")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"1:new-one\n"))

    def test_reload_streams_before_command_exit(self):
        options = ['--bind=ctrl-r:reload(printf "new candidate\\n"; sleep 20)']
        with self.session(*options) as terminal:
            terminal.see(b"alpha")
            terminal.send(b"\x12")
            terminal.see(b"new candidate")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"new candidate\n"))

    def test_reload_sync_keeps_old_list_while_running(self):
        options = ['--bind=ctrl-r:reload-sync(printf "new candidate\\n"; sleep 20)']
        with self.session(*options) as terminal:
            terminal.see(b"alpha")
            terminal.send(b"\x12")
            terminal.read(0.18)
            self.assertNotIn(b"new candidate", terminal.screen)
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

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

    def test_candidate_and_preview_only_render_safe_color_escapes(self):
        line = b"\x1b[31mred-text\x1b[999;999H\x1b[0m"
        opts = ["--ansi", "--preview=printf '\\033[32mpreview-green\\033[0m'"]
        with TerminalSession(self.binary, opts, candidates=line + b"\n") as terminal:
            terminal.see(b"\x1b[31mred-text")
            terminal.see(b"\x1b[32mpreview-green")
            self.assertNotIn(b"\x1b[999;999H", terminal.screen)
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"red-text\n"))

    def test_preview_only_passes_inline_kitty_and_sixel_graphics(self):
        output = (
            "printf 'before\\n"
            "\\033_Ga=T,t=f;YWJj\\033\\\\"
            "\\033P+qblocked\\033\\\\"
            "\\033_Ga=T,f=32,s=1,v=1;AAAAAA==\\033\\\\"
            "\\033P0;0;0q~\\033\\\\after\\n'"
        )
        with TerminalSession(self.binary, ["--preview=" + output]) as terminal:
            terminal.see(b"\x1b_Ga=T,f=32,s=1,v=1,q=2,C=1;AAAAAA==\x1b\\")
            terminal.see(b"\x1bP0;0;0q~\x1b\\")
            self.assertNotIn(b"\x1b_Ga=T,t=f", terminal.screen)
            self.assertNotIn(b"\x1bP+qblocked", terminal.screen)
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_preview_scrollbar_uses_second_glyph(self):
        options = ["--preview=for i in $(seq 99); do printf 'preview-%s\\n' \"$i\"; done", "--scrollbar=θΦ"]
        with TerminalSession(self.binary, options) as terminal:
            terminal.see("Φ".encode())
            self.assertNotIn("θ".encode(), terminal.screen)
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_ambidouble_uses_two_cells_for_ambiguous_text(self):
        with TerminalSession(self.binary, ["--ambidouble", "--query=·"], candidates="x·y\n".encode()) as terminal:
            terminal.see(b"\x1b[20;5H\x1b[?25h")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, "x·y\n".encode()))

    def test_adaptive_height_reserves_layout_and_reports_content_size(self):
        sizes = [
            (["--height=~10"], b"5"),
            (["--height=~10", "--border", "--padding=1"], b"5"),
            (["--height=10%", "--min-height=4+", "--border", "--padding=1"], b"6"),
            (["--height=10%", "--min-height=4+", "--input-border", "--list-border"], b"10"),
        ]
        for flags, expected in sizes:
            options = flags + ['--bind=start:become(printf "%s" "$FZF_LINES")']
            with TerminalSession(self.binary, options) as terminal:
                self.assertEqual(terminal.finish(), (0, expected), flags)

    def test_adaptive_height_starts_when_open_input_fills_the_window(self):
        with TerminalSession(self.binary, ["--height=~5"], candidates=None) as terminal:
            terminal.feed(b"alpha\n")
            terminal.read(0.1)
            self.assertNotIn(b"alpha", terminal.screen)
            terminal.feed(b"beta\ngamma\n")
            terminal.see(b"alpha")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_preview_alternative_uses_pane_size(self):
        options = [
            "--preview-window=right,50%,<40(up,50%)",
            "--preview=test \"$FZF_PREVIEW_COLUMNS\" -gt 60 && printf wide-preview",
        ]
        with TerminalSession(self.binary, options) as terminal:
            terminal.see(b"wide-preview")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_fuzzy_highlight_marks_only_matched_characters(self):
        options = ["--query=abc", "--color=hl:31,hl+:31"]
        with TerminalSession(self.binary, options, candidates=b"a---b---c\n") as terminal:
            for letter in (b"a", b"b", b"c"):
                terminal.see(b"\x1b[38;5;31m" + letter + b"\x1b[0m")
            self.assertNotIn(b"\x1b[38;5;31ma---", terminal.screen)
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"a---b---c\n"))

    def test_independent_section_borders_and_preview_label(self):
        opts = [
            "--list-border=bold", "--list-label=Candidates",
            "--input-border=double", "--input-label=Filter",
            "--header-border=sharp", "--header-label=Header", "--header=STATIC",
            "--header-lines=1", "--header-lines-border=none",
            "--footer-border=rounded", "--footer-label=Status", "--footer=FOOT",
            "--preview=printf 'PREVIEW'", "--preview-window=up,25%,border-sharp",
            "--preview-label=Inspect",
        ]
        with TerminalSession(self.binary, opts, candidates=b"INPUT HEADER\nalpha\nbeta\n") as terminal:
            for text in ("┏", "╔", "┌", "╭", "Candidates", "Filter", "Header", "Status", "PREVIEW", "Inspect", "INPUT HEADER"):
                terminal.see(text.encode())
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_horizontal_scroll_exposes_match_and_frozen_fields(self):
        record = b"FIRST:" + b"x" * 100 + b" needle " + b"y" * 100 + b":LAST"
        opts = [
            "--delimiter=:", "--freeze-left=1", "--freeze-right=1",
            "--query=needle", "--hscroll-off=2",
        ]
        with TerminalSession(self.binary, opts, candidates=record + b"\n") as terminal:
            for text in (b"FIRST:", b"needle", b":LAST"):
                terminal.see(text)
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, record + b"\n"))

    def test_style_label_color_and_gap(self):
        with self.session(
            "--style=full:double",
            "--border=double",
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

    def test_modified_keys_and_alt_character_case(self):
        options = [
            "--bind=alt-A:print(upper),alt-a:print(lower),ctrl-alt-left:print(combo)",
            "--bind=ctrl-shift-page-up:print(page),ctrl-6:print(caret),insert:accept",
        ]
        with self.session(*options) as terminal:
            terminal.see(b"3/3")
            terminal.send(b"\x1bA\x1ba\x1b[1;7D\x1b[5;6~\x1e\x1b[2~")
            self.assertEqual(terminal.finish(), (0, b"upper\nlower\ncombo\npage\ncaret\nalpha\n"))

    def test_tty_device_falls_back_to_stderr(self):
        for option in ("--no-tty-default", "--tty-default=/no-such-b4b-terminal"):
            with self.subTest(option=option), self.session(option) as terminal:
                terminal.see(b"3/3")
                terminal.send(b"\r")
                self.assertEqual(terminal.finish(), (0, b"alpha\n"))

    def test_wait_cancel_runs_remaining_key_actions(self):
        options = ["--bind=start:wait+last+accept", "--bind=esc:cancel+first+accept"]
        with TerminalSession(self.binary, options, candidates=None) as terminal:
            terminal.feed(b"first\nlast\n")
            terminal.see(b"2/2")
            terminal.send(b"\x1b")
            self.assertEqual(terminal.finish(), (0, b"first\n"))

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

    def test_tcp_listener_authenticates_before_running_actions(self):
        options = ["--listen=0", '--bind=load:transform-header(printf "port:%s!" "$FZF_PORT")']
        with TerminalSession(self.binary, options, env={"FZF_API_KEY": "b4b-test-key"}) as terminal:
            terminal.see(b"port:")
            port = None
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                match = re.search(rb"port:(\d+)!", terminal.screen)
                if match:
                    port = int(match[1])
                    break
                terminal.read(0.05)
            self.assertIsNotNone(port)

            def post(body, headers):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    connection.request("POST", "/", body=body, headers=headers)
                    response = connection.getresponse()
                    return response.status, response.read()
                finally:
                    connection.close()

            self.assertEqual(post("change-query(beta)", {})[0], 401)
            headers = {"X-API-Key": "b4b-test-key"}
            self.assertEqual(post("change-query(beta)", {**headers, "Origin": "https://example.org"})[0], 403)
            self.assertEqual(post("change-query(gamma)", headers), (200, b""))
            terminal.see(b"1/3")
            terminal.send(b"\r")
            self.assertEqual(terminal.finish(), (0, b"gamma\n"))

    def test_listener(self):
        with tempfile.TemporaryDirectory(prefix="b4b-test-", dir="/tmp") as directory:
            path = Path(directory) / "control.sock"
            with self.session(f"--listen={path}") as terminal:
                terminal.see(b"3/3")
                status, body = unix_http(path, target="/?limit=1&offset=1")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["matches"][0]["text"], "beta")
                status, body = unix_http(path, "POST", body=b"invalid-action")
                self.assertEqual((status, body), (400, b"unknown action: invalid-action\n"))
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
