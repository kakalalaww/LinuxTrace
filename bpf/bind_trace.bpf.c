// LinuxTrace eBPF bind tracer (BPF program side, C + libbpf).
// Tracepoints are traced from the syscalls category; contexts mirror the
// kernel's tracefs format verified on the lab VM (6.8.0-163-generic):
//   sys_enter_bind: common(8) | __syscall_nr(4)+pad(4) | fd(8) | umyaddr(8) | addrlen(8)
//   sys_exit_bind : common(8) | __syscall_nr(4)+pad(4) | ret(8)
// Only binds issued by threads in the configured cgroup are recorded.
#include <linux/types.h>
#include <linux/bpf.h>
#include <bpf/bpf_helpers.h>
#include "bind_trace.h"

struct bind_enter_ctx {
    __u64 common;
    __s32 syscall_nr;
    __u32 _pad;
    __u64 fd;
    __u64 umyaddr;
    __u64 addrlen;
};

struct bind_exit_ctx {
    __u64 common;
    __s32 syscall_nr;
    __u32 _pad;
    __s64 ret;
};

// Compile-time guard for the tracefs ABI we verified on the lab VM (6.8.0-163).
_Static_assert(__builtin_offsetof(struct bind_enter_ctx, syscall_nr) == 8, "enter syscall_nr offset");
_Static_assert(__builtin_offsetof(struct bind_enter_ctx, fd) == 16, "enter fd offset");
_Static_assert(__builtin_offsetof(struct bind_enter_ctx, umyaddr) == 24, "enter umyaddr offset");
_Static_assert(__builtin_offsetof(struct bind_enter_ctx, addrlen) == 32, "enter addrlen offset");
_Static_assert(__builtin_offsetof(struct bind_exit_ctx, ret) == 16, "exit ret offset");

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 1024);
    __type(key, __u32);
    __type(value, struct enter_info);
} enters SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_RINGBUF);
    __uint(max_entries, 256 * 1024);
} events SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u64);
} cgroup_filter SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u64);
} lost_events SEC(".maps");

static __always_inline __u32 lt_tgid(void) {
    return (__u32)(bpf_get_current_pid_tgid() >> 32);
}

static __always_inline __u32 lt_tid(void) {
    return (__u32)(bpf_get_current_pid_tgid() & 0xffffffffULL);
}

SEC("tracepoint/syscalls/sys_enter_bind")
int trace_enter_bind(struct bind_enter_ctx *ctx)
{
    __u32 key = 0;
    __u64 cg = bpf_get_current_cgroup_id();
    __u64 *target = bpf_map_lookup_elem(&cgroup_filter, &key);
    if (target != 0 && *target != 0 && cg != *target)
        return 0;

    struct enter_info info = {};
    info.ktime_ns = bpf_ktime_get_ns();
    info.fd = ctx->fd;
    info.pid = lt_tgid();
    info.tid = lt_tid();
    info.cgroup_id = (__u32)cg;
    info.addrlen = (__u32)ctx->addrlen;
    bpf_get_current_comm(&info.comm, sizeof(info.comm));
    if (ctx->umyaddr != 0 && ctx->addrlen >= 2) {
        __u32 n = (__u32)ctx->addrlen;
        if (n > LT_MAX_SA)
            n = LT_MAX_SA;
        if (bpf_probe_read_user(info.sa, n, (const void *)ctx->umyaddr) == 0)
            info.read_ok = 1;
    }
    __u32 tid = info.tid;
    bpf_map_update_elem(&enters, &tid, &info, BPF_ANY);
    return 0;
}

SEC("tracepoint/syscalls/sys_exit_bind")
int trace_exit_bind(struct bind_exit_ctx *ctx)
{
    __u32 tid = lt_tid();
    struct enter_info *info = bpf_map_lookup_elem(&enters, &tid);
    if (info == 0)
        return 0;

    struct bind_event *ev = bpf_ringbuf_reserve(&events, sizeof(struct bind_event), 0);
    if (ev == 0) {
        __u32 key = 0;
        __u64 *lost = bpf_map_lookup_elem(&lost_events, &key);
        if (lost != 0)
            __sync_fetch_and_add(lost, 1);
        bpf_map_delete_elem(&enters, &tid);
        return 0;
    }
    ev->ktime_ns = info->ktime_ns;
    ev->fd = info->fd;
    ev->pid = info->pid;
    ev->tid = info->tid;
    ev->cgroup_id = info->cgroup_id;
    ev->addrlen = info->addrlen;
    ev->ret = (__s32)ctx->ret;
    ev->errno_val = ctx->ret < 0 ? (__u32)(-ctx->ret) : 0;
    __builtin_memcpy(ev->sa, info->sa, LT_MAX_SA);
    __builtin_memcpy(ev->comm, info->comm, LT_COMM_LEN);
    ev->read_ok = info->read_ok;
    bpf_ringbuf_submit(ev, 0);
    bpf_map_delete_elem(&enters, &tid);
    return 0;
}

char LICENSE[] SEC("license") = "GPL";
