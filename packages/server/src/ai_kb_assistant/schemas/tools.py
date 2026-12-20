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
