"""App-owned paths and caches stay inside the folder that contains the app."""

import os
import tempfile
import unittest
from pathlib import Path

from mwn_app import clip_engine, config


class PortableLayoutTests(unittest.TestCase):
    def test_runtime_data_paths_are_project_local(self):
        root = config.PROJECT_DIR.resolve()
        for path in (
            config.APP_DIR,
            config.MODEL_DIR,
            config.TEMP_DIR,
            config.OUT_DIR,
            config.PROJECTS_DIR,
            config.OLLAMA_MODELS_DIR,
        ):
            self.assertTrue(path.resolve().is_relative_to(root), str(path))

        self.assertEqual(Path(tempfile.gettempdir()).resolve(), config.TEMP_DIR.resolve())
        self.assertEqual(clip_engine.OLLAMA_BASE, config.OLLAMA_BASE)
        for name in (
            "TEMP",
            "TMP",
            "HF_HOME",
            "HUGGINGFACE_HUB_CACHE",
            "TORCH_HOME",
            "XDG_CACHE_HOME",
            "PIP_CACHE_DIR",
            "CUDA_CACHE_PATH",
            "OLLAMA_MODELS",
        ):
            self.assertTrue(Path(os.environ[name]).resolve().is_relative_to(root), name)


if __name__ == "__main__":
    unittest.main()
