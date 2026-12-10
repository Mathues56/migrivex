#ifndef _SHIM_UNISTD_H
#define _SHIM_UNISTD_H
#include <io.h>
#include <process.h>
#include <stddef.h>
#ifndef STDIN_FILENO
#define STDIN_FILENO 0
#endif
#ifndef STDOUT_FILENO
#define STDOUT_FILENO 1
#endif
#ifndef STDERR_FILENO
#define STDERR_FILENO 2
#endif
#endif
