"""Verify generated shell scripts with python3 tests/shell.py [path/to/b4b]."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class ShellIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory(prefix="b4b-shell-")
        cls.addClassCleanup(cls.directory.cleanup)
        cls.root = Path(cls.directory.name)
        cls.env = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith("FZF_")
        }
        bindir = cls.root / "bin"
        bindir.mkdir()
        (bindir / "b4b").symlink_to(cls.binary)
        cls.env.update(
            HOME=str(cls.root),
            HISTFILE=os.devnull,
            XDG_CACHE_HOME=str(cls.root / "cache"),
            XDG_CONFIG_HOME=str(cls.root / "config"),
            XDG_DATA_HOME=str(cls.root / "data"),
            PATH=os.pathsep.join([str(bindir), os.environ.get("PATH", os.defpath)]),
            FZF_COMPLETION_OPTS="--filter=completion-target",
        )
        (cls.root / "completion-target file").touch()

    def executable(self, name):
        path = os.environ.get(f"B4B_{name.upper()}") or shutil.which(name)
        if path is None:
            self.skipTest(f"{name} is unavailable")
        return path

    def generated(self, flavor, suffix=None):
        path = self.root / f"integration.{suffix or flavor}"
        path.write_bytes(
            subprocess.check_output(
                [self.binary, f"--{flavor}"], env=self.env, timeout=10
            )
        )
        return path

    def shell(self, executable, flags, script=None):
        return subprocess.run(
            [executable, *flags, *([] if script is None else [script])],
            env=self.env,
            cwd=self.root,
            capture_output=True,
            check=True,
            timeout=10,
        ).stdout

    def test_bash_completion_and_multiline_history(self):
        bash = self.executable("bash")
        self.generated("bash")
        self.shell(bash, ["-n", "integration.bash"])
        output = self.shell(
            bash,
            ["--noprofile", "--norc", "-c"],
            """
            source ./integration.bash
            _b4b_complete_path cat 'completion**' path
            printf '%s\\0' "${COMPREPLY[@]}"
            set -o history; history -c; history -s $'printf first\\nsecond'; _b4b_history_records
            """,
        )
        self.assertEqual(output, b"completion-target file\0printf first\nsecond\0")

    def test_zsh_completion_quotes_the_result(self):
        zsh = self.executable("zsh")
        self.generated("zsh")
        self.shell(zsh, ["-n", "integration.zsh"])
        output = self.shell(
            zsh,
            ["-f", "-c"],
            r"""
            source ./integration.zsh
            zle() { : }
            LBUFFER='cat completion**'
            _b4b_completion_widget
            print -r -- "$LBUFFER"
            """,
        )
        self.assertEqual(output, b"cat completion-target\\ file \n")

    def test_fish_source_registers_widgets(self):
        fish = self.executable("fish")
        self.generated("fish")
        self.shell(fish, ["--no-config", "-n", "integration.fish"])
        output = self.shell(
            fish,
            ["--no-config", "-c"],
            "source ./integration.fish; b4b_key_bindings; bind",
        )
        for widget in (b"_b4b_file_widget", b"_b4b_history_widget", b"_b4b_directory_widget"):
            self.assertIn(widget, output)

    def test_nushell_import_registers_keybindings(self):
        nu = self.executable("nu")
        self.generated("nushell", "nu")
        output = self.shell(
            nu,
            ["--no-config-file", "-c"],
            """
            use ./integration.nu *
            $env.config.keybindings | get name | where {|name| $name =~ '^b4b_' } | to json --raw
            """,
        )
        self.assertEqual(
            sorted(json.loads(output)), ["b4b_alt_c", "b4b_ctrl_r", "b4b_ctrl_t"]
        )


if __name__ == "__main__":
    ShellIntegrationTests.binary = str(Path(sys.argv.pop(1) if len(sys.argv) > 1 else "b4b").resolve())
    unittest.main()
