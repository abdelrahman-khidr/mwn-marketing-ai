import os
import unittest
from unittest.mock import patch

from mwn_app.cover_generator import _openai_api_key


class CoverCredentialTests(unittest.TestCase):
    def test_cover_key_is_read_from_environment(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-placeholder"}):
            self.assertEqual(_openai_api_key(), "test-placeholder")

    def test_missing_cover_key_is_empty(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            self.assertEqual(_openai_api_key(), "")


if __name__ == "__main__":
    unittest.main()
