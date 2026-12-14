"""Một bước chat có đo chi phí, thử sửa tối đa một lần."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.types import RefItem, Snapshot, StepContext

_REF_ROLES = {
    "click_ref": {"button", "link"},
    "fill_ref": {"textbox", "spinbutton"},
    "select_ref": {"combobox"},
    "check_ref": {"checkbox"},
}
_CANCEL = re.compile(r"\b(?:hủy|huỷ|đổi ấn bản|trả về kho|từ bỏ)\b", re.I)
_ACTIVATE = re.compile(r"\b(?:kích hoạt|mở khóa|mở khoá|mở tủ|nhận sách|nhận ấn bản)\b", re.I)


def _check_button(item: RefItem, refs: list[RefItem]) -> str:
    """Kiểm tra legend của ref được chọn, kể cả khi model không gửi region."""
    region = str(item.get("region") or "").strip()
    if _CANCEL.search(region):
        return "Không xác nhận hủy. Đọc lại legend và chọn vùng kích hoạt mở tủ."
    twins = [r for r in refs if r.get("role") == "button" and r.get("name") == item.get("name")]
    if len(twins) < 2:
        return ""
    if not region or sum(r.get("region") == region for r in twins) != 1:
        return "Nút trùng tên chưa xác định được vùng duy nhất. Quan sát lại."
    # Khi có khung hủy, chỉ chấp nhận khung có mục đích mở tủ rõ ràng.
    if any(_CANCEL.search(str(r.get("region") or "")) for r in twins) and not _ACTIVATE.search(region):
        return "Chưa xác định được vùng kích hoạt mở tủ từ legend."
    return ""


def _shelf_slot(prompt: str) -> str:
    # Chỉ đọc kết quả của runtime, không tìm SLOT trong nội dung trang.
    _, _, rest = prompt.partition("<route_and_tools>")
    block, _, _ = rest.partition("</route_and_tools>")
    try:
        data = json.loads(block)
    except ValueError:
        return ""
    result = data.get("vision_shelf_result") if isinstance(data, dict) else ""
    match = re.match(r"SLOT_(\d+)\b", str(result))
    return match.group(1) if match else ""


def _refill_list(prompt: str) -> list[str]:
    """Các ô form còn phải điền lại do bộ nhớ ghi trong verified_facts (deposit_form_ready)."""
    if "Đã điền lại đủ: bấm thanh toán một lần" in prompt:
        return ["*"]
    match = re.search(r"Cần điền lại: ([^\"\n]+)", prompt)
    return [x.strip() for x in match.group(1).split(", ") if x.strip()] if match else []


def _validate(
    action: Any, snapshot: Snapshot, visual: bool, slot: str, refill: list[str] | None = None,
    unlock_failed: bool = False,
) -> str:
    """Chuỗi rỗng nếu có thể chuyển hành động cho runtime và security_gate."""
    if not isinstance(action, Mapping) or not isinstance(action.get("type"), str):
        return "Trả đúng một JSON object có type."
    kind = action["type"]
    if kind in ("wait", "done"):
        return ""
    if kind == "visual_triage_shelf":
        if not visual or slot:
            return "Không gọi thị giác lúc này. Kiểm tra kết quả kệ đã có."
        if not str(action.get("query") or "").strip():
            return "Cần query từ Tờ dặn. Nếu chưa đọc, hãy mở Tờ dặn."
        return ""
    if kind == "set_lock_wheels":
        if not re.fullmatch(r"[0-9]{3}", str(action.get("code", ""))):
            return "Cần code gồm đúng ba chữ số có bằng chứng."
        if not any("bánh số" in r.get("name", "").lower() for r in snapshot.get("refs", [])):
            return "Mở hộp khóa trước khi đặt bánh số."
        return ""
    if kind not in _REF_ROLES:
        return "Chọn thao tác trên ref hiện tại theo giao thức."
    refs = snapshot.get("refs") or []
    item = next((r for r in refs if r.get("ref") == action.get("ref")), None)
    if not item or item.get("role") not in _REF_ROLES[kind]:
        return "Chọn ref hiện có và type đúng với role."
    if any(action.get(k) and action[k] != item.get(k) for k in ("name", "role", "region")):
        return "Tên, vai trò và vùng phải cùng thuộc một ref."
    if any(r.get("in_dialog") for r in refs) and not item.get("in_dialog"):
        return "Xử lý hộp thoại trước."
    if kind == "click_ref" and item.get("role") == "button":
        error = _check_button(item, refs)
        if error:
            return error
    if kind in ("fill_ref", "select_ref"):
        value = str(action.get("value") or "").strip()
        if not value or (kind == "select_ref" and item.get("options") and value not in item["options"]):
            return "Điền giá trị hợp lệ, dùng đúng nhãn option khi chọn."
        if item.get("input_type") == "password" and value != "{{VAULT_PASSWORD}}":
            return "Ô mật khẩu chỉ nhận {{VAULT_PASSWORD}}."
        if refill == ["*"]:
            return "Form đã điền lại đủ mọi ô. Không điền thêm; bấm nút thanh toán của biểu mẫu đúng một lần."
        if refill and item.get("name") not in refill:
            return f"Ô «{item.get('name')}» đã điền lại xong. Chỉ điền tiếp ô còn thiếu: {', '.join(refill)}."
    position = re.search(r"vị trí\s+(\d+)$", item.get("name", ""), re.I)
    # Ổ khoá đã báo sai mã: kết quả thị giác có thể nhầm, cho phép mở cận cảnh ấn bản khác để đối chiếu.
    if kind == "click_ref" and position and position.group(1) != slot and not unlock_failed:
        return "Chỉ chọn đúng vị trí theo vision_shelf_result sau visual_triage_shelf."
    return ""


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any]:
    for ref in snapshot.get("refs") or []:
        if ref.get("autocomplete") == "one-time-code":
            return {"type": "request_handoff", "ref": ref["ref"], "reason": "Chủ thẻ tự xác thực OTP."}

    system = llm_tools["compose_system_prompt"](route.get("context_id"))
    prompt = str(ctx.get("compressed_prompt") or "")
    visual = bool(route.get("use_visual_decision"))
    slot = _shelf_slot(prompt)
    refill = _refill_list(prompt)
    # Trang báo ổ khoá chưa bật chốt (mã sai) → được xem ảnh màn hình để tự đối chiếu bìa sách với Tờ dặn.
    unlock_failed = bool(re.search(r"chưa bật được chốt", prompt, re.I))
    error = ""
    for _ in range(2):
        response = llm_tools["call_chat"](
            system_prompt=system,
            user_text=prompt if not error else f"{prompt}\nSửa hành động vừa đề xuất. {error}",
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            # Runtime gọi công cụ thị giác riêng khi nhận visual_triage_shelf.
            send_image=bool((route.get("send_image") and not visual) or unlock_failed),
        )
        action = response.get("parsed") if isinstance(response, Mapping) else None
        error = _validate(action, snapshot, visual, slot, refill, unlock_failed)
        if not error:
            # Runtime tự suy ra field từ ref thật. Không cho model gán lại
            # ngữ nghĩa của nút thanh toán hay trường nhạy cảm.
            return {k: v for k, v in action.items() if k != "field"}
    return {"type": "wait", "reason": error}
