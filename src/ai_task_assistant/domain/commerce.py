"""Pure-stdlib commerce domain types for /dathang, /thanhtoan, and /baohanh."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from enum import StrEnum
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Product:
    code: str
    name: str
    price_vnd: int


PRODUCT_CATALOG: dict[str, Product] = {
    "A": Product("A", "Sản Phẩm A", 150_000),
    "B": Product("B", "Sản Phẩm B", 220_000),
    "C": Product("C", "Sản Phẩm C", 310_000),
    "D": Product("D", "Sản Phẩm D", 450_000),
    "E": Product("E", "Sản Phẩm E", 580_000),
    "F": Product("F", "Sản Phẩm F", 720_000),
    "G": Product("G", "Sản Phẩm G", 890_000),
    "H": Product("H", "Sản Phẩm H", 1_150_000),
}


class PaymentMethod(StrEnum):
    COD = "cod"
    BANK_TRANSFER = "bank_transfer"
    PAY_LATER = "pay_later"


class WarrantyAction(StrEnum):
    CANCEL = "huy"
    REFUND = "hoantien"
    SUPPORT = "lienhe"


_PAYMENT_ALIASES: dict[str, PaymentMethod] = {
    "cod": PaymentMethod.COD,
    "khi_giao_hang": PaymentMethod.COD,
    "thanh_toan_khi_giao_hang": PaymentMethod.COD,
    "ck": PaymentMethod.BANK_TRANSFER,
    "chuyenkhoan": PaymentMethod.BANK_TRANSFER,
    "chuyen_khoan": PaymentMethod.BANK_TRANSFER,
    "da_chuyen_khoan": PaymentMethod.BANK_TRANSFER,
    "dachuyenkhoan": PaymentMethod.BANK_TRANSFER,
    "bank_transfer": PaymentMethod.BANK_TRANSFER,
    "sau": PaymentMethod.PAY_LATER,
    "pay_later": PaymentMethod.PAY_LATER,
}

_WARRANTY_ALIASES: dict[str, WarrantyAction] = {
    "huy": WarrantyAction.CANCEL,
    "cancel": WarrantyAction.CANCEL,
    "hoantien": WarrantyAction.REFUND,
    "hoan_tien": WarrantyAction.REFUND,
    "refund": WarrantyAction.REFUND,
    "lienhe": WarrantyAction.SUPPORT,
    "lien_he": WarrantyAction.SUPPORT,
    "baohanh": WarrantyAction.SUPPORT,
    "support": WarrantyAction.SUPPORT,
}


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"[\s.\-()]+", "", raw.strip())
    if digits.startswith("+84"):
        digits = "0" + digits[3:]
    if not re.fullmatch(r"0\d{8,10}", digits):
        raise ValueError("Số điện thoại không hợp lệ (cần 9–11 chữ số, bắt đầu bằng 0).")
    return digits


def normalize_product_code(raw: str) -> str:
    cleaned = raw.strip().upper()
    cleaned = re.sub(r"^(SẢN\s*PHẨM|SAN\s*PHAM|SP)\s*", "", cleaned)
    if cleaned not in PRODUCT_CATALOG:
        raise ValueError("Mã sản phẩm không hợp lệ. Chọn từ A đến H (Sản Phẩm A - H).")
    return cleaned


def parse_payment_method(raw: str, *, allow_pay_later: bool = True) -> PaymentMethod:
    key = re.sub(r"\s+", "_", raw.strip().lower())
    method = _PAYMENT_ALIASES.get(key)
    if method is None or (not allow_pay_later and method == PaymentMethod.PAY_LATER):
        allowed = "COD, CK (chuyển khoản), hoặc để trống để thanh toán sau"
        if not allow_pay_later:
            allowed = "da_chuyen_khoan (Đã Chuyển Khoản) hoặc cod (Thanh toán khi giao hàng)"
        raise ValueError(f"Hình thức thanh toán không hợp lệ. Chọn: {allowed}.")
    return method


def parse_warranty_action(raw: str) -> WarrantyAction:
    key = re.sub(r"\s+", "_", raw.strip().lower())
    action = _WARRANTY_ALIASES.get(key)
    if action is None:
        raise ValueError(
            "Yêu cầu bảo hành không hợp lệ. Chọn 1 trong 3: huy, hoantien, hoặc lienhe."
        )
    return action


@dataclass(frozen=True, slots=True)
class OrderPayload:
    product_code: str
    quantity: int
    customer_name: str
    phone: str
    address: str
    payment_method: PaymentMethod = PaymentMethod.PAY_LATER
    order_id: UUID | None = None

    def __post_init__(self) -> None:
        if self.product_code not in PRODUCT_CATALOG:
            raise ValueError("Unknown product code")
        if self.quantity <= 0 or self.quantity > 1000:
            raise ValueError("Số lượng phải từ 1 đến 1000.")
        if not self.customer_name.strip():
            raise ValueError("Vui lòng nhập tên người nhận.")
        if not self.address.strip():
            raise ValueError("Vui lòng nhập địa chỉ giao hàng.")
        normalize_phone(self.phone)

    @property
    def product(self) -> Product:
        return PRODUCT_CATALOG[self.product_code]

    @property
    def total_vnd(self) -> int:
        return self.product.price_vnd * self.quantity

    def with_order_id(self, order_id: UUID) -> OrderPayload:
        return replace(self, order_id=order_id)

    def encode(self) -> str:
        payload: dict[str, object] = {
            "product_code": self.product_code,
            "quantity": self.quantity,
            "customer_name": self.customer_name,
            "phone": self.phone,
            "address": self.address,
            "payment_method": self.payment_method.value,
        }
        if self.order_id is not None:
            payload["order_id"] = str(self.order_id)
        return json.dumps(payload, ensure_ascii=False)

    @classmethod
    def decode(cls, raw: str) -> OrderPayload:
        data = json.loads(raw)
        raw_order_id = data.get("order_id")
        return cls(
            product_code=str(data["product_code"]),
            quantity=int(data["quantity"]),
            customer_name=str(data["customer_name"]),
            phone=str(data["phone"]),
            address=str(data["address"]),
            payment_method=PaymentMethod(str(data["payment_method"])),
            order_id=UUID(str(raw_order_id)) if raw_order_id else None,
        )


def parse_order_command(argument: str) -> OrderPayload:
    """Parse `/dathang <SP A-H> | <SL> | <Tên> | <SĐT> | <Địa chỉ> | [COD|CK]`."""
    parts = [part.strip() for part in argument.split("|")]
    if len(parts) not in (5, 6):
        raise ValueError(
            "Sai cú pháp đặt hàng. Dùng:\n"
            "/dathang <Mã SP: A-H> | <Số lượng> | <Tên> | <SĐT> | <Địa chỉ> | [COD | CK]\n"
            "Ví dụ: /dathang A | 2 | Nguyen Van A | 0901234567 | 123 Le Loi, Q1 | COD"
        )
    product_code = normalize_product_code(parts[0])
    try:
        quantity = int(parts[1])
    except ValueError as error:
        raise ValueError("Số lượng phải là số nguyên dương.") from error
    customer_name = parts[2]
    phone = normalize_phone(parts[3])
    address = parts[4]
    payment_method = (
        parse_payment_method(parts[5], allow_pay_later=True)
        if len(parts) == 6 and parts[5]
        else PaymentMethod.PAY_LATER
    )
    return OrderPayload(
        product_code=product_code,
        quantity=quantity,
        customer_name=customer_name,
        phone=phone,
        address=address,
        payment_method=payment_method,
    )


@dataclass(frozen=True, slots=True)
class PaymentPayload:
    order_id: UUID
    phone: str
    method: PaymentMethod

    def __post_init__(self) -> None:
        normalize_phone(self.phone)
        if self.method == PaymentMethod.PAY_LATER:
            raise ValueError("Thanh toán cần chọn da_chuyen_khoan hoặc cod.")

    def encode(self) -> str:
        return json.dumps(
            {
                "order_id": str(self.order_id),
                "phone": self.phone,
                "method": self.method.value,
            },
            ensure_ascii=False,
        )

    @classmethod
    def decode(cls, raw: str) -> PaymentPayload:
        data = json.loads(raw)
        return cls(
            order_id=UUID(str(data["order_id"])),
            phone=str(data["phone"]),
            method=PaymentMethod(str(data["method"])),
        )


@dataclass(frozen=True, slots=True)
class WarrantyPayload:
    order_id: UUID
    phone: str
    action: WarrantyAction
    note: str = ""

    def __post_init__(self) -> None:
        normalize_phone(self.phone)

    def encode(self) -> str:
        return json.dumps(
            {
                "order_id": str(self.order_id),
                "phone": self.phone,
                "action": self.action.value,
                "note": self.note,
            },
            ensure_ascii=False,
        )

    @classmethod
    def decode(cls, raw: str) -> WarrantyPayload:
        data = json.loads(raw)
        return cls(
            order_id=UUID(str(data["order_id"])),
            phone=str(data["phone"]),
            action=WarrantyAction(str(data["action"])),
            note=str(data.get("note", "")),
        )


WARRANTY_FAQ: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("thời hạn", "bao lâu", "thoi han", "bao lau", "mấy tháng", "may thang"),
        "Thời hạn bảo hành tiêu chuẩn là 12 tháng kể từ ngày đặt hàng thành công "
        "(đổi mới 1-1 trong 7 ngày đầu nếu có lỗi nhà sản xuất).",
    ),
    (
        ("địa chỉ", "dia chi", "trung tâm", "trung tam", "gửi ở đâu", "gui o dau", "mang đến"),
        "Anh/chị có thể gửi sản phẩm bảo hành về Trung tâm Bảo hành CS420: "
        "Số 123 Lê Lợi, Quận 1, TP.HCM (8h00–17h30, Thứ 2 – Thứ 7) "
        "hoặc gửi chuyển phát kèm mã phiếu bảo hành.",
    ),
    (
        ("phí", "phi", "tiền", "tien", "miễn phí", "mien phi", "tốn"),
        "Bảo hành hoàn toàn miễn phí đối với lỗi kỹ thuật từ nhà sản xuất trong thời hạn 12 tháng. "
        "Trường hợp rơi vỡ/vào nước sẽ được báo giá sửa chữa ưu đãi trước khi thực hiện.",
    ),
    (
        ("màn hình", "man hinh", "nguồn", "nguon", "sạc", "sac", "hỏng", "hong", "lỗi", "loi"),
        "Hệ thống đã ghi nhận mô tả lỗi kỹ thuật của sản phẩm. Kỹ thuật viên sẽ kiểm tra phần cứng "
        "trong vòng 24–48 giờ sau khi nhận được sản phẩm và thông báo tiến độ qua Telegram.",
    ),
    (
        ("quy trình", "quy trinh", "cách gửi", "cach gui", "thủ tục", "thu tuc"),
        "Quy trình gửi bảo hành gồm 3 bước: (1) Đóng gói sản phẩm kèm mã phiếu WRT, "
        "(2) Gửi về Trung tâm Bảo hành hoặc đặt nhân viên đến lấy, "
        "(3) Nhận kết quả kiểm tra trong 1–3 ngày làm việc.",
    ),
)


def match_warranty_faq(question: str) -> str:
    lowered = question.strip().lower()
    if lowered:
        for keywords, answer in WARRANTY_FAQ:
            if any(keyword in lowered for keyword in keywords):
                return answer
    return (
        "Cảm ơn anh/chị đã liên hệ Nhân viên AI Bảo hành. "
        "Chính sách hỗ trợ: bảo hành 12 tháng, đổi mới 7 ngày cho lỗi nhà sản xuất, "
        "kiểm tra miễn phí tại Trung tâm Bảo hành (123 Lê Lợi, Q1). "
        "Anh/chị có thể hỏi cụ thể về: thời hạn bảo hành, địa chỉ gửi hàng, "
        "chi phí, hoặc quy trình bảo hành."
    )


def format_catalog_text() -> str:
    lines = ["Danh sách sản phẩm hiện có (Sản Phẩm A - H):"]
    for product in PRODUCT_CATALOG.values():
        lines.append(f"- {product.code}: {product.name} — {product.price_vnd:,} VNĐ")
    lines.append("")
    lines.append("Cú pháp đặt hàng:")
    lines.append("/dathang <Mã SP: A-H> | <SL> | <Tên> | <SĐT> | <Địa chỉ> | [COD | CK]")
    lines.append("Ví dụ: /dathang A | 2 | Nguyen Van A | 0901234567 | 123 Le Loi, Q1 | COD")
    lines.append("(Để trống phần cuối nếu muốn chọn thanh toán sau bằng /thanhtoan)")
    return "\n".join(lines)


_KEYBOARD_MARKER = "\n\x1eKEYBOARD:"


def encode_inline_keyboard(text: str, rows: list[list[tuple[str, str]]]) -> str:
    """Attach Telegram inline keyboard metadata without changing notification storage schema."""
    payload = [[{"text": label, "callback_data": data} for label, data in row] for row in rows]
    return f"{text}{_KEYBOARD_MARKER}{json.dumps(payload, ensure_ascii=False)}"


def extract_inline_keyboard(text: str) -> tuple[str, dict | None]:
    """Split visible message text and optional Telegram reply_markup."""
    if _KEYBOARD_MARKER not in text:
        return text, None
    body, raw = text.rsplit(_KEYBOARD_MARKER, maxsplit=1)
    try:
        rows = json.loads(raw)
    except ValueError:
        return text, None
    if not isinstance(rows, list):
        return text, None
    return body, {"inline_keyboard": rows}
