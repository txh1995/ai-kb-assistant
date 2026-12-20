"""工具路由：截图取字、翻译、文件上传与联网搜索。"""

from fastapi import APIRouter, Depends, HTTPException, status

from ...core.ocr import extract_text
from ...schemas import OcrRequest, OcrResponse
from ..deps import verify_api_token

router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(verify_api_token)])


@router.post("/ocr", response_model=OcrResponse)
def ocr(payload: OcrRequest) -> OcrResponse:
    try:
        return OcrResponse(text=extract_text(payload.image))
    except Exception as exc:  # noqa: BLE001 - 统一转成可理解的 502 错误
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"OCR_UNAVAILABLE: {exc}",
        ) from exc
