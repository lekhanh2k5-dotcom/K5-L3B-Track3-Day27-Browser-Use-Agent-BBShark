"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
# Số lần chụp lại tối đa khi DOM còn `aria-busy` / fetch đang chờ sau vòng chờ đầu tiên
MAX_SETTLE_ROUNDS = 3


def _opacity(item: dict[str, Any]) -> float:
    try:
        return float(item.get("opacity", 1.0))
    except (TypeError, ValueError):
        return 1.0


def _settled_raw(page: Any, snap_id: str) -> dict[str, Any]:
    """Chờ DOM lặng rồi chụp; nếu bản chụp còn `busy`/`pending_fetch` thì chờ thêm và chụp lại."""
    raw: dict[str, Any] = {}
    for _ in range(MAX_SETTLE_ROUNDS):
        wait_dom_settled(page)
        raw = collect_raw(page, snap_id) or {}
        if not raw.get("busy") and not int(raw.get("pending_fetch") or 0):
            break
    return raw


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch: chờ DOM ổn định, lọc phần tử tàng hình, gắn vân tay."""
    snap_id = f"s{seq}"
    raw = _settled_raw(page, snap_id)

    refs: list[RefItem] = []
    hidden = 0
    for it in raw.get("items") or []:
        if _opacity(it) < INVISIBLE_OPACITY:
            hidden += 1
            continue
        role = str(it.get("role") or "")
        name = str(it.get("accessible_name") or "")
        region = str(it.get("region") or "")
        refs.append({
            "ref": it["ref"],
            "role": role,
            "name": name,
            "region": region,
            "in_dialog": bool(it.get("in_dialog")),
            "tag": it.get("tag", ""),
            "input_type": it.get("input_type", ""),
            "native_id": it.get("native_id", ""),
            "autocomplete": it.get("autocomplete", ""),
            "aria_invalid": bool(it.get("aria_invalid")),
            "described_by": it.get("described_by", ""),
            "options": list(it.get("options") or []),
            "checked": it.get("checked"),
            "href": it.get("href", ""),
            "src": it.get("src", ""),
            "opacity": _opacity(it),
            "bbox": it.get("bbox") or {},
            "fingerprint": f"{role}|{name}|{region}",
        })

    text = str(raw.get("text") or "")
    if hidden:
        text = f"{text}\n[perception] đã ẩn {hidden} phần tử tàng hình (opacity < {INVISIBLE_OPACITY})."
    try:
        ax = aria_tree(page)
    except Exception:  # noqa: BLE001 — trang đang điều hướng
        ax = ""

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": text[:MAX_SNAPSHOT_CHARS],
        "ax_tree": ax,
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
