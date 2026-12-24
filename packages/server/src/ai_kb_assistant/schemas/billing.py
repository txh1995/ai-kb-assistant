"""账单接口的 Pydantic 模型。"""

from pydantic import BaseModel


class BillingSummary(BaseModel):
    balance: float = 0.0
    monthTokens: int = 0
    todayTokens: int = 0
    todayAmount: float = 0.0
    monthAmount: float = 0.0
    available: bool = False
