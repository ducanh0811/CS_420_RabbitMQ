"""Warranty, cancellation, refund, and virtual AI FAQ support handler."""

import asyncio

from ai_task_assistant.application.ports.ai import ExecutionConfig, GeneratedText
from ai_task_assistant.domain.commerce import (
    WarrantyAction,
    WarrantyPayload,
    match_warranty_faq,
)
from ai_task_assistant.domain.tasks import TaskKind


class WarrantyHandler:
    kind = TaskKind.WARRANTY

    def __init__(self, *, delay_seconds: float = 0.0) -> None:
        if delay_seconds < 0:
            raise ValueError("Delay cannot be negative")
        self._delay = delay_seconds

    async def handle(self, text: str, *, config: ExecutionConfig) -> GeneratedText:
        if config.prompt_version != "v1":
            raise ValueError("Warranty handler requires prompt version v1")
        request = WarrantyPayload.decode(text)
        if self._delay > 0:
            await asyncio.sleep(self._delay)

        short_id = str(request.order_id)[:8].upper()
        reason_line = f"\n- Ghi chú khách hàng: {request.note}" if request.note else ""

        if request.action == WarrantyAction.CANCEL:
            body = (
                "ĐÃ GHI NHẬN YÊU CẦU HỦY ĐƠN HÀNG\n"
                f"- Mã yêu cầu: CAN-{short_id}\n"
                f"- Mã đơn hàng: {request.order_id}\n"
                f"- SĐT đặt hàng: {request.phone}{reason_line}\n"
                "- Trạng thái: Đã tiếp nhận hủy đơn hàng."
            )
        elif request.action == WarrantyAction.REFUND:
            body = (
                "ĐÃ GHI NHẬN YÊU CẦU HOÀN TIỀN\n"
                f"- Mã phiếu hoàn tiền: REF-{short_id}\n"
                f"- Mã đơn hàng: {request.order_id}\n"
                f"- SĐT đặt hàng: {request.phone}{reason_line}\n"
                "- Dự kiến xử lý: 3-5 ngày làm việc sau khi xác minh đơn hàng."
            )
        else:
            faq_answer = match_warranty_faq(request.note)
            body = (
                "NHÂN VIÊN AI BẢO HÀNH — TIẾP NHẬN HỖ TRỢ\n"
                f"- Mã phiếu bảo hành: WRT-{short_id}\n"
                f"- Mã đơn hàng: {request.order_id}\n"
                f"- SĐT đặt hàng: {request.phone}{reason_line}\n"
                f"- Tư vấn từ nhân viên AI ảo: {faq_answer}"
            )
        return GeneratedText(text=body)
