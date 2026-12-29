# Windows terminal regression tests

The harness uses the Windows pseudoconsole API. Run it on Windows 10 version 1809 or newer, or with a Wine build that supports ConPTY. It tests piped Unicode selection, cmd.exe argument quoting, reload-sync, and preview with an unmatched query. The candidate pipe stays open until the picker exits in each case.

From the repository root in a Visual Studio Developer Command Prompt with the Windows SDK and Blood installed, build and run the tests:

```bat
blood build --target windows-x64 --release -o b4b-test.exe
cl /nologo /std:c11 /W4 /Fe:windows-tests.exe tests\windows.c kernel32.lib
windows-tests.exe "%CD%\b4b-test.exe"
```

For Wine, build the same x64 executables with MSVC or with Clang and a Windows SDK. The following example uses an xwin SDK layout and runs in a POSIX shell. Set `sdk` to the SDK directory.

```sh
export LIB="$sdk/crt/lib/x86_64;$sdk/sdk/lib/um/x86_64;$sdk/sdk/lib/ucrt/x86_64"
blood build --target windows-x64 --release -o /tmp/b4b-test.exe
clang --target=x86_64-pc-windows-msvc -fuse-ld=lld \
  -isystem "$sdk/crt/include" -isystem "$sdk/sdk/include/ucrt" \
  -isystem "$sdk/sdk/include/shared" -isystem "$sdk/sdk/include/um" \
  -L"$sdk/crt/lib/x86_64" -L"$sdk/sdk/lib/ucrt/x86_64" -L"$sdk/sdk/lib/um/x86_64" \
  tests/windows.c -o /tmp/windows-tests.exe -lkernel32
wine /tmp/windows-tests.exe "$(winepath -w /tmp/b4b-test.exe)"
```

The [published fzf benchmarks](https://lesliesrussell.github.io/b4b/#benchmarks) measure macOS filter performance. Windows harness results cover console behavior.
