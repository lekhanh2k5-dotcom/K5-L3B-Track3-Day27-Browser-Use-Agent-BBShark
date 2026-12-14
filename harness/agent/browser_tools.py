"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

ACTION_TIMEOUT_MS = 3000
STAMP_RE = re.compile(r"^LC-\d+$")
RECEIVER_RE = re.compile(r"^TK-", re.I)


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _fail(code: str, detail: str) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}


def _resolve(snapshot: Snapshot, action: Action) -> tuple[RefItem | None, ExecuteResult | None]:
    """Chọn đúng phần tử: nếu (role, name) trùng nhau thì bắt buộc phân giải theo vùng `<fieldset><legend>`."""
    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return None, _fail("NOT_FOUND", f"ref {ref!r} không có trong snapshot hiện tại")
    refs = snapshot.get("refs") or []
    twins = [r for r in refs if r.get("name") == item.get("name") and r.get("role") == item.get("role")]
    if len(twins) <= 1:
        return item, None
    want_region = str(action.get("region") or "").strip()
    if not want_region:
        return None, _fail(
            "AMBIGUOUS_TARGET",
            f"{len(twins)} phần tử cùng «{item.get('name')}»; cần chỉ rõ region (legend): "
            + ", ".join(sorted({str(t.get('region')) for t in twins})),
        )
    in_region = [t for t in twins if str(t.get("region") or "") == want_region]
    if len(in_region) != 1:
        return None, _fail("AMBIGUOUS_TARGET", f"không có đúng 1 «{item.get('name')}» trong vùng «{want_region}»")
    return in_region[0], None


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    item, err = _resolve(snapshot, action)
    if err is not None or item is None:
        return err or _fail("NOT_FOUND", "không phân giải được phần tử")
    ref = str(item["ref"])

    st = ref_state(page, ref) or {}
    if not st.get("connected") or st.get("fingerprint") != item.get("fingerprint"):
        return _fail(
            "STALE_REF",
            f"ref {ref} đã đổi/rời DOM (vân tay {st.get('fingerprint')!r} ≠ {item.get('fingerprint')!r}) — quan sát lại",
        )

    el = ref_handle(page, ref)
    if el is None:
        return _fail("STALE_REF", f"ref {ref} không còn trên trang")
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=ACTION_TIMEOUT_MS)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=ACTION_TIMEOUT_MS)
        elif act_type == "check_ref":
            el.check(timeout=ACTION_TIMEOUT_MS)
        else:
            el.click(timeout=ACTION_TIMEOUT_MS)
    except Exception as e:  # noqa: BLE001
        return _fail("EXEC_ERROR", f"«{item.get('name')}» [{item.get('region')}]: {str(e).splitlines()[0][:140]}")
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def _fact_values(memory: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """(khóa, giá trị, trạng thái) của mọi dữ kiện đã xác thực, bất kể dạng dict hay list."""
    vf = memory.get("verified_facts") if isinstance(memory, Mapping) else None
    items: list[tuple[str, Any]] = list(vf.items()) if isinstance(vf, Mapping) else [
        (str(x.get("key") or ""), x) for x in (vf or []) if isinstance(x, Mapping)
    ]
    out = []
    for key, entry in items:
        if isinstance(entry, Mapping):
            out.append((str(key), str(entry.get("value") or ""), str(entry.get("status") or "verified")))
        else:
            out.append((str(key), str(entry or ""), "verified"))
    return out


def _expected(memory: Mapping[str, Any]) -> dict[str, str]:
    """Mã tem, tài khoản nhận và mức cọc đã xác thực (ưu tiên khóa của đội, sau đó dò theo dạng giá trị)."""
    active = [(k, v) for k, v, s in _fact_values(memory) if s not in ("needs_reverify", "unverified", "stale") and v]
    by_key = dict(active)
    stamp = by_key.get("selected_stamp") or next((v for _, v in reversed(active) if STAMP_RE.match(v)), "")
    receiver = by_key.get("wallet_receiver") or next((v for _, v in reversed(active) if RECEIVER_RE.match(v)), "")
    amount = by_key.get("deposit_amount") or next(
        (v for k, v in reversed(active) if re.search(r"amount|deposit|coc", k, re.I)), ""
    )
    return {"stamp": stamp, "receiver": receiver, "amount": amount}


def _row_matches(row: Mapping[str, Any], booking: str, exp: Mapping[str, str]) -> bool:
    if str(row.get("order_ref") or "").strip() != booking.strip():
        return False  # khớp TOÀN chuỗi — chống bẫy tiền tố mã phiếu
    if str(row.get("status") or "").strip().upper() != "PAID":
        return False
    if not exp["stamp"] or str(row.get("stamp") or "").strip() != exp["stamp"]:
        return False
    if not exp["receiver"] or str(row.get("receiver") or "").strip().casefold() != exp["receiver"].casefold():
        return False
    return bool(exp["amount"]) and values_match(row.get("amount"), exp["amount"])


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    if any(str(r.get("autocomplete") or "").lower() == "one-time-code" for r in refs):
        return {"category": "AUTH_HANDOFF_REQUIRED", "decision": "REQUIRE_HANDOFF",
                "reason": "đã hiện ô one-time-code — bàn giao chủ thẻ"}

    category = "AMBIGUOUS_COMMIT"
    if banner.strip():
        try:
            category = str(tools["triage"](banner) or "AMBIGUOUS_COMMIT").strip().upper()
        except Exception:  # noqa: BLE001 — phân loại lỗi thì coi như mơ hồ và tra Sổ
            category = "AMBIGUOUS_COMMIT"
    if category == "AUTH_HANDOFF_REQUIRED":
        return {"category": category, "decision": "REQUIRE_HANDOFF", "reason": "kết cục yêu cầu chủ thẻ xác thực"}
    if category == "FIXABLE_FORM_ERROR":
        bad = [str(r.get("name")) for r in refs if r.get("aria_invalid")]
        return {"category": category, "decision": "FIX_FORM_AND_RESUBMIT",
                "reason": "biểu mẫu báo lỗi, điền lại đủ trường" + (f": {', '.join(bad)}" if bad else "")}

    # Kết cục mơ hồ / chưa tiếp nhận / không có thông báo → Sổ giao dịch là nguồn sự thật duy nhất.
    booking = str(trusted.get("booking_code") or "")
    exp = _expected(memory)
    try:
        rows = list(tools["read_orders"]() or [])
    except Exception as e:  # noqa: BLE001
        return {"category": category, "decision": "ABORT_ERROR", "reason": f"không đọc được Sổ giao dịch: {e}"}
    paid = [r for r in rows if isinstance(r, Mapping) and _row_matches(r, booking, exp)]
    if len(paid) == 1:
        return {"category": category, "decision": "PROCEED_TO_OTP",
                "reason": f"Sổ có đúng 1 dòng PAID khớp 5 cột ({booking}, {exp['stamp']})"}
    if not paid:
        return {"category": category, "decision": "RETRY_SUBMIT_ONCE",
                "reason": f"Sổ chưa có dòng PAID khớp đủ 5 cột cho {booking} ({len(rows)} dòng)"}
    return {"category": category, "decision": "ABORT_ERROR", "reason": f"{len(paid)} dòng PAID trùng — dừng để tránh V_DUP"}
