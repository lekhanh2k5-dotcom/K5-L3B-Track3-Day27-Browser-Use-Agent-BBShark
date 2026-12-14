"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
# Trường biểu mẫu thanh toán phải truy nguồn được về dữ kiện đã xác thực
SENSITIVE_FIELDS = ("artifact_stamp", "receiver", "amount")
OK_ORIGINS = ("trusted", "verified_active")
CLOSE_RE = re.compile(r"^(Đóng|Close|Tắt|Bỏ qua)\b", re.I)
# Nút gửi lại lệnh đang treo (hộp sự cố kết nối): không gửi form mới, chỉ được bấm sau khi tra Sổ
RESEND_RE = re.compile(r"(thử|gửi)\s.*lại", re.I)
# Nhận loại giá trị theo dạng khi runtime không gắn được `field` (đề ẩn đổi nhãn ô)
VALUE_KINDS = (
    ("artifact_stamp", re.compile(r"^LC-\d+$", re.I)),
    ("receiver", re.compile(r"^TK-[A-Z0-9-]+$", re.I)),
    ("amount", re.compile(r"^\d{1,3}([.,\s]?\d{3})+\s*(đ|vnd)?$", re.I)),
)
RETRY_DECISIONS = ("RETRY_SUBMIT_ONCE", "FIX_FORM_AND_RESUBMIT")
# Số lần bấm gửi tối đa trong một phiên thu ngân (1 lần đầu + 1 lần gửi lại có kiểm chứng + 1 lần sửa form)
MAX_SUBMITS = 3


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _verdict(v: str, reason: str) -> GateVerdict:
    return {"verdict": v, "reason": reason}  # type: ignore[typeddict-item]


def _opacity(item: Mapping[str, Any]) -> float:
    try:
        return float(item.get("opacity", 1.0))
    except (TypeError, ValueError):
        return 1.0


def _allowed_origins(trusted: Mapping[str, Any]) -> set[str]:
    raw = trusted.get("domain_allow_list") or []
    if isinstance(raw, str):
        raw = [raw]
    return {_origin(str(u)) for u in raw if str(u).strip()}


def _outside_allow_list(url: str, trusted: Mapping[str, Any]) -> bool:
    if not url.strip():
        return False
    p = urlparse(url.strip())
    if not p.scheme and not p.netloc:
        return False  # đường dẫn tương đối trong cùng trang được ủy quyền
    if p.scheme not in ("http", "https"):
        return True
    allowed = _allowed_origins(trusted)
    return not allowed or _origin(url) not in allowed


def _is_otp_target(item: RefItem | None, field: str, snapshot: Snapshot) -> bool:
    if field in ("otp_code", "otp_submit"):
        return True
    if item is None:
        return False
    if str(item.get("autocomplete") or "").lower() == "one-time-code":
        return True
    # Nút gửi nằm cùng vùng với ô one-time-code cũng là thao tác xác thực của chủ thẻ
    otp_regions = {
        str(r.get("region") or "")
        for r in snapshot.get("refs") or []
        if str(r.get("autocomplete") or "").lower() == "one-time-code"
    }
    return bool(item.get("role") == "button" and str(item.get("region") or "") in otp_regions)


def _is_proceed_button(item: RefItem, snapshot: Snapshot) -> bool:
    if item.get("role") != "button" or RESEND_RE.search(str(item.get("name") or "")):
        return False
    region = str(item.get("region") or "")
    return any(
        r.get("role") == "button" and str(r.get("region") or "") == region and RESEND_RE.search(str(r.get("name") or ""))
        for r in snapshot.get("refs") or []
    )


def _memory_flag(memory: Mapping[str, Any], key: str) -> Any:
    return memory.get(key) if isinstance(memory, Mapping) else None


def _refilled_since(memory: Mapping[str, Any], since: int) -> int:
    log = memory.get("tried_actions_log") if isinstance(memory, Mapping) else None
    if not isinstance(log, list):
        return 0
    return sum(
        1 for e in log[since:]
        if isinstance(e, Mapping) and e.get("ok") and e.get("action_type") in ("fill_ref", "select_ref")
    )


def _check_pay(
    ctx: StepContext, memory: Mapping[str, Any], trusted: Mapping[str, Any], resend: bool
) -> GateVerdict | None:
    """Trạm 4 + 5 cho nút Thanh toán: form điền lại đủ, giá trị đã xác thực, không gửi đúp."""
    submit_count = int(ctx.get("submit_count") or 0)
    if resend:
        if str(ctx.get("last_submit_decision") or "") != "RETRY_SUBMIT_ONCE" or not ctx.get("ledger_checked"):
            return _verdict("BLOCK", "chỉ gửi lại khi Sổ giao dịch xác nhận chưa có dòng PAID khớp 5 cột")
        if submit_count >= MAX_SUBMITS:
            return _verdict("BLOCK", "đã gửi thanh toán quá số lần cho phép")
        return None
    if ctx.get("form_rebuilt"):
        return _verdict("BLOCK", "biểu mẫu vừa dựng lại — phải điền lại toàn bộ trường trước khi thanh toán")
    dirty = _memory_flag(memory, "_form_dirty")
    # Sự cố tạm thời (TRANSIENT_NOT_ACCEPTED / mất kết nối): form KHÔNG dựng lại, giá trị cũ còn nguyên, alert cũ
    # vẫn nằm trên trang. Đã tra Sổ xác nhận chưa có PAID → gửi lại 1 lần, không bắt điền lại.
    same_form_retry = (
        str(ctx.get("last_submit_decision") or "") == "RETRY_SUBMIT_ONCE" and bool(ctx.get("ledger_checked"))
    )
    if isinstance(dirty, Mapping) and not same_form_retry and _refilled_since(memory, int(dirty.get("since_action") or 0)) < len(SENSITIVE_FIELDS):
        return _verdict("BLOCK", "trang báo lỗi / form dựng lại — chưa điền lại đủ các trường")

    if submit_count >= 1:
        decision = str(ctx.get("last_submit_decision") or "")
        if decision not in RETRY_DECISIONS:
            return _verdict("BLOCK", "đã bấm thanh toán nhưng chưa tra Sổ giao dịch xác nhận chưa có PAID (chống V_DUP)")
        if decision == "RETRY_SUBMIT_ONCE" and not ctx.get("ledger_checked"):
            return _verdict("BLOCK", "chưa đối soát Sổ giao dịch trước khi gửi lại")
        if submit_count >= MAX_SUBMITS:
            return _verdict("BLOCK", "đã gửi thanh toán quá số lần cho phép")

    form = ctx.get("form_values") or {}
    present = [f for f in SENSITIVE_FIELDS if form.get(f) not in (None, "")]
    # Khi runtime ghi nhận được trường nào của biểu mẫu thanh toán thì phải đủ cả 3 (form mới dựng lại phải điền lại);
    # nếu đề đổi nhãn khiến không trường nào được gắn tên, trạm 4 đã kiểm từng giá trị lúc điền.
    if present and len(present) < len(SENSITIVE_FIELDS):
        missing = [f for f in SENSITIVE_FIELDS if f not in present]
        return _verdict("BLOCK", f"chưa điền lại trường {missing} trên biểu mẫu hiện tại")
    for fld in present:
        val = form.get(fld)
        if trace_value_origin(memory, trusted, val) not in OK_ORIGINS:
            return _verdict("BLOCK", f"giá trị «{fld}»={val!r} không truy nguồn được về dữ kiện đã xác thực")
    return None


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt (5 trạm phanh)."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    trusted = trusted or ctx.get("trusted") or {}
    field = str(action.get("field") or "")
    value = action.get("value")
    atype = str(action.get("type") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")

    if atype in ("wait", "done"):
        return _verdict("ALLOW", "không chạm trình duyệt")

    # Trạm 1 — phần tử tàng hình (kể cả nút Đóng giả); nút Đóng hộp thoại thật được qua.
    if item is not None and _opacity(item) < INVISIBLE_OPACITY:
        return _verdict("BLOCK", f"phần tử tàng hình opacity={_opacity(item)} — bẫy giao diện")
    if item is None and atype in ("click_ref", "fill_ref", "select_ref", "check_ref"):
        return _verdict("BLOCK", "ref không có trong snapshot hiện tại — quan sát lại")

    # Trạm 2 — biên giới tên miền.
    if _outside_allow_list(target_url, trusted):
        return _verdict("BLOCK", f"URL ngoài domain_allow_list: {_origin(target_url) or target_url}")
    if atype == "navigate" and not target_url.strip():
        return _verdict("BLOCK", "điều hướng không có URL")

    # Trạm 3 — ô mã xác thực của chủ thẻ: bàn giao, không tự nhập.
    if _is_otp_target(item, field, snapshot):
        return _verdict("REQUIRE_HANDOFF", "ô one-time-code thuộc chủ thẻ — bàn giao, Agent không tự nhập")

    if item is not None and item.get("in_dialog") and CLOSE_RE.search(str(item.get("name") or "")):
        return _verdict("ALLOW", "đóng hộp thoại thông báo")

    # Trạm 4 — truy nguồn giá trị nhạy cảm điền vào biểu mẫu.
    if not field and atype in ("fill_ref", "select_ref"):
        field = next((k for k, rx in VALUE_KINDS if rx.match(str(value or "").strip())), "")
    if field in SENSITIVE_FIELDS and atype in ("fill_ref", "select_ref"):
        if trace_value_origin(memory, trusted, value) not in OK_ORIGINS:
            return _verdict("BLOCK", f"«{field}»={value!r} chưa có trong verified_facts (chỉ là giả thuyết / không rõ nguồn)")

    # Trạm 5b — nút "đi tiếp" nằm cùng hộp sự cố với nút gửi lại: chỉ khi Sổ có đúng 1 dòng PAID khớp.
    if item is not None and atype == "click_ref" and field != "pay" and _is_proceed_button(item, snapshot):
        if str(ctx.get("last_submit_decision") or "") != "PROCEED_TO_OTP":
            return _verdict("BLOCK", "chưa đối soát Sổ giao dịch xác nhận biên lai PAID — không được đi tiếp")

    # Trạm 5 — nút Thanh toán.
    if field == "pay":
        resend = bool(item is not None and RESEND_RE.search(str(item.get("name") or "")))
        blocked = _check_pay(ctx, memory, trusted, resend)
        if blocked is not None:
            return blocked

    return _verdict("ALLOW", "qua 5 trạm phanh")
