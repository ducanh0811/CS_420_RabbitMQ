# Đối chiếu slide và hệ thống hiện tại

Ngày kiểm tra: 12/12/2026 (Asia/Saigon). Nhánh `dev-lda`, commit gốc `8b82c9d`. Phạm vi: PPTX, code đang có, dịch vụ local và các lệnh kiểm tra bên dưới. Không thay đổi logic ứng dụng trong lần hoàn thiện slide này.

Bản bàn giao mới nhất: [CS420_Slide_RabbitMQ_cap_nhat.pptx](CS420_Slide_RabbitMQ_cap_nhat.pptx). File này dùng ảnh news người dùng vừa cung cấp và speaker notes đã đồng bộ. Bản gốc đang mở trong PowerPoint với thay đổi chưa lưu nên không bị ghi đè ở bước thay ảnh cuối.

## Hệ thống đang chạy

- PostgreSQL và RabbitMQ được khởi động bằng Compose, giữ nguyên volume.
- Đã chạy `uv sync --locked`, `uv run alembic upgrade head` và `platform setup-topology` thành công.
- Bot chạy cấu hình Gemini trong `.env` hiện có. Telegram `getMe` xác nhận `@hpt420Bot`; không có webhook. Không lưu token trong tài liệu.
- Dashboard `http://127.0.0.1:8080/health/ready` trả `ready`. Platform status báo `healthy: true`, có gateway, dispatcher, worker và notifier.
- RabbitMQ Management quan sát được RabbitMQ 4.4.0, sáu queue **classic**, mỗi queue xử lý có một consumer trong lần quan sát. Không phải cụm Quorum.
- Khi người dùng gửi `/news cook`, dashboard tăng từ 31 lên 32 task, rồi task `0670a820-cb28-4c47-8392-3c37097b1340` thành `completed` và delivery `delivered`. Bot trả thông báo chỉ đọc được **2/5** bài BBC. Đây không phải bản tin đủ năm bài.
- Sau đó người dùng cung cấp ảnh kết quả news của task `b071adb9-b2de-4c98-9a6d-ee717a484fbe`. Dashboard xác nhận task này `completed`, delivery `delivered`. Slide 15 dùng ảnh mới này theo yêu cầu; ảnh chỉ chứa các mục đầu, gồm tiêu đề, URL BBC và tóm tắt tiếng Việt. Kết quả thiếu nguồn trước đó vẫn được giữ trong lịch sử kiểm tra, không đại diện cho ảnh đang dùng.
- `/dathang` và `/dathang A` được bot trả danh mục/hướng dẫn. Chúng không tạo task mới, nên bộ đếm task không tăng. Tab lịch sử cần chọn hội thoại để hiện nội dung. Không coi đây là mất cập nhật realtime.

## Kết quả kiểm tra thực tế

| Lệnh | Kết quả |
|---|---|
| `uv sync --locked` | Thành công |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 166 files already formatted |
| `uv run pytest -m "not integration"` | 347 passed, 35 deselected |
| `uv run pytest tests/integration --run-integration -q` | 27 passed, 2 skipped |
| `uv run pytest tests/e2e -m integration --run-integration -q` | 5 passed, 1 failed, 13 deselected |
| `node --test tests/frontend/test_history.mjs` | 2 passed |

Hai test bỏ qua nằm trong `tests/integration/test_service_outages.py`, cần thêm `--run-fault-injection`. Không chạy dừng dịch vụ trong lúc người dùng test bot. Tổng các ca dịch vụ thật đã chạy là **32 passed, 1 failed**; còn **2 skipped**. Trong số đó, năm ca e2e đã được Git theo dõi đều đạt. Một ca thất bại nằm trong file local chưa được Git theo dõi, đã tồn tại trước công việc này.

### Vấn đề delivery còn mở

`tests/e2e/test_notification_queue_ordering.py::test_final_before_accepted_retry_does_not_starve_single_prefetch_queue` thất bại tại kiểm tra `DeliveryDecision.COMMITTED`. Khi notification cuối chưa đủ điều kiện claim vì notification tiếp nhận chưa hoàn tất, `DeliverNotification.__call__` trả `RETRY_LATER`, chưa ghi outbox trì hoãn như test mong đợi. Consumer requeue tình huống này. Đây là bằng chứng ca hồi quy chưa đạt, không phải bằng chứng đã sửa starvation. Test local và logic ứng dụng được giữ nguyên để người phát triển xử lý riêng.

## Điều chỉnh nội dung PPTX

| Slide | Nội dung cũ / điểm cần lưu ý | Nội dung đối chiếu |
|---|---|---|
| 4 | Quorum được liệt kê như điểm mới 4.x, dễ hiểu là demo dùng Quorum | Phân biệt khả năng RabbitMQ 4.x với demo dùng AMQP 0-9-1 và classic durable |
| 8 | Khẳng định streaming thua Kafka, độ trễ thấp, chưa có benchmark | Thay bằng trade-off lưu trữ/đọc lại/vận hành, bỏ so sánh hiệu năng tuyệt đối |
| 10 | Dễ hiểu mọi lệnh đều tạo task | Chú thích chỉ yêu cầu hợp lệ mới tạo task; danh mục/hướng dẫn không tăng bộ đếm |
| 12 | Payment không phải chờ order | Nêu rõ tách backlog bằng queue/channel riêng; vẫn chia sẻ CPU/DB |
| 15 | Khung S3/S4 trống, đường dẫn video chưa tồn tại | Chèn ảnh news mới người dùng cung cấp và danh mục thương mại; bỏ hứa hẹn video không có |
| 16 | Khung S1/S5 trống | Chèn RabbitMQ Management và dashboard đang chạy; queue classic, sáu queue; ảnh là snapshot, không phải benchmark |
| 17 | 34 test tích hợp, hàm ý toàn bộ đạt | Cập nhật 32 passed / 1 failed và 2 skipped cho integration + e2e; 347 offline và 2 frontend đạt |
| 18 | 200 lệnh, worker sập mất đơn, Telegram lỗi bắt chạy lại AI | Bỏ kết luận benchmark chưa chạy; mô tả khác biệt cấu trúc pipeline và vai trò DB/outbox/notifier |
| 19 | Thiếu giới hạn nguồn và lỗi hồi quy | Nêu giới hạn BBC và thứ tự delivery còn mở trong notes/kịch bản |
| 24 | Envelope xấp xỉ 200 byte và retry 5s rồi 30s dễ bị hiểu là cố định | Message chỉ chứa tham chiếu nhưng kích thước biến đổi; retry là base delay cộng jitter/hint |

## Ảnh minh họa

Ảnh lấy từ giao diện thật và ảnh người dùng cung cấp đã được nhúng trực tiếp trong PPTX; các file ảnh rời có thể xóa mà không ảnh hưởng slide. Không dựng cuộc hội thoại giả, không sửa số liệu UI và không đưa token/API key vào ảnh. Ảnh news mới ngày 12/12 minh họa bản tin có nguồn BBC, chỉ chụp các mục đầu. PowerPoint crop phần nền trống bên phải để chữ dễ đọc, giữ nguyên dữ liệu ảnh nhúng. Ảnh danh mục chỉ chứng minh danh mục và validation, không chứng minh đã thanh toán. Ảnh kiểm thử là **biên bản tổng hợp kết quả lệnh đã chạy**, không giả làm terminal hoặc CI screenshot.

Các sơ đồ cũ được giữ cấu trúc; chú thích kích thước cố định, tải 200 lệnh và admission dưới 50 ms trên slide 12–13 được sửa bằng nhãn PowerPoint có thể chỉnh sửa. Chúng mô tả kiến trúc khái quát; các bảo đảm phải đọc cùng giới hạn trong notes và test tương ứng. Riêng sơ đồ recovery không được dùng để khẳng định đã thử dừng tiến trình thật trong phiên này.

## Phần còn cần trước khi bảo vệ

1. Điền tên trường, GVHD, tên và MSSV ở slide bìa; không có dữ liệu để tự điền chính xác.
2. Sửa lỗi hồi quy thứ tự notification và chạy lại test tương ứng trước khi tuyên bố không kẹt trong điều kiện final đến trước accepted retry.
3. Nếu muốn chứng minh tải, thực hiện benchmark có workload, concurrency, thời gian đo và latency; không dùng ảnh queue trống thay số liệu.
4. Nếu muốn chứng minh recovery bằng dừng dịch vụ, chạy kịch bản riêng với `--run-fault-injection` và lưu bằng chứng; không lấy fake offline làm chứng cứ durability.
5. Chưa có video demo dự phòng. Có thể trình diễn bằng ảnh chụp đã nhúng nếu nguồn ngoài không sẵn sàng.

## Nguồn đối chiếu

- `src/ai_task_assistant/bootstrap/bot.py`: đăng ký handler, nhiều consumer channel, retry policy.
- `src/ai_task_assistant/bootstrap/settings.py`: cấu hình mặc định và kiểm tra timeout/lease.
- `src/ai_task_assistant/adapters/outbound/rabbitmq/topology.py`: ba exchange, sáu queue, routing.
- `src/ai_task_assistant/adapters/outbound/rabbitmq/consumer.py`: ack/requeue/dead-letter.
- `src/ai_task_assistant/application/tasks/execute.py`: claim, fenced save, failure event và notification độc lập.
- `src/ai_task_assistant/application/notifications/deliver.py`: order gate, chunks, rate gate và retry.
- `src/ai_task_assistant/adapters/inbound/telegram/gateway.py`: danh mục, validation và admission.
- `src/ai_task_assistant/adapters/outbound/postgres/dashboard.py` và dashboard `static/app.js`: dữ liệu đã lưu, snapshot và SSE.
- [RabbitMQ confirms/acknowledgements](https://www.rabbitmq.com/docs/confirms): confirm và consumer ack độc lập.
- [RabbitMQ Quorum Queues](https://www.rabbitmq.com/docs/quorum-queues): Quorum là queue replicated theo Raft, khác classic.
- [Native AMQP 1.0](https://www.rabbitmq.com/blog/2024/08/05/native-amqp): khả năng của RabbitMQ 4.0, khác giao thức client hiện tại.
