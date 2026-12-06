# Thiết kế chi tiết: Mở rộng dịch vụ `/dathang`, `/thanhtoan`, `/baohanh` trên nền tảng RabbitMQ

> **Trạng thái tài liệu:** Đã triển khai (Phase 1 — tính năng hoạt động chính thức trên nền RabbitMQ + PostgreSQL).  
> **Mục tiêu:** Mô tả kiến trúc RabbitMQ, luồng vận hành 3 lệnh slash Telegram (`/dathang`, `/thanhtoan`, `/baohanh`), nút bấm tương tác trực tiếp (`inline_keyboard` / `callback_query`), và cơ chế xử lý song song của Worker dưới tải đồng thời cao.  
> **Phạm vi Phase 1:** Danh mục Sản Phẩm A–H, đặt hàng kèm Tên/SĐT/Địa chỉ, 2 hình thức thanh toán (COD và nhấn nút **Đã Chuyển Khoản** kèm chống thanh toán trùng), tra cứu đơn theo SĐT trong `/baohanh` với 3 tùy chọn (`huy`, `hoantien`, `lienhe` nhân viên AI FAQ).

---

## 1. Bối cảnh & Tính năng hiện có của dự án

Hệ thống `CS_420_RabbitMQ` hiện tại đã hoàn thiện nền tảng xử lý tác vụ bất đồng bộ bền vững trên PostgreSQL và RabbitMQ:

- **Lệnh xử lý bất đồng bộ qua RabbitMQ (`assistant.tasks` → `ai.text.q`):**
  - Nhắn text trực tiếp hoặc `/ask <câu hỏi>`: Trò chuyện AI có bộ nhớ hội thoại gần đây trong cùng chat.
  - `/summarize <văn bản>` hoặc gửi file `.txt` / `.md` / `.pdf` (≤ 5 MiB) kèm caption `/summarize` (hoặc reply `/summarize` vào file): Tóm tắt văn bản hoặc nội dung tài liệu.
  - `/news <chủ đề>`: Lấy và tóm tắt 5 bài BBC News có kèm nguồn.
- **Lệnh tra cứu & hỗ trợ tức thời (đọc PostgreSQL, trả lời qua `telegram.send.q`):**
  - `/start`, `/help`: Hiển thị hướng dẫn sử dụng.
  - `/status <task UUID>`: Tra cứu trạng thái xử lý task và trạng thái giao tin nhắn Telegram.
  - `/history`: Liệt kê 10 tác vụ gần nhất của chính người dùng trong cuộc trò chuyện.
- **Hạ tầng nền sẵn có:**
  - PostgreSQL + Alembic migrations, Unit of Work, Transactional Outbox + `OutboxDispatcher`.
  - RabbitMQ Topic/Direct/Dead-Letter Exchange, Publisher Confirms (`mandatory=True`), Manual Ack (`prefetch_count=1`), Lease/Fencing và tự phục hồi lease quá hạn.
  - Realtime Workflow Dashboard (`entrypoints/dashboard.py`) theo dõi hội thoại và trạng thái hàng đợi.

Toàn bộ 3 chức năng mới (`/dathang`, `/thanhtoan`, `/baohanh`) sẽ **tái sử dụng trực tiếp** pipeline này và bảng `tasks` hiện có (không cần tạo thêm bảng nghiệp vụ mới).

---

## 2. Cách xây dựng hạ tầng RabbitMQ cho 3 dịch vụ

### 2.1. Sơ đồ kiến trúc Topology

Thay vì gom tất cả về một hàng đợi duy nhất `ai.text.q`, hệ thống tận dụng **Topic Exchange** `assistant.tasks` sẵn có để định tuyến 3 nghiệp vụ vào **3 queue độc lập**:

```mermaid
flowchart LR
    TG["Telegram / Load Burst\n(100-500 users đồng thời)"] --> GW["TelegramGateway\n(/dathang, /thanhtoan, /baohanh)"]
    GW --> DB[("PostgreSQL\ntasks + processed_updates\n+ notifications + outbox")]
    DB --> DISP["OutboxDispatcher"]
    DISP --> EX{{"Exchange: assistant.tasks\n(TOPIC, durable=True)"}}

    EX -->|"task.order.v1"| Q1["Queue: service.order.q\n(durable=True)"]
    EX -->|"task.payment.v1"| Q2["Queue: service.payment.q\n(durable=True)"]
    EX -->|"task.warranty.v1"| Q3["Queue: service.warranty.q\n(durable=True)"]

    Q1 --> W1["Order Workers\n(1..N instances, prefetch=1)"]
    Q2 --> W2["Payment Workers\n(1..N instances, prefetch=1)"]
    Q3 --> W3["Warranty Workers\n(1..N instances, prefetch=1)"]

    W1 & W2 & W3 -->|"Commit kết quả + Outbox"| NOTIF_EX{{"Exchange: assistant.notifications\n(DIRECT, durable=True)"}}
    NOTIF_EX -->|"telegram.send.v1"| NQ["Queue: telegram.send.q"]
    NQ --> BOT["Notifier\n(Rate Gate + Ordered Delivery)"]
    BOT --> TG

    Q1 & Q2 & Q3 -.->|"Malformed / Exhausted (DLX)"| DLX{{"Exchange: assistant.failed\n(TOPIC, durable=True)"}}
    DLX -->|"#"| DLQ["Queue: assistant.failed.q\n(Dead-Letter Queue)"]
```

### 2.2. Bảng định tuyến & cấu hình Broker

| Thành phần | Tên | Kiểu / Cấu hình | Mục đích |
| :--- | :--- | :--- | :--- |
| Task Exchange | `assistant.tasks` | `TOPIC`, `durable=True` | Nhận toàn bộ `TaskMessage`, định tuyến theo `task.<kind>.v1` |
| Order Queue | `service.order.q` | `durable=True`, `x-dead-letter-exchange: assistant.failed` | Hàng đợi riêng cho lệnh `/dathang` (`routing_key = task.order.v1`) |
| Payment Queue | `service.payment.q` | `durable=True`, `x-dead-letter-exchange: assistant.failed` | Hàng đợi riêng cho lệnh `/thanhtoan` (`routing_key = task.payment.v1`) |
| Warranty Queue | `service.warranty.q` | `durable=True`, `x-dead-letter-exchange: assistant.failed` | Hàng đợi riêng cho lệnh `/baohanh` (`routing_key = task.warranty.v1`) |
| Notification Exchange & Queue | `assistant.notifications` → `telegram.send.q` | `DIRECT`, `durable=True` | Tách biệt việc gửi tin nhắn Telegram khỏi worker nghiệp vụ |
| Dead-Letter Exchange & Queue | `assistant.failed` → `assistant.failed.q` | `TOPIC`, `durable=True`, binding `#` | Lưu giữ message lỗi định dạng hoặc vượt quá số lần retry |

### 2.3. Ba bất biến đảm bảo độ tin cậy (End-to-End Reliability)

1. **Reference-only Payload (`contracts/messages.py`)**:  
   Message đẩy lên RabbitMQ chỉ chứa thông tin tham chiếu gọn nhẹ (~200 bytes): `schema_version`, `message_id`, `correlation_id`, `created_at`, `event_type`, `task_id`, `task_kind`, `dispatch_generation`. Nội dung chi tiết đơn hàng/lỗi nằm bền vững trong PostgreSQL, giúp RabbitMQ đạt thông lượng định tuyến cao và tránh rò rỉ dữ liệu lớn trên broker.
2. **Transactional Outbox + Publisher Confirms (`application/outbox/dispatcher.py`, `adapters/outbound/rabbitmq/publisher.py`)**:  
   `TelegramGateway` không publish trực tiếp lên RabbitMQ. Mọi yêu cầu được ghi nguyên tử (`tasks` + `processed_updates` + `notifications` + `outbox`) trong **1 SQL transaction**. `OutboxDispatcher` đọc các dòng đến hạn, publish với `DeliveryMode.PERSISTENT`, `mandatory=True`, `publisher_confirms=True`, và chỉ đánh dấu `published_at` khi nhận được `Basic.Ack` từ RabbitMQ.
3. **Manual Ack + Fair Dispatch (`adapters/outbound/rabbitmq/connection.py`, `consumer.py`)**:  
   Mỗi channel consumer cài đặt `channel.set_qos(prefetch_count=1)`. Message chỉ được `Basic.Ack` sau khi `ExecuteTask` trả về `DeliveryDecision.COMMITTED` (đã commit kết quả xuống PostgreSQL).

---

## 3. Luồng vận hành chi tiết của 3 lệnh Slash

### 3.1. Sơ đồ trình tự vòng đời yêu cầu

```mermaid
sequenceDiagram
    actor U as User (Telegram)
    participant GW as TelegramGateway
    participant DB as PostgreSQL (tasks / outbox)
    participant D as OutboxDispatcher
    participant RMQ as RabbitMQ (assistant.tasks)
    participant W as Service Worker
    participant N as Notifier (telegram.send.q)

    U->>GW: Gửi /dathang | /thanhtoan | /baohanh
    GW->>DB: Kiểm tra trùng processed_updates(bot_id, update_id)
    opt Riêng lệnh /baohanh
        GW->>DB: get_owned(order_id, user_id, chat_id)
        Note over GW,DB: Bắt buộc tồn tại, kind=ORDER, status=COMPLETED.<br/>Nếu sai -> trả từ chối ngay, KHÔNG đẩy queue.
    end
    GW->>DB: 1 Transaction: insert Task(QUEUED) + Notification(ordinal=0) + Outbox(Task & Notif)
    DB-->>GW: Commit thành công (< 50ms)

    par Phản hồi tiếp nhận tức thời
        D->>RMQ: Publish NotificationMessage (ordinal=0)
        RMQ->>N: Deliver telegram.send.q
        N-->>U: "Đã tiếp nhận yêu cầu (Mã tác vụ: <task_id>)"
    and Xử lý nghiệp vụ bất đồng bộ
        D->>RMQ: Publish TaskMessage (task.<kind>.v1)
        RMQ->>W: Deliver 1 message (prefetch_count=1)
        W->>DB: Atomic claim() -> status=PROCESSING, cấp lease_token
        Note over W: Thực thi handler (Order / Payment / Warranty)
        W->>DB: 1 Transaction: status=COMPLETED + result_text + Notification(ordinal=1) + Outbox
        W-->>RMQ: Basic.Ack (chỉ Ack sau khi DB commit)
        D->>RMQ: Publish NotificationMessage (ordinal=1)
        RMQ->>N: Deliver telegram.send.q
        N-->>U: Trả kết quả xác nhận hoàn tất
    end
```

### 3.2. Đặc tả từng lệnh Slash

#### 1. `/dathang <mã_sp> <số_lượng>`
- **Mục đích:** Tạo yêu cầu đặt hàng và trả về mã đơn hàng bền vững.
- **Ví dụ:** `/dathang SP01 2`
- **Bước 1 — Intake (`TelegramGateway`):**
  - Validate cú pháp: `<mã_sp>` không rỗng, `<số_lượng>` là số nguyên dương (`> 0`). Nếu sai cú pháp → phản hồi hướng dẫn ngay, không đưa vào queue.
  - Chống trùng lặp: `processed_updates` đảm bảo cùng `(bot_id, update_id)` chỉ được tiếp nhận đúng 1 lần.
  - Commit 1 transaction tạo `Task(kind=TaskKind.ORDER, status=QUEUED)`, `Notification(ordinal=0)` báo đã tiếp nhận, và 2 bản ghi `outbox`.
- **Bước 2 — Routing & Xử lý (`OrderWorker` tiêu thụ `service.order.q`):**
  - Claim task độc quyền từ PostgreSQL.
  - Thực hiện xử lý đơn cơ bản (có thể cấu hình độ trễ mô phỏng nhỏ như `0.5s–1.0s` để dễ quan sát queue depth khi bắn tải đồng thời).
  - Sinh kết quả xác nhận đặt hàng với **Mã đơn hàng chính là `<task_id>` (UUID)** — người dùng có thể copy trực tiếp mã này để dùng cho `/thanhtoan`, `/baohanh`, hoặc tra cứu bằng `/status <task_id>`.
  - Lưu `COMPLETED` + tạo `Notification(ordinal=1)` trong cùng 1 transaction → `Basic.Ack`.

#### 2. `/thanhtoan <mã_đơn> [phương_thức]`
- **Mục đích:** Xác nhận thanh toán đơn giản cho một đơn hàng thông qua hàng đợi riêng.
- **Ví dụ:** `/thanhtoan 550e8400-e29b-41d4-a716-446655440000 QR` (phương thức mặc định: `QR`; chấp nhận `QR`, `CARD`, `COD`).
- **Bước 1 — Intake (`TelegramGateway`):**
  - Validate có `<mã_đơn>` và phương thức nằm trong tập hợp lệ.
  - Commit `Task(kind=TaskKind.PAYMENT, status=QUEUED)` + `Notification(ordinal=0)` + `outbox(routing_key="task.payment.v1")`.
- **Bước 2 — Routing & Xử lý (`PaymentWorker` tiêu thụ `service.payment.q`):**
  - Claim task từ DB.
  - Thực hiện xác nhận thanh toán đơn giản: tạo mã giao dịch giả lập `PAY-<8 ký tự đầu task_id>`, ghi nhận trạng thái `PAID` kèm `<mã_đơn>`, phương thức và thời điểm xác nhận.
  - *(Tùy chọn phục vụ demo chịu lỗi)*: Có thể hỗ trợ 1 từ khóa mô phỏng lỗi tạm thời (vd phương thức `FAIL`) để `PaymentHandler` ném `TransientProviderError`, giúp quan sát trực tiếp cơ chế retry theo `available_at` và đẩy sang `assistant.failed.q` khi hết ngân sách retry.
  - Commit `COMPLETED` + `Notification(ordinal=1)` → `Basic.Ack`.

#### 3. `/baohanh <mã_đơn_UUID> <mô_tả_lỗi>`
- **Mục đích:** Ghi nhận yêu cầu bảo hành **chỉ khi người dùng thực sự đã có đơn đặt hàng hoàn tất trước đó**.
- **Ví dụ:** `/baohanh 550e8400-e29b-41d4-a716-446655440000 Màn hình bị sọc`
- **Bước 1 — Pre-admission Check tại Intake (`TelegramGateway`):**
  1. Kiểm tra `<mã_đơn_UUID>` đúng định dạng UUID và `<mô_tả_lỗi>` không rỗng.
  2. Gọi `uow.tasks.get_owned(order_id, user_id=user_id, chat_id=chat_id)` (hàm đã có sẵn trong `TaskRepository`).
  3. Kiểm tra 3 bất biến bắt buộc:
     - Bản ghi tồn tại và **thuộc đúng `user_id` + `chat_id` đang gửi lệnh** (ngăn user A dùng mã đơn của user B).
     - `order.kind == TaskKind.ORDER` (đúng là đơn đặt hàng, không chấp nhận UUID của lệnh `/ask` hay `/thanhtoan`).
     - `order.status == TaskStatus.COMPLETED` (đơn hàng đã được xử lý xong trước đó).
  4. **Nếu không thỏa mãn:** Gọi `_reserve_reply(...)` trả thông báo từ chối rõ ràng (*"Không tìm thấy đơn hàng hợp lệ hoặc đơn hàng chưa hoàn tất để đăng ký bảo hành."*). **Không tạo Task và không đẩy message rác vào `service.warranty.q`.**
- **Bước 2 — Routing & Xử lý (`WarrantyWorker` tiêu thụ `service.warranty.q`):**
  - Nếu hợp lệ: commit `Task(kind=TaskKind.WARRANTY, status=QUEUED)` + `outbox(routing_key="task.warranty.v1")`.
  - `WarrantyWorker` claim task, sinh mã phiếu tiếp nhận bảo hành `WRT-<8 ký tự đầu task_id>` gắn với `<mã_đơn_UUID>` và mô tả lỗi, commit `COMPLETED` + trả xác nhận cho user → `Basic.Ack`.

---

## 4. Cơ chế xử lý của RabbitMQ Worker khi nhiều User đặt hàng & thanh toán cùng lúc

Xét kịch bản cao điểm: **200 user đồng thời gửi `/dathang`** và **50 user khác gửi `/thanhtoan`** cho các đơn đã đặt trước đó trong cùng một khoảng thời gian ngắn.

### 4.1. Hấp thụ đỉnh tải (Spike Buffering / Load Leveling)
- `TelegramGateway` không thực hiện xử lý nghiệp vụ trực tiếp trong luồng nhận request; nó chỉ ghi nhanh bản ghi vào PostgreSQL rồi kết thúc.
- `OutboxDispatcher` đẩy toàn bộ 250 message vào RabbitMQ. Các queue bền vững đóng vai trò **bộ đệm đàn hồi (shock absorber)**, lưu trữ an toàn toàn bộ yêu cầu chờ xử lý mà không làm sập bot hay gây timeout cho người dùng.

### 4.2. Cô lập nghẽn cổ chai giữa Đặt hàng và Thanh toán (Queue Isolation / Bulkhead)
- Nhờ Topic Exchange định tuyến `task.order.v1 → service.order.q` và `task.payment.v1 → service.payment.q`:
  - Dù `service.order.q` đang tồn 200 đơn hàng chờ xử lý, 50 lệnh `/thanhtoan` vẫn đi thẳng vào `service.payment.q` và được `PaymentWorker` xử lý ngay lập tức.
  - Triệt tiêu hoàn toàn hiện tượng **Head-of-Line Blocking** (một dịch vụ quá tải kéo nghẽn toàn bộ dịch vụ còn lại).

### 4.3. Competing Consumers & Fair Dispatch (`prefetch_count=1`)
- Khi chạy nhiều tiến trình `OrderWorker` song song (vd: `OrderWorker-1`, `OrderWorker-2`, `OrderWorker-3`) cùng lắng nghe `service.order.q`:
  - **Competing Consumers:** RabbitMQ đảm bảo mỗi đơn hàng chỉ được giao cho **duy nhất 1 Worker** tại một thời điểm, không bao giờ giao trùng cùng một đơn cho nhiều Worker.
  - **Fair Dispatch (`prefetch_count=1`):** Mỗi Worker chỉ nhận tối đa **1 message chưa `ack`** tại một thời điểm (`connection.py:30`). Worker nào xử lý xong và gửi `Basic.Ack` trước sẽ lập tức được RabbitMQ giao đơn kế tiếp. Nếu một đơn hàng xử lý lâu hơn bình thường trên `OrderWorker-1`, `OrderWorker-2` và `OrderWorker-3` vẫn tiếp tục kéo các đơn còn lại mà không bị bỏ đói hay dồn ứ cục bộ.
  - **Horizontal Scaling:** Tăng số lượng Worker cho `service.order.q` (1 → 3 workers) giúp tốc độ xả 200 đơn hàng tăng gần tuyến tính mà không phải sửa code nghiệp vụ.

### 4.4. Chống mất đơn khi Worker sập & Chống xử lý trùng (At-Least-Once + Fencing)
- **Worker crash giữa chừng:** Do sử dụng **Manual Ack** (`consumer.py:36-53`), nếu `OrderWorker-1` bị dừng đột ngột khi đang xử lý đơn #42 (chưa commit DB nên chưa gửi `Basic.Ack`), RabbitMQ phát hiện kết nối TCP đứt và tự động **requeue** đơn #42 để `OrderWorker-2` nhận xử lý tiếp.
- **Redelivery / Race Condition:** Nếu mạng chập chờn khiến cùng 1 message được giao lại trong khi Worker khác đã xử lý, `ExecuteTask` (`application/tasks/execute.py:69-101`) bảo vệ tính đúng đắn bằng 2 lớp:
  1. **Atomic Claim (`SELECT ... FOR UPDATE SKIP LOCKED`)** kèm kiểm tra `dispatch_generation`: Worker thứ 2 thấy đơn đã `COMPLETED` hoặc đang `PROCESSING` với lease còn hạn sẽ bỏ qua và `ack` ngay, không xử lý lặp.
  2. **Lease Token Fencing:** Nếu Worker cũ bị treo quá `lease_seconds`, bộ `recovery` thu hồi lease và tăng `dispatch_generation`. Khi Worker cũ tỉnh lại cố ghi kết quả bằng `lease_token` cũ, PostgreSQL chặn lại bằng lỗi `StaleLease`, đảm bảo không bao giờ ghi đè kết quả mới.

### 4.5. Độc lập luồng gửi tin nhắn Telegram (`telegram.send.q` + Rate Gate)
- Khi nhiều Worker hoàn tất hàng chục đơn hàng/giây, gọi Telegram API trực tiếp từ Worker sẽ nhanh chóng chạm ngưỡng rate limit (`HTTP 429`).
- Vì kết quả phản hồi được đưa sang queue riêng `telegram.send.q`, Worker nghiệp vụ **được giải phóng ngay lập tức** để xử lý đơn tiếp theo.
- `Notifier` (`DeliverNotification`) tiêu thụ `telegram.send.q` với `rate_gates` dùng chung trong PostgreSQL (giới hạn tốc độ global & theo từng `chat_id`) và đảm bảo đúng thứ tự tin nhắn của từng đơn (`ordinal=0` "Đã tiếp nhận" luôn hoàn tất trước `ordinal=1` "Kết quả").

---

## 5. Bản đồ phạm vi thay đổi dự kiến trong Codebase

Khi tiến hành triển khai code theo thiết kế này, các điểm chạm được giữ gọn gàng và tương thích ngược với bộ 332 unit tests hiện tại:

| Tầng kiến trúc | File mục tiêu | Thay đổi dự kiến |
| :--- | :--- | :--- |
| Domain | `src/ai_task_assistant/domain/tasks.py` | Thêm `ORDER = "order"`, `PAYMENT = "payment"`, `WARRANTY = "warranty"` vào `TaskKind`. |
| Persistence | `src/ai_task_assistant/adapters/outbound/postgres/models.py` + `migrations/versions/` | Mở rộng `CheckConstraint` `task_kind` và tạo 1 Alembic migration mới. |
| Messaging | `src/ai_task_assistant/adapters/outbound/rabbitmq/topology.py` | Khai báo thêm 3 queue `service.order.q`, `service.payment.q`, `service.warranty.q` và bind routing keys tương ứng trên `assistant.tasks`. |
| Inbound Adapter | `src/ai_task_assistant/adapters/inbound/telegram/gateway.py` | Thêm nhánh xử lý `/dathang`, `/thanhtoan`, `/baohanh` (gồm pre-admission check `get_owned` cho `/baohanh`) và cập nhật `HELP`. |
| Features | `src/ai_task_assistant/features/{order,payment,warranty}/handler.py` | Tạo 3 handler nhẹ, deterministic (không phụ thuộc LLM trả phí), hỗ trợ cấu hình độ trễ mô phỏng. |
| Bootstrap / CLI | `src/ai_task_assistant/bootstrap/bot.py` & `entrypoints/bot.py` | Đăng ký 3 handler vào `FeatureRegistry`; hỗ trợ lắng nghe toàn bộ `task_queues` hoặc scale riêng từng queue bằng `--queue service.order.q`. |

---

## 6. Kịch bản kiểm chứng & So sánh hiệu quả cho Demo / Báo cáo

### 6.1. Bảng so sánh trực diện

| Tình huống kiểm chứng | Không có RabbitMQ (xử lý đồng bộ) | Có RabbitMQ (Kiến trúc đề xuất) |
| :--- | :--- | :--- |
| **200 user gửi `/dathang` cùng lúc** | Nghẽn thread/connection, user chờ lâu hoặc timeout | Bot phản hồi "Đã tiếp nhận" < 50ms; `service.order.q` đệm toàn bộ 200 đơn |
| **Vừa đặt hàng ồ ạt vừa `/thanhtoan`** | Thanh toán bị xếp hàng chung, chậm theo đặt hàng | Tách `service.order.q` và `service.payment.q`; thanh toán xử lý tức thì |
| **Tăng tải đột biến giờ cao điểm** | Khó chia tải, dễ xung đột trạng thái | Bật thêm `OrderWorker` (Competing Consumers + `prefetch=1`), thông lượng tăng tuyến tính |
| **Worker sập giữa chừng** | Mất đơn hoặc kẹt trạng thái không xác định | RabbitMQ tự requeue (chưa `Ack`) + Lease Recovery tự phục hồi |
| **Telegram API chậm / dính 429** | Kéo chậm toàn bộ luồng đặt hàng & thanh toán | Cô lập ở `telegram.send.q` + `rate_gates`, Worker nghiệp vụ không bị ảnh hưởng |

### 6.2. Các chỉ số nên đo khi chạy Demo tải cao
1. **Admission Latency (p50 / p95):** Thời gian từ lúc gửi lệnh đến lúc commit DB thành công khi bắn 200 request song song.
2. **Queue Depth theo thời gian thực:** Quan sát số lượng `Ready` / `Unacked` trên RabbitMQ Management UI (`:15672`) ở cả 3 queue `service.order.q`, `service.payment.q`, `service.warranty.q`.
3. **Throughput Comparison:** So sánh tổng thời gian xả sạch 100 đơn `/dathang` khi chạy **1 `OrderWorker`** so với **3 `OrderWorker`**.
4. **Isolation Check:** Đang xả 200 đơn `/dathang` (delay 1s/đơn) thì bắn `/thanhtoan` và đo thời gian hoàn tất của `/thanhtoan`.
5. **Ownership & Validation Check:** Gửi `/baohanh` với mã đơn không tồn tại, mã đơn của user khác, và mã đơn hợp lệ để chứng minh kiểm soát đầu vào.
