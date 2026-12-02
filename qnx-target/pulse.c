/* QNX-Pulse: deterministic fixtures + measured pthread/QNX IPC experiment.
 * SPDX-License-Identifier: MIT
 * Virtual mode is reproducible. --live is measured and scheduler-dependent.
 * MinGW requires winpthreads; the Python emitter is the dependency-free fallback.
 */
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#ifdef __QNXNTO__
#ifndef _QNX_SOURCE
#define _QNX_SOURCE 1
#endif
#endif
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef _WIN32
#include <windows.h>
#endif
#ifdef __QNXNTO__
#include <sys/neutrino.h>
#include <sys/trace.h>
#endif

typedef struct {
    double ts;
    const char *kind;
    int pid, tid, cpu, priority, target;
    const char *name, *state, *resource;
    char message[64], job[64];
    double deadline;
    unsigned order;
} Event;

static Event *events;
static size_t event_count, event_capacity;
static pthread_mutex_t log_lock = PTHREAD_MUTEX_INITIALIZER;
static FILE *output;
static int csv_mode, fixed_mode, live_mode, kernel_events;
static struct timespec epoch;
static _Thread_local int role_tid;

static void die(const char *message) { perror(message); exit(2); }
static void checked(int result, const char *what) {
    if (result) { errno = result; die(what); }
}
static double now_us(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) die("clock_gettime");
    return (double)(t.tv_sec - epoch.tv_sec) * 1000000.0 + (double)(t.tv_nsec - epoch.tv_nsec) / 1000.0;
}
static int actual_tid(void) {
#ifdef __QNXNTO__
    return (int)pthread_self();
#else
    return role_tid;
#endif
}

/* Strings originate in this program, not user input. Keep JSON and CSV schemas
 * identical to qnx-pulse.trace/v1. Absent optional values are omitted in JSON. */
static void append_json(char *buffer, size_t capacity, size_t *used, const char *format, ...) {
    va_list args;
    va_start(args, format);
    int n = vsnprintf(buffer + *used, capacity - *used, format, args);
    va_end(args);
    if (n < 0 || (size_t)n >= capacity - *used) { errno = ENOSPC; die("event JSON buffer"); }
    *used += (size_t)n;
}
static void encode_json(char *buffer, size_t capacity, const Event *e) {
    size_t used = 0;
    append_json(buffer, capacity, &used, "{\"ts_us\":%.3f,\"event\":\"%s\",\"pid\":%d,\"tid\":%d", e->ts, e->kind, e->pid, e->tid);
    if (e->cpu >= 0) append_json(buffer, capacity, &used, ",\"cpu\":%d", e->cpu);
    if (e->priority >= 0) append_json(buffer, capacity, &used, ",\"priority\":%d", e->priority);
    if (e->target > 0) append_json(buffer, capacity, &used, ",\"target_tid\":%d", e->target);
    if (e->name) append_json(buffer, capacity, &used, ",\"name\":\"%s\"", e->name);
    if (e->state) append_json(buffer, capacity, &used, ",\"state\":\"%s\"", e->state);
    if (e->resource) append_json(buffer, capacity, &used, ",\"resource\":\"%s\"", e->resource);
    if (e->message[0]) append_json(buffer, capacity, &used, ",\"message_id\":\"%s\"", e->message);
    if (e->job[0]) append_json(buffer, capacity, &used, ",\"job_id\":\"%s\"", e->job);
    if (e->deadline >= 0) append_json(buffer, capacity, &used, ",\"deadline_us\":%.3f", e->deadline);
    append_json(buffer, capacity, &used, "}");
}
static void write_json(FILE *file, const Event *e) {
    char buffer[1536];
    encode_json(buffer, sizeof(buffer), e);
    fputs(buffer, file);
}
static void record(Event e) {
    checked(pthread_mutex_lock(&log_lock), "log lock");
    if (event_count == event_capacity) {
        event_capacity = event_capacity ? event_capacity * 2 : 256;
        Event *next = realloc(events, event_capacity * sizeof(*events));
        if (!next) die("realloc");
        events = next;
    }
    e.order = (unsigned)event_count;
    events[event_count++] = e;
#ifdef __QNXNTO__
    if (kernel_events) {
        char json[1543] = "QPULSE ";
        encode_json(json + 7, sizeof(json) - 7, &e);
        if (TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, 1001, json) == -1) {
            fprintf(stderr, "TraceEvent failed: %s; check trace ability/tracelogger\n", strerror(errno));
            kernel_events = 0;
        }
    }
#endif
    checked(pthread_mutex_unlock(&log_lock), "log unlock");
}
static Event event_at(double ts, const char *kind, int tid, int cpu) {
    Event e;
    memset(&e, 0, sizeof(e));
    e.ts = ts; e.kind = kind; e.pid = live_mode ? (int)getpid() : 42;
    e.tid = tid; e.cpu = cpu; e.priority = -1; e.deadline = -1;
    return e;
}
static void simple(double ts, const char *kind, int tid, int cpu) { record(event_at(ts, kind, tid, cpu)); }
static void blocked(double ts, int tid, int cpu, const char *state) {
    Event e = event_at(ts, "blocked", tid, cpu); e.state = state; record(e);
}
static void priority(double ts, int tid, int value) {
    Event e = event_at(ts, "priority", tid, -1); e.priority = value; record(e);
}
static void message(double ts, const char *kind, int tid, int cpu, int peer, const char *resource, const char *id) {
    Event e = event_at(ts, kind, tid, cpu); e.target = peer; e.resource = resource;
    snprintf(e.message, sizeof(e.message), "%s", id); record(e);
}
static void job(double ts, const char *kind, int tid, const char *id, double deadline) {
    Event e = event_at(ts, kind, tid, -1); e.deadline = deadline;
    snprintf(e.job, sizeof(e.job), "%s", id); record(e);
}
static void virtual_trace(int cycles) {
    const char *names[] = {"control-loop", "sensor-server", "storage-worker", "telemetry-compute", "health-monitor"};
    const int priorities[] = {30, 10, 5, 20, 8};
    for (int i = 0; i < 5; ++i) {
        Event e = event_at(0, "thread_create", i + 1, i == 4 ? 1 : 0);
        e.name = names[i]; e.priority = priorities[i]; record(e);
    }
    for (int i = 0; i < cycles; ++i) {
        double b = (double)i * 12000, storage, sensor, complete;
        char m1[64], m2[64], j[64];
        snprintf(m1, sizeof(m1), "sensor-%d", i); snprintf(m2, sizeof(m2), "storage-%d", i);
        snprintf(j, sizeof(j), "control-%d", i);
        simple(b, "running", 2, 0); simple(b, "running", 5, 1);
        message(b + 200, "msg_send", 2, 0, 3, "storage", m2);
        message(b + 250, "msg_receive", 3, 0, 2, NULL, m2); simple(b + 250, "running", 3, 0);
        blocked(b + 700, 5, 1, "NANOSLEEP"); simple(b + 800, "ready", 3, 0);
        simple(b + 900, "running", 4, 0); simple(b + 1000, "ready", 4, 0);
        job(b + 1000, "job_release", 1, j, b + 5000); simple(b + 1000, "running", 1, 0);
        message(b + 1100, "msg_send", 1, 0, 2, "sensor", m1);
        if (fixed_mode) {
            priority(b + 1100, 2, 30); priority(b + 1100, 3, 30);
            simple(b + 1200, "running", 3, 0); simple(b + 1200, "running", 4, 1);
            blocked(b + 9000, 4, 1, "NANOSLEEP"); storage = 2100; sensor = 2700; complete = 3000;
        } else {
            simple(b + 1200, "running", 4, 0); blocked(b + 8000, 4, 0, "NANOSLEEP");
            simple(b + 8000, "running", 3, 0); storage = 9500; sensor = 10300; complete = 10600;
        }
        message(b + storage, "msg_reply", 3, 0, 2, NULL, m2); blocked(b + storage, 3, 0, "RECEIVE");
        simple(b + storage, "running", 2, 0); message(b + storage + 10, "msg_receive", 2, 0, 1, NULL, m1);
        message(b + sensor, "msg_reply", 2, 0, 1, NULL, m1); blocked(b + sensor, 2, 0, "RECEIVE");
        simple(b + sensor, "running", 1, 0); job(b + complete, "job_complete", 1, j, -1);
        blocked(b + complete, 1, 0, "NANOSLEEP"); priority(b + 11900, 2, 10); priority(b + 11900, 3, 5);
    }
}

/* Measured experiment: low holds a lock, high needs it, medium consumes CPU.
 * Synchronization starts low first. No claims about CPU scheduling are emitted
 * from userspace: the real kernel capture supplies RUNNING/READY/boost events.
 * Host mode emulates synchronous request/reply using a mutex/condition channel.
 */
#ifndef __QNXNTO__
typedef struct {
    pthread_mutex_t lock;
    pthread_cond_t cond;
    int pending, replied;
} HostChannel;
static HostChannel host = {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, 0, 0};
#endif
static pthread_mutex_t resource_lock;
static pthread_mutex_t gate_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cond = PTHREAD_COND_INITIALIZER;
static int low_holds, high_waits, registered, tid_by_role[5];
static int scheduling_failed;
#ifdef __QNXNTO__
static int channel_id = -1, connection_id = -1;
#endif
static double thread_cpu_ms(void) {
#ifdef _WIN32
    FILETIME creation, exit_time, kernel, user;
    if (!GetThreadTimes(GetCurrentThread(), &creation, &exit_time, &kernel, &user)) {
        errno = EIO; die("GetThreadTimes");
    }
    ULARGE_INTEGER k, u;
    k.LowPart = kernel.dwLowDateTime; k.HighPart = kernel.dwHighDateTime;
    u.LowPart = user.dwLowDateTime; u.HighPart = user.dwHighDateTime;
    return (double)(k.QuadPart + u.QuadPart) / 10000.0;
#else
    struct timespec t;
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t)) die("thread clock");
    return (double)t.tv_sec * 1000 + (double)t.tv_nsec / 1000000;
#endif
}
static void burn_ms(long milliseconds) {
    /* CLOCK_THREAD_CPUTIME_ID measures execution, so preemption extends wall time. */
    double start = thread_cpu_ms();
    volatile unsigned work = 1;
    for (;;) {
        for (int i = 0; i < 10000; ++i) work = work * 1664525u + 1013904223u;
        if (thread_cpu_ms() - start >= (double)milliseconds) break;
    }
    (void)work;
}
static void register_thread(int role, const char *name, int requested_priority) {
    role_tid = role;
    int effective = -1;
    struct sched_param param;
    memset(&param, 0, sizeof(param));
    param.sched_priority = requested_priority;
    int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &param);
    checked(pthread_mutex_lock(&gate_lock), "gate");
    if (rc) {
        scheduling_failed = 1;
        fprintf(stderr, "%s: real-time priority unavailable (%s); measured fallback uses host scheduling\n", name, strerror(rc));
    } else {
        effective = requested_priority;
    }
#ifdef __QNXNTO__
    if (ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)1) == -1) {
        scheduling_failed = 1;
        fprintf(stderr, "%s: CPU0 runmask failed: %s\n", name, strerror(errno));
    }
#endif
    tid_by_role[role] = actual_tid();
    Event e = event_at(now_us(), "thread_create", actual_tid(), -1);
    e.priority = effective; e.name = name; record(e);
    ++registered;
    checked(pthread_cond_broadcast(&gate_cond), "gate broadcast");
    while (registered < 4) checked(pthread_cond_wait(&gate_cond, &gate_lock), "gate wait");
    checked(pthread_mutex_unlock(&gate_lock), "gate");
}
static void wait_flag(int *flag) {
    checked(pthread_mutex_lock(&gate_lock), "gate");
    while (!*flag) checked(pthread_cond_wait(&gate_cond, &gate_lock), "gate wait");
    checked(pthread_mutex_unlock(&gate_lock), "gate");
}
static void set_flag(int *flag) {
    checked(pthread_mutex_lock(&gate_lock), "gate"); *flag = 1;
    checked(pthread_cond_broadcast(&gate_cond), "gate broadcast");
    checked(pthread_mutex_unlock(&gate_lock), "gate");
}
static void *low_thread(void *arg) {
    (void)arg; register_thread(3, "storage-worker", 5);
    checked(pthread_mutex_lock(&resource_lock), "resource");
    Event e = event_at(now_us(), "mutex_lock", actual_tid(), -1); e.resource = "storage-lock"; record(e);
    set_flag(&low_holds); wait_flag(&high_waits);
    burn_ms(12);
    e = event_at(now_us(), "mutex_unlock", actual_tid(), -1); e.resource = "storage-lock"; record(e);
    checked(pthread_mutex_unlock(&resource_lock), "resource");
    simple(now_us(), "thread_exit", actual_tid(), -1); return NULL;
}
static void *server_thread(void *arg) {
    (void)arg; register_thread(2, "sensor-server", 10); wait_flag(&low_holds);
#ifdef __QNXNTO__
    int payload = 0;
    uint64_t timeout = 2000000000ULL;
    if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, &timeout, NULL) == -1) die("TimerTimeout");
    int rcvid = MsgReceive(channel_id, &payload, sizeof(payload), NULL);
    if (rcvid <= 0) die("MsgReceive");
#else
    checked(pthread_mutex_lock(&host.lock), "channel");
    while (!host.pending) checked(pthread_cond_wait(&host.cond, &host.lock), "receive");
#endif
    message(now_us(), "msg_receive", actual_tid(), -1, tid_by_role[1], NULL, "live-request");
    Event e = event_at(now_us(), "mutex_lock", actual_tid(), -1);
    e.resource = "storage-lock"; e.target = tid_by_role[3]; record(e);
    set_flag(&high_waits);
    checked(pthread_mutex_lock(&resource_lock), "resource"); burn_ms(2);
    e = event_at(now_us(), "mutex_unlock", actual_tid(), -1); e.resource = "storage-lock"; record(e);
    checked(pthread_mutex_unlock(&resource_lock), "resource");
    message(now_us(), "msg_reply", actual_tid(), -1, tid_by_role[1], NULL, "live-request");
#ifdef __QNXNTO__
    if (MsgReply(rcvid, 0, &payload, sizeof(payload)) == -1) die("MsgReply");
#else
    host.replied = 1; checked(pthread_cond_broadcast(&host.cond), "reply");
    checked(pthread_mutex_unlock(&host.lock), "channel");
#endif
    simple(now_us(), "thread_exit", actual_tid(), -1); return NULL;
}
static void *high_thread(void *arg) {
    (void)arg; register_thread(1, "control-loop", 30); wait_flag(&low_holds);
    double release = now_us(); job(release, "job_release", actual_tid(), "live-control", release + 25000);
    message(now_us(), "msg_send", actual_tid(), -1, tid_by_role[2], "sensor", "live-request");
#ifdef __QNXNTO__
    int payload = 1, reply = 0;
    uint64_t timeout = 2000000000ULL;
    /* Nothing may enter the kernel between TimerTimeout and MsgSend. */
    if (TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &timeout, NULL) == -1) die("TimerTimeout");
    if (MsgSend(connection_id, &payload, sizeof(payload), &reply, sizeof(reply)) == -1) die("MsgSend");
#else
    checked(pthread_mutex_lock(&host.lock), "channel"); host.pending = 1;
    checked(pthread_cond_broadcast(&host.cond), "send");
    while (!host.replied) checked(pthread_cond_wait(&host.cond, &host.lock), "reply wait");
    checked(pthread_mutex_unlock(&host.lock), "channel");
#endif
    job(now_us(), "job_complete", actual_tid(), "live-control", -1);
    simple(now_us(), "thread_exit", actual_tid(), -1); return NULL;
}
static void *medium_thread(void *arg) {
    (void)arg; register_thread(4, "telemetry-compute", 20); wait_flag(&high_waits);
    Event e = event_at(now_us(), "marker", actual_tid(), -1); e.name = "medium-work-start"; record(e);
    burn_ms(80);
    simple(now_us(), "thread_exit", actual_tid(), -1); return NULL;
}
static void live_trace(void) {
    pthread_mutexattr_t attr;
    checked(pthread_mutexattr_init(&attr), "mutexattr");
#if defined(__QNXNTO__) || !defined(_WIN32)
    checked(pthread_mutexattr_setprotocol(&attr, fixed_mode ? PTHREAD_PRIO_INHERIT : PTHREAD_PRIO_NONE), "mutex protocol");
#else
    fprintf(stderr, "MinGW host scheduling: priority inheritance not configured; use virtual mode for reproducible results\n");
    scheduling_failed = 1;
#endif
    checked(pthread_mutex_init(&resource_lock, &attr), "mutex init");
    checked(pthread_mutexattr_destroy(&attr), "mutexattr");
#ifdef __QNXNTO__
    channel_id = ChannelCreate(fixed_mode ? 0 : _NTO_CHF_FIXED_PRIORITY);
    if (channel_id == -1) die("ChannelCreate");
    connection_id = ConnectAttach(0, getpid(), channel_id, _NTO_SIDE_CHANNEL, 0);
    if (connection_id == -1) die("ConnectAttach");
#endif
    pthread_t threads[4];
    void *(*functions[])(void *) = {high_thread, server_thread, low_thread, medium_thread};
    for (int i = 0; i < 4; ++i) checked(pthread_create(&threads[i], NULL, functions[i], NULL), "pthread_create");
    for (int i = 0; i < 4; ++i) checked(pthread_join(threads[i], NULL), "pthread_join");
#ifdef __QNXNTO__
    if (ConnectDetach(connection_id) == -1) die("ConnectDetach");
    if (ChannelDestroy(channel_id) == -1) die("ChannelDestroy");
#endif
    checked(pthread_mutex_destroy(&resource_lock), "resource destroy");
}
static int compare_events(const void *a, const void *b) {
    const Event *x = a, *y = b;
    if (x->ts < y->ts) return -1;
    if (x->ts > y->ts) return 1;
    return (x->order > y->order) - (x->order < y->order);
}
static void write_trace(double end) {
    qsort(events, event_count, sizeof(*events), compare_events);
    const char *source = live_mode ? "measured-thread-instrumentation" : fixed_mode ? "synthetic-fixed" : "synthetic-inversion";
    if (csv_mode) {
        fprintf(output, "# qnx-pulse source=%s cpu_count=%d end_us=%.3f\n", source, live_mode ? 1 : 2, end);
        fputs("ts_us,event,pid,tid,cpu,priority,name,state,target_tid,resource,message_id,job_id,deadline_us\n", output);
        for (size_t i = 0; i < event_count; ++i) {
            const Event *e = &events[i];
            fprintf(output, "%.3f,%s,%d,%d,", e->ts, e->kind, e->pid, e->tid);
            if (e->cpu >= 0) fprintf(output, "%d", e->cpu);
            fputc(',', output); if (e->priority >= 0) fprintf(output, "%d", e->priority);
            fprintf(output, ",%s,%s,", e->name ? e->name : "", e->state ? e->state : "");
            if (e->target > 0) fprintf(output, "%d", e->target);
            fprintf(output, ",%s,%s,%s,", e->resource ? e->resource : "", e->message, e->job);
            if (e->deadline >= 0) fprintf(output, "%.3f", e->deadline);
            fputc('\n', output);
        }
    } else {
        fprintf(output, "{\"schema_version\":\"qnx-pulse.trace/v1\",\"source\":\"%s\",\"cpu_count\":%d,\"start_us\":0,\"end_us\":%.3f,\"warnings\":[", source, live_mode ? 1 : 2, end);
        if (live_mode) fputs("\"Userspace markers do not measure scheduling/core utilization; import a kernel capture for CPU states and effective boosts.\"", output);
        if (live_mode && scheduling_failed) fputs(",\"Requested real-time policy or affinity was unavailable.\"", output);
        fputs("],\"events\":[\n", output);
        for (size_t i = 0; i < event_count; ++i) {
            if (i) fputs(",\n", output);
            write_json(output, &events[i]);
        }
        fputs("\n]}\n", output);
    }
    if (ferror(output)) die("write trace");
}
static void usage(FILE *file) {
    fputs("Usage: qnx-pulse-target [--scenario inversion|fixed] [--format json|csv]\n"
          "                        [--cycles 1..1000] [--output FILE] [--live] [--kernel-events]\n"
          "Default: labelled, deterministic virtual-time trace. --live: measured threads/IPC.\n", file);
}
int main(int argc, char **argv) {
    int cycles = 4;
    const char *path = NULL;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--help")) { usage(stdout); return 0; }
        if (!strcmp(argv[i], "--live")) { live_mode = 1; continue; }
        if (!strcmp(argv[i], "--kernel-events")) { kernel_events = 1; continue; }
        if (i + 1 >= argc) { usage(stderr); return 2; }
        const char *option = argv[i], *value = argv[++i];
        if (!strcmp(option, "--scenario") && (!strcmp(value, "fixed") || !strcmp(value, "inversion"))) fixed_mode = !strcmp(value, "fixed");
        else if (!strcmp(option, "--format") && (!strcmp(value, "json") || !strcmp(value, "csv"))) csv_mode = !strcmp(value, "csv");
        else if (!strcmp(option, "--output")) path = value;
        else if (!strcmp(option, "--cycles")) {
            char *end = NULL;
            long n = strtol(value, &end, 10);
            if (!end || *end || n < 1 || n > 1000) { usage(stderr); return 2; }
            cycles = (int)n;
        } else { usage(stderr); return 2; }
    }
    if (kernel_events && !live_mode) { fputs("--kernel-events requires --live\n", stderr); return 2; }
#ifndef __QNXNTO__
    if (kernel_events) { fputs("--kernel-events requires QNX 8.0\n", stderr); return 2; }
#endif
    output = path ? fopen(path, "w") : stdout;
    if (!output) die("output");
    if (clock_gettime(CLOCK_MONOTONIC, &epoch)) die("clock_gettime");
    if (live_mode) live_trace(); else virtual_trace(cycles);
    write_trace(live_mode ? now_us() : (double)cycles * 12000);
    if (path && fclose(output)) die("fclose");
    free(events);
    return 0;
}
