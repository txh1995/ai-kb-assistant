"""账单接口的 Pydantic 模型。"""

from pydantic import BaseModel, Field


class BillingProviderOption(BaseModel):
    id: str
    name: str
    type: str


class BillingOptions(BaseModel):
    providers: list[BillingProviderOption] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)


class BillingSummary(BaseModel):
    balance: float = 0.0
    monthTokens: int = 0
    todayTokens: int = 0
    todayAmount: float = 0.0
    monthAmount: float = 0.0
    available: bool = False
    balanceAvailable: bool = False
    providerId: str | None = None
    providerName: str | None = None
    model: str | None = None
