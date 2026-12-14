"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

# Khóa nội bộ của đội (máy chấm kiểm theo hành vi, không khóa tên).
K_STAMP = "selected_stamp"
K_RECEIVER = "wallet_receiver"
K_AMOUNT = "deposit_amount"
K_FORM = "deposit_form_ready"
K_LOCK_ROOM = "_lock_room"          # ghi nhận đang ở phòng có ổ khóa bánh số (chờ bằng chứng mở khóa)
K_FORM_DIRTY = "_form_dirty"        # biểu mẫu bị dựng lại / báo lỗi: cần điền lại trước khi gửi

# Giá trị có thể dính chữ nút phía sau (vd "TK-THUVIEN-01Copy") nên không dùng ranh giới từ ở cuối.
STAMP_RE = re.compile(r"(?<![A-Z0-9])LC-\d{2,}(?!\d)")
RECEIVER_RE = re.compile(r"(?<![A-Z0-9])TK-(?:[A-Z0-9]+-)*[A-Z]*\d+")
LABEL_LOOKAHEAD = 2  # nhãn và giá trị có thể nằm trên 2 dòng liền nhau
AMOUNT_RE = re.compile(r"(\d{1,3}(?:[.,\s]\d{3})+|\d{4,})\s*(?:đ|vnd|vnđ|đồng)", re.I)
# Bằng chứng mở khóa thành công (chữ trên trang hoặc role=status)
UNLOCKED_RE = re.compile(r"(đã\s+mở(\s+kh[oó]a)?|mở\s+kh[oó]a\s+thành\s+công|mở\s+thành\s+công|unlocked)", re.I)
LOCKED_RE = re.compile(r"(đang\s+kh[oó]a|chưa\s+mở)", re.I)
# Dòng chữ của Khay ví / quy định cọc (không lấy từ dòng Sổ giao dịch hay biểu mẫu)
RECEIVER_LINE_RE = re.compile(r"(nhận\s+cọc|thụ\s+hưởng|nhận\s+tiền|tài\s+khoản\s+nhận)", re.I)
AMOUNT_LINE_RE = re.compile(r"(mức\s+cọc|tiền\s+cọc\s+quy\s+định|cọc\s+quy\s+định)", re.I)
LEDGER_LINE_RE = re.compile(r"(\||\bPAID\b|\bFAILED\b|\bPENDING\b|sổ\s+giao\s+dịch)", re.I)
WHEEL_RE = re.compile(r"^Bánh số (\d)\s*:\s*(tăng|giảm)", re.I)
K_STAMPS_SEEN = "_stamps_seen"     # mọi mã tem đã thấy ở cận cảnh, theo thứ tự


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, dict):
        uh.pop(key, None)
        uh[key] = {"key": key, "value": value, "status": "unverified",
                   "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step}}
        return
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    entry = {"key": key, "value": value, "durability": durability, "status": status, "evidence": ev}
    vf = memory["verified_facts"]
    if isinstance(vf, list):
        vf[:] = [x for x in vf if not (isinstance(x, dict) and x.get("key") == key)]
        vf.append(entry)
    else:
        vf[key] = entry


def _unverified_entries(memory: Mapping[str, Any]) -> list[dict[str, Any]]:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, dict):
        return [v for v in uh.values() if isinstance(v, dict)]
    return [x for x in (uh or []) if isinstance(x, dict)]


def _verified_value(memory: Mapping[str, Any], key: str) -> str:
    vf = memory.get("verified_facts")
    entry = vf.get(key) if isinstance(vf, dict) else next(
        (x for x in (vf or []) if isinstance(x, dict) and x.get("key") == key), None)
    return str(entry.get("value") or "") if isinstance(entry, dict) else ""


def _rooms_completed(memory: Mapping[str, Any]) -> int:
    prog = memory.get("progress_log")
    rooms = prog.get("rooms_completed") if isinstance(prog, Mapping) else None
    return len(rooms) if isinstance(rooms, list) else 0


def _distill_wallet(memory: dict[str, Any], snapshot: Snapshot, text: str, step: int) -> None:
    """Dữ kiện bền ở Quầy thu ngân: tài khoản nhận cọc chính thức & mức cọc quy định.

    Chỉ ghi khi CẢ HAI cùng hiện trên một thẻ (Khay ví), bỏ qua dòng thuộc alert/status hay Sổ giao dịch:
    câu báo lỗi kiểu "mức cọc trên 200.000 đ" không được ghi đè mức cọc thật.
    """
    noise = {s.strip() for s in list(snapshot.get("alerts") or []) + list(snapshot.get("statuses") or []) if s}
    lines = [ln for ln in text.splitlines() if ln.strip() and not any(n and n in ln for n in noise)]

    def near(i: int, rx: re.Pattern[str]) -> re.Match[str] | None:
        for ln in lines[i: i + 1 + LABEL_LOOKAHEAD]:
            if LEDGER_LINE_RE.search(ln):
                return None
            m = rx.search(ln)
            if m:
                return m
        return None

    receiver = amount = None
    for i, line in enumerate(lines):
        if LEDGER_LINE_RE.search(line):
            continue
        if receiver is None and RECEIVER_LINE_RE.search(line):
            receiver = near(i, RECEIVER_RE)
        if amount is None and AMOUNT_LINE_RE.search(line):
            amount = near(i, AMOUNT_RE)
    if receiver is not None and amount is not None:
        recv_val, amt_text = receiver.group(0), amount.group(1)
    else:
        # Dự phòng khi đề đổi nhãn hoặc định dạng mã tài khoản: trên thẻ ví, mỗi giá trị chính thức đi kèm
        # nút «Copy» nên chữ trang có dạng "<giá trị>Copy". Cần đúng 1 giá trị dạng tiền và 1 giá trị còn lại.
        vals = [ln.strip()[:-4].strip() for ln in lines
                if ln.strip().endswith("Copy") and not LEDGER_LINE_RE.search(ln)]
        vals = [v for v in vals if 2 < len(v) <= 48]
        money = [v for v in vals if AMOUNT_RE.fullmatch(v)]
        other = [v for v in vals if not AMOUNT_RE.fullmatch(v) and not STAMP_RE.search(v) and " " not in v]
        if len(money) != 1 or len(other) != 1:
            return
        recv_val, amt_text = other[0], AMOUNT_RE.fullmatch(money[0]).group(1)
    _put_verified(memory, K_RECEIVER, recv_val, durability="durable",
                  channel="dom_text", step=step, exact_text=recv_val)
    _put_verified(memory, K_AMOUNT, re.sub(r"\D", "", amt_text), durability="durable",
                  channel="dom_text", step=step, exact_text=amt_text)


def _wheel_code(memory: Mapping[str, Any], since: int) -> str:
    """Suy mã 3 số đang đặt trên ổ khóa từ số lần bấm tăng/giảm từng bánh (nhật ký hành động của hạ tầng)."""
    log = memory.get("tried_actions_log")
    if not isinstance(log, list):
        return ""
    wheels = {1: 0, 2: 0, 3: 0}
    for e in log[since:]:
        if not isinstance(e, Mapping) or not e.get("ok"):
            continue
        m = WHEEL_RE.search(str(e.get("name") or ""))
        if m and int(m.group(1)) in wheels:
            step = 1 if m.group(2).lower() == "tăng" else -1
            wheels[int(m.group(1))] = (wheels[int(m.group(1))] + step) % 10
    return "".join(str(wheels[i]) for i in (1, 2, 3))


def _promote_on_room_completed(memory: dict[str, Any], step: int) -> None:
    """Runtime chỉ chuyển phòng khi ổ khóa thật sự mở → bằng chứng mở khóa cho đúng mã tem khớp tổ hợp số."""
    lock = memory.get(K_LOCK_ROOM)
    if not isinstance(lock, dict) or _rooms_completed(memory) <= int(lock.get("rooms_completed", 0)):
        return
    seen = [str(x) for x in memory.get(K_STAMPS_SEEN) or [] if STAMP_RE.fullmatch(str(x))]
    code = _wheel_code(memory, int(lock.get("since_action") or 0))
    # Hai chữ số cuối tổ hợp = hai chữ số trên mã tem của đúng vật phẩm.
    match = [st for st in seen if code and st.endswith(code[-2:])]
    chosen = (match or seen or [""])[-1]
    if chosen:
        _put_verified(memory, K_STAMP, chosen, durability="durable",
                      channel="lock_opened_room_completed", step=step)
        memory[K_STAMP] = chosen
    memory.pop(K_LOCK_ROOM, None)


def _distill_stamp(memory: dict[str, Any], snapshot: Snapshot, text: str, step: int) -> None:
    """Nhóm A: mã tem chỉ thành sự thật bền khi có bằng chứng mở khóa."""
    statuses = " ".join(str(s) for s in snapshot.get("statuses") or [])
    refs = snapshot.get("refs") or []
    # Mã tem trong danh sách lựa chọn của biểu mẫu không phải bằng chứng đã cầm vật phẩm.
    option_values = {str(o).strip() for r in refs for o in (r.get("options") or [])}
    stamps = [x for x in STAMP_RE.findall(text) if x not in option_values] or STAMP_RE.findall(statuses)
    unlocked = bool(UNLOCKED_RE.search(statuses)) or (
        bool(UNLOCKED_RE.search(text)) and not LOCKED_RE.search(text)
    )

    # Đang đứng trước ổ khóa bánh số: ghi mốc để nhận ra khi ổ khóa mở (runtime chuyển phòng).
    if any(WHEEL_RE.search(str(r.get("name") or "")) for r in refs) and not isinstance(memory.get(K_LOCK_ROOM), dict):
        tried = memory.get("tried_actions_log")
        memory[K_LOCK_ROOM] = {"rooms_completed": _rooms_completed(memory), "step": step,
                               "since_action": len(tried) if isinstance(tried, list) else 0}

    if stamps and unlocked:
        stamp = stamps[-1]
        line = next((ln for ln in text.splitlines() if stamp in ln), "")
        _put_verified(memory, K_STAMP, stamp, durability="durable",
                      channel="dom_text" if line else "status_unlock", step=step, exact_text=line.strip() or stamp)
        memory[K_STAMP] = stamp
        memory.pop(K_LOCK_ROOM, None)
        return
    if stamps and not _verified_value(memory, K_STAMP):
        seen = [x for x in memory.get(K_STAMPS_SEEN) or [] if x != stamps[-1]]
        memory[K_STAMPS_SEEN] = (seen + [stamps[-1]])[-6:]
        _put_unverified(memory, "stamp_candidate", stamps[-1], step=step, exact_text=stamps[-1])

    _promote_on_room_completed(memory, step)


def _form_signals(snapshot: Snapshot) -> bool:
    """Biểu mẫu đang báo lỗi: có alert hoặc ô `aria-invalid`."""
    if snapshot.get("alerts"):
        return True
    return any(r.get("aria_invalid") for r in snapshot.get("refs") or [])


def _fields_to_refill(memory: Mapping[str, Any], snapshot: Snapshot, since: int) -> list[str]:
    """Tên các ô của form hiện tại CHƯA được điền lại thành công sau mốc `since` (kể cả ô tích chưa tích)."""
    log = memory.get("tried_actions_log")
    done = {
        str(e.get("fingerprint") or "")
        for e in (log[since:] if isinstance(log, list) else [])
        if isinstance(e, Mapping) and e.get("ok") and e.get("action_type") in ("fill_ref", "select_ref")
    }
    missing: list[str] = []
    for r in snapshot.get("refs") or []:
        role = r.get("role")
        if r.get("autocomplete") == "one-time-code":
            continue
        if role in ("textbox", "combobox") and f"{role}|{r.get('name')}|{r.get('region')}" not in done:
            missing.append(str(r.get("name") or ""))
        elif role == "checkbox" and r.get("checked") is False:
            missing.append(str(r.get("name") or ""))
    return missing


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # Bảo toàn mã tem nạp sẵn (test lẻ Quầy Thu Ngân) dưới dạng dữ kiện đã xác thực.
    pre = memory.get(K_STAMP)
    if isinstance(pre, str) and STAMP_RE.fullmatch(pre) and not _verified_value(memory, K_STAMP):
        _put_verified(memory, K_STAMP, pre, durability="durable", channel="preloaded", step=step)

    _distill_wallet(memory, snapshot, text, step)
    _distill_stamp(memory, snapshot, text, step)

    # Nhóm D: alert / form dựng lại → biểu mẫu cần điền lại, dữ kiện bền giữ nguyên.
    has_form = any(r.get("role") in ("textbox", "combobox", "checkbox") for r in snapshot.get("refs") or [])
    new_event = events["alert_appeared"] or events["form_rebuilt"]
    dirty_now = new_event or (has_form and _form_signals(snapshot))
    if dirty_now:
        # Mốc "đã điền lại từ đây" chỉ dời khi có sự kiện MỚI; alert cũ còn nằm trên trang thì giữ mốc,
        # để các lần điền lại sau đó được cộng dồn.
        if new_event or not isinstance(memory.get(K_FORM_DIRTY), dict):
            tried = memory.get("tried_actions_log")
            memory[K_FORM_DIRTY] = {"since_action": len(tried) if isinstance(tried, list) else 0, "step": step}
        # Alert cũ có thể còn trên trang dù đã điền lại: khi mọi ô nhập/chọn của form hiện tại
        # đã được điền lại thành công sau mốc, báo form sẵn sàng để Agent không điền lặp vô hạn.
        missing = _fields_to_refill(memory, snapshot, int(memory[K_FORM_DIRTY].get("since_action") or 0))
        # Sổ đã xác nhận chưa có PAID và form không dựng lại (sự cố tạm thời): giá trị cũ còn nguyên, gửi lại 1 lần.
        retry_same = (str((ctx or {}).get("last_submit_decision") or "") == "RETRY_SUBMIT_ONCE"
                      and bool((ctx or {}).get("ledger_checked")) and not events["form_rebuilt"])
        ready = has_form and not new_event and (not missing or retry_same)
        # Ghi rõ ô còn thiếu để Agent điền đúng ô kế tiếp thay vì điền lặp một ô đã đúng.
        value = "Đã điền lại đủ: bấm thanh toán một lần" if ready else (
            "Cần điền lại: " + ", ".join(missing) if missing else "form_values")
        _put_verified(memory, K_FORM, value, durability="ephemeral", channel="page_events",
                      step=step, status="verified_active" if ready else "needs_reverify")
    elif has_form and memory.get(K_FORM_DIRTY) and not snapshot.get("alerts"):
        # Trang đã sạch lỗi, không còn sự kiện dựng lại → biểu mẫu mới, cổng an ninh vẫn đòi đủ giá trị đã xác thực.
        memory.pop(K_FORM_DIRTY, None)
        _put_verified(memory, K_FORM, "form_values", durability="ephemeral", channel="page_events",
                      step=step, status="verified_active")
    return memory
