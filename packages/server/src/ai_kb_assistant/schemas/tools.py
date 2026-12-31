"""工具接口的 Pydantic 模型。"""

from enum import Enum

from pydantic import BaseModel, Field


class OcrMode(str, Enum):
    ocr = "ocr"
    translate = "translate"


class OcrRequest(BaseModel):
    image: str = Field(min_length=1, description="PNG 图片的 base64 data URL")
    mode: OcrMode = OcrMode.ocr


class OcrResponse(BaseModel):
    text: str


class TranslateRequest(BaseModel):
    image: str | None = Field(default=None, description="PNG 图片的 base64 data URL")
    text: str | None = Field(default=None, description="待翻译的纯文本")
    target_lang: str = Field(default="简体中文", min_length=1, description="目标语言")


class TranslateResponse(BaseModel):
    text: str
    source_text: str | None = None
    warning: str | None = None


class TranslateBlocksRequest(BaseModel):
    blocks: list[str] = Field(min_length=1, max_length=80, description="按页面顺序提取的原文段落")
    target_lang: str = Field(default="简体中文", min_length=1, description="目标语言")


class TranslateBlocksResponse(BaseModel):
    blocks: list[str]


class PromptRequest(BaseModel):
    image: str | None = Field(default=None, description="PNG 图片的 base64 data URL")
    text: str | None = Field(default=None, description="用于生成提示词的纯文本")
    target_lang: str = Field(default="简体中文", min_length=1, description="提示词输出语言")


class PromptResponse(BaseModel):
    text: str
    source_text: str | None = None
    warning: str | None = None


class ImageEnhanceRequest(BaseModel):
    image: str = Field(min_length=1, description="图片地址（http/https）或 data URL")
    prompt: str | None = Field(default=None, description="可选自定义提示词")
    model: str | None = Field(default=None, description="可选图片修复模型")
    filename: str | None = Field(default=None, description="原图文件名，用于生成下载文件名")
    referrer: str | None = Field(
        default=None, description="图片所在页面地址，后端抓取防盗链图片时作为 Referer"
    )
    includeImage: bool = Field(default=True, description="响应是否内联 base64 图片")
    aiRedraw: bool = Field(
        default=False,
        description="是否显式启用云端 AI 重绘；默认走本地去水印 + 超分管线，仅在本地 AI 超分不可用时才兜底重绘",
    )


class ImageEnhanceResponse(BaseModel):
    image: str
    prompt: str
    filename: str
    scale: int = 2
    width: int = 0
    height: int = 0
    method: str = "local-lanczos"
    warning: str | None = None
    downloadUrl: str | None = None
