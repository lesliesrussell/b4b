# b4b

b4b is a clean-room implementation of the fzf command-line fuzzy finder in Blood. Its behavior was developed from the public command-line documentation and comparisons with the installed fzf executable. The source and runtime are independent of fzf.

## Build

The package uses Blood 0.0.23 and a POSIX terminal. The native build has been verified on macOS.

```sh
blood build --release -o b4b
./b4b --help
```

## Use

```sh
# Search files under the current directory.
./b4b

# Search a piped list interactively.
git branch --format='%(refname:short)' | ./b4b --layout=reverse

# Filter without opening a terminal interface.
printf '%s\n' src/filter.blood src/main.blood README.md | ./b4b --filter smb

# Match an exact prefix or suffix, and exclude paths containing "test".
find . -type f | ./b4b --filter '^./src/ | .md$ !test'

# Search field 2 and print field 1.
printf 'id1,build log\nid2,deploy log\n' | ./b4b -d , --nth=2 --accept-nth=1 -f deploy
```

Use the arrow keys to move, Enter to accept, and Escape or Ctrl-C to cancel. Use Tab and Shift-Tab to mark multiple items with `--multi`. Shell integration is available through `--bash`, `--zsh`, `--fish`, and `--nushell`. Put the built `b4b` binary on your PATH before loading those scripts.

## Compatibility

b4b supports fuzzy and exact search, extended queries, smart case, Latin normalization, scoring schemes, sort criteria, field ranges and templates, and NUL-delimited I/O. It supports streaming piped input, previews, reload and execute bindings, query history, directory walking, and tmux popups. Use `--listen` for local HTTP actions over loopback TCP or a Unix socket. `FZF_DEFAULT_COMMAND`, `FZF_DEFAULT_OPTS`, and `FZF_DEFAULT_OPTS_FILE` are supported.

Compatibility is still partial. The file walker, default command, reloads, and previews run synchronously. Delimiter regular expressions use the host POSIX engine. Advanced terminal layouts, the complete binding action set, Zellij popups, and native Windows support remain open.

## Verify

```sh
blood check
blood test
python3 tests/smoke.py ./b4b
python3 tests/terminal.py ./b4b
```

Add `--reference` to run the same CLI fixtures against an installed fzf binary.

## Project site

The static landing page lives in `docs/`. Preview it with `python3 -m http.server --bind 127.0.0.1 --directory docs` and open `http://127.0.0.1:8000`.

To publish on GitHub Pages, open the repository’s **Settings → Pages**. Under **Build and deployment**, select **Deploy from a branch**, then choose the default branch and the `/docs` folder. [GitHub Pages publishing guide](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## Homebrew

The formula for the `lesliesrussell/tap` tap is in `Formula/b4b.rb`. It installs the arm64 release on macOS 15 or later and makes `b4b` available in Homebrew’s `bin` directory.

Once the release archive and formula are published on GitHub:

```sh
brew install lesliesrussell/tap/b4b
brew test lesliesrussell/tap/b4b
```

For maintainers, upload `b4b-0.1.0-macos-arm64.tar.gz` to the `v0.1.0` GitHub release for `lesliesrussell/b4b`, then add `Formula/b4b.rb` to `lesliesrussell/homebrew-tap`. The archived executable is at the root of the tarball. The formula’s SHA-256 must match the uploaded archive. [Homebrew tap guide](https://docs.brew.sh/How-to-Create-and-Maintain-a-Tap)
