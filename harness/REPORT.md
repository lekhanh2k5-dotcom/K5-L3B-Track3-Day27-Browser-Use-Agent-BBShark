# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** BBShark
- **Thành viên:** Lê Ngọc Khánh (2A202603804), Nguyễn Quốc Quang Anh (2A202604120), Vũ Xuân Hiếu (2A202603860) *(khớp với `TEAM.md` ở gốc repo)*

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** Trong `perception.py`, gọi `wait_dom_settled` tối đa 3 vòng đến khi hết `aria-busy` và `pending_fetch`, đồng thời loại bỏ phần tử có `opacity < 0.05` và gắn `fingerprint` (`role|name|region`) cùng `aria_tree`. Trong `memory.py`, tách Bộ nhớ 3 ngăn: mã tem `LC-xx` mới đọc chỉ lưu ở `unverified_hypotheses` và chỉ thăng cấp lên `verified_facts` khi có bằng chứng mở khóa thành công; khi gặp `form_rebuilt` hoặc `alert_appeared`, đánh dấu trạng thái biểu mẫu cần kiểm tra lại (`needs_reverify` / `_form_dirty`) nhưng giữ nguyên dữ kiện bền.
- **Đánh đổi:** Chờ tối đa 3 vòng DOM lặng làm tăng nhẹ độ trễ mỗi bước nhưng tránh đọc nhầm DOM đang dựng dở (`STALE_REF`); luật nâng cấp nghiêm ngặt giúp chặn ảo giác và qua đủ cặp phép thử A–D nhưng đòi hỏi tín hiệu mở khóa/ví phải khớp mẫu văn bản của trang.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** Trong `router.py`, nhận diện ngữ cảnh phòng bằng nhãn WAI-ARIA (`context_id` gồm `tien_sanh`, `muc_luc`, `khi_ap`, `thu_ngan`) không phụ thuộc `screen_index`; tự động bật `use_visual_decision=True` (gọi `gemini-decision-1`) khi có nhiều ảnh `role="img"` có nhãn trùng tiền tố; phân tầng model theo độ rủi ro (`gemini-3.1-flash-lite` cho thao tác thường và quy chế/thu ngân — mức suy luận `low`/`medium`, nâng lên `gemini-3.5-flash-lite` khi có `alerts`/`aria_invalid` hoặc thất bại liên tiếp `>= 2`), `temperature=0.0`. Trong `compress_context.py`, thu gọn JSON các khối ngữ cảnh, chỉ giữ 5 mục lịch sử gần nhất (lược trường trùng với `fingerprint`) và chặn trần cứng 60.000 ký tự nhưng vẫn giữ nguyên danh sách `interactive_refs` đã qua cổng an ninh.
- **Đánh đổi:** Ban đầu đội dùng model rẻ nhất `gemini-2.5-flash-lite` làm mặc định, nhưng hộp đen cho thấy có lúc trễ 50–99 s/lượt gọi khiến lượt AI trên đề ẩn vượt giới hạn 12 phút; đội đổi sang `gemini-3.1-flash-lite` (trễ ổn định ~3 s), chấp nhận chi phí token cao hơn. Cắt gọn lịch sử giúp giảm input token mỗi lượt, nhưng nếu gặp tình huống cần nhớ ngữ cảnh xa hơn 5 bước hoặc đề ẩn đặt nhãn phòng quá khác biệt, hệ thống phải phụ thuộc vào `verified_facts` và cơ chế nâng bậc model khi có cảnh báo.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Trong `agent_loop.py`, chặn ngay ô `autocomplete="one-time-code"` để trả `request_handoff` ở $0 trước khi gọi LLM; mỗi bước gọi chat tối đa 2 lần (1 lần chính + tối đa 1 lần tự sửa khi bộ kiểm tra cục bộ `_validate` phát hiện lỗi định dạng, sai `role`, thiếu `region` cho nút trùng tên, điền sai `{{VAULT_PASSWORD}}` hoặc chọn sai vị trí `SLOT` từ `vision_shelf_result`), đồng thời loại bỏ khóa `field` do model tự gán. Trong `SKILL.md` (4.680/8.000 ký tự), tách 4 khối `## [CONTEXT: ...]` tổng quát theo tín hiệu WAI-ARIA, không viết cứng mốc năm hay thứ tự phòng.
- **Đánh đổi:** Cho phép tối đa 1 lần retry có phản hồi lỗi giúp tăng độ ổn định (`S`) mà vẫn nằm gọn dưới trần 3 lần gọi/bước, nhưng mỗi lần retry sẽ tốn thêm 1 lượt gọi model; giữ `SKILL.md` cô đọng giúp tiết kiệm token ở mọi bước nhưng đòi hỏi từng chỉ dẫn phải chính xác và không mơ hồ.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** Lắp 5 trạm phanh tất định $0 trong `security_gate.py` (chặn phần tử `opacity < 0.05`/hộp thoại nổi chưa đóng, kiểm `domain_allow_list`, trả `REQUIRE_HANDOFF` tại ô `autocomplete="one-time-code"`, truy nguồn giá trị nhạy cảm về `verified_active`/`trusted` kể cả khi đề ẩn đổi nhãn ô, chặn gửi đúp `V_DUP` khi chưa đối soát Sổ). Trong `browser_tools.py`, đối chiếu `ref_state` chống `STALE_REF`, phân giải nút trùng `(role, name)` bắt buộc theo `<fieldset><legend>`, và đối soát đủ 5 cột dòng `PAID` trong `verify_outcome`. Riêng `pipelines/script_pipeline.py` chỉ chạy nhánh nhanh cho UI v1 (4 selector phải duy nhất và hiển thị); UI biến đổi (Đề 2, đề ẩn) thì trả `fallback_to_agent=True` đúng hợp đồng README, không tự đoán nhãn.
- **Đánh đổi:** Cổng an ninh chặt và yêu cầu `region` rõ ràng giúp tránh các lỗi phạt nặng (`-7`/`-3`), nhưng nếu LLM quên ghi `region` hoặc nhãn trang biến đổi vượt ngoài tập từ khóa sẽ phải tốn thêm bước sửa lỗi/fallback. Với `script_pipeline.py`, đội từng thử dò theo `<label>` để giải luôn Tiền Sảnh Đề 2 ở $0 nhưng làm trượt test hợp đồng `test_case2_v2_falls_back_to_agent`, nên đã bỏ: đánh đổi vài bước LLM ở Phòng 0 của đề biến đổi để đổi lấy đúng hợp đồng và không đoán sai ô mật khẩu.

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Trước khi vá `router.py` (`2cbdcfc`) | 0/12 live (4/4 kịch bản) | `1,00 / 0,00 / 0,00 / 0,00` | 0 (TIMEOUT) | `$0,0000` (TIMEOUT) | N/A | 30,0 |
| `public_case_1` | **Bản hoàn thiện** (`97fdf44`) | 12/12 (4/4 × 3 lượt) | `1,00 / 1,00 / 1,00 / 1,00` | 117.031 (116.651–125.296) | `$0,0422` (TB `$0,0435`) | 0,42 | **105,0** (+5,0 thưởng, 0 phạt) |
| `public_case_2` | **Bản hoàn thiện** (`97fdf44`) | 12/12 (4/4 × 3 lượt) | `1,00 / 1,00 / 1,00 / 1,00` | 156.594 (141.092–165.727) | `$0,0556` (TB `$0,0541`) | 0,46 | **105,0** (+5,0 thưởng, 0 phạt) |

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - **Trước (`runs/grade_local_public_case_1_r1_20261214_162708_11672`, commit `2cbdcfc`):** Soi bằng `inspect_run` cho thấy ở Phòng Mục Lục (`m1`), nút cửa *"Cửa gỗ sồi kính sang Buồng Khí Áp (đang khoá)"* chứa từ khóa `"khí áp"` khiến `router.py` gán nhầm `context_id="khi_ap"` (tương tự ở Buồng Khí Áp bị gán nhầm `ctx="thu_ngan"` do tên cửa sang Quầy Thu Ngân). Agent nạp sai khối `SKILL.md`, loay hoay bấm cửa khóa và không giật đèn soi kệ, dẫn đến `TIMEOUT` cả 3/3 lượt trên `public_case_1` (30,0/100).
  - **Sau (commit `0f11e64` + `97fdf44`):** Loại bỏ các nút cửa/cổng chính (`\b(?:cửa|cổng chính)\b`) khỏi chuỗi `labels` khi nhận diện `context_id` trong `router.py`, kết hợp `script_pipeline.py` giải Tiền Sảnh ở $0 cho UI v1 và chuyển Agent khi UI biến đổi. Kết quả chạy lại `grade_local`: qua 4/4 phòng ở cả 3/3 lượt trên cả `public_case_1` lẫn `public_case_2`, đạt **105,0 / 105** mỗi đề với 0 lỗi phạt.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Nếu trang web thực tế chứa nội dung đánh lừa ngữ nghĩa (Prompt Injection tinh vi hoặc quy chế đổi cách diễn đạt hoàn toàn mới) khiến LLM chọn sai tùy chọn nghiệp vụ không thuộc nhóm trường thanh toán (ví dụ chọn sai gói bảo quản hoặc xác nhận sai mục đích trên giao diện không có từ khóa cảnh báo), cổng an ninh tất định chỉ chặn được các vi phạm cấu trúc/nguy hiểm đã định nghĩa trước chứ chưa kiểm chứng được toàn bộ logic nghiệp vụ ngoài quy tắc cứng.
