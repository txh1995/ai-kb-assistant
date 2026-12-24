"""统一 HTTP 错误构造与响应格式：{code, message, detail?}。"""

from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ..schemas.errors import ErrorResponse


def api_error(
    status_code: int,
    code: str,
    message: str,
    detail: str | None = None,
) -> HTTPException:
    """构造带规范错误码与中文提示的 HTTPException。"""
    return HTTPException(
        status_code=status_code,
        detail=ErrorResponse(code=code, message=message, detail=detail).model_dump(exclude_none=True),
    )


async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    """把 HTTPException 统一序列化为 {code, message, detail?}。"""
    raw = exc.detail
    if isinstance(raw, dict):
        body = ErrorResponse.model_validate(raw).model_dump(exclude_none=True)
    elif isinstance(raw, str):
        code, sep, message = raw.partition(": ")
        body = ErrorResponse(
            code=code if sep and code.isupper() else "INTERNAL_ERROR",
            message=message if sep else raw,
        ).model_dump(exclude_none=True)
    else:
        body = ErrorResponse(code="INTERNAL_ERROR", message="请求处理失败").model_dump(
            exclude_none=True
        )
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)


async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """把参数校验失败转成中文错误原因，不直接暴露英文校验文案。"""
    parts: list[str] = []
    for item in exc.errors():
        loc = [str(field) for field in item.get("loc", ()) if field != "body"]
        parts.append(".".join(loc) if loc else "请求参数")
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=ErrorResponse(
            code="VALIDATION_ERROR",
            message="请求参数校验未通过，请检查提交内容",
            detail="；".join(parts) if parts else None,
        ).model_dump(exclude_none=True),
    )


async def unhandled_exception_handler(_: Request, __: Exception) -> JSONResponse:
    """避免未捕获异常把英文堆栈或内部信息暴露给前端。"""
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=ErrorResponse(
            code="INTERNAL_ERROR",
            message="本地服务处理请求时出错，请查看后端日志",
        ).model_dump(exclude_none=True),
    )
