# Windows/MSVC portability shims for libpg_query 17-6.2.5
#
# libpg_query upstream targets POSIX (its Makefile uses -fPIC, uname, and the
# MinGW port headers under src/postgres/include/port/win32). Native MSVC has no
# <unistd.h>, <dirent.h> or <sys/time.h>. These headers supply the *declarations*
# those files reference, but ONLY the declarations actually used by the JSON
# parse path. The POSIX *calls* (pipe/dup2/fcntl/read/close) live behind
# `#ifndef DEBUG` in libpg_query's own sources and are therefore not compiled in
# this PoC, which builds with -DDEBUG. Nothing here changes libpg_query's
# behaviour; it only satisfies the preprocessor on a platform upstream does not
# officially build with MSVC.
#
# These are ORIGINAL shims authored for this PoC. They are not copied from any
# GPL source and contain no pglast code.
