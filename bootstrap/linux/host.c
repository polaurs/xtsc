#include <errno.h>
#include <dirent.h>
#include <limits.h>
#include <openssl/sha.h>
#include <pthread.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdio_ext.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int32_t xts_linux_executable(uint8_t *path, uint32_t *capacity) {
  if (*capacity == 0) return -1;
  const ssize_t count = readlink("/proc/self/exe", (char *)path, *capacity);
  if (count < 0) return -1;
  if ((size_t)count == *capacity) {
    if (*capacity <= UINT32_MAX / 2) *capacity *= 2;
    return -1;
  }
  path[count] = 0;
  return 0;
}

int32_t xts_linux_purge(uint8_t *file) { __fpurge((FILE *)file); return 0; }
uint8_t *xts_linux_stdout(void) { return (uint8_t *)stdout; }

bool xts_linux_regular_file(const uint8_t *path) {
  struct stat entry;
  return stat((const char *)path, &entry) == 0 && S_ISREG(entry.st_mode);
}

size_t xts_linux_file_length(const uint8_t *path) {
  struct stat entry;
  if (stat((const char *)path, &entry) != 0 || !S_ISREG(entry.st_mode) || entry.st_size < 0) return 0;
  return (size_t)entry.st_size;
}

int32_t xts_linux_file_mode(const uint8_t *path) {
  struct stat entry;
  if (stat((const char *)path, &entry) != 0) return -1;
  return entry.st_mode & 07777;
}

void *xts_linux_create_init_file(const char *path) {
  return fopen(path, "wbx");
}

int32_t xts_linux_prepare_init_directory(const char *path) {
  if (mkdir(path, 0755) == 0) return 2;
  if (errno != EEXIST) return -1;
  DIR *directory = opendir(path);
  if (!directory) return errno == ENOTDIR ? -2 : -1;
  int result = 1;
  struct dirent *entry;
  while ((entry = readdir(directory)) != NULL) {
    if (strcmp(entry->d_name, ".") != 0 && strcmp(entry->d_name, "..") != 0) {
      result = 0;
      break;
    }
  }
  closedir(directory);
  return result;
}

int32_t *xts_linux_errno(void) { return &errno; }

// XTS stores an opaque pointer. glibc needs storage for the actions structure.
int32_t xts_linux_actions_init(uint8_t **slot) {
  posix_spawn_file_actions_t *actions = malloc(sizeof(*actions));
  if (!actions) return ENOMEM;
  const int error = posix_spawn_file_actions_init(actions);
  if (error != 0) free(actions);
  else *slot = (uint8_t *)actions;
  return error;
}

int32_t xts_linux_actions_destroy(uint8_t **slot) {
  posix_spawn_file_actions_t *actions = (posix_spawn_file_actions_t *)*slot;
  const int error = posix_spawn_file_actions_destroy(actions);
  free(actions);
  *slot = NULL;
  return error;
}

int32_t xts_linux_actions_dup2(uint8_t **slot, int32_t from, int32_t to) {
  return posix_spawn_file_actions_adddup2((posix_spawn_file_actions_t *)*slot, from, to);
}

int32_t xts_linux_actions_close(uint8_t **slot, int32_t descriptor) {
  return posix_spawn_file_actions_addclose((posix_spawn_file_actions_t *)*slot, descriptor);
}

int32_t xts_linux_actions_inherit(uint8_t **slot, int32_t descriptor) {
  return xts_linux_actions_dup2(slot, descriptor, descriptor);
}

int32_t xts_linux_spawn(int32_t *process, uint8_t *file, uint8_t *actions, uint8_t *attributes,
                       uint8_t **arguments, uint8_t **environment) {
  const posix_spawn_file_actions_t *native = actions ? (posix_spawn_file_actions_t *)*(uint8_t **)actions : NULL;
  pid_t child;
  const int error = posix_spawnp(&child, (char *)file, native,
      (posix_spawnattr_t *)attributes, (char **)arguments, (char **)environment);
  if (error == 0) *process = child;
  return error;
}

uint8_t ***xts_linux_environ(void) {
  static _Thread_local uint8_t **environment;
  environment = (uint8_t **)environ;
  return &environment;
}

// Output publication changes only these signals. Preserve all others.
int32_t xts_linux_publish_mask(int32_t how, const uint32_t *value, uint32_t *previous) {
  const int signals[] = {SIGHUP, SIGINT, SIGTERM};
  sigset_t mask;
  sigemptyset(&mask);
  if (how == 1) {
    for (size_t i = 0; i < sizeof(signals) / sizeof(signals[0]); ++i) sigaddset(&mask, signals[i]);
    sigset_t old;
    const int error = pthread_sigmask(SIG_BLOCK, &mask, &old);
    if (error != 0) return error;
    *previous = 0;
    for (size_t i = 0; i < sizeof(signals) / sizeof(signals[0]); ++i) {
      if (sigismember(&old, signals[i]) == 1) *previous |= UINT32_C(1) << i;
    }
    return 0;
  }
  if (how != 3) return EINVAL;
  for (size_t i = 0; i < sizeof(signals) / sizeof(signals[0]); ++i) {
    if ((*value & (UINT32_C(1) << i)) == 0) sigaddset(&mask, signals[i]);
  }
  return pthread_sigmask(SIG_UNBLOCK, &mask, NULL);
}

// The Linux runner bypasses the Mach-O cache. Keep the historical driver
// entry points fail-closed if another path reaches the Darwin probes.
int32_t xts_linux_no_file_identity(int32_t fd, uint8_t *attributes, uint8_t *result,
                                    size_t length, uint32_t options) {
  (void)fd; (void)attributes; (void)result; (void)length; (void)options;
  errno = ENOTSUP;
  return -1;
}

int32_t xts_linux_no_code_identity(int32_t process, uint32_t operation, uint8_t *result, size_t length) {
  (void)process; (void)operation; (void)result; (void)length;
  errno = ENOTSUP;
  return -1;
}

_Static_assert(sizeof(SHA256_CTX) <= 128, "Linux XTS SHA-256 context storage is too small");
int32_t xts_linux_sha_init(uint8_t *context) { return SHA256_Init((SHA256_CTX *)context); }
int32_t xts_linux_sha_update(uint8_t *context, uint8_t *data, uint32_t length) {
  return SHA256_Update((SHA256_CTX *)context, data, length);
}
int32_t xts_linux_sha_final(uint8_t *result, uint8_t *context) {
  return SHA256_Final(result, (SHA256_CTX *)context);
}
