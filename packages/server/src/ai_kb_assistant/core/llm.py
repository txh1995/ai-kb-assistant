"""统一模型适配层：本地 Ollama 与官方 DeepSeek API（待实现）。"""

from typing import Protocol


class LLMProvider(Protocol):
    """流式模型接口的占位协议。"""

    def stream(self, prompt: str, model: str) -> object:
        ...
