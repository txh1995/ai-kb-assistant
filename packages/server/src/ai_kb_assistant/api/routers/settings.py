"""设置路由：通用、模型、快捷键、密钥掩码读写（待实现）。"""

from fastapi import APIRouter

router = APIRouter(prefix="/settings", tags=["settings"])
