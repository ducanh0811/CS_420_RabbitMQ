# Danh sách Hình ảnh & Chuẩn bị trước khi nộp / bảo vệ

## Cập nhật Word ngày 13/12/2026 (Hoàn tất 14/14 hình ảnh)

Báo cáo Word [`CS420_BaoCao_RabbitMQ.docx`](./CS420_BaoCao_RabbitMQ.docx) đã được bổ sung đầy đủ **6/6 ảnh thực tế** (`S1`–`S6`) và cập nhật toàn bộ chú thích + *Bảng tóm tắt danh mục hình ảnh và trạng thái chuẩn bị* (giữ nguyên trang bìa và logo từ commit `d9a43d1`):

| Ký hiệu | Mã | File ảnh trong `images/` | Trạng thái |
| :--- | :---: | :--- | :--- |
| Hình 2.6 | S2 | `s2_docker_platform_status.png` | **Đã nhúng (Ảnh thực tế PNG)** — chạy thật Docker Compose, Alembic `9a4b7c2e1f03`, `setup-topology`, `platform status` |
| Hình 2.7 | S1 | `s1_rabbitmq_management.png` | **Đã nhúng (Ảnh thực tế PNG)** — RabbitMQ Management UI (:15672) đủ 6 queues |
| Hình 2.8 | S6 | `s6_pytest_verification.png` | **Đã nhúng (Ảnh thực tế PNG)** — chạy thật Ruff (167 files), Pytest Offline (347 passed), Integration (32 passed, 2 skipped), Node Test (2 passed) |
| Hình 2.9 | S3 | `s3_telegram_ai_news.png` | **Đã nhúng (Ảnh thực tế PNG)** — Telegram `@hpt420Bot` bản tin tiếng Việt kèm link nguồn BBC (`b071adb9`) |
| Hình 2.10 | S4 | `s4_telegram_commerce.png` | **Đã nhúng (Ảnh thực tế PNG)** — Telegram `@hpt420Bot` danh mục Sản Phẩm A–H và hướng dẫn `/dathang`, `/thanhtoan` |
| Hình 2.11 | S5 | `s5_admin_dashboard.png` | **Đã nhúng (Ảnh thực tế PNG)** — Local Admin Dashboard (:8080) Workflow realtime và 4 Process Health Heartbeats |

> **Lưu ý khi mở Word:** Nhấn **`Ctrl + A`** rồi **`F9`** → **Update entire table** để Word cập nhật lại số trang chính xác cho *Mục lục*, *Danh mục Hình ảnh* và *Danh mục Bảng biểu* sau khi 6 ảnh đã được nhúng.

## Cập nhật PPTX ngày 12/12/2026

Bản mới nhất: [CS420_Slide_RabbitMQ_cap_nhat.pptx](CS420_Slide_RabbitMQ_cap_nhat.pptx). Bản gốc đang mở có thay đổi chưa lưu nên lần thay ảnh news cuối được lưu sang file mới.

PPTX đã được bổ sung ảnh thật S1, S3, S4, S5 và biên bản kết quả kiểm thử S6 tại slide 15–17. Speaker notes đã có lời thuyết trình cho 24 slide. Xem [kịch bản](KICH_BAN_THUYET_TRINH.md) và [đối chiếu hệ thống](REVIEW_SLIDE_VA_HE_THONG.md).

- Ảnh S3 đã được thay bằng ảnh người dùng cung cấp: bản tin tiếng Việt kèm URL BBC của task `b071adb9`. Ảnh chỉ chụp các mục đầu. Kết quả `/news cook` thiếu nguồn trước đó được ghi riêng trong review.
- Ảnh S4 là danh mục và hướng dẫn cú pháp, không phải chứng cứ thanh toán.
- S6 là biên bản tổng hợp lệnh đã chạy, không giả làm ảnh terminal. Có một test hồi quy local chưa tracked thất bại.
- File Word chưa được chỉnh trong lần này; S2 chỉ dùng cho Word nên chưa chụp. Các yêu cầu cũ bên dưới được giữ để tham khảo cho Word.
- Chưa có video demo dự phòng. PPTX đã bỏ đường dẫn video chưa tồn tại. Thông tin trường, GVHD, họ tên và MSSV vẫn cần điền trước khi nộp.

---

Tài liệu này liệt kê toàn bộ các vị trí ảnh trong hai file báo cáo đã tạo:
- Báo cáo Word: [`CS420_BaoCao_RabbitMQ.docx`](./CS420_BaoCao_RabbitMQ.docx)
- Slide PowerPoint: [`CS420_Slide_RabbitMQ.pptx`](./CS420_Slide_RabbitMQ.pptx) *(20 slide chính + 4 slide Phụ lục A–D sau Q&A)*

---

## 1. Các sơ đồ kiến trúc & luồng xử lý đã tạo sẵn và nhúng tự động (8 hình — KHÔNG cần bổ sung)

Toàn bộ 8 sơ đồ chất lượng cao (Retina 2x PNG) nằm trong thư mục [`images/`](./images/) và đã được chèn hoàn chỉnh vào cả Word lẫn PowerPoint:

| File ảnh | Vị trí trong Word | Vị trí trong PowerPoint | Nội dung |
| :--- | :--- | :--- | :--- |
| `fig01_rabbitmq_architecture.png` | Hình 1.1 (Mục 1.2) | Slide 5 | Kiến trúc tổng thể AMQP & các thành phần RabbitMQ 4.x |
| `fig02_exchange_types.png` | Hình 1.2 (Mục 1.2) | Slide 6 | So sánh cơ chế định tuyến của 4 loại Exchange |
| `fig03_rabbitmq_lifecycle.png` | Hình 1.3 (Mục 1.3) | Slide 7 | Nguyên lý hoạt động End-to-End & bảo đảm tin cậy |
| `fig04_system_architecture.png` | Hình 2.1 (Mục 2.1) | Slide 11 | Kiến trúc tổng thể `CS_420_RabbitMQ` (4 vai trò + Dashboard) |
| `fig08_clean_architecture_erd.png` | Hình 2.2 (Mục 2.3) | Slide 21 (Phụ lục A) | Clean Architecture (6 tầng) & Lược đồ 8 bảng PostgreSQL 17 |
| `fig05_rabbitmq_topology.png` | Hình 2.3 (Mục 2.3) | Slide 12 | Topology RabbitMQ 4 trong dự án (3 Exchanges, 6 Queues) |
| `fig06_request_lifecycle.png` | Hình 2.4 (Mục 2.3) | Slide 13 | Biểu đồ trình tự vòng đời yêu cầu & Transactional Outbox |
| `fig07_task_state_and_recovery.png` | Hình 2.5 (Mục 2.3) | Slide 14 | Máy trạng thái tác vụ & Cơ chế Lease Fencing / Recovery |

---

## 2. Danh sách 6 ảnh chụp thực tế CHƯA CÓ MẪU cần chụp và chèn vào khung chờ (Placeholder)

Trong file Word (khung nét đứt vàng) và PowerPoint (khung nét đứt cam), mỗi vị trí chưa có ảnh chụp thực tế đều ghi mã `[S1]`–`[S6]`. Khi chụp ảnh, **tuyệt đối che/không để lộ** `.env`, `ASSISTANT_TELEGRAM_BOT_TOKEN`, `ASSISTANT_AI_API_KEY` và chuỗi kết nối thật.

| Mã ảnh | Vị trí trong Word | Vị trí trong PowerPoint | Nội dung cần chụp | Lệnh / Đường dẫn thực hiện để chụp |
| :---: | :--- | :--- | :--- | :--- |
| **S1** | Hình 2.7 (Mục 2.3.4) | Slide 16 (Khung trái) | **RabbitMQ Management UI** tab *Queues and Streams* (thấy đủ 6 queue: `ai.text.q`, `service.order.q`, `service.payment.q`, `service.warranty.q`, `telegram.send.q`, `assistant.failed.q` kèm số `Ready`/`Unacked`/`Consumers`). | Mở trình duyệt `http://localhost:15672` (tài khoản cục bộ: `assistant` / `assistant`) sau khi chạy `setup-topology`. |
| **S2** | Hình 2.6 (Mục 2.3.4) | *(Chỉ dùng trong Word)* | **Terminal khởi chạy hạ tầng**: `docker compose ps -a` (PostgreSQL 17 & RabbitMQ 4 `healthy`), `alembic upgrade head` thành công và output JSON của `platform status` (`healthy: true`). | `docker compose up -d --wait postgres rabbitmq && uv run alembic upgrade head && uv run python -m ai_task_assistant.entrypoints.platform status` |
| **S3** | Hình 2.9 (Mục 2.4.2) | Slide 15 (Khung trái) | **Telegram Bot `@hpt420Bot` — Nhóm AI & Tin tức**: (a) Hội thoại 2 lượt thể hiện nhớ ngữ cảnh; (b) Gửi file PDF kèm `/summarize` nhận phản hồi tiếp nhận + bản tóm tắt; (c) Lệnh `/news technology` trả 5 bài BBC News có link nguồn. | Chạy `uv run python -m ai_task_assistant.entrypoints.bot` rồi thao tác trên Private Chat Telegram với `@hpt420Bot`. |
| **S4** | Hình 2.10 (Mục 2.4.2) | Slide 15 (Khung phải) | **Telegram Bot — Nhóm dịch vụ Thương mại & Tra cứu**: `/dathang` hiển thị Sản Phẩm A–H, đặt đơn kèm nút Inline Keyboard (`Đã Chuyển Khoản` / `COD`), `/thanhtoan`, `/baohanh <SĐT>`, `/status <UUID>` và `/history`. | Thao tác trên Private Chat Telegram với `@hpt420Bot` theo cú pháp trong `docs/order-payment-warranty-design.md`. |
| **S5** | Hình 2.11 (Mục 2.4.2) | Slide 16 (Khung phải) | **Local Admin Dashboard**: Tab 1 *Lịch sử hội thoại* (mở khung Inspector chi tiết task/attempts/chunks) và Tab 2 *Workflow realtime* đang cập nhật số liệu PostgreSQL + RabbitMQ + Heartbeats qua SSE. | `uv run python -m ai_task_assistant.entrypoints.dashboard --port 8080` → mở `http://127.0.0.1:8080`. |
| **S6** | Hình 2.8 (Mục 2.4.1) | Slide 17 (Khung dưới) | **Kết quả chạy bộ kiểm thử tự động**: Terminal hiển thị `347 passed` (offline), kết quả `tests/integration --run-integration -v` và (tùy chọn) `test_service_outages.py --run-fault-injection`. | `uv run pytest -m "not integration"` và `uv run pytest tests/integration --run-integration -v` |

---

## 3. Các bước hoàn thiện nhanh trước khi nộp & bảo vệ

1. **Thông tin cá nhân & Logo trường**:
   - Trang bìa Word & Slide 1 PowerPoint: điền `[TÊN TRƯỜNG]`, `[Họ tên GVHD]`, `[Họ tên — MSSV]` của Thành viên A & B, và ngày bảo vệ.
   - PowerPoint: mở `View` → `Slide Master` → thay khung `LOGO` góc trên phải bằng ảnh logo trường để đồng bộ trên toàn bộ 24 slide.
2. **Cập nhật trường tự động trong Word**: Mở file bằng Microsoft Word, nhấn **`Ctrl + A`** rồi nhấn **`F9`** → chọn **Update entire table** để cập nhật Mục lục, Danh mục Hình ảnh, Danh mục Bảng biểu và số trang (`i, ii, iii...` cho phần đầu, `1, 2, 3...` từ Chương 1).
3. **Chuẩn bị bảo vệ PowerPoint**:
   - **Quay sẵn video demo ngắn** (1–2 phút) lưu tại `docs/report/demo/demo.mp4` (hoặc chèn trực tiếp vào Slide 15) để dự phòng mất mạng/lỗi thiết bị.
   - **Bật nhúng font**: `File` → `Options` → `Save` → tích chọn `Embed fonts in the file` nếu mang máy khác chiếu.
   - **Xuất thêm bản PDF song song** cho cả Word và PowerPoint (`File` → `Save As` → `PDF`) để rà soát ngắt trang và phòng lệch bố cục khi chiếu.
