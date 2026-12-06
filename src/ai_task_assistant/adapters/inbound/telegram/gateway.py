"""Telegram intake: return only after a durable admission decision."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from ai_task_assistant.adapters.inbound.telegram.commands import parse_command
from ai_task_assistant.application.ports.documents import DocumentRejected, DocumentRequest
from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.application.tasks.queries import GetTaskStatus, ListTaskHistory
from ai_task_assistant.application.tasks.submit import AdmissionLimited, SubmitTask, utcnow
from ai_task_assistant.contracts.messages import NotificationMessage
from ai_task_assistant.domain.commerce import (
    OrderPayload,
    PaymentMethod,
    PaymentPayload,
    WarrantyAction,
    WarrantyPayload,
    encode_inline_keyboard,
    format_catalog_text,
    normalize_phone,
    parse_order_command,
    parse_payment_method,
    parse_warranty_action,
)
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import Task, TaskKind, TaskStatus

HELP = (
    "Nhắn trực tiếp để trò chuyện; bot nhớ các lượt gần đây trong cùng hội thoại. "
    "Gửi TXT/MD/PDF kèm caption /summarize hoặc reply /summarize vào file. "
    "Dùng /news <chủ đề> để tóm tắt 5 bài BBC News có nguồn. "
    "Dùng /dathang để xem danh sách Sản Phẩm A-H và đặt hàng, "
    "/thanhtoan <mã_đơn> <SĐT> [da_chuyen_khoan|cod] để xác nhận thanh toán, "
    "/baohanh <SĐT> để tra cứu đơn và chọn hủy/hoàn tiền/liên hệ AI bảo hành. "
    "/ask <question> và /summarize <text> vẫn dùng được. "
    "Use /status <task UUID> to see computation and delivery status, "
    "/history for your latest ten tasks, and /help for these instructions. "
    "Commands are available in private chats."
)


def valid_update(update: object) -> bool:
    return (
        isinstance(update, dict)
        and type(update.get("update_id")) is int
        and update["update_id"] >= 0
        and ("message" not in update or isinstance(update["message"], dict))
        and ("callback_query" not in update or isinstance(update["callback_query"], dict))
    )


class TelegramGateway:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        bot_id: int,
        bot_username: str,
        submit: SubmitTask,
        max_input_chars: int = 12000,
        admission_interval_seconds: float = 1,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        if bot_id <= 0 or not bot_username or max_input_chars <= 0:
            raise ValueError("Bot identity and positive input limit are required")
        if admission_interval_seconds < 0:
            raise ValueError("Admission interval cannot be negative")
        self.uow_factory = uow_factory
        self.bot_id = bot_id
        self.bot_username = bot_username
        self.submit = submit
        self.max_input_chars = max_input_chars
        self.clock = clock

    async def handle(self, update: dict) -> None:
        if not valid_update(update):
            raise ValueError("Invalid Telegram update envelope")
        update_id = update["update_id"]
        # Avoid fresh queries for a durable duplicate, including no-task updates.
        async with self.uow_factory() as uow:
            if await uow.updates.contains(bot_id=self.bot_id, update_id=update_id):
                return
        callback_query = update.get("callback_query")
        if isinstance(callback_query, dict):
            chat_id, reply = await self._handle_callback_query(callback_query, update_id=update_id)
            if reply is None and chat_id is not None:
                return
            await self._reserve_reply(update_id, chat_id=chat_id, text=reply)
            return
        message = update.get("message")
        chat_id = None
        reply = None
        if isinstance(message, dict):
            chat = message.get("chat")
            sender = message.get("from")
            if (
                isinstance(chat, dict)
                and chat.get("type") == "private"
                and type(chat.get("id")) is int
                and isinstance(sender, dict)
                and type(sender.get("id")) is int
                and not sender.get("is_bot", False)
            ):
                chat_id = chat["id"]
                user_id = sender["id"]
                text = message.get("text", message.get("caption", ""))
                if isinstance(text, str):
                    command = parse_command(text, bot_username=self.bot_username)
                    if command is not None:
                        document = message.get("document")
                        replied = message.get("reply_to_message")
                        if command.name == "summarize" and isinstance(replied, dict):
                            document = document or replied.get("document")
                        file_version = None
                        argument = command.argument
                        name = command.name
                        if document is not None and (name == "summarize" or not text.strip()):
                            try:
                                argument = self._document(document).encode()
                            except DocumentRejected as error:
                                await self._reserve_reply(
                                    update_id, chat_id=chat_id, text=str(error)
                                )
                                return
                            name, file_version = "summarize", "file-v1"
                        if name in ("ask", "summarize", "news"):
                            if not argument:
                                reply = (
                                    "Attach TXT/MD/PDF with /summarize in the caption, "
                                    "or reply /summarize to a file."
                                    if name == "summarize"
                                    else f"Usage: /{name} <text>."
                                )
                            elif len(argument) > self.max_input_chars:
                                reply = f"Input must be at most {self.max_input_chars} characters."
                            else:
                                try:
                                    await self.submit.execute(
                                        bot_id=self.bot_id,
                                        update_id=update_id,
                                        user_id=user_id,
                                        chat_id=chat_id,
                                        kind=TaskKind(name),
                                        input_text=argument,
                                        prompt_version=file_version,
                                    )
                                except AdmissionLimited:
                                    reply = "Please wait before submitting another task."
                                else:
                                    return
                        elif name in ("dathang", "thanhtoan", "baohanh"):
                            reply = await self._handle_commerce(
                                name,
                                argument,
                                update_id=update_id,
                                user_id=user_id,
                                chat_id=chat_id,
                            )
                            if reply is None:
                                return
                        else:
                            reply = await self._reply(
                                command.name, command.argument, user_id=user_id, chat_id=chat_id
                            )
                else:
                    reply = "Please send a text command. " + HELP
        await self._reserve_reply(update_id, chat_id=chat_id, text=reply)

    @staticmethod
    def _document(document: object) -> DocumentRequest:
        if not isinstance(document, dict):
            raise DocumentRejected("Please attach a TXT, MD or PDF file.")
        filename = document.get("file_name")
        if not isinstance(filename, str) or Path(filename).suffix.lower() not in {
            ".txt",
            ".md",
            ".markdown",
            ".pdf",
        }:
            raise DocumentRejected("Supported files: TXT, Markdown and textual PDF.")
        size = document.get("file_size")
        if size is not None and (type(size) is not int or not 0 < size <= 5 * 1024 * 1024):
            raise DocumentRejected("Document must be nonempty and at most 5 MiB.")
        return DocumentRequest(file_id=document.get("file_id"), filename=filename)

    async def _handle_commerce(
        self,
        name: str,
        argument: str,
        *,
        update_id: int,
        user_id: int,
        chat_id: int,
    ) -> str | None:
        if name == "dathang":
            if not argument:
                return format_catalog_text()
            try:
                payload = parse_order_command(argument)
            except ValueError as error:
                return str(error)
            return await self._submit_commerce(
                update_id=update_id,
                user_id=user_id,
                chat_id=chat_id,
                kind=TaskKind.ORDER,
                encoded=payload.encode(),
            )
        if name == "thanhtoan":
            return await self._handle_payment(
                argument, update_id=update_id, user_id=user_id, chat_id=chat_id
            )
        return await self._handle_warranty(
            argument, update_id=update_id, user_id=user_id, chat_id=chat_id
        )

    async def _submit_commerce(
        self,
        *,
        update_id: int,
        user_id: int,
        chat_id: int,
        kind: TaskKind,
        encoded: str,
    ) -> str | None:
        try:
            await self.submit.execute(
                bot_id=self.bot_id,
                update_id=update_id,
                user_id=user_id,
                chat_id=chat_id,
                kind=kind,
                input_text=encoded,
            )
        except AdmissionLimited:
            return "Please wait before submitting another task."
        return None

    async def _find_verified_order(
        self, order_id: UUID, phone: str, *, user_id: int, chat_id: int
    ) -> tuple[Task, OrderPayload] | None:
        async with self.uow_factory() as uow:
            task = await uow.tasks.get_owned(order_id, user_id=user_id, chat_id=chat_id)
        if task is None or task.kind != TaskKind.ORDER or task.status != TaskStatus.COMPLETED:
            return None
        try:
            order = OrderPayload.decode(task.input_text)
        except (ValueError, KeyError):
            return None
        if order.phone != phone:
            return None
        return task, order

    async def _handle_callback_query(
        self, callback: dict, *, update_id: int
    ) -> tuple[int | None, str | None]:
        sender = callback.get("from")
        message = callback.get("message")
        data = callback.get("data")
        if not (
            isinstance(sender, dict)
            and type(sender.get("id")) is int
            and not sender.get("is_bot", False)
            and isinstance(message, dict)
            and isinstance(message.get("chat"), dict)
            and message["chat"].get("type") == "private"
            and type(message["chat"].get("id")) is int
            and isinstance(data, str)
        ):
            return None, None
        user_id = sender["id"]
        chat_id = message["chat"]["id"]
        parts = data.split(":")
        if len(parts) != 3:
            return chat_id, "Tùy chọn không hợp lệ."
        prefix, action_code, raw_order_id = parts
        try:
            order_id = UUID(raw_order_id)
        except ValueError:
            return chat_id, "Mã đơn hàng không hợp lệ."
        async with self.uow_factory() as uow:
            task = await uow.tasks.get_owned(order_id, user_id=user_id, chat_id=chat_id)
        if task is None or task.kind != TaskKind.ORDER or task.status != TaskStatus.COMPLETED:
            return chat_id, "Không tìm thấy đơn hàng hợp lệ thuộc tài khoản của bạn."
        try:
            order = OrderPayload.decode(task.input_text)
        except (ValueError, KeyError):
            return chat_id, "Dữ liệu đơn hàng không hợp lệ."

        if prefix == "pay" and action_code in {"ck", "cod"}:
            paid = await self._latest_payment_method(order_id, user_id=user_id, chat_id=chat_id)
            if paid == PaymentMethod.BANK_TRANSFER:
                return chat_id, f"Đơn hàng {order_id} đã được ghi nhận Đã Chuyển Khoản trước đó."
            method = PaymentMethod.BANK_TRANSFER if action_code == "ck" else PaymentMethod.COD
            payload = PaymentPayload(order_id=order_id, phone=order.phone, method=method)
            reply = await self._submit_commerce(
                update_id=update_id,
                user_id=user_id,
                chat_id=chat_id,
                kind=TaskKind.PAYMENT,
                encoded=payload.encode(),
            )
            return chat_id, reply

        if prefix == "wr" and action_code in {"huy", "hoantien", "lienhe"}:
            action = WarrantyAction(action_code)
            payload = WarrantyPayload(order_id=order_id, phone=order.phone, action=action)
            reply = await self._submit_commerce(
                update_id=update_id,
                user_id=user_id,
                chat_id=chat_id,
                kind=TaskKind.WARRANTY,
                encoded=payload.encode(),
            )
            return chat_id, reply

        return chat_id, "Tùy chọn không được hỗ trợ."

    async def _latest_payment_method(
        self, order_id: UUID, *, user_id: int, chat_id: int
    ) -> PaymentMethod | None:
        async with self.uow_factory() as uow:
            recent = await uow.tasks.history(user_id=user_id, chat_id=chat_id, limit=50)
        for item in recent:
            if item.kind != TaskKind.PAYMENT or item.status != TaskStatus.COMPLETED:
                continue
            try:
                payment = PaymentPayload.decode(item.input_text)
            except (ValueError, KeyError):
                continue
            if payment.order_id == order_id:
                return payment.method
        return None

    async def _handle_payment(
        self, argument: str, *, update_id: int, user_id: int, chat_id: int
    ) -> str | None:
        parts = argument.split()
        if len(parts) < 2:
            return (
                "Cú pháp thanh toán:\n"
                "/thanhtoan <mã_đơn_UUID> <SĐT> [da_chuyen_khoan | cod]\n"
                "Ví dụ: /thanhtoan <UUID> 0901234567 da_chuyen_khoan"
            )
        try:
            order_id = UUID(parts[0])
        except ValueError:
            return "Mã đơn hàng không hợp lệ (cần đúng UUID đơn hàng từ /dathang)."
        try:
            phone = normalize_phone(parts[1])
        except ValueError as error:
            return str(error)
        verified = await self._find_verified_order(
            order_id, phone, user_id=user_id, chat_id=chat_id
        )
        if verified is None:
            return (
                "Không tìm thấy đơn hàng hoàn tất khớp với mã đơn và số điện thoại này. "
                "Vui lòng kiểm tra lại mã đơn UUID và SĐT đã dùng khi /dathang."
            )
        _, order = verified
        paid = await self._latest_payment_method(order_id, user_id=user_id, chat_id=chat_id)
        if paid == PaymentMethod.BANK_TRANSFER:
            return f"Đơn hàng {order_id} đã được ghi nhận Đã Chuyển Khoản trước đó."
        if len(parts) == 2:
            text = (
                f"Đơn hàng {order_id} ({order.product.name} x {order.quantity} — "
                f"{order.total_vnd:,}đ, SĐT: {phone}).\n"
                "Nhấn nút bên dưới hoặc gửi lệnh để xác nhận thanh toán:\n"
                f"1. Đã Chuyển Khoản: /thanhtoan {order_id} {phone} da_chuyen_khoan\n"
                f"2. COD (Thanh toán khi giao hàng): /thanhtoan {order_id} {phone} cod"
            )
            return encode_inline_keyboard(
                text,
                [
                    [("Đã Chuyển Khoản", f"pay:ck:{order_id}")],
                    [("COD (Thanh toán khi giao hàng)", f"pay:cod:{order_id}")],
                ],
            )
        try:
            method = parse_payment_method(" ".join(parts[2:]), allow_pay_later=False)
        except ValueError as error:
            return str(error)
        payload = PaymentPayload(order_id=order_id, phone=phone, method=method)
        return await self._submit_commerce(
            update_id=update_id,
            user_id=user_id,
            chat_id=chat_id,
            kind=TaskKind.PAYMENT,
            encoded=payload.encode(),
        )

    async def _handle_warranty(
        self, argument: str, *, update_id: int, user_id: int, chat_id: int
    ) -> str | None:
        parts = argument.split(maxsplit=3)
        if not parts:
            return (
                "Vui lòng cung cấp số điện thoại đã đặt hàng để tra cứu đơn bảo hành:\n"
                "/baohanh <SĐT>\n"
                "Ví dụ: /baohanh 0901234567"
            )
        try:
            phone = normalize_phone(parts[0])
        except ValueError as error:
            return str(error)
        if len(parts) == 1:
            async with self.uow_factory() as uow:
                recent = await uow.tasks.history(user_id=user_id, chat_id=chat_id, limit=50)
            payments_by_order: dict[UUID, PaymentMethod] = {}
            for item in recent:
                if item.kind != TaskKind.PAYMENT or item.status != TaskStatus.COMPLETED:
                    continue
                try:
                    payment = PaymentPayload.decode(item.input_text)
                except (ValueError, KeyError):
                    continue
                payments_by_order.setdefault(payment.order_id, payment.method)
            matched: list[tuple[Task, OrderPayload]] = []
            for item in recent:
                if item.kind != TaskKind.ORDER or item.status != TaskStatus.COMPLETED:
                    continue
                try:
                    order = OrderPayload.decode(item.input_text)
                except (ValueError, KeyError):
                    continue
                if order.phone == phone:
                    matched.append((item, order))
            if not matched:
                return (
                    f"Không tìm thấy đơn hàng hoàn tất nào gắn với SĐT {phone}. "
                    "Vui lòng đặt hàng bằng /dathang trước khi yêu cầu bảo hành."
                )
            lines = [f"Tìm thấy {len(matched)} đơn hàng của SĐT {phone}:"]
            for task, order in matched[:5]:
                effective_method = payments_by_order.get(task.id, order.payment_method)
                if effective_method == PaymentMethod.BANK_TRANSFER and task.id in payments_by_order:
                    pay_label = "Đã Chuyển Khoản"
                elif effective_method == PaymentMethod.COD:
                    pay_label = "COD (Thanh toán khi giao hàng)"
                else:
                    pay_label = "Chờ thanh toán"
                lines.append(
                    f"- Mã đơn: {task.id} | {order.product.name} x {order.quantity} "
                    f"({order.total_vnd:,}đ, {pay_label})"
                )
            sample_id = matched[0][0].id
            lines.append("")
            lines.append("Chọn 1 trong 3 yêu cầu bảo hành (nhấn nút hoặc gửi lệnh):")
            lines.append(f"1. Hủy đơn: /baohanh {phone} {sample_id} huy [lý do]")
            lines.append(f"2. Hoàn tiền: /baohanh {phone} {sample_id} hoantien [lý do]")
            lines.append(
                f"3. Liên hệ nhân viên AI gửi bảo hành: "
                f"/baohanh {phone} {sample_id} lienhe <câu hỏi/lỗi>"
            )
            return encode_inline_keyboard(
                "\n".join(lines),
                [
                    [
                        ("Hủy đơn", f"wr:huy:{sample_id}"),
                        ("Hoàn tiền", f"wr:hoantien:{sample_id}"),
                    ],
                    [("Liên hệ nhân viên AI bảo hành", f"wr:lienhe:{sample_id}")],
                ],
            )
        if len(parts) < 3:
            return (
                "Cú pháp yêu cầu bảo hành:\n"
                "/baohanh <SĐT> <mã_đơn_UUID> <huy | hoantien | lienhe> [nội dung]"
            )
        try:
            order_id = UUID(parts[1])
        except ValueError:
            return "Mã đơn hàng không hợp lệ (cần đúng UUID đơn hàng)."
        try:
            action = parse_warranty_action(parts[2])
        except ValueError as error:
            return str(error)
        verified = await self._find_verified_order(
            order_id, phone, user_id=user_id, chat_id=chat_id
        )
        if verified is None:
            return (
                "Không tìm thấy đơn hàng hoàn tất khớp với mã đơn và số điện thoại này "
                "để tiếp nhận yêu cầu bảo hành."
            )
        note = parts[3].strip() if len(parts) == 4 else ""
        payload = WarrantyPayload(order_id=order_id, phone=phone, action=action, note=note)
        return await self._submit_commerce(
            update_id=update_id,
            user_id=user_id,
            chat_id=chat_id,
            kind=TaskKind.WARRANTY,
            encoded=payload.encode(),
        )

    async def _reply(self, name: str, argument: str, *, user_id: int, chat_id: int) -> str:
        if name in ("help", "start") and not argument:
            return HELP
        if name == "history" and not argument:
            tasks = await ListTaskHistory(self.uow_factory).execute(
                user_id=user_id, chat_id=chat_id
            )
            return (
                "\n".join(f"{t.id} {t.kind.value}: {t.status.value}" for t in tasks)
                or "No tasks yet."
            )
        if name == "status":
            try:
                task_id = UUID(argument)
            except ValueError:
                return "Usage: /status <task UUID>."
            view = await GetTaskStatus(self.uow_factory).execute(
                task_id, user_id=user_id, chat_id=chat_id
            )
            if view is None:
                return "Task not found."
            delivery = ", ".join(f"{n.ordinal}: {n.status.value}" for n in view.notifications)
            return f"Task {view.task.id}: {view.task.status.value}. Delivery: {delivery or 'none'}."
        return "Unknown command or invalid arguments. " + HELP

    async def _reserve_reply(
        self, update_id: int, *, chat_id: int | None, text: str | None
    ) -> None:
        now = self.clock()
        async with self.uow_factory() as uow:
            if not await uow.updates.reserve(bot_id=self.bot_id, update_id=update_id):
                await uow.rollback()
                return
            if chat_id is not None and text is not None:
                notification = Notification(
                    id=uuid4(), task_id=None, chat_id=chat_id, text=text, ordinal=0
                )
                await uow.notifications.add(notification)
                await uow.outbox.add(
                    NotificationMessage(
                        message_id=uuid4(),
                        correlation_id=notification.id,
                        created_at=now,
                        notification_id=notification.id,
                    ),
                    available_at=now,
                )
            await uow.commit()
