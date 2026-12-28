#ifndef XTS_WINDOWS_ENTRY_H
#define XTS_WINDOWS_ENTRY_H

#if defined(__MINGW64__) && defined(__x86_64__) && !defined(_WINDOWS_)
// A plain executable needs just four imports. Avoid preprocessing the whole
// Windows SDK in its entry unit. The Windows cache test checks these prototypes
// against the bundled SDK in the same translation unit.
#include <wchar.h>
__declspec(dllimport) wchar_t * __stdcall GetCommandLineW(void);
__declspec(dllimport) wchar_t ** __stdcall CommandLineToArgvW(const wchar_t *, int *);
__declspec(dllimport) void * __stdcall LocalFree(void *);
__declspec(dllimport) int __stdcall WideCharToMultiByte(unsigned, unsigned long, const wchar_t *,
                                                       int, char *, int, const char *, int *);
enum { xts_utf8 = 65001, xts_reject_invalid = 0x80 };
#else
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <shellapi.h>
enum { xts_utf8 = CP_UTF8, xts_reject_invalid = WC_ERR_INVALID_CHARS };
#endif
#include <fcntl.h>
#include <io.h>
#include <locale.h>

// Platform setup is allocation-free. The normal entry then converts wide
// arguments into a process-lifetime UTF-8 array. A strict --no-alloc entry
// skips that conversion and uses the CRT's argv directly.
static void xts_windows_prepare(void) {
  _setmode(0, _O_BINARY);
  _setmode(1, _O_BINARY);
  _setmode(2, _O_BINARY);
  setlocale(LC_CTYPE, ".UTF8");
}

#ifndef XTS_NO_ALLOC
// Both emitters expose argv as NUL-terminated UTF-8, including empty arguments.
// Keep the storage alive until process exit just like the CRT's argv.
static char **xts_windows_argv;
static void xts_windows_free_arguments(void) {
  free(xts_windows_argv);
}

static char **xts_windows_arguments(int *count) {
  xts_windows_prepare();
  wchar_t **wide = CommandLineToArgvW(GetCommandLineW(), count);
  if (!wide) return NULL;
  // Windows limits the entire command line to 32767 UTF-16 code units.
  size_t bytes = 0;
  for (int i = 0; i < *count; ++i) bytes += 3 * (wcslen(wide[i]) + 1);
  char **args = malloc(((size_t)*count + 1) * sizeof(char *) + bytes);
  if (!args || atexit(xts_windows_free_arguments) != 0) {
    free(args);
    LocalFree(wide);
    return NULL;
  }
  xts_windows_argv = args;
  char *next = (char *)(args + *count + 1);
  for (int i = 0; i < *count; ++i) {
    int written = WideCharToMultiByte(xts_utf8, xts_reject_invalid, wide[i], -1,
                                       next, (int)bytes, NULL, NULL);
    if (!written) {
      LocalFree(wide);
      return NULL;
    }
    args[i] = next;
    next += written;
    bytes -= (size_t)written;
  }
  args[*count] = NULL;
  LocalFree(wide);
  return args;
}
#endif

#endif
