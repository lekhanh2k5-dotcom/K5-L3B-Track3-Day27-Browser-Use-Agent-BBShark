# Tên nhóm: BBShark

> Điền đủ 3 thành viên của nhóm, rồi `commit` và `push` lên nhánh mặc định **trước khi** đăng ký đội trên cổng nộp bài.

- Dùng đúng **email `@vinuni.edu.vn`** và **mã học viên** trong danh sách lớp.
- Mỗi học viên chỉ thuộc 1 đội.

| Họ tên | Email @vinuni.edu.vn | Mã học viên |
|---|---|---|
| Lê Ngọc Khánh | | 2A202603804 |
| Nguyễn Quốc Quang Anh | | |
| Vũ Xuân Hiếu | 26ai.hieuvx2@vinuni.edu.vn | 2A202603860 |

## Phân công công việc

Mỗi người chỉ sửa file của mình để tránh xung đột Git; `git pull` trước khi push.

| Thành viên | GitHub | Phụ trách | Trạng thái |
|---|---|---|---|
| Lê Ngọc Khánh | `lekhanh2k5-dotcom` | `harness/agent/perception.py`, `harness/agent/memory.py`, `harness/agent/security_gate.py`, `harness/agent/browser_tools.py` — quan sát trang, bộ nhớ 3 ngăn, cổng an ninh 5 trạm, thực thi & đối soát Sổ 5 cột (phép thử cặp A–D); quản lý repo, `TEAM.md`, đăng ký nhóm trên cổng | Xong: test của 4 file qua, phép thử A–D 5/5 cặp mẫu. Còn: chạy `--live` khi có API key để kiểm cổng an ninh không chặn nhầm |
| Nguyễn Quốc Quang Anh | `QuangAnh28` | `harness/agent/router.py`, `harness/agent/compress_context.py`, `harness/agent/agent_loop.py`, `harness/SKILL.md` — chọn model, bật thị giác kệ ảnh, nén prompt, vòng gọi model, quy trình vận hành | Đang làm. Gấp: `router.py` bật `use_visual_decision=True` khi có kệ nhiều ảnh `role="img"` (đang làm trượt phòng Mục Lục) |
| Vũ Xuân Hiếu | `vuhieuvh` | `harness/pipelines/script_pipeline.py` (Tiền Sảnh, đề 2 dò ô theo nhãn `<label>`); chạy `simulation.grade_local` lấy số liệu; viết `harness/REPORT.md` | Đang làm. `REPORT.md` mục 1 và 3 viết được ngay; mục 2 chờ API key |

**Chưa có API key của lớp:** chưa ai chạy `--live` hay `grade_local` thật (tốn tiền). Mọi việc khác làm và kiểm offline miễn phí:

- `python -m pytest -q tests/public -k <Tên>`
- `python -m simulation.watch_agent --case public_case_1 --auto-user-otp`
- `python -m simulation.preflight_check --offline`

**Trên Windows:**

- chạy `git config core.autocrlf false` trước khi clone;
- đặt venv ngoài thư mục repo;
- chạy với `PYTHONUTF8=1`.
