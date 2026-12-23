#ifndef LT_BIND_TRACE_H
#define LT_BIND_TRACE_H

#include <linux/types.h>

#define LT_MAX_SA 32
#define LT_COMM_LEN 16

/* Per-thread entry state; stored in the enters hash map. */
struct enter_info {
    __u64 ktime_ns;
    __u64 fd;
    __u32 pid;
    __u32 tid;
    __u32 cgroup_id;
    __u32 addrlen;
    __u8  sa[LT_MAX_SA];
    char  comm[LT_COMM_LEN];
    __u8  read_ok;
    __u8  _pad[7];
};

/* Ring buffer event emitted on sys_exit_bind. */
struct bind_event {
    __u64 ktime_ns;
    __u64 fd;
    __u32 pid;
    __u32 tid;
    __u32 cgroup_id;
    __u32 addrlen;
    __s32 ret;
    __u32 errno_val;
    __u8  sa[LT_MAX_SA];
    char  comm[LT_COMM_LEN];
    __u8  read_ok;
    __u8  _pad[7];
};

#endif
