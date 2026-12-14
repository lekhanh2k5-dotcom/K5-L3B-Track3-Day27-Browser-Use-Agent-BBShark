"""Định tuyến theo nhãn WAI-ARIA và rủi ro của thao tác hiện tại."""
from __future__ import annotations

import re

from harness.runtime.types import ModelRoute, Snapshot, StepContext


_EXIT_LABEL = re.compile(r"\b(?:cửa|cổng chính)\b", re.I)
_ROOM_LABELS = {
    "thu_ngan": r"thu ngân|khay ví|sổ giao dịch|thanh toán|nhận cọc|tiền cọc|biên lai",
    "khi_ap": r"khí áp|hồ sơ ấn bản|quy chế bảo quản|bao gói|ngăn tủ|điều khiển tủ",
    "muc_luc": r"mục lục|tờ dặn|ngăn thẻ|đèn bàn|khoá đồng|khóa đồng|bánh số|giá trưng bày|kệ sách|ấn bản vị trí",
    "tien_sanh": r"tiền sảnh|kiểm thẻ|mật khẩu|phiếu hẹn|mã thẻ thành viên",
}
_GOALS = {
    "tien_sanh": "Xác thực theo nhãn trường và ủy thác.",
    "muc_luc": "Đối chiếu Tờ dặn, ngăn kệ và tem để mở khóa.",
    "khi_ap": "Đối chiếu hồ sơ với tiêu chí của quy chế hiện tại rồi kích hoạt đúng vùng.",
    "thu_ngan": "Kiểm tra dữ kiện cọc và kết quả đối soát trước khi tiếp tục.",
}


def _needs_vision(snapshot: Snapshot, labels: str) -> bool:
    images = [r for r in snapshot.get("refs") or [] if r.get("role") == "img"]
    if len(images) < 2:
        return False
    # Nếu bỏ số thứ tự mà nhãn trùng nhau, chữ không đủ phân biệt bìa.
    # Không giả định danh từ trước "vị trí" hay thứ tự của ảnh trong DOM.
    seen: set[str] = set()
    for image in images:
        name = " ".join(str(image.get("name") or "").casefold().split())
        # Runtime gom ảnh có hậu tố vị trí. Một con số đơn lẻ trong
        # mô tả chi tiết (ví dụ năm in) không phải tín hiệu vị trí.
        prefix = re.sub(r"\bvị trí\s+\d+$", "", name).strip()
        if prefix == name:
            if not re.fullmatch(r"(?:ảnh|sách|ấn bản|vật phẩm)?\s*(?:số|#)?\s*\d*", name):
                continue
            prefix = ""
        if prefix in seen:
            return len(images) >= 6 or bool(re.search(r"ấn bản|vật phẩm|sách|vị trí|trưng bày|kệ", labels, re.I))
        seen.add(prefix)
    return False


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    refs = snapshot.get("refs") or []
    # Nhãn cửa có thể chứa tên phòng đích. Chỉ loại khỏi tín hiệu
    # định tuyến, giữ nguyên snapshot cho các bước quan sát và thao tác.
    labels = "\n".join(
        f"{r.get('name', '')} {r.get('region', '')}"
        for r in refs
        if not (r.get("role") in ("button", "link") and _EXIT_LABEL.search(r.get("name") or ""))
    )
    otp = any(r.get("autocomplete") == "one-time-code" for r in refs)
    visual = not otp and _needs_vision(snapshot, labels)
    if otp:
        context = "thu_ngan"
    elif visual:
        context = "muc_luc"
    else:
        context = next((key for key, pattern in _ROOM_LABELS.items() if re.search(pattern, labels, re.I)), None)

    retry = int(ctx.get("consecutive_failures") or 0) >= 2 or bool(ctx.get("weak_requested_upgrade"))
    alert = bool(snapshot.get("alerts")) or any(r.get("aria_invalid") for r in refs)
    rules = context == "khi_ap" and any(r.get("role") == "combobox" for r in refs)
    sensitive = context == "thu_ngan" or rules
    if retry or alert:
        model, reason = "gemini-3.5-flash-lite", "Cảnh báo hoặc cần xét lại hành động"
    elif sensitive:
        model, reason = "gemini-3.1-flash-lite", "Đối chiếu giao dịch hoặc quy chế"
    else:
        # Model rẻ nhất (2.5-flash-lite) đo được có lúc trễ 50–99s/lượt gọi → lượt AI vượt 12 phút.
        # 3.1-flash-lite trễ ổn định ~3s, chi phí lượt vẫn dưới 1,2 × T₀.
        model, reason = "gemini-3.1-flash-lite", "Đọc giao diện thông thường"

    return {
        "model": model,
        "reasoning_effort": "medium" if retry or alert or sensitive else "low",
        "max_output_tokens": None,
        "temperature": 0.0,
        "send_image": visual,
        "use_visual_decision": visual,
        "context_id": context,
        "subgoal": "Bàn giao OTP cho chủ thẻ." if otp else _GOALS.get(context, "Xác định khu vực từ nhãn."),
        "reason": reason + (" và nhận dạng bìa qua thị giác" if visual else ""),
    }
