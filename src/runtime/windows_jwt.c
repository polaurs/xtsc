#include <winsock2.h>
#include <windows.h>
#include <bcrypt.h>
#include <limits.h>
#include <stdlib.h>

// Bind the private SHA-256 primitive used by jwt.xts to Windows CNG.
void CCHmac(uint32_t algorithm, uint8_t *key, size_t key_size,
            uint8_t *message, size_t size, uint8_t *mac) {
  BCRYPT_ALG_HANDLE provider;
  if (algorithm != 2 || key_size > ULONG_MAX || size > ULONG_MAX ||
      BCryptOpenAlgorithmProvider(&provider, BCRYPT_SHA256_ALGORITHM, NULL,
                                  BCRYPT_ALG_HANDLE_HMAC_FLAG) < 0) abort();
  NTSTATUS result = BCryptHash(provider, key, (ULONG)key_size, message, (ULONG)size, mac, 32);
  BCryptCloseAlgorithmProvider(provider, 0);
  if (result < 0) abort();
}

int timingsafe_bcmp(const uint8_t *left, const uint8_t *right, size_t length) {
  volatile uint8_t difference = 0;
  for (size_t i = 0; i < length; i++) difference |= left[i] ^ right[i];
  return difference;
}

int memset_s(void *data, size_t capacity, int byte, size_t length) {
  if (byte || length > capacity) return 1;
  SecureZeroMemory(data, length);
  return 0;
}
