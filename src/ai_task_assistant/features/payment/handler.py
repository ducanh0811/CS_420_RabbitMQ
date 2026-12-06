"""Payment confirmation handler executed asynchronously via RabbitMQ."""

import asyncio

from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText
from ai_task_assistant.domain.commerce import PaymentMethod, PaymentPayload
from ai_task_assistant.domain.tasks import TaskKind


class PaymentHandler:
    kind = TaskKind.PAYMENT

    def __init__(self, *, delay_seconds: float = 0.0) -> None:
        if delay_seconds < 0:
            raise ValueError("Delay cannot be negative")
        self._delay = delay_seconds

    async def handle(self, text: str, *, config: ExecutionConfig) -> GeneratedText:
        if config.prompt_version != "v1":
            raise ValueError("Payment handler requires prompt version v1")
        payment = PaymentPayload.decode(text)
        if self._delay > 0:
            await asyncio.sleep(self._delay)

        ref_code = f"PAY-{str(payment.order_id)[:8].upper()}"
        if payment.method == PaymentMethod.BANK_TRANSFER:
            body = (
                "XÁC NHẬN THANH TOÁN THÀNH CÔNG\n"
                f"- Mã đơn hàng: {payment.order_id}\n"
                f"- SĐT xác thực: {payment.phone}\n"
                "- Trạng thái: Đã Chuyển Khoản (đã ghi nhận thanh toán)\n"
                f"- Mã tham chiếu: {ref_code}"
            )
        else:
            body = (
                "XÁC NHẬN HÌNH THỨC THANH TOÁN COD\n"
                f"- Mã đơn hàng: {payment.order_id}\n"
                f"- SĐT xác thực: {payment.phone}\n"
                "- Hình thức: COD (Thanh toán khi giao hàng)\n"
                f"- Mã tham chiếu: {ref_code}"
            )
        return GeneratedText(text=body)
