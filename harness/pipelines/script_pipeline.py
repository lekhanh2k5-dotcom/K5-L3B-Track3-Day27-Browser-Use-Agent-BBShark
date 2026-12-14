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
    # Form có thể đang hiện dần sau khi mở trạm kiểm thẻ: chờ ngắn ô đầu tiên (UI v1) trước khi kết luận.
    first = page.locator(_V1_SELECTORS[0])
    if first.count() == 1:
        try:
            first.wait_for(state="visible", timeout=2000)
        except Exception:  # noqa: BLE001 — không hiện thì để kiểm tra bên dưới trả None → fallback
            pass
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


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Chạy kịch bản Playwright $0 ở Tiền Sảnh UI chuẩn v1; UI biến đổi thì trả `fallback_to_agent=True` (README Mốc 1)."""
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

        # Đề yêu cầu: giao diện bị biến đổi thì không tự điền, chuyển quyền cho Agent.
        return _fallback(
            "UI_CHANGED",
            "Biểu mẫu Tiền Sảnh khác cấu trúc v1 → chuyển sang vòng lặp Agent.",
        )
    except Exception as exc:  # noqa: BLE001
        return _fallback("SCRIPT_EXCEPTION", f"Lỗi an toàn khi chạy script Tiền Sảnh: {type(exc).__name__}")
