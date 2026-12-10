#ifndef _SHIM_DIRENT_H
#define _SHIM_DIRENT_H
/* MSVC has no <dirent.h>. libpg_query only needs the DIR type name here;
   no libpg_query parsing path calls opendir/readdir/closedir. */
typedef struct _dirstream DIR;
#endif
