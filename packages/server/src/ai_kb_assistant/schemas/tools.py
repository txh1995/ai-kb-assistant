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


class PromptRequest(BaseModel):
    image: str | None = Field(default=None, description="PNG 图片的 base64 data URL")
    text: str | None = Field(default=None, description="用于生成提示词的纯文本")


class PromptResponse(BaseModel):
    text: str
    source_text: str | None = None
