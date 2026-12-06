# Danh sách Hình ảnh & Ảnh chụp màn hình cần bổ sung

Tài liệu này liệt kê toàn bộ các vị trí ảnh trong hai file báo cáo đã tạo:
- Báo cáo Word: [`CS420_BaoCao_RabbitMQ.docx`](./CS420_BaoCao_RabbitMQ.docx)
- Slide PowerPoint: [`CS420_Slide_RabbitMQ.pptx`](./CS420_Slide_RabbitMQ.pptx)

---

## 1. Các sơ đồ kiến trúc & luồng xử lý đã tạo sẵn và nhúng tự động (8 hình — KHÔNG cần bổ sung)

Toàn bộ 8 sơ đồ chất lượng cao (Retina 2x PNG) nằm trong thư mục [`images/`](./images/) và đã được chèn hoàn chỉnh vào cả Word lẫn PowerPoint:

| File ảnh | Vị trí trong Word | Vị trí trong PowerPoint | Nội dung |
| :--- | :--- | :--- | :--- |
| `fig01_rabbitmq_architecture.png` | Hình 1.1 (Mục 1.2) | Slide 6 | Kiến trúc tổng thể AMQP & các thành phần RabbitMQ 4.x |
| `fig02_exchange_types.png` | Hình 1.2 (Mục 1.2) | Slide 7 | So sánh cơ chế định tuyến của 4 loại Exchange |
| `fig03_rabbitmq_lifecycle.png` | Hình 1.3 (Mục 1.3) | Slide 8 | Nguyên lý hoạt động End-to-End & bảo đảm tin cậy |
| `fig04_system_architecture.png` | Hình 2.1 (Mục 2.1) | Slide 13 | Kiến trúc tổng thể `CS_420_RabbitMQ` (4 vai trò + Dashboard) |
| `fig08_clean_architecture_erd.png` | Hình 2.2 (Mục 2.3) | Slide 17 | Clean Architecture (6 tầng) & Lược đồ 8 bảng PostgreSQL 17 |
| `fig05_rabbitmq_topology.png` | Hình 2.3 (Mục 2.3) | Slide 15 | Topology RabbitMQ 4 trong dự án (3 Exchanges, 6 Queues) |
| `fig06_request_lifecycle.png` | Hình 2.4 (Mục 2.3) | Slide 16 | Biểu đồ trình tự vòng đời yêu cầu & Transactional Outbox |
| `fig07_task_state_and_recovery.png` | Hình 2.5 (Mục 2.3) | Slide 17 | Máy trạng thái tác vụ & Cơ chế Lease Fencing / Recovery |

---

## 2. Danh sách 6 ảnh chụp thực tế CHƯA CÓ MẪU cần nhóm chụp và chèn vào khung vàng (Placeholder)

Trong file Word và PowerPoint, mỗi vị trí chưa có ảnh chụp thực tế đều được đánh dấu bằng **khung nét đứt màu vàng** kèm mã `[S1]` – `[S6]`. Khi chụp ảnh, lưu ý **tuyệt đối che/không để lộ** `.env`, `ASSISTANT_TELEGRAM_BOT_TOKEN`, `ASSISTANT_AI_API_KEY` và chuỗi kết nối thật.

| Mã ảnh | Vị trí trong Word | Vị trí trong PowerPoint | Nội dung cần chụp | Lệnh / Đường dẫn thực hiện để chụp |
| :---: | :--- | :--- | :--- | :--- |
| **S1** | Hình 2.7 (Mục 2.3.4) | Slide 19 (Khung trái) | **RabbitMQ Management UI** tab *Queues and Streams* (thấy đủ 6 queue: `ai.text.q`, `service.order.q`, `service.payment.q`, `service.warranty.q`, `telegram.send.q`, `assistant.failed.q` kèm số `Ready`/`Unacked`/`Consumers`) và/hoặc tab *Exchanges*. | Mở trình duyệt `http://localhost:15672` (tài khoản cục bộ: `assistant` / `assistant`) sau khi chạy `setup-topology`. |
| **S2** | Hình 2.6 (Mục 2.3.4) | Slide 20 (Khung phải) | **Terminal khởi chạy hạ tầng**: `docker compose ps -a` (PostgreSQL 17 & RabbitMQ 4 `healthy`), `alembic upgrade head` thành công và output JSON của `platform status` (`healthy: true`). | `docker compose up -d --wait postgres rabbitmq && uv run alembic upgrade head && uv run python -m ai_task_assistant.entrypoints.platform status` |
| **S3** | Hình 2.9 (Mục 2.4.2) | Slide 19 (Khung phải) | **Telegram Bot `@hpt420Bot` — Nhóm AI & Tin tức**: (a) Hội thoại 2 lượt thể hiện nhớ ngữ cảnh; (b) Gửi file PDF kèm `/summarize` nhận phản hồi tiếp nhận + bản tóm tắt; (c) Lệnh `/news technology` trả 5 bài BBC News có link nguồn. | Chạy `uv run python -m ai_task_assistant.entrypoints.bot` rồi thao tác trên Private Chat Telegram với `@hpt420Bot`. |
| **S4** | Hình 2.10 (Mục 2.4.2) | Slide 19 (Khung phải) | **Telegram Bot — Nhóm dịch vụ Thương mại & Tra cứu**: `/dathang` hiển thị Sản Phẩm A–H, đặt đơn kèm nút Inline Keyboard (`Đã Chuyển Khoản` / `COD`), `/thanhtoan`, `/baohanh <SĐT>`, `/status <UUID>` và `/history`. | Thao tác trên Private Chat Telegram với `@hpt420Bot` theo cú pháp trong `docs/order-payment-warranty-design.md`. |
| **S5** | Hình 2.11 (Mục 2.4.2) | Slide 20 (Khung trái) | **Local Admin Dashboard**: Tab 1 *Lịch sử hội thoại* (mở khung Inspector chi tiết task/attempts/chunks) và Tab 2 *Workflow realtime* đang cập nhật số liệu PostgreSQL + RabbitMQ + Heartbeats qua SSE. | `uv run python -m ai_task_assistant.entrypoints.dashboard --port 8080` → mở `http://127.0.0.1:8080`. |
| **S6** | Hình 2.8 (Mục 2.4.1) | Slide 20 (Khung phải) | **Kết quả chạy bộ kiểm thử tự động**: Terminal hiển thị `347 passed` (offline), kết quả `tests/integration --run-integration -v` và (tùy chọn) `test_service_outages.py --run-fault-injection`. | `uv run pytest -m "not integration"` và `uv run pytest tests/integration --run-integration -v` |

---

## 3. Các mục thông tin cá nhân cần điền nhanh trước khi nộp

1. **Trang bìa Word & Slide 1 PowerPoint**: Thay `[Điền Tên Trường]`, `[Điền Họ và Tên GVHD]`, `[Điền Họ và Tên — MSSV]` của Thành viên A và Thành viên B.
2. **Cập nhật toàn bộ trường tự động trong Word**: Khi mở file bằng Microsoft Word, nhấn **`Ctrl + A`** rồi nhấn **`F9`** → chọn **Update entire table** để Word tự động cập nhật đồng thời Mục lục, Danh mục Hình ảnh, Danh mục Bảng biểu và số trang (La Mã `i, ii, iii...` cho phần đầu và Ả Rập `1, 2, 3...` từ Chương 1).
3. **Xuất PDF kiểm tra lần cuối**: Sau khi chèn ảnh và nhấn `F9`, xuất ra file **PDF** từ Word (`File → Save As → PDF`) để rà soát ngắt trang/bảng biểu trước khi nộp hoặc in.
