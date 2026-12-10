#ifndef _SHIM_SYS_TIME_H
#define _SHIM_SYS_TIME_H
/* MSVC has no <sys/time.h>. Provide the timeval layout and gettimeofday
   declaration from Winsock; libpg_query's parse path does not call it. */
#include <winsock2.h>
#endif
