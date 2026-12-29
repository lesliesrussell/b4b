#define _WIN32_WINNT 0x0A00
#include <Windows.h>
#include <fcntl.h>
#include <io.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

static const char item[] = "\xf0\x9f\x98\x80 a&b|c<d>e^f!x!%TEMP% \"y\" (z)\\\n";

static void win_check(BOOL ok, const char *operation) {
    if (!ok) {
        fprintf(stderr, "%s failed (Win32 error %lu)\n", operation, GetLastError());
        exit(1);
    }
}

static void pipe_write(HANDLE pipe, const char *bytes) {
    DWORD written;
    DWORD length = (DWORD)strlen(bytes);
    win_check(WriteFile(pipe, bytes, length, &written, NULL) && written == length, "WriteFile");
}

static DWORD WINAPI drain_screen(void *pipe) {
    char bytes[4096];
    DWORD count;
    while (ReadFile(pipe, bytes, sizeof(bytes), &count, NULL) && count) {}
    return 0;
}

static int echo_argument(const wchar_t *mode, const wchar_t *argument) {
    char bytes[4096];
    int length = WideCharToMultiByte(CP_UTF8, 0, argument, -1, bytes, sizeof(bytes), NULL, NULL);
    win_check(length > 0, "WideCharToMultiByte");
    bytes[length - 1] = '\n';
    HANDLE output = GetStdHandle(STD_OUTPUT_HANDLE);
    int redirect = wcscmp(mode, L"reload") != 0;
    if (redirect) {
        wchar_t marker[MAX_PATH];
        win_check(GetEnvironmentVariableW(L"B4B_TEST_MARKER", marker, MAX_PATH) > 0, "get marker path");
        output = CreateFileW(marker, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, 0, NULL);
        win_check(output != INVALID_HANDLE_VALUE, "open marker");
    }
    DWORD written;
    win_check(WriteFile(output, bytes, (DWORD)length, &written, NULL) && written == (DWORD)length, "write argument");
    if (redirect) CloseHandle(output);
    return 0;
}

static void assert_output(const char *test, HANDLE handle, const char *expected) {
    char output[1024];
    DWORD length = 0, count;
    while (length < sizeof(output) && ReadFile(handle, output + length, sizeof(output) - length, &count, NULL) && count) {
        length += count;
    }
    if (length != strlen(expected) || memcmp(output, expected, length)) {
        fprintf(stderr, "%s expected [%s], received [%.*s]\n", test, expected, (int)length, output);
        exit(1);
    }
}

static void run_case(const wchar_t *picker, const wchar_t *marker, const char *name,
                     const wchar_t *options, const char *input, const char *keys,
                     DWORD expected_code, const char *expected_output, const char *expected_marker) {
    HANDLE console_input, keyboard, screen, console_output;
    win_check(CreatePipe(&console_input, &keyboard, NULL, 0), "create console input pipe");
    win_check(CreatePipe(&screen, &console_output, NULL, 65536), "create console output pipe");
    HPCON console;
    HRESULT result = CreatePseudoConsole((COORD){80, 24}, console_input, console_output, 0, &console);
    if (FAILED(result)) {
        fprintf(stderr, "CreatePseudoConsole failed (HRESULT %08lx)\n", (unsigned long)result);
        exit(1);
    }
    CloseHandle(console_input);
    CloseHandle(console_output);
    HANDLE reader = CreateThread(NULL, 0, drain_screen, screen, 0, NULL);
    win_check(reader != NULL, "start console output reader");

    SECURITY_ATTRIBUTES inheritable = {sizeof(inheritable), NULL, TRUE};
    HANDLE candidates, feed, results, capture;
    win_check(CreatePipe(&candidates, &feed, &inheritable, 0), "create candidate pipe");
    win_check(CreatePipe(&results, &capture, &inheritable, 0), "create result pipe");
    win_check(SetHandleInformation(feed, HANDLE_FLAG_INHERIT, 0), "protect candidate writer");
    win_check(SetHandleInformation(results, HANDLE_FLAG_INHERIT, 0), "protect result reader");

    STARTUPINFOEXW startup = {0};
    startup.StartupInfo.cb = sizeof(startup);
    startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    startup.StartupInfo.hStdInput = candidates;
    startup.StartupInfo.hStdOutput = capture;
    startup.StartupInfo.hStdError = capture;
    SIZE_T size = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &size);
    startup.lpAttributeList = malloc(size);
    win_check(startup.lpAttributeList != NULL, "allocate process attributes");
    win_check(InitializeProcThreadAttributeList(startup.lpAttributeList, 1, 0, &size), "initialize process attributes");
    win_check(UpdateProcThreadAttribute(startup.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                                       console, sizeof(console), NULL, NULL), "attach pseudo console");

    wchar_t command[32768];
    int length = swprintf(command, sizeof(command) / sizeof(*command),
                          L"\"%ls\" --no-mouse --layout=reverse --print-query", picker);
    win_check(length > 0, "format command");
    win_check(SetEnvironmentVariableW(L"FZF_DEFAULT_OPTS", options), "set finder options");
    PROCESS_INFORMATION process = {0};
    win_check(CreateProcessW(picker, command, NULL, NULL, TRUE, EXTENDED_STARTUPINFO_PRESENT,
                             NULL, NULL, &startup.StartupInfo, &process), "launch b4b");
    DeleteProcThreadAttributeList(startup.lpAttributeList);
    free(startup.lpAttributeList);
    CloseHandle(process.hThread);
    CloseHandle(candidates);
    CloseHandle(capture);

    pipe_write(feed, input);
    // Allow Wine to start cmd.exe and the argument helper on its first launch.
    Sleep(2000);
    pipe_write(keyboard, keys);
    if (WaitForSingleObject(process.hProcess, 10000) != WAIT_OBJECT_0) {
        TerminateProcess(process.hProcess, 255);
        fprintf(stderr, "%s timed out while the candidate pipe was open\n", name);
        exit(1);
    }
    DWORD code;
    win_check(GetExitCodeProcess(process.hProcess, &code), "get b4b exit status");
    CloseHandle(feed);
    CloseHandle(process.hProcess);
    CloseHandle(keyboard);
    ClosePseudoConsole(console);
    WaitForSingleObject(reader, INFINITE);
    CloseHandle(reader);
    CloseHandle(screen);
    assert_output(name, results, expected_output);
    CloseHandle(results);
    if (code != expected_code) {
        fprintf(stderr, "%s expected exit %lu, received %lu\n", name, expected_code, code);
        exit(1);
    }
    if (expected_marker) {
        HANDLE file = CreateFileW(marker, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
        win_check(file != INVALID_HANDLE_VALUE, "read action marker");
        assert_output(name, file, expected_marker);
        CloseHandle(file);
        win_check(DeleteFileW(marker), "remove action marker");
    }
    printf("%s passed\n", name);
}

int wmain(int argc, wchar_t **argv) {
    if (argc == 4 && !wcscmp(argv[1], L"--echo-argument")) return echo_argument(argv[2], argv[3]);
    if (argc != 2) {
        fputs("usage: windows-tests.exe PATH-TO-B4B.EXE\n", stderr);
        return 2;
    }
    wchar_t helper[MAX_PATH], temp[MAX_PATH], marker[MAX_PATH];
    DWORD length = GetModuleFileNameW(NULL, helper, MAX_PATH);
    win_check(length > 0 && length < MAX_PATH, "get helper path");
    length = GetTempPathW(MAX_PATH, temp);
    win_check(length > 0 && length < MAX_PATH, "get temporary directory");
    win_check(GetTempFileNameW(temp, L"b4b", 0, marker) != 0, "create action marker");
    win_check(SetEnvironmentVariableW(L"B4B_TEST_HELPER", helper), "set helper path");
    win_check(SetEnvironmentVariableW(L"B4B_TEST_MARKER", marker), "set marker path");
    SetEnvironmentVariableW(L"SHELL", NULL);
    SetEnvironmentVariableW(L"FZF_DEFAULT_OPTS_FILE", NULL);

    run_case(argv[1], marker, "piped Unicode selection", L"", "alpha\n\xf0\x9f\x98\x80 beta\n",
             "\xf0\x9f\x98\x80\r", 0, "\xf0\x9f\x98\x80\n\xf0\x9f\x98\x80 beta\n", NULL);
    char selection[sizeof(item) + 1];
    snprintf(selection, sizeof(selection), "\n%s", item);
    run_case(argv[1], marker, "execute metacharacters",
             L"--bind 'enter:execute-silent(\"%B4B_TEST_HELPER%\" --echo-argument execute {})+accept'",
             item, "\r", 0, selection, item);
    run_case(argv[1], marker, "reload-sync Unicode",
             L"--bind 'start:reload-sync(\"%B4B_TEST_HELPER%\" --echo-argument reload {q})' --query 'r\U0001f600'",
             "alpha\n", "\r", 0, "r\xf0\x9f\x98\x80\nr\xf0\x9f\x98\x80\n", NULL);
    run_case(argv[1], marker, "preview unmatched query",
             L"--preview '\"%B4B_TEST_HELPER%\" --echo-argument preview {q}' --query '\U0001f600&no-match!%TEMP%'",
             "alpha\n", "\x1b", 130, "", "\xf0\x9f\x98\x80&no-match!%TEMP%\n");
    return 0;
}
