"""Offline unit tests for /dathang, /thanhtoan, and /baohanh workflows and concurrency."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import httpx
import pytest

from ai_task_assistant.adapters.inbound.telegram.gateway import TelegramGateway
from ai_task_assistant.application.tasks.submit import SubmitTask
from ai_task_assistant.bootstrap.bot import build_gateway, build_worker
from ai_task_assistant.bootstrap.settings import Settings
from ai_task_assistant.contracts.messages import TaskMessage
from ai_task_assistant.domain.commerce import (
    PRODUCT_CATALOG,
    PaymentMethod,
    WarrantyAction,
    match_warranty_faq,
    normalize_phone,
    parse_order_command,
)
from ai_task_assistant.domain.tasks import TaskKind, TaskStatus
from tests.fakes.storage import MemoryStore, MemoryUnitOfWork
from tests.unit.test_execution import envelope


def _update(update_id: int, text: str, *, user_id: int = 101, chat_id: int = 202) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "from": {"id": user_id},
            "chat": {"id": chat_id, "type": "private"},
            "text": text,
        },
    }


def _make_gateway(store: MemoryStore) -> TelegramGateway:
    def factory():
        return MemoryUnitOfWork(store)

    return TelegramGateway(
        factory,
        bot_id=1,
        bot_username="shopbot",
        submit=SubmitTask(factory, admission_interval_seconds=None),
    )


def test_catalog_contains_products_a_through_h():
    assert list(PRODUCT_CATALOG.keys()) == ["A", "B", "C", "D", "E", "F", "G", "H"]
    parsed = parse_order_command("Sản Phẩm C | 2 | Tran Van B | +84 901-234-567 | 12 Le Loi | COD")
    assert parsed.product_code == "C"
    assert parsed.quantity == 2
    assert parsed.phone == "0901234567"
    assert parsed.payment_method == PaymentMethod.COD


def test_phone_and_order_validation_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        normalize_phone("12345")
    with pytest.raises(ValueError):
        parse_order_command("Z | 1 | A | 0901234567 | Addr | COD")
    with pytest.raises(ValueError):
        parse_order_command("A | 0 | A | 0901234567 | Addr | COD")


def test_warranty_faq_answers_common_topics():
    assert "12 tháng" in match_warranty_faq("Sản phẩm bảo hành bao lâu?")
    assert "Trung tâm Bảo hành" in match_warranty_faq("Địa chỉ gửi bảo hành ở đâu?")
    assert "miễn phí" in match_warranty_faq("Bảo hành có tốn phí không?")


async def test_order_without_args_replies_catalog_without_enqueuing_task():
    store = MemoryStore()
    gateway = _make_gateway(store)

    await gateway.handle(_update(1, "/dathang"))

    assert len(store.tasks) == 0
    (notification,) = store.notifications.values()
    assert "Sản Phẩm A" in notification.text
    assert "Sản Phẩm H" in notification.text


async def test_full_order_payment_and_warranty_lifecycle():
    store = MemoryStore()

    def factory():
        return MemoryUnitOfWork(store)

    settings = Settings(_env_file=None)
    gateway = build_gateway(
        settings,
        factory,
        {"id": 1, "username": "shopbot"},
    )
    gateway.submit = SubmitTask(factory, admission_interval_seconds=None)

    # 1. Place order (pay later / bank transfer)
    await gateway.handle(
        _update(1, "/dathang B | 2 | Nguyen Van A | 0901234567 | 123 Le Loi, Q1 | CK")
    )
    (order_task,) = store.tasks.values()
    assert order_task.kind == TaskKind.ORDER
    order_msg = next(msg for msg, _ in store.outbox.values() if isinstance(msg, TaskMessage))
    assert order_msg.routing_key == "task.order.v1"

    async with httpx.AsyncClient() as http:
        worker = build_worker(settings, factory, http)
        await worker(envelope(order_task))

        completed_order = store.tasks[order_task.id]
        assert completed_order.status == TaskStatus.COMPLETED
        order_result = completed_order.result_text or ""
        assert "Sản Phẩm B" in order_result
        assert f"- Mã đơn hàng: {order_task.id}" in order_result
        assert f"/thanhtoan {order_task.id} 0901234567 da_chuyen_khoan" in order_result
        assert "<mã_đơn_UUID>" not in order_result

        # 2. Payment step 1: check order with wrong phone -> rejected, no payment task created
        await gateway.handle(_update(2, f"/thanhtoan {order_task.id} 0999999999 da_chuyen_khoan"))
        assert len(store.tasks) == 1

        # 3. Payment step 2: check order with right phone (no action) -> shows 2 options
        await gateway.handle(_update(3, f"/thanhtoan {order_task.id} 0901234567"))
        assert len(store.tasks) == 1
        latest_reply = list(store.notifications.values())[-1].text
        assert "da_chuyen_khoan" in latest_reply and "cod" in latest_reply

        # 4. Payment step 3: confirm "Đã Chuyển Khoản" -> enqueued on task.payment.v1
        await gateway.handle(_update(4, f"/thanhtoan {order_task.id} 0901234567 da_chuyen_khoan"))
        payment_task = next(t for t in store.tasks.values() if t.kind == TaskKind.PAYMENT)
        await worker(envelope(payment_task))
        assert store.tasks[payment_task.id].status == TaskStatus.COMPLETED
        assert "Đã Chuyển Khoản" in (store.tasks[payment_task.id].result_text or "")

        # 5. Warranty step 1: lookup by phone -> returns matching order + 3 options
        await gateway.handle(_update(5, "/baohanh 0901234567"))
        lookup_reply = list(store.notifications.values())[-1].text
        assert str(order_task.id) in lookup_reply
        assert "huy" in lookup_reply
        assert "hoantien" in lookup_reply
        assert "lienhe" in lookup_reply

        # 6. Warranty step 2: all 3 actions (huy, hoantien, lienhe AI FAQ)
        for idx, (action, detail, expected) in enumerate(
            [
                (WarrantyAction.CANCEL.value, "Đổi ý", "HỦY ĐƠN HÀNG"),
                (WarrantyAction.REFUND.value, "Nhầm mẫu", "HOÀN TIỀN"),
                (WarrantyAction.SUPPORT.value, "Bảo hành bao lâu?", "12 tháng"),
            ],
            start=6,
        ):
            await gateway.handle(
                _update(idx, f"/baohanh 0901234567 {order_task.id} {action} {detail}")
            )
            warranty_task = [t for t in store.tasks.values() if t.kind == TaskKind.WARRANTY][-1]
            await worker(envelope(warranty_task))
            done = store.tasks[warranty_task.id]
            assert done.status == TaskStatus.COMPLETED
            assert expected in (done.result_text or "")


async def test_warranty_rejects_unowned_or_missing_order():
    store = MemoryStore()
    gateway = _make_gateway(store)

    # Unknown phone lookup
    await gateway.handle(_update(1, "/baohanh 0912345678"))
    assert len(store.tasks) == 0
    assert "Không tìm thấy đơn hàng" in list(store.notifications.values())[-1].text

    # Unknown order UUID
    await gateway.handle(_update(2, f"/baohanh 0912345678 {uuid4()} huy"))
    assert len(store.tasks) == 0


async def test_concurrent_multi_user_orders_and_payments():
    store = MemoryStore()

    def factory():
        return MemoryUnitOfWork(store)

    settings = Settings(_env_file=None)
    gateway = _make_gateway(store)
    products = list(PRODUCT_CATALOG.keys())
    user_count = 24

    await asyncio.gather(
        *(
            gateway.handle(
                _update(
                    100 + i,
                    f"/dathang {products[i % len(products)]} | 1 | User {i} | "
                    f"090{i:07d} | Addr {i} | COD",
                    user_id=1000 + i,
                    chat_id=2000 + i,
                )
            )
            for i in range(user_count)
        )
    )
    assert len(store.tasks) == user_count
    order_tasks = list(store.tasks.values())

    async with httpx.AsyncClient() as http:
        worker = build_worker(settings, factory, http)
        await asyncio.gather(*(worker(envelope(task)) for task in order_tasks))

    assert all(store.tasks[t.id].status == TaskStatus.COMPLETED for t in order_tasks)
    assert all(
        f"- Mã đơn hàng: {t.id}" in (store.tasks[t.id].result_text or "")
        and f"/status {t.id}" in (store.tasks[t.id].result_text or "")
        for t in order_tasks
    )


async def test_inline_keyboard_callback_buttons_and_duplicate_payment_guard():
    import json

    from ai_task_assistant.adapters.outbound.telegram.client import TelegramClient
    from ai_task_assistant.domain.commerce import extract_inline_keyboard

    store = MemoryStore()

    def factory():
        return MemoryUnitOfWork(store)

    settings = Settings(_env_file=None)
    gateway = _make_gateway(store)

    # 1. Create and complete an order
    await gateway.handle(_update(1, "/dathang D | 1 | Le Thi C | 0912345678 | 45 Hai Ba Trung, Q1"))
    (order_task,) = store.tasks.values()
    async with httpx.AsyncClient() as http:
        worker = build_worker(settings, factory, http)
        await worker(envelope(order_task))
        pay_later_result = store.tasks[order_task.id].result_text or ""
        assert f"- Mã đơn hàng: {order_task.id}" in pay_later_result
        assert f"/thanhtoan {order_task.id} 0912345678 da_chuyen_khoan" in pay_later_result
        assert "<mã_đơn_UUID>" not in pay_later_result

        # 2. Request payment options -> includes inline keyboard buttons
        await gateway.handle(_update(2, f"/thanhtoan {order_task.id} 0912345678"))
        payment_prompt = list(store.notifications.values())[-1].text
        visible, markup = extract_inline_keyboard(payment_prompt)
        assert "Đã Chuyển Khoản" in visible
        assert markup is not None
        assert markup["inline_keyboard"][0][0]["callback_data"] == f"pay:ck:{order_task.id}"

        # Verify TelegramClient sends reply_markup cleanly without internal marker
        captured: list[dict] = []

        def respond(request):
            captured.append(json.loads(request.content))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as mock_http:
            msg_id = await TelegramClient(mock_http, "offline-token").send_text(
                chat_id=202, text=payment_prompt
            )
        assert msg_id == 77
        assert "\x1eKEYBOARD:" not in captured[0]["text"]
        assert captured[0]["reply_markup"]["inline_keyboard"][0][0]["text"] == "Đã Chuyển Khoản"

        # 3. Click "Đã Chuyển Khoản" button via callback_query
        await gateway.handle(
            {
                "update_id": 3,
                "callback_query": {
                    "id": "cb-1",
                    "from": {"id": 101},
                    "message": {"chat": {"id": 202, "type": "private"}},
                    "data": f"pay:ck:{order_task.id}",
                },
            }
        )
        payment_task = next(t for t in store.tasks.values() if t.kind == TaskKind.PAYMENT)
        await worker(envelope(payment_task))
        assert store.tasks[payment_task.id].status == TaskStatus.COMPLETED

        # 4. Duplicate click on "Đã Chuyển Khoản" is rejected cleanly
        await gateway.handle(
            {
                "update_id": 4,
                "callback_query": {
                    "id": "cb-2",
                    "from": {"id": 101},
                    "message": {"chat": {"id": 202, "type": "private"}},
                    "data": f"pay:ck:{order_task.id}",
                },
            }
        )
        assert len([t for t in store.tasks.values() if t.kind == TaskKind.PAYMENT]) == 1
        assert "đã được ghi nhận Đã Chuyển Khoản" in list(store.notifications.values())[-1].text

        # 5. Lookup /baohanh by phone shows live "Đã Chuyển Khoản" status + 3 inline buttons
        await gateway.handle(_update(5, "/baohanh 0912345678"))
        warranty_prompt = list(store.notifications.values())[-1].text
        w_visible, w_markup = extract_inline_keyboard(warranty_prompt)
        assert "Đã Chuyển Khoản" in w_visible
        assert w_markup is not None
        flat_callbacks = [
            btn["callback_data"] for row in w_markup["inline_keyboard"] for btn in row
        ]
        assert flat_callbacks == [
            f"wr:huy:{order_task.id}",
            f"wr:hoantien:{order_task.id}",
            f"wr:lienhe:{order_task.id}",
        ]

        # 6. Click "Liên hệ nhân viên AI bảo hành" button -> enqueues WARRANTY task
        await gateway.handle(
            {
                "update_id": 6,
                "callback_query": {
                    "id": "cb-3",
                    "from": {"id": 101},
                    "message": {"chat": {"id": 202, "type": "private"}},
                    "data": f"wr:lienhe:{order_task.id}",
                },
            }
        )
        warranty_task = next(t for t in store.tasks.values() if t.kind == TaskKind.WARRANTY)
        await worker(envelope(warranty_task))
        assert store.tasks[warranty_task.id].status == TaskStatus.COMPLETED
        assert "NHÂN VIÊN AI BẢO HÀNH" in (store.tasks[warranty_task.id].result_text or "")
