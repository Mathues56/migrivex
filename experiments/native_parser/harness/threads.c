/*
 * Run a native concurrency stress against libpg_query interior calls.
 *
 * Purpose (Phase 03.1): ThreadSanitizer cannot be driven reliably from inside a
 * Python interpreter that itself is uninstrumented and that holds interpreter
 * state across threads. This small harness exercises libpg_query directly from
 * C worker threads *without* Python, so a TSan-instrumented libpg_query runs
 * under a TSan-instrumented harness. Python-level concurrency tests remain in
 * the ASan/UBSan job (see tests/test_native_parser_concurrency.py).
 *
 * What this proves: concurrent calls to pg_query_parse / pg_query_scan from
 * multiple threads on a build instrumented with TSan produce no data-race
 * report. What this does NOT prove: the Python layer above the binding.
 *
 * Usage:
 *     build/threads <libpg_query.so> [threads] [iterations]
 *
 * Exit code 0 if every thread completed; non-zero if TSan reports a race (TSan
 * sets the process exit code) or a thread failed to initialise the library.
 */

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "pg_query.h"

typedef struct {
    int index;
    int iterations;
    int failures;
} thread_arg;

static const char *STATEMENTS[] = {
    "SELECT 1;",
    "CREATE TABLE app.orders (id bigint primary key, total numeric(12,2));",
    "WITH r AS (SELECT * FROM app.orders LIMIT 10) SELECT * FROM r;",
    "SELECT '日本' AS label;",
    "THIS IS NOT SQL;", /* invalid on purpose: exercises the error path */
};
static const int NSTATEMENTS = (int)(sizeof(STATEMENTS) / sizeof(STATEMENTS[0]));

static void *worker(void *raw) {
    thread_arg *arg = (thread_arg *)raw;
    for (int i = 0; i < arg->iterations; i++) {
        const char *sql = STATEMENTS[(arg->index + i) % NSTATEMENTS];

        PgQueryParseResult parse = pg_query_parse(sql);
        if (parse.error != NULL) {
            /* invalid statement: expected for the last entry */
            if (strstr(sql, "NOT SQL") == NULL) {
                arg->failures++;
            }
        } else if (parse.parse_tree == NULL) {
            arg->failures++;
        }
        pg_query_free_parse_result(parse);

        PgQueryScanResult scan = pg_query_scan(sql);
        if (scan.error != NULL && strstr(sql, "NOT SQL") == NULL) {
            arg->failures++;
        }
        pg_query_free_scan_result(scan);
    }
    return NULL;
}

int main(int argc, char **argv) {
    int threads = argc > 2 ? atoi(argv[2]) : 8;
    int iterations = argc > 3 ? atoi(argv[3]) : 50;
    if (threads < 1) threads = 1;

    pthread_t *ids = calloc((size_t)threads, sizeof(pthread_t));
    thread_arg *args = calloc((size_t)threads, sizeof(thread_arg));
    if (!ids || !args) {
        fprintf(stderr, "allocation failed\n");
        return 2;
    }

    for (int t = 0; t < threads; t++) {
        args[t].index = t;
        args[t].iterations = iterations;
        args[t].failures = 0;
        if (pthread_create(&ids[t], NULL, worker, &args[t]) != 0) {
            fprintf(stderr, "pthread_create failed for thread %d\n", t);
            return 2;
        }
    }

    int total_failures = 0;
    for (int t = 0; t < threads; t++) {
        pthread_join(ids[t], NULL);
        total_failures += args[t].failures;
    }

    printf("threads=%d iterations=%d failures=%d\n", threads, iterations,
           total_failures);

    free(ids);
    free(args);
    /* A non-zero exit would conceal a TSan race report; TSan overrides this to
     * its own failure code when it detects a race. */
    return total_failures == 0 ? 0 : 1;
}
