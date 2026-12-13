#ifndef XTS_DESCRIPTOR_H
#define XTS_DESCRIPTOR_H

// Winsock SOCKET is pointer-sized. Keep -1 available as the no-watch sentinel.
#ifdef _WIN32
#include <stdint.h>
typedef intptr_t xts_descriptor;
#else
typedef int xts_descriptor;
#endif

#endif
