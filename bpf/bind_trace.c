// LinuxTrace eBPF bind tracer (userspace loader, C + libbpf ring buffer).
// Emits JSONL bind events with realtime timestamps; cgroup filter via map.
#include <arpa/inet.h>
#include <bpf/bpf.h>
#include <bpf/libbpf.h>
#include <errno.h>
#include <limits.h>
#include <linux/types.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "bind_trace.h"
#include "bind_trace.skel.h"

static volatile sig_atomic_t running = 1;
static FILE *g_out = NULL;
static long long g_offset_ns = 0;
static unsigned long long g_seq = 1;

static void on_signal(int sig) { (void)sig; running = 0; }

static void json_escape(const char *src, char *dst, size_t cap) {
    size_t j = 0;
    for (size_t i = 0; src[i] && j + 6 < cap; i++) {
        unsigned char c = (unsigned char)src[i];
        if (c == '"' || c == '\\') { dst[j++] = '\\'; dst[j++] = (char)c; }
        else if (c >= 32 && c < 127) dst[j++] = (char)c;
        else { dst[j++] = '?'; }
    }
    dst[j] = 0;
}

static int handle_event(void *ctx, void *data, size_t size) {
    (void)ctx;
    if (size < sizeof(struct bind_event)) return 0;
    const struct bind_event *e = (const struct bind_event *)data;
    char addr[INET6_ADDRSTRLEN] = "";
    int family = 0;
    unsigned int port = 0;
    if (e->read_ok && e->addrlen >= 2) {
        family = (int)(e->sa[0] | ((unsigned) e->sa[1] << 8));
        if (family == AF_INET && e->addrlen >= 8) {
            port = (unsigned)((e->sa[2] << 8) | e->sa[3]);
            inet_ntop(AF_INET, e->sa + 4, addr, sizeof(addr));
        } else if (family == AF_INET6 && e->addrlen >= 24) {
            port = (unsigned)((e->sa[2] << 8) | e->sa[3]);
            inet_ntop(AF_INET6, e->sa + 8, addr, sizeof(addr));
        } else {
            family = 0;
        }
    }
    char comm[128]; json_escape(e->comm, comm, sizeof(comm));
    long long realtime_ns = (long long)e->ktime_ns + g_offset_ns;
    fprintf(g_out,
            "{\"seq\":%llu,\"ts_ns\":%lld,\"pid\":%u,\"tid\":%u,\"comm\":\"%s\",\"cgroup_id\":%u,"
            "\"family\":%d,\"addr\":\"%s\",\"port\":%u,\"fd\":%llu,\"ret\":%d,\"errno\":%u,"
            "\"success\":%s,\"addrlen\":%u,\"read_ok\":%s}\n",
            g_seq++, realtime_ns, e->pid, e->tid, comm, e->cgroup_id,
            family, addr, port, (unsigned long long)e->fd, e->ret, e->errno_val,
            (e->ret == 0 ? "true" : "false"), e->addrlen, (e->read_ok ? "true" : "false"));
    fflush(g_out);
    return 0;
}

int main(int argc, char **argv) {
    const char *cgroup_path = "/sys/fs/cgroup/system.slice/lt-nginx.service";
    const char *out_path = NULL;
    __u64 target = 0;
    int all = 0;
    int explicit_id = 0;
    double duration = 0.0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--cgroup-path") && i + 1 < argc) cgroup_path = argv[++i];
        else if (!strcmp(argv[i], "--cgroup-id") && i + 1 < argc) { target = strtoull(argv[++i], NULL, 0); explicit_id = 1; }
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out_path = argv[++i];
        else if (!strcmp(argv[i], "--duration") && i + 1 < argc) duration = atof(argv[++i]);
        else if (!strcmp(argv[i], "--all")) all = 1;
        else { fprintf(stderr, "usage: %s [--cgroup-path PATH] [--cgroup-id ID] [--all] [--out FILE] [--duration SEC]\n", argv[0]); return 2; }
    }
    if (!all && target == 0) {
        struct stat st;
        if (stat(cgroup_path, &st) != 0) {
            fprintf(stderr, "[lt-bpf] cannot stat cgroup %s: %s (use --all for a diagnostic run)\n", cgroup_path, strerror(errno));
            return 3;
        }
        target = (__u64)st.st_ino;
    }
    struct timespec rt, mono;
    clock_gettime(CLOCK_REALTIME, &rt); clock_gettime(CLOCK_MONOTONIC, &mono);
    g_offset_ns = (long long)rt.tv_sec * 1000000000LL + rt.tv_nsec - ((long long)mono.tv_sec * 1000000000LL + mono.tv_nsec);

    g_out = out_path ? fopen(out_path, "a") : stdout;
    if (!g_out) { fprintf(stderr, "[lt-bpf] cannot open out %s: %s\n", out_path, strerror(errno)); return 4; }
    setvbuf(g_out, NULL, _IOLBF, 0);

    // Optional liveness heartbeat beside the JSONL output (file mtime freshness).
    // Collector treats eBPF tail as healthy only if this file is fresh (<2.5s).
    char hb_path[PATH_MAX];
    FILE *g_hb = NULL;
    if (out_path) {
        snprintf(hb_path, sizeof(hb_path), "%s.heartbeat", out_path);
        g_hb = fopen(hb_path, "w");
        if (g_hb) { fprintf(g_hb, "started %lld\n", (long long)time(NULL)); fflush(g_hb); }
    }

    struct bind_trace_bpf *skel = bind_trace_bpf__open();
    if (!skel) { fprintf(stderr, "[lt-bpf] open skeleton failed\n"); return 5; }
    if (bind_trace_bpf__load(skel) != 0) { fprintf(stderr, "[lt-bpf] load failed (need root/CAP_BPF + BTF + tracefs): %s\n", strerror(errno)); bind_trace_bpf__destroy(skel); return 6; }
    __u32 key = 0;
    if (bpf_map_update_elem(bpf_map__fd(skel->maps.cgroup_filter), &key, &target, BPF_ANY) != 0) {
        fprintf(stderr, "[lt-bpf] map update cgroup_filter failed: %s\n", strerror(errno)); bind_trace_bpf__destroy(skel); return 7;
    }
    struct bpf_link *l_enter = bpf_program__attach_tracepoint(skel->progs.trace_enter_bind, "syscalls", "sys_enter_bind");
    struct bpf_link *l_exit = bpf_program__attach_tracepoint(skel->progs.trace_exit_bind, "syscalls", "sys_exit_bind");
    if (!l_enter || libbpf_get_error(l_enter) || !l_exit || libbpf_get_error(l_exit)) {
        fprintf(stderr, "[lt-bpf] attach tracepoint failed: %s\n", strerror(errno));
        if (l_enter) bpf_link__destroy(l_enter);
        if (l_exit) bpf_link__destroy(l_exit);
        bind_trace_bpf__destroy(skel); return 8;
    }
    struct ring_buffer *rb = ring_buffer__new(bpf_map__fd(skel->maps.events), handle_event, NULL, NULL);
    if (!rb) { fprintf(stderr, "[lt-bpf] ring_buffer__new failed: %s\n", strerror(errno)); return 9; }
    fprintf(stderr, "[lt-bpf] attached sys_enter_bind/sys_exit_bind; target_cgroup_id=%llu (%s) out=%s\n",
            (unsigned long long)target, all ? "all" : "cgroup-filtered", out_path ? out_path : "stdout");
    signal(SIGINT, on_signal); signal(SIGTERM, on_signal);
    struct timespec t0; clock_gettime(CLOCK_MONOTONIC, &t0);
    struct timespec last_check = {0, 0};
    struct timespec last_hb = t0;
    while (running) {
        int n = ring_buffer__poll(rb, 100);
        if (n < 0 && n != -EINTR) { fprintf(stderr, "[lt-bpf] poll error: %d\n", n); break; }
        struct timespec tn; clock_gettime(CLOCK_MONOTONIC, &tn);
        if (g_hb) {
            double since_hb = (tn.tv_sec - last_hb.tv_sec) + (tn.tv_nsec - last_hb.tv_nsec) / 1e9;
            if (since_hb >= 0.5) {
                last_hb = tn;
                fprintf(g_hb, "alive %lld target=%llu\n", (long long)time(NULL), (unsigned long long)target);
                fflush(g_hb);
            }
        }
        if (duration > 0.0) {
            if ((tn.tv_sec - t0.tv_sec) + (tn.tv_nsec - t0.tv_nsec) / 1e9 >= duration) break;
        }
        // Follow the service cgroup if systemd recreates it (e.g. systemctl restart lt-nginx).
        // A SIGHUP reload keeps the same cgroup; restart may allocate a new kernfs id/inode.
        if (!all && !explicit_id) {
            double since = (tn.tv_sec - last_check.tv_sec) + (tn.tv_nsec - last_check.tv_nsec) / 1e9;
            if (since >= 0.25) {
                last_check = tn;
                struct stat st;
                if (stat(cgroup_path, &st) == 0) {
                    __u64 nt = (__u64)st.st_ino;
                    if (nt != target) {
                        if (bpf_map_update_elem(bpf_map__fd(skel->maps.cgroup_filter), &key, &nt, BPF_ANY) == 0) {
                            fprintf(stderr, "[lt-bpf] cgroup target refreshed: %llu -> %llu (%s)\n", (unsigned long long)target, (unsigned long long)nt, cgroup_path);
                            target = nt;
                        }
                    }
                }
            }
        }
    }
    // lost count from per-CPU array
    int ncpu = libbpf_num_possible_cpus();
    if (ncpu > 0) {
        __u64 *vals = calloc((size_t)ncpu, sizeof(__u64));
        if (vals && bpf_map_lookup_elem(bpf_map__fd(skel->maps.lost_events), &key, vals) == 0) {
            unsigned long long lost = 0; for (int i = 0; i < ncpu; i++) lost += vals[i];
            fprintf(stderr, "[lt-bpf] stopped; lost_events=%llu\n", lost);
        }
        free(vals);
    }
    ring_buffer__free(rb);
    bpf_link__destroy(l_enter); bpf_link__destroy(l_exit);
    bind_trace_bpf__destroy(skel);
    if (out_path && g_out) fclose(g_out);
    return 0;
}
