"""应用骨架与设置持久化冒烟测试。"""

import unittest

from sqlmodel import SQLModel, Session, create_engine, select

from ai_kb_assistant.api.app import app
from ai_kb_assistant.core.settings import load_settings, save_settings
from ai_kb_assistant.db import models  # noqa: F401  注册表结构
from ai_kb_assistant.schemas.settings import SettingsWrite

PASSPHRASE = "test-token"


class AppTestCase(unittest.TestCase):
    def test_app_metadata(self) -> None:
        self.assertEqual(app.title, "AI Assistant")
        self.assertEqual(app.version, "1.2.0")


class ProviderSwitchTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        SQLModel.metadata.create_all(self.engine)
        self.session = Session(self.engine)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def _write(self, provider: dict, api_key: str | None) -> SettingsWrite:
        return SettingsWrite(
            general={"providers": [{**provider, "apiKey": api_key}]},
            model={
                "model": "deepseek-chat",
                "reasoningLevel": "标准推理",
                "configs": [
                    {"id": "model-default", "model": "deepseek-chat", "reasoningLevel": "标准推理"}
                ],
            },
            shortcuts=[],
        )

    def test_switch_provider_clears_key_and_sets_base_url(self) -> None:
        initial = {
            "id": "local-default",
            "type": "local",
            "name": "本地 Ollama",
            "baseUrl": "http://127.0.0.1:11434/v1",
            "model": "deepseek-chat",
        }
        save_settings(self.session, self._write(initial, "old-secret"), PASSPHRASE)

        switched = {
            **initial,
            "type": "official",
            "name": "DeepSeek",
            "baseUrl": "https://api.deepseek.com",
        }
        result = save_settings(self.session, self._write(switched, ""), PASSPHRASE)
        provider = result.general.providers[0]
        self.assertEqual(provider.name, "DeepSeek")
        self.assertEqual(provider.baseUrl, "https://api.deepseek.com")
        self.assertEqual(provider.apiKey, "")
        self.assertEqual(provider.apiKeyMasked, "")
        row = self.session.exec(select(models.ApiProvider)).first()
        self.assertIsNone(row.api_key_enc)

    def test_switch_provider_without_api_key_field_also_clears_old_key(self) -> None:
        initial = {
            "id": "local-default",
            "type": "local",
            "name": "本地 Ollama",
            "baseUrl": "http://127.0.0.1:11434/v1",
            "model": "deepseek-chat",
        }
        save_settings(self.session, self._write(initial, "old-secret"), PASSPHRASE)
        switched = {
            **initial,
            "type": "official",
            "name": "DeepSeek",
            "baseUrl": "https://api.deepseek.com",
        }
        result = save_settings(self.session, self._write(switched, None), PASSPHRASE)
        self.assertEqual(result.general.providers[0].apiKey, "")

    def test_same_provider_preserves_key_and_new_key_roundtrips(self) -> None:
        initial = {
            "id": "local-default",
            "type": "official",
            "name": "DeepSeek",
            "baseUrl": "https://api.deepseek.com",
            "model": "deepseek-chat",
        }
        save_settings(self.session, self._write(initial, "sk-first"), PASSPHRASE)
        kept = save_settings(self.session, self._write(initial, None), PASSPHRASE)
        self.assertEqual(kept.general.providers[0].apiKey, "sk-first")

        updated = save_settings(self.session, self._write(initial, "sk-second"), PASSPHRASE)
        self.assertEqual(updated.general.providers[0].apiKey, "sk-second")
        self.assertEqual(load_settings(self.session, PASSPHRASE).general.providers[0].apiKey, "sk-second")


if __name__ == "__main__":
    unittest.main()
