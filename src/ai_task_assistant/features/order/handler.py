"""Order confirmation handler executed asynchronously via RabbitMQ."""

import asyncio

from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText
from ai_task_assistant.domain.commerce import OrderPayload, PaymentMethod
from ai_task_assistant.domain.tasks import TaskKind


class OrderHandler:
    kind = TaskKind.ORDER

    def __init__(self, *, delay_seconds: float = 0.0) -> None:
        if delay_seconds < 0:
            raise ValueError("Delay cannot be negative")
        self._delay = delay_seconds

    async def handle(self, text: str, *, config: ExecutionConfig) -> GeneratedText:
        if config.prompt_version != "v1":
            raise ValueError("Order handler requires prompt version v1")
        order = OrderPayload.decode(text)
        if self._delay > 0:
            await asyncio.sleep(self._delay)

        order_id_text = str(order.order_id) if order.order_id is not None else "<mã_đơn_UUID>"
        order_id_line = f"- Mã đơn hàng: {order.order_id}\n" if order.order_id is not None else ""

        if order.payment_method == PaymentMethod.COD:
            payment_line = "Hình thức thanh toán: COD (Thanh toán khi giao hàng)."
            status_target = str(order.order_id) if order.order_id is not None else "<UUID>"
            next_step = (
                f"Đơn hàng đã sẵn sàng giao. Dùng mã đơn {order_id_text} "
                f"để tra cứu /status {status_target} hoặc yêu cầu /baohanh {order.phone}."
            )
        elif order.payment_method == PaymentMethod.BANK_TRANSFER:
            payment_line = "Hình thức thanh toán: Thanh toán chuyển khoản (Chờ xác nhận)."
            next_step = (
                f"Sau khi chuyển khoản, gửi: /thanhtoan {order_id_text} "
                f"{order.phone} da_chuyen_khoan (hoặc đổi sang cod)."
            )
        else:
            payment_line = "Hình thức thanh toán: Thanh toán sau (Chưa chọn COD/Chuyển khoản)."
            next_step = (
                f"Khách có thể thanh toán sau bằng: /thanhtoan {order_id_text} "
                f"{order.phone} da_chuyen_khoan (hoặc chọn cod)."
            )

        summary = (
            "ĐẶT HÀNG THÀNH CÔNG\n"
            f"{order_id_line}"
            f"- Sản phẩm: {order.product.name} (Mã {order.product_code}) x {order.quantity}\n"
            f"- Đơn giá: {order.product.price_vnd:,}đ | Thành tiền: {order.total_vnd:,}đ\n"
            f"- Người nhận: {order.customer_name}\n"
            f"- SĐT: {order.phone}\n"
            f"- Địa chỉ: {order.address}\n"
            f"- {payment_line}\n"
            f"{next_step}"
        )
        return GeneratedText(text=summary)
