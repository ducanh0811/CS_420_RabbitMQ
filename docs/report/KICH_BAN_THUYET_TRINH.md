# Kịch bản thuyết trình RabbitMQ và trợ lý Telegram

Bản đối chiếu ngày 12/12/2026, nhánh `dev-lda`, commit gốc `8b82c9d`. Dùng cùng bản mới nhất `CS420_Slide_RabbitMQ_cap_nhat.pptx` (ảnh news người dùng cung cấp). Bản gốc đang mở với thay đổi chưa lưu nên không bị ghi đè trong lần thay ảnh cuối. Phần chính dự kiến 15 phút, gồm khoảng 2 phút demo; slide 21–24 chỉ mở khi được hỏi. A phụ trách nền tảng và độ tin cậy, B phụ trách ứng dụng và demo. Thay tên trường, giảng viên và sinh viên ở trang bìa trước khi nộp.

## Slide 1 — Mở đầu (20 giây, A)

Kính thưa Thầy/Cô, nhóm em trình bày đề tài công nghệ RabbitMQ và ứng dụng trợ lý tác vụ trên Telegram. Hệ thống hỗ trợ hội thoại AI, tóm tắt tài liệu, tin tức và các tác vụ thương mại mô phỏng. Trọng tâm của đề tài là cách tách tiếp nhận yêu cầu, thực thi tác vụ và gửi kết quả, đồng thời lưu trạng thái để có thể theo dõi và xử lý lại khi gặp lỗi.

## Slide 2 — Nội dung (15 giây, A)

Bài trình bày gồm năm phần: bài toán, kiến thức RabbitMQ, thiết kế hệ thống, kết quả kiểm chứng và hướng phát triển. Nhóm dành nhiều thời gian nhất cho luồng xử lý một yêu cầu và các điều kiện xác nhận hoàn tất. Những sơ đồ chi tiết về mã nguồn, cài đặt và cấu hình được đưa vào phụ lục để phục vụ phần trao đổi.

## Slide 3 — Đặt vấn đề (40 giây, A)

Một tác vụ AI có thể kéo dài nhiều giây, trong khi người dùng cần biết yêu cầu đã được tiếp nhận. Nếu thực hiện mọi bước trong một luồng trực tiếp, lỗi ở dịch vụ ngoài sẽ làm việc xử lý và phản hồi phụ thuộc chặt vào nhau. Nhóm đặt mục tiêu lưu yêu cầu trước, xử lý bất đồng bộ và gửi kết quả độc lập. PostgreSQL giữ trạng thái bền vững, RabbitMQ chuyển tham chiếu công việc. Bản triển khai hiện tại chạy trên một máy, chưa phải hệ thống sẵn sàng cao nhiều nút.

## Slide 4 — RabbitMQ là gì (40 giây, A)

RabbitMQ là một message broker, giúp producer và consumer trao đổi công việc qua hàng đợi. Producer không cần gọi trực tiếp tiến trình xử lý. RabbitMQ 4.x hỗ trợ AMQP 1.0 ở lõi và có các lựa chọn như Quorum Queue, Streams, Khepri. Cần phân biệt khả năng của sản phẩm với cấu hình của đồ án: ứng dụng của nhóm dùng aio-pika với AMQP 0-9-1, các queue hiện tại là classic durable. Nhóm chưa triển khai cụm Quorum.

## Slide 5 — Thành phần (35 giây, A)

Em xin đọc sơ đồ theo chiều từ trái sang phải. Producer gửi message đến exchange. Exchange dùng routing key và binding để chọn queue phù hợp. Consumer lấy công việc từ queue để xử lý. Trong đồ án, dispatcher là producer, worker và notifier là consumer. Nội dung message chủ yếu là mã tham chiếu và phiên bản, còn dữ liệu nghiệp vụ nằm trong PostgreSQL. Cách này giúp broker không phải mang toàn bộ nội dung tài liệu hoặc kết quả AI.

## Slide 6 — Exchange (40 giây, A)

Direct exchange định tuyến theo khóa khớp chính xác. Topic exchange hỗ trợ mẫu routing key. Fanout phát đến mọi queue đã bind, còn Headers định tuyến theo thuộc tính header. Đồ án sử dụng Topic cho các loại tác vụ và sự kiện lỗi, Direct cho gửi thông báo. Fanout và Headers được giới thiệu để trình bày đầy đủ kiến thức, không phải cả bốn loại đều được dùng trong bản triển khai hiện tại.

## Slide 7 — Xác nhận và an toàn (50 giây, A)

Hai cơ chế cần phân biệt là publisher confirm và consumer acknowledgement. Confirm cho producer biết broker đã xác nhận publication theo cấu hình của queue, không chứng minh worker đã xử lý nghiệp vụ. Ack do consumer gửi khi đã hoàn thành điều kiện của ứng dụng. Trong đồ án, kết quả và ý định gửi thông báo phải commit xuống PostgreSQL trước khi ack. Cờ mandatory giúp phát hiện publication không định tuyến được. Prefetch bằng một áp dụng trên từng channel, không có nghĩa toàn bộ hệ thống chỉ chạy một tác vụ.

## Slide 8 — Ưu và nhược điểm (35 giây, A)

RabbitMQ phù hợp khi cần định tuyến công việc và xác nhận từng message. Đổi lại, nhóm phải vận hành thêm broker, theo dõi backlog và xử lý message có thể được giao lại. Không nên diễn giải hàng đợi như một bảo đảm xử lý đúng một lần. Ứng dụng vẫn cần chống trùng và ràng buộc cập nhật trong cơ sở dữ liệu. Với nhu cầu lưu lịch sử dài và đọc lại luồng sự kiện, cần đánh giá Streams hoặc giải pháp log theo yêu cầu cụ thể; nhóm chưa thực hiện benchmark so sánh với Kafka.

## Slide 9 — Lĩnh vực áp dụng (20 giây, A)

Các ví dụ thường gặp gồm thương mại điện tử, xử lý AI bất đồng bộ, microservices và thu thập sự kiện. Trong phạm vi đồ án, nhóm chọn hai nhóm tác vụ gần gũi: trợ lý AI và thương mại mô phỏng. Đây là môi trường để thể hiện định tuyến, phân tách hàng đợi và theo dõi trạng thái, không phải một cổng thanh toán hay hệ thống bán hàng thực tế.

## Slide 10 — Chức năng (40 giây, B)

Bot hỗ trợ chat thường, tóm tắt văn bản hoặc tệp, và yêu cầu tin tức BBC. Ba tác vụ thương mại là đặt hàng, xác nhận hình thức thanh toán và bảo hành. Người dùng có thể xem trạng thái và lịch sử tác vụ. Cần lưu ý: lệnh mở danh mục hoặc nhập sai cú pháp chỉ tạo phản hồi hướng dẫn, không tạo task nghiệp vụ mới. Vì vậy dashboard không phải bản sao đầy đủ của mọi tin nhắn Telegram. Đây cũng là lý do lệnh `/dathang` không làm bộ đếm task tăng.

## Slide 11 — Kiến trúc (50 giây, A)

Hệ thống có bốn vai trò logic: gateway tiếp nhận, dispatcher chuyển outbox đến broker, worker thực thi và notifier gửi phản hồi. Khi chạy demo, bốn vai trò có thể cùng nằm trong một tiến trình host. PostgreSQL lưu task, notification, attempt, chunk, outbox và heartbeat. Dashboard là tiến trình đọc độc lập, không tiêu thụ message và không gọi AI. Việc chia vai trò cho phép chạy riêng và mở rộng về sau, nhưng không đồng nghĩa bản demo đã triển khai trên nhiều máy.

## Slide 12 — Topology (45 giây, A)

Hệ thống có ba exchange ứng dụng và sáu queue. Chat, tóm tắt và news dùng ai.text.q. Đặt hàng, thanh toán và bảo hành dùng ba queue dịch vụ riêng. Gửi Telegram dùng telegram.send.q, còn assistant.failed.q phục vụ kiểm tra lỗi. Worker tạo channel tiêu thụ riêng cho từng queue tác vụ, mỗi channel có prefetch bằng một. Nhờ đó payment không bị xếp sau backlog order trong cùng queue. Các queue vẫn dùng chung CPU và cơ sở dữ liệu, nên đây chưa phải cô lập hoàn toàn tài nguyên.

## Slide 13 — Transactional Outbox (70 giây, A)

Đây là luồng quan trọng nhất. Gateway ghi task, thông tin chống trùng, thông báo tiếp nhận và các dòng outbox trong một transaction. Sau commit, dispatcher mới publish tham chiếu đến RabbitMQ. Worker claim task bằng lease, gọi handler, rồi lưu kết quả và thông báo cuối trong một transaction khác. Chỉ sau commit worker mới ack. Notifier gửi kết quả đã lưu, ghi lại mã message của từng chunk thành công rồi hoàn tất trạng thái giao tin. Nếu dispatcher mất kết nối sau publication, message có thể lặp; mã tham chiếu và điều kiện claim giúp tránh ghi kết quả trùng. Các cơ chế này phối hợp với nhau, không phải chỉ cần bật durable là đủ.

## Slide 14 — Lease và phục hồi (60 giây, A)

Khi worker nhận quyền xử lý, cơ sở dữ liệu cấp token và thời hạn lease. Muốn lưu kết quả, worker phải chứng minh token còn đúng và chưa quá hạn. Recovery có thể xử lý lease đã hết hạn, trong khi worker cũ quay lại không được ghi đè kết quả mới. Ngân sách retry cho tác vụ và thông báo là độc lập. Những quy tắc này có test trên PostgreSQL thật; fake trong bộ test offline chỉ kiểm tra logic của caller. Nhóm chưa chạy lại tình huống cưỡng bức dừng dịch vụ trong phiên demo này và không khẳng định ảnh chụp giao diện chứng minh được crash recovery.

## Slide 15 — Telegram và demo (120 giây, B)

Ảnh bên trái do người dùng cung cấp, thể hiện kết quả news với tiêu đề, đường dẫn BBC và bản tóm tắt tiếng Việt. Ảnh chỉ chụp các mục đầu của bản tin. Khi đối chiếu mã task b071adb9 trong dashboard, tác vụ có trạng thái completed và delivery delivered. Ảnh bên phải thể hiện danh mục và kiểm tra cú pháp đặt hàng. Em sẽ demo thêm một yêu cầu hợp lệ, sau đó mở dashboard để đối chiếu mã task. Cần kiểm tra riêng computation và delivery vì completed không tự động có nghĩa thông báo đã đến Telegram. Nguồn BBC vẫn có thể thiếu ở những chủ đề khác. Thanh toán trong hệ thống là ghi nhận mô phỏng, không xác thực giao dịch ngân hàng.

## Slide 16 — Giám sát (50 giây, B)

RabbitMQ Management cho thấy sáu queue và các chỉ số Ready, Unacked cùng tốc độ message. Dashboard kết hợp trạng thái PostgreSQL, queue và heartbeat, cập nhật qua SSE khoảng hai giây một lần. Queue trống có thể là do worker đã xử lý nhanh, không có nghĩa yêu cầu chưa từng được nhận. Task và notification trong cơ sở dữ liệu mới cho biết kết quả đã lưu và giao tin ra sao. Nếu muốn xem nội dung chi tiết, phải chọn một hội thoại ở tab lịch sử. Các ảnh chụp là quan sát tại một thời điểm, không phải phép đo tải.

## Slide 17 — Kiểm thử (60 giây, A)

Lần kiểm tra này có 347 test offline đạt, lint và format đều đạt, hai test frontend đạt. Nhóm chạy riêng 27 test tích hợp nền tảng và năm test e2e tích hợp đã có, đều đạt; hai test dừng dịch vụ được bỏ qua để giữ bot hoạt động. Ngoài ra có một test hồi quy local chưa được Git theo dõi đang thất bại. Test này yêu cầu trì hoãn bền vững khi thông báo cuối đến trước thông báo tiếp nhận đang retry; code hiện tại trả RETRY_LATER. Vì vậy nhóm ghi nhận đây là vấn đề còn mở, không trình bày toàn bộ kiểm thử là xanh và không dùng test có provider fake để khẳng định AI hoặc Telegram thật luôn sẵn sàng.

## Slide 18 — Đánh giá (50 giây, A)

Bảng này so sánh cách tổ chức xử lý, không phải kết quả benchmark hai hệ thống. Xử lý trực tiếp làm thời gian phản hồi phụ thuộc thời gian handler. Với pipeline hiện tại, việc tiếp nhận và thực thi được tách ra sau commit. Queue riêng giúp tách backlog các loại tác vụ, outbox giữ ý định publication, notifier giúp lỗi gửi tin không phải gọi lại AI đã lưu. Những lợi ích này còn phụ thuộc thiết kế PostgreSQL, retry và chống trùng. Nhóm chưa có số liệu tải 200 lệnh hoặc bảo đảm exactly-once với dịch vụ ngoài.

## Slide 19 — Kết luận (40 giây, B)

Nhóm đã xây dựng được pipeline xử lý tác vụ có lưu trạng thái, định tuyến qua RabbitMQ và gửi Telegram độc lập. Điểm học được là phải thiết kế transaction, ack, chống trùng và khả năng quan sát cùng nhau. Giới hạn hiện tại gồm một máy, thanh toán mô phỏng, PDF không OCR, nguồn BBC có thể thiếu và vấn đề thứ tự thông báo trong test hồi quy. Hướng tiếp theo là giải quyết vấn đề delivery trước, sau đó đánh giá cụm Quorum, giám sát và mở rộng worker bằng số liệu tải thực tế.

## Slide 20 — Kết thúc (15 giây, B)

Phần trình bày của nhóm em đến đây là kết thúc. Nhóm xin cảm ơn Thầy/Cô đã theo dõi và mong nhận được câu hỏi, góp ý về thiết kế cũng như cách kiểm chứng hệ thống.

## Slide 21 — Phụ lục A: mã nguồn và dữ liệu

Domain chỉ phụ thuộc thư viện chuẩn và domain. Application định nghĩa port và use case, không nhập adapter hoặc bootstrap. Bootstrap lắp ghép PostgreSQL, RabbitMQ, Telegram và AI. Các bảng lưu task, attempt, notification, chunk, outbox, update chống trùng, rate gate và heartbeat. Dữ liệu thương mại được biểu diễn trong task, chưa có bộ bảng đơn hàng, kho và đối soát độc lập. Sơ đồ này là mức khái quát, không thay thế migration và model trong mã nguồn.

## Slide 22 — Phụ lục B: cách chạy

Đồng bộ dependency theo lockfile, bật PostgreSQL và RabbitMQ, áp dụng migration, khai báo topology rồi chạy bot và dashboard. Giữ nguyên file .env riêng, không đưa token lên slide hoặc Git. Chỉ chạy một polling instance cho một token và không chạy polling cùng webhook. Khi demo, không xóa volume hoặc purge queue để làm trống giao diện. Dashboard tại 127.0.0.1:8080 là công cụ quản trị local, chưa có cơ chế triển khai truy cập công khai.

## Slide 23 — Phụ lục C: phân công

Thành viên A phụ trách PostgreSQL, broker, outbox, recovery và hạ tầng. Thành viên B phụ trách Telegram, use case, AI, worker và notifier. Hai bên phối hợp ở port, schema message, bootstrap và kiểm thử tích hợp. Con số 31 điểm là ước lượng phân chia công việc trong kế hoạch, không phải số commit hoặc bằng chứng khối lượng thực tế. Các thay đổi hợp đồng dùng một người chỉnh sửa chính và cả hai cùng review.

## Slide 24 — Phụ lục D: giới hạn

Giá trị trên slide là mặc định trong code. Timeout AI là 60 giây trong lease 90 giây, timeout Telegram là 20 giây trong lease 90 giây. Mỗi luồng có ngân sách ba lần thử; thời gian chờ cơ sở là năm rồi ba mươi giây, cộng jitter hoặc retry hint. Rate gate mặc định là 0,04 giây toàn bot và một giây mỗi chat. Kích thước envelope thay đổi theo metadata, không có bảo đảm cố định 200 byte. Cấu hình triển khai thực tế có thể ghi đè các giá trị mặc định này.

## Runbook demo hai phút

1. Mở sẵn bot và hai tab trình duyệt: dashboard và RabbitMQ Management. Chọn hội thoại trong dashboard trước khi bắt đầu.
2. Gửi `Giải thích RabbitMQ trong hai câu.` Chờ phản hồi tiếp nhận và kết quả, mở task mới trong dashboard. Không gửi liên tục dưới một giây.
3. Gửi `/dathang` để minh họa danh mục. Giải thích đây là hướng dẫn, không tăng bộ đếm task.
4. Gửi `/dathang A | 2 | Demo CS420 | 0901234567 | Dia chi demo | COD`. Dùng toàn bộ dữ liệu demo, không dùng SĐT hay địa chỉ thật.
5. Sao chép UUID vào `/status <UUID>`; kiểm tra computation và delivery. Mở inspector nếu cần thấy attempt và chunk.
6. Với `/news technology`, giải thích trước rằng nguồn BBC có thể không đủ. Nếu thiếu nguồn, trình bày thông báo thực tế thay vì nói đã có năm bài.
7. Không thực hiện dừng worker, broker hoặc DB ngay trong demo chính. Cần kịch bản riêng nếu muốn trình diễn recovery.

## Câu hỏi dự kiến

**Vì sao có PostgreSQL rồi vẫn cần RabbitMQ?** PostgreSQL giữ sự thật bền vững và transaction. RabbitMQ định tuyến, đệm công việc và giao cho consumer. Outbox nối hai cơ chế mà không giả định một transaction bao trùm cả hai.

**Publisher confirm có chứng minh task hoàn tất?** Không. Confirm và consumer ack là hai cơ chế độc lập. Xem task và notification đã commit để đánh giá nghiệp vụ.

**Có exactly-once không?** Không bảo đảm với HTTP bên ngoài. Nếu lời gọi thành công nhưng mất phản hồi trước khi lưu, lần thử sau có thể lặp AI hoặc gửi Telegram.

**Vì sao không thấy `/start` hoặc lệnh sai trên dashboard?** Dashboard đọc các task đã lưu, không lưu toàn bộ transcript Telegram. Phản hồi hướng dẫn có thể có notification nhưng không có task.

**Task news completed nhưng không có năm bài?** Handler đã hoàn tất bằng thông báo không đủ nguồn. Đây là hoàn tất thực thi, không chứng minh yêu cầu thông tin đã được đáp ứng đủ năm bài.

**Prefetch một nghĩa là một worker chỉ chạy một việc?** Một message chưa ack trên từng channel. Runtime có nhiều channel theo queue và có thể có nhiều tiến trình worker.

**Có Quorum và ngân hàng thật chưa?** Chưa. Các queue quan sát được là classic durable trên một broker. Payment là mô phỏng ghi nhận, không tích hợp xác thực ngân hàng.

**Test hồi quy lỗi nghĩa là gì?** Điều kiện thứ tự thông báo chưa có cơ chế trì hoãn bền vững như test local yêu cầu. Cần sửa và chạy lại đúng ca này trước khi tuyên bố bảo đảm chống kẹt hàng đợi trong tình huống đó.

## Nguồn kỹ thuật

- [Publisher confirms và consumer acknowledgements](https://www.rabbitmq.com/docs/confirms)
- [Quorum queues](https://www.rabbitmq.com/docs/quorum-queues)
- [Native AMQP 1.0 trong RabbitMQ 4.0](https://www.rabbitmq.com/blog/2024/08/05/native-amqp)
- Mã nguồn, migration, test và kết quả chạy local được đối chiếu trong `REVIEW_SLIDE_VA_HE_THONG.md`.
