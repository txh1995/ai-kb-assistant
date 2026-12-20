"""应用骨架冒烟测试。"""

import unittest

from ai_kb_assistant.api.app import app


class AppTestCase(unittest.TestCase):
    def test_app_metadata(self) -> None:
        self.assertEqual(app.title, "DeepSeek Assistant")
        self.assertEqual(app.version, "1.2.0")


if __name__ == "__main__":
    unittest.main()
