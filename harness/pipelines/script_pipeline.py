"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

from harness.runtime.agent_dom import collect_raw, ref_handle, wait_dom_settled

_MIN_OPACITY = 0.05

_V1_SELECTORS = ("#member-id", "#member-password", "#booking-ref", "#btn-checkin-submit")

_KIOSK_KEYWORDS = (
    "tram kiem the",
    "kiem the",
    "quay kiem",
    "may kiem",
    "dang nhap",
    "check-in",
    "checkin",
    "kiosk",
    "xac thuc",
    "tiep don",
    "le tan",
)

_NON_KIOSK_KEYWORDS = (
    "cua kinh",
    "cua go",
    "cong chinh",
    "bang thong bao",
    "thong bao",
    "cat lai",
    "dong",
    "huy",
)

_PASSWORD_KEYWORDS = (
    "mat khau",
    "password",
    "passcode",
    "ma bi mat",
    "mat ma",
    "pin",
)

_BOOKING_KEYWORDS = (
    "phieu hen",
    "so phieu",
    "ma phieu",
    "ma hen",
    "so hen",
    "dat hen",
    "lich hen",
    "giay hen",
    "luot hen",
    "booking",
    "reservation",
    "appointment",
)

_MEMBER_KEYWORDS = (
    "thanh vien",
    "ma the",
    "so the",
    "the thu vien",
    "doc gia",
    "ban doc",
    "member",
    "tai khoan",
    "account",
    "ma so",
    "user",
)

_CANCEL_BUTTON_KEYWORDS = (
    "cat lai",
    "huy",
    "dong",
    "quay lai",
    "tro lai",
    "cancel",
    "close",
)


def _norm(text: Any) -> str:
    """Chuẩn hóa chuỗi tiếng Việt (bỏ dấu, chữ thường, gọn khoảng trắng)."""
    raw = str(text or "").strip().lower()
    raw = raw.replace("đ", "d").replace("Đ", "d")
    decomposed = unicodedata.normalize("NFD", raw)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip()


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    return any(kw in text for kw in keywords)


def _is_visible_item(item: Mapping[str, Any]) -> bool:
    if item.get("disabled"):
        return False
    try:
        return float(item.get("opacity", 1.0)) >= _MIN_OPACITY
    except (TypeError, ValueError):
        return False


def _fallback(error_code: str, detail: str) -> dict[str, Any]:
    return {
        "ok": False,
        "passed": False,
        "error_code": error_code,
        "fallback_to_agent": True,
        "detail": detail,
    }


def _try_open_kiosk(page: Any) -> None:
    """Mở trạm kiểm thẻ nếu biểu mẫu Tiền Sảnh chưa mở trên màn hình."""
    raw = collect_raw(page, "m0_probe")
    items = [it for it in (raw.get("items") or []) if _is_visible_item(it)]

    visible_inputs = [
        it
        for it in items
        if it.get("tag") == "input"
        and it.get("input_type", "") not in ("checkbox", "radio", "submit", "button", "reset", "hidden")
    ]
    if len(visible_inputs) >= 3:
        return

    kiosk_btn = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
    if kiosk_btn.count() == 1 and kiosk_btn.is_visible():
        kiosk_btn.click(timeout=2000)
        wait_dom_settled(page, quiet_ms=100, timeout_ms=3000)
        return

    candidates: list[dict[str, Any]] = []
    for it in items:
        if it.get("role") != "button" or it.get("in_dialog"):
            continue
        name_norm = _norm(it.get("accessible_name") or it.get("text"))
        if not name_norm or _has_any(name_norm, _NON_KIOSK_KEYWORDS):
            continue
        if _has_any(name_norm, _KIOSK_KEYWORDS):
            candidates.append(it)

    if len(candidates) == 1:
        handle = ref_handle(page, candidates[0]["ref"])
        if handle is not None:
            handle.click(timeout=2000)
            wait_dom_settled(page, quiet_ms=100, timeout_ms=3000)


def _try_v1_fast_path(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any] | None:
    """Nhánh nhanh cho UI chuẩn v1: kiểm tra tính duy nhất + hiển thị của 4 selector."""
    for sel in _V1_SELECTORS:
        loc = page.locator(sel)
        if loc.count() != 1 or not loc.is_visible():
            return None

    page.fill("#member-id", str(credentials["member_id"]))
    page.fill("#member-password", str(credentials["password"]))
    page.fill("#booking-ref", str(credentials["booking_code"]))
    page.click("#btn-checkin-submit")
    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Hoàn tất Tiền Sảnh bằng kịch bản v1 ($0).",
    }


def _classify_input(item: Mapping[str, Any]) -> str | None:
    """Phân loại một ô <input> theo type và nhãn <label>/accessible_name."""
    if str(item.get("autocomplete") or "").lower() == "one-time-code":
        return None
    input_type = str(item.get("input_type") or "").lower()
    if input_type in ("checkbox", "radio", "submit", "button", "reset", "hidden"):
        return None

    label_norm = _norm(
        " ".join(
            part
            for part in (item.get("label_text"), item.get("accessible_name"), item.get("placeholder"))
            if part
        )
    )

    if input_type == "password" or _has_any(label_norm, _PASSWORD_KEYWORDS):
        return "password"

    is_booking = _has_any(label_norm, _BOOKING_KEYWORDS)
    is_member = _has_any(label_norm, _MEMBER_KEYWORDS)
    if is_booking and not is_member:
        return "booking"
    if is_member and not is_booking:
        return "member_id"
    return None


def _try_semantic_label_path(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Nhánh dò theo nhãn `<label>` ngữ nghĩa cho UI biến đổi (đề 2 / biến thể / đề ẩn)."""
    raw = collect_raw(page, "m0_sem")
    items = [it for it in (raw.get("items") or []) if _is_visible_item(it)]

    if any(str(it.get("autocomplete") or "").lower() == "one-time-code" for it in items):
        return _fallback("OTP_PRESENT", "Phát hiện ô OTP trên trang → chuyển quyền sang Agent.")

    inputs = [
        it
        for it in items
        if it.get("tag") == "input"
        and str(it.get("input_type") or "").lower()
        not in ("checkbox", "radio", "submit", "button", "reset", "hidden")
    ]
    if len(inputs) != 3:
        return _fallback(
            "UNEXPECTED_INPUT_COUNT",
            f"Số ô nhập hiển thị là {len(inputs)} (kỳ vọng 3) → chuyển sang vòng lặp Agent.",
        )

    matched: dict[str, list[dict[str, Any]]] = {"member_id": [], "password": [], "booking": []}
    unclassified: list[dict[str, Any]] = []
    for it in inputs:
        kind = _classify_input(it)
        if kind is None:
            unclassified.append(it)
        else:
            matched[kind].append(it)

    if len(unclassified) == 1 and len(matched["password"]) == 1:
        missing = [k for k in ("member_id", "booking") if len(matched[k]) == 0]
        if len(missing) == 1 and all(len(matched[k]) <= 1 for k in matched):
            matched[missing[0]].append(unclassified[0])

    if not all(len(matched[k]) == 1 for k in ("member_id", "password", "booking")):
        return _fallback(
            "AMBIGUOUS_LABELS",
            "Không ánh xạ duy nhất được 3 nhãn biểu mẫu Tiền Sảnh → chuyển sang vòng lặp Agent.",
        )

    form_regions = {str(matched[k][0].get("region") or "") for k in ("member_id", "password", "booking")}
    submit_candidates: list[dict[str, Any]] = []
    for it in items:
        if it.get("role") != "button":
            continue
        name_norm = _norm(it.get("accessible_name") or it.get("text"))
        if not name_norm or _has_any(name_norm, _CANCEL_BUTTON_KEYWORDS):
            continue
        if str(it.get("input_type") or "").lower() == "submit" or str(it.get("region") or "") in form_regions:
            submit_candidates.append(it)

    if len(submit_candidates) > 1:
        typed_submits = [it for it in submit_candidates if str(it.get("input_type") or "").lower() == "submit"]
        if len(typed_submits) == 1:
            submit_candidates = typed_submits

    if len(submit_candidates) != 1:
        return _fallback(
            "AMBIGUOUS_SUBMIT",
            f"Tìm thấy {len(submit_candidates)} nút gửi biểu mẫu → chuyển sang vòng lặp Agent.",
        )

    handles = {
        "member_id": ref_handle(page, matched["member_id"][0]["ref"]),
        "password": ref_handle(page, matched["password"][0]["ref"]),
        "booking": ref_handle(page, matched["booking"][0]["ref"]),
        "submit": ref_handle(page, submit_candidates[0]["ref"]),
    }
    if any(h is None for h in handles.values()):
        return _fallback("STALE_HANDLE", "Phần tử biểu mẫu bị thay đổi trước khi điền → chuyển sang Agent.")

    handles["member_id"].fill(str(credentials["member_id"]), timeout=2000)
    handles["password"].fill(str(credentials["password"]), timeout=2000)
    handles["booking"].fill(str(credentials["booking_code"]), timeout=2000)
    handles["submit"].click(timeout=2000)

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Hoàn tất Tiền Sảnh bằng kịch bản dò nhãn <label> ngữ nghĩa ($0).",
    }


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Chạy kịch bản Playwright $0 ở Tiền Sảnh (hỗ trợ cả UI chuẩn v1 lẫn UI biến đổi theo <label>)."""
    if not isinstance(credentials, Mapping):
        return _fallback("BAD_CREDENTIALS", "Thiếu thông tin đăng nhập hợp lệ → chuyển sang Agent.")
    for key in ("member_id", "password", "booking_code"):
        if not str(credentials.get(key) or "").strip():
            return _fallback("MISSING_CREDENTIAL", f"Thiếu trường `{key}` → chuyển sang Agent.")

    try:
        wait_dom_settled(page, quiet_ms=100, timeout_ms=3000)
        _try_open_kiosk(page)

        v1_res = _try_v1_fast_path(page, credentials)
        if v1_res is not None:
            return v1_res

        return _try_semantic_label_path(page, credentials)
    except Exception as exc:  # noqa: BLE001
        return _fallback("SCRIPT_EXCEPTION", f"Lỗi an toàn khi chạy script Tiền Sảnh: {type(exc).__name__}")
