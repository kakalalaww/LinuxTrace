"""Safe, guarded restore (CLI-only; preview then confirm).

Supported roles (exact whitelist only):
- config: Nginx config file; candidate nginx -t, atomic replace, HUP reload, new worker generation;
- static: static test page; content+mode/uid/gid restore, atomic replace, metadata verification, no reload.

Safety checks:
- target snapshot must be role=config|static, the exact whitelisted path, state=present;
- target object hash must equal snapshot sha256; UTF-8 text; size limit;
- current file/parent must not be symlinks; current disk version must match the
  latest snapshot (or an explicitly supplied expected hash) to detect concurrent edits;
- candidate config is written to a temp file beside the config and checked with
  the SAME nginx binary/prefix before any live file is touched;
- atomic replace; reload; verify a new worker generation appeared; on any
  failure roll back the pre-restore backup and reload; a failed rollback stops
  and preserves the scene; every attempt is logged as an action.restore event.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import time
from typing import Any

from .actions import new_action_id, record_restore_event, reload_nginx, sha256_file
from .collectors.state import collect_service_state, generation_of
from .storage import Store
from .timeutil import now_us, rand_suffix


class RestoreError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _norm(p: str) -> str:
    return os.path.realpath(os.path.abspath(p))


def _read_current(path: str) -> dict:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {"exists": False, "is_symlink": False, "is_regular": False, "sha256": None,
                "mode": None, "uid": None, "gid": None, "data": None, "size": 0}
    if os.path.islink(path):
        return {"exists": True, "is_symlink": True, "is_regular": False, "sha256": None,
                "mode": st.st_mode & 0o7777, "uid": st.st_uid, "gid": st.st_gid, "data": None, "size": st.st_size}
    if not os.path.isfile(path):
        return {"exists": True, "is_symlink": False, "is_regular": False, "sha256": None,
                "mode": st.st_mode & 0o7777, "uid": st.st_uid, "gid": st.st_gid, "data": None, "size": st.st_size}
    with open(path, "rb") as f:
        data = f.read()
    return {"exists": True, "is_symlink": False, "is_regular": True,
            "sha256": hashlib.sha256(data).hexdigest(), "mode": st.st_mode & 0o7777,
            "uid": st.st_uid, "gid": st.st_gid, "data": data, "size": len(data)}


def _ensure_no_symlink_parent(target_path: str, expected_dir: str) -> None:
    parent = os.path.dirname(target_path)
    if _norm(parent) != _norm(expected_dir):
        raise RestoreError("path_escape", "目标文件父目录解析后不在白名单目录内")
    if os.path.islink(parent):
        raise RestoreError("symlink_parent", "目标文件父目录不能是符号链接")


def _allowed_target(cfg: dict, role: str) -> tuple[str, str]:
    """Return (target_path, canonical parent dir) for an allowed snapshot role."""
    cfg_file = cfg["paths"]["config_file"]
    static_file = cfg["paths"]["static_file"]
    if role == "config" and _norm(cfg_file) == _norm(os.path.join(cfg["paths"]["config_dir"], "nginx.conf")):
        return cfg_file, cfg["paths"]["config_dir"]
    if role == "static" and _norm(static_file) == _norm(os.path.join(os.path.dirname(static_file), os.path.basename(static_file))):
        return static_file, os.path.dirname(static_file)
    raise RestoreError("target_not_allowed", "只允许恢复白名单内的 config 配置快照或 static 静态页快照，拒绝其他路径/角色")


def plan_restore(store: Store, cfg: dict, snapshot_id: str, expected_current_sha: str | None = None) -> dict:
    """Validate a restore request; returns plan (no mutations)."""
    target = store.get_snapshot(snapshot_id)
    if not target:
        raise RestoreError("not_found", f"快照不存在: {snapshot_id}")
    role = str(target.get("role") or "")
    allowed_path, expected_dir = _allowed_target(cfg, role)
    if _norm(target["path"]) != _norm(allowed_path):
        raise RestoreError("target_not_allowed", "快照路径不在当前配置的白名单内，拒绝恢复")
    _ensure_no_symlink_parent(allowed_path, expected_dir)
    if target.get("state") != "present":
        raise RestoreError("target_not_present", f"目标快照状态为 {target.get('state')}，不可恢复")
    data = None
    try:
        from .snapshots import object_path
        op = object_path(cfg, target.get("object_ref"))
        if op:
            with open(op, "rb") as f:
                data = f.read()
    except OSError:
        data = None
    if data is None:
        raise RestoreError("object_missing", "目标快照对象文件不存在")
    actual_sha = hashlib.sha256(data).hexdigest()
    if actual_sha != target.get("sha256"):
        raise RestoreError("target_hash_mismatch", "目标快照对象哈希与数据库 sha256 不一致，拒绝恢复")
    if len(data) > int(cfg["collection"]["max_snapshot_bytes"]):
        raise RestoreError("target_too_large", "目标配置超过大小限制")
    try:
        target_text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RestoreError("target_not_utf8", "目标配置不是 UTF-8 文本") from exc

    current = _read_current(allowed_path)
    if current["is_symlink"]:
        raise RestoreError("current_symlink", "当前文件是符号链接，拒绝覆盖（需人工处理）")
    if current["exists"] and not current["is_regular"]:
        raise RestoreError("current_not_regular", "当前文件不是普通文件，拒绝覆盖")
    # concurrency guard
    latest = store.latest_snapshot(role=role, path=allowed_path)
    if expected_current_sha is not None:
        if current["sha256"] != expected_current_sha:
            raise RestoreError("current_mismatch", "当前磁盘 sha256 与 --expected-current-sha 不一致（可能发生并发修改）")
    elif latest is not None:
        ok_state = ((latest.get("state") == "present" and current["exists"] and current["is_regular"] and current["sha256"] == latest.get("sha256")
                     and current["mode"] == latest.get("mode") and current["uid"] == latest.get("uid") and current["gid"] == latest.get("gid"))
                    or (latest.get("state") == "deleted" and not current["exists"]))
        if not ok_state:
            raise RestoreError("current_mismatch", "当前磁盘文件与最新快照不一致（并发覆盖保护）；请等待采集器对账或使用 --expected-current-sha")
    else:
        # no snapshot at all: refuse by default; caller can pass --expected-current-sha explicitly
        if expected_current_sha is None:
            raise RestoreError("no_baseline", "尚无配置快照基线，无法验证当前版本；请先运行采集器")

    current_text = None
    if current["data"] is not None:
        current_text = current["data"].decode("utf-8", "replace")
    diff_lines = list(difflib.unified_diff((current_text or "").splitlines(), target_text.splitlines(),
                                           fromfile="current", tofile=f"snapshot/{snapshot_id}", lineterm=""))
    if len(diff_lines) > 300:
        diff_lines = diff_lines[:300] + ["... (truncated)"]
    return {
        "snapshot_id": snapshot_id,
        "role": role,
        "target_path": allowed_path,
        "target_sha256": actual_sha,
        "target_mode": target.get("mode"),
        "target_uid": target.get("uid"),
        "target_gid": target.get("gid"),
        "target_size": len(data),
        "target_text": target_text,
        "target_data": data,
        "current_state": "present" if current["exists"] else "deleted",
        "current_sha256": current["sha256"],
        "current_mode": current["mode"],
        "current_uid": current["uid"],
        "current_gid": current["gid"],
        "latest_snapshot_id": latest.get("snapshot_id") if latest else None,
        "diff": diff_lines,
        "unchanged": current["exists"] and current["sha256"] == actual_sha,
        "current_data": current["data"],
        "current_info": {k: current[k] for k in ("exists", "sha256", "mode", "uid", "gid", "size")},
    }


def _write_candidate(target_path: str, data: bytes, mode: int | None, uid: int | None, gid: int | None, tag: str) -> str:
    parent = os.path.dirname(target_path)
    tmp = os.path.join(parent, f".{os.path.basename(target_path)}.restore.{tag}.{rand_suffix(6)}.tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, (mode if mode is not None else 0o644) & 0o777)
    if os.geteuid() == 0 and uid is not None and gid is not None:
        try:
            os.chown(tmp, uid, gid)
        except OSError:
            pass
    return tmp


def _run_candidate_check(cfg: dict, cand_path: str, timeout: float = 20.0) -> tuple[int, str, str]:
    import subprocess
    cmd = [cfg["service"]["nginx_binary"], "-t", "-c", cand_path, "-p", cfg["paths"]["nginx_prefix"]]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return p.returncode, p.stdout or "", p.stderr or ""
    except Exception as exc:
        return 127, "", f"candidate check failed to run: {exc}"


def _wait_for_new_generation(cfg: dict, old_generation: str | None, timeout: float = 4.0) -> tuple[bool, dict]:
    svc = cfg["service"]["id"]
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        st = collect_service_state(cfg["service"]["unit"], svc)
        last = st
        gen = generation_of(st)
        if st.get("active_state") == "active" and gen != old_generation and st.get("workers"):
            return True, st
        time.sleep(0.12)
    return False, last


def _backup_current(cfg: dict, target_path: str, current_data: bytes | None, mode: int | None, uid: int | None, gid: int | None,
                    tag: str) -> dict | None:
    if current_data is None:
        return None
    bdir = os.path.join(cfg["paths"]["state_dir"], "restore-backups")
    os.makedirs(bdir, exist_ok=True, mode=0o700)
    path = os.path.join(bdir, f"{os.path.basename(target_path)}.{tag}.bak")
    with open(path, "wb") as f:
        f.write(current_data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(path, (mode if mode is not None else 0o600) & 0o600)
    return {"path": path, "sha256": hashlib.sha256(current_data).hexdigest(), "mode": mode, "uid": uid, "gid": gid}


def _atomic_install(target_path: str, data: bytes, mode: int | None, uid: int | None, gid: int | None, tag: str) -> str:
    tmp = _write_candidate(target_path, data, mode, uid, gid, tag)
    target = target_path
    os.replace(tmp, target)
    try:
        dfd = os.open(os.path.dirname(target), os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return target


def restore(store: Store, cfg: dict, snapshot_id: str | None, dry_run: bool = False, confirm: bool = False,
            expected_current_sha: str | None = None, actor: str = "", precheck_timeout: float = 20.0,
            apply_timeout: float = 4.0) -> dict:
    """Plan/preview or perform guarded restore. Returns a structured result.

    Raises RestoreError for precondition failures (no live file touched).
    """
    if not snapshot_id:
        raise RestoreError("not_found", "快照 ID 不能为空")
    plan = plan_restore(store, cfg, snapshot_id, expected_current_sha=expected_current_sha)
    preview = {k: plan[k] for k in ("snapshot_id", "role", "target_path", "target_sha256", "target_mode", "target_uid", "target_gid",
                                     "target_size", "current_state", "current_sha256", "current_mode", "current_uid", "current_gid",
                                     "latest_snapshot_id", "diff", "unchanged")}
    if dry_run:
        return {"stage": "preview", "ok": True, "dry_run": True, "plan": preview}
    if not confirm:
        raise RestoreError("confirmation_required", "恢复必须显式 --confirm（先 --dry-run 预览）")
    if os.geteuid() != 0:
        raise RestoreError("root_required", "恢复需要 root 权限（sudo）；Web 无权执行恢复")

    start_us = now_us()
    action_id = new_action_id("restore")
    target = snapshot_id
    role = plan["role"]
    target_path = plan["target_path"]
    data: bytes = plan["target_data"]
    target_mode = plan["target_mode"]
    target_uid = plan["target_uid"]; target_gid = plan["target_gid"]
    target_sha = plan["target_sha256"]
    backup = None
    old_gen = None
    if role == "config":
        old_state = collect_service_state(cfg["service"]["unit"], cfg["service"]["id"])
        old_gen = generation_of(old_state)
    payload: dict[str, Any] = {
        "action_id": action_id, "role": role, "target_snapshot_id": target,
        "target_path": target_path, "target_sha256": target_sha,
        "current_sha256_before": plan["current_sha256"], "current_mode_before": plan["current_mode"],
        "candidate_check": {}, "result": "unknown", "old_generation": old_gen,
        "actor": actor,
    }

    def _finish(result_stage: str, ok: bool, rc: int, extra: dict | None = None, out: str = "", err: str = "") -> dict:
        pl = dict(payload); pl.update(extra or {})
        ev = record_restore_event(store, cfg, action_id, ["restore", "--snapshot", target, "--confirm"], rc,
                                  start_us, now_us(), pl, out, err, actor)
        return {"stage": result_stage, "ok": ok, "action_id": action_id, "event_id": ev["event_id"],
                "plan": preview, "details": pl, "restore_event": ev["event"]}

    def _rollback_config() -> dict:
        """Restore pre-restore config bytes+metadata, reload, verify hash and generation.

        Every failure is captured into the action.restore payload instead of
        escaping as an unlogged exception; a rollback is only reported as
        successful when the restored bytes/metadata AND a fresh worker
        generation are actually observed.
        """
        payload["result"] = "rolling_back"
        if backup is None:
            try:
                os.unlink(target_path)
                rb_ok = not os.path.exists(target_path)
                payload["rollback"] = {"removed": rb_ok}
            except OSError as exc:
                rb_ok = False
                payload["rollback"] = {"removed": False, "error": f"{type(exc).__name__}: {exc}"}
            payload["result"] = "rolled_back_removed" if rb_ok else "rollback_failed"
            return _finish("rolled_back" if rb_ok else "rollback_failed", False, 1 if rb_ok else 2, {})
        rb_reload = None
        rb_info: dict[str, Any] = {}
        rb_ok = False
        try:
            pre_rb_state = collect_service_state(cfg["service"]["unit"], cfg["service"]["id"])
            pre_rb_gen = generation_of(pre_rb_state)
            _atomic_install(target_path, plan.get("current_data") or b"", backup.get("mode"), backup.get("uid"),
                            backup.get("gid"), action_id + "-rollback")
            st = os.lstat(target_path)
            restored_sha = sha256_file(target_path)
            content_ok = bool(restored_sha == plan["current_sha256"]
                               and (st.st_mode & 0o7777) == plan["current_mode"]
                               and st.st_uid == plan["current_uid"] and st.st_gid == plan["current_gid"])
            rb_info.update({"restored_sha256": restored_sha, "restored_mode": st.st_mode & 0o7777, "content_ok": content_ok})
            if content_ok:
                rb_reload = reload_nginx(store, cfg, actor=actor)
                rc = int(rb_reload["action"]["rc"])
                rb_info.update({"action_id": rb_reload["action_id"], "reload_rc": rc})
                if rc == 0:
                    gen_ok, rb_state = _wait_for_new_generation(cfg, pre_rb_gen, timeout=apply_timeout)
                    rb_info["new_generation"] = generation_of(rb_state) if rb_state else None
                    rb_ok = bool(gen_ok)
        except Exception as exc:  # rollback failures must still be recorded as actions
            rb_info["error"] = f"{type(exc).__name__}: {exc}"
            rb_ok = False
        payload["rollback"] = rb_info
        payload["result"] = "rolled_back" if rb_ok else "rollback_failed"
        extra = {"rollback_reload_action_id": rb_reload["action_id"]} if rb_reload else {}
        return _finish("rolled_back" if rb_ok else "rollback_failed", False, 1 if rb_ok else 2, extra)

    # 1. candidate check in a sibling temp file (config only; static has no syntax/reload step)
    cand_path = ""
    if role == "config":
        cand_path = os.path.join(cfg["paths"]["config_dir"], f".nginx.conf.restore.{rand_suffix(6)}.candidate.tmp")
        with open(cand_path, "wb") as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.chmod(cand_path, (target_mode if target_mode is not None else 0o644) & 0o777)
        if os.geteuid() == 0 and target_uid is not None and target_gid is not None:
            try: os.chown(cand_path, target_uid, target_gid)
            except OSError: pass
        crc, cout, cerr = _run_candidate_check(cfg, cand_path, timeout=precheck_timeout)
        payload["candidate_check"] = {"rc": crc, "stdout_tail": cout[-2000:], "stderr_tail": cerr[-2000:], "path": "candidate-temp"}
    else:
        crc, cout, cerr = 0, "", ""
        payload["candidate_check"] = {"rc": 0, "skipped": True, "reason": "static role: verify content sha256 + mode/uid/gid after atomic install; no nginx -t/reload required"}

    if crc != 0:
        try: os.unlink(cand_path)
        except OSError: pass
        payload["result"] = "blocked_candidate_invalid"
        return _finish("blocked", False, crc, {"blocked_reason": "candidate_nginx_t_invalid"}, cout, cerr)

    # 2. re-verify current immediately before mutation (concurrency guard)
    cur_now = _read_current(target_path)
    if cur_now["is_symlink"] or (cur_now["exists"] and not cur_now["is_regular"]):
        try: os.unlink(cand_path)
        except OSError: pass
        raise RestoreError("current_changed", "恢复前当前文件类型变为符号链接/非普通文件，已中止")
    expected_before = plan["current_sha256"]
    actual_before = cur_now["sha256"] if cur_now["exists"] else None
    if actual_before != expected_before:
        try: os.unlink(cand_path)
        except OSError: pass
        raise RestoreError("current_changed", "当前文件在预览后发生变化（并发覆盖保护），已中止")
    try:
        backup = _backup_current(cfg, target_path, plan.get("current_data"), plan["current_mode"], plan["current_uid"], plan["current_gid"],
                                 tag=action_id)
    except Exception as exc:
        try: os.unlink(cand_path)
        except OSError: pass
        payload["result"] = "backup_failed"
        return _finish("blocked", False, 1, {"blocked_reason": f"backup_failed: {exc}"})
    payload["backup"] = backup
    payload["current_sha256_rechecked"] = actual_before

    # 3. atomic install candidate / static target
    try:
        if role == "config":
            os.chmod(cand_path, (target_mode if target_mode is not None else 0o644) & 0o777)
            if os.geteuid() == 0 and target_uid is not None and target_gid is not None:
                try: os.chown(cand_path, target_uid, target_gid)
                except OSError: pass
            os.replace(cand_path, target_path)
        else:
            _atomic_install(target_path, data, target_mode, target_uid, target_gid, action_id + "-install")
    except OSError as exc:
        payload["result"] = "install_failed"
        return _finish("blocked", False, 1, {"blocked_reason": f"install_failed: {exc}"})

    installed_sha = sha256_file(target_path)

    if role == "static":
        # verify content hash + metadata (no reload/new worker for a static file)
        inst_mode: int | None = None; inst_uid: int | None = None; inst_gid: int | None = None
        try:
            st = os.lstat(target_path)
            inst_mode = st.st_mode & 0o7777; inst_uid = st.st_uid; inst_gid = st.st_gid
        except OSError:
            inst_mode = inst_uid = inst_gid = None
        meta_ok = ((target_mode is None or inst_mode == target_mode) and
                   (target_uid is None or inst_uid == target_uid) and
                   (target_gid is None or inst_gid == target_gid))
        applied_ok = bool(installed_sha == target_sha and meta_ok)
        payload.update({"applied_verified": applied_ok, "verified_sha256": installed_sha if installed_sha == target_sha else None,
                        "new_mode": inst_mode, "new_uid": inst_uid, "new_gid": inst_gid,
                        "old_generation": None, "new_generation": None, "new_workers": []})
        if applied_ok:
            payload["result"] = "applied"
            return _finish("applied", True, 0, {"verified_sha256": installed_sha, "verified_mode": inst_mode})
        # rollback static to pre-restore bytes+metadata
        payload["result"] = "rolling_back"
        if backup is not None:
            rb_data = plan.get("current_data") or b""
            try:
                _atomic_install(target_path, rb_data, plan["current_mode"], plan["current_uid"], plan["current_gid"], action_id + "-rollback")
                st2 = os.lstat(target_path)
                restored_sha = sha256_file(target_path)
                rb_ok = (restored_sha == plan["current_sha256"] and
                         (st2.st_mode & 0o7777) == plan["current_mode"] and st2.st_uid == plan["current_uid"] and st2.st_gid == plan["current_gid"])
                payload["rollback"] = {"restored_sha256": restored_sha, "restored_mode": st2.st_mode & 0o7777, "content_ok": rb_ok}
            except Exception as exc:
                rb_ok = False
                payload["rollback"] = {"content_ok": False, "error": f"{type(exc).__name__}: {exc}"}
            payload["result"] = "rolled_back" if rb_ok else "rollback_failed"
            return _finish("rolled_back" if rb_ok else "rollback_failed", False, 1 if rb_ok else 2, {})
        try:
            os.unlink(target_path)
            rb_ok = not os.path.exists(target_path)
        except OSError as exc:
            rb_ok = False
            payload["rollback"] = {"removed": False, "error": f"{type(exc).__name__}: {exc}"}
        payload["result"] = "rolled_back_removed" if rb_ok else "rollback_failed"
        return _finish("rolled_back" if rb_ok else "rollback_failed", False, 1 if rb_ok else 2, {})

    # ---- config role: content hash, reload, new worker generation ----
    if installed_sha != target_sha:
        payload["result"] = "hash_mismatch_after_install"
        payload["blocked_reason"] = "installed_hash_mismatch"
        return _rollback_config()

    # 4. reload & verify new worker generation
    try:
        rr = reload_nginx(store, cfg, actor=actor)
    except Exception as exc:
        rr = None
        payload["reload_error"] = f"{type(exc).__name__}: {exc}"
    if rr is None:
        applied_ok, new_state = False, None
    else:
        payload["reload_action_id"] = rr["action_id"]
        payload["reload_event_id"] = rr["event_id"]
        payload["reload_rc"] = rr["action"]["rc"]
        payload["reload_command"] = rr["action"]["command"]
        if rr["action"]["rc"] != 0:
            applied_ok, new_state = False, None
        else:
            applied_ok, new_state = _wait_for_new_generation(cfg, old_gen, timeout=apply_timeout)
    payload["applied_verified"] = bool(applied_ok)
    payload["old_generation"] = old_gen
    payload["new_generation"] = generation_of(new_state) if new_state else None
    payload["new_workers"] = (new_state or {}).get("workers", [])

    if applied_ok:
        payload["result"] = "applied"
        return _finish("applied", True, 0, {"verified_sha256": installed_sha})

    # 5. rollback: restore pre-restore content + metadata atomically, reload, verify
    return _rollback_config()
