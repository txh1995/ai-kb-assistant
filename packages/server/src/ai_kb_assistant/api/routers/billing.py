"""账单路由：官方 API 余额与用量摘要（本地模式返回不可用，待实现）。"""

from fastapi import APIRouter

router = APIRouter(prefix="/billing", tags=["billing"])
