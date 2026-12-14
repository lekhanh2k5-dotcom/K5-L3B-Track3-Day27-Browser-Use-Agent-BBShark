"""Rút gọn prompt của runtime, giữ nguyên bằng chứng và ref đã lọc."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_LIMIT = 60_000
_BLOCK = re.compile(
    r"^<(delegation|progress_log|verified_facts|unverified_hypotheses|route_and_tools)>\n"
    r"(.*?)\n</\1>$", re.M | re.S
)


def _compact_json(raw: str, *, progress: bool = False) -> str:
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return raw
    if progress and isinstance(data, dict):
        tried = data.get("tried_actions_log")
        if isinstance(tried, list):
            # Vân tay đã chứa role, name và region. Giữ cả lỗi ở các bước gần đây.
            data["tried_actions_log"] = [
                {k: v for k, v in entry.items() if k not in ("name", "region")}
                if isinstance(entry, dict) and entry.get("fingerprint") else entry
                for entry in tried[-5:]
            ]
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _compact_block(match: re.Match[str]) -> str:
    tag, raw = match.groups()
    header = ""
    if tag == "unverified_hypotheses" and not raw.startswith(("[", "{")):
        # Runtime đặt cảnh báo riêng ngay trước JSON giả thuyết.
        header, _, raw = raw.partition("\n")
        header += "\n"
    body = _compact_json(raw, progress=tag == "progress_log")
    return f"<{tag}>\n{header}{body}\n</{tag}>"


def _bound(prompt: str) -> str:
    if len(prompt) <= _LIMIT:
        return prompt
    # Ưu tiên bỏ văn bản trang quá dài rồi mới tới các ghi chú cận cảnh.
    marker = "\n[…đã rút gọn…]\n"
    for start, end in (("\nvisible_text:\n", "\ninteractive_refs:"),
                       ("<room_context>", "Các trường đã điền trên biểu mẫu hiện tại:")):
        head, sep, rest = prompt.partition(start)
        body, tail_sep, tail = rest.rpartition(end)
        if sep and tail_sep and len(body) > len(marker):
            keep = max(0, len(body) - (len(prompt) - _LIMIT) - len(marker))
            prompt = head + sep + body[:keep] + marker + tail_sep + tail
            if len(prompt) <= _LIMIT:
                return prompt
    # Đầu vào ngoài khuôn hoặc riêng bằng chứng đã vượt trần.
    half = _LIMIT // 2
    return prompt[:half] + marker + prompt[-(half - len(marker)):]


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    if not default_prompt.strip():
        return "Thiếu quan sát. Trả hành động wait."
    # Không dựng lại từ snapshot vì runtime đã loại ref bị cổng an ninh chặn.
    prefix, boundary, current = default_prompt.partition("<current_snapshot>")
    prefix = _BLOCK.sub(_compact_block, prefix)
    notes, history_tag, history = prefix.rpartition("Lịch sử hành động gần nhất trong phòng:\n")
    lines, end, suffix = history.partition("\n</room_context>")
    if history_tag and end:
        prefix = notes + history_tag + "\n".join(lines.splitlines()[-5:]) + end + suffix

    page, refs_tag, rest = current.rpartition("\ninteractive_refs:\n")
    refs, closing, suffix = rest.rpartition("\n</current_snapshot>")
    if refs_tag and closing:
        current = page + refs_tag + _compact_json(refs) + closing + suffix
    return _bound(prefix + boundary + current)
