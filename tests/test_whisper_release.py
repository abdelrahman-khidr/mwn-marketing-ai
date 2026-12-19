"""Whisper's GPU memory is really freed before clip analysis.

``Engine.release()`` only drops the engine's own reference. A job that still
holds its local ``model`` kept Whisper (~900 MB) on a 4 GB GPU for the whole
clip analysis, which pushed part of the local Qwen3 model onto the CPU and made
analysis and caption cleanup several times slower.
"""

import ast
import gc
import unittest
import weakref
from pathlib import Path

from mwn_app import transcription

SOURCE = Path(transcription.__file__).read_text(encoding="utf-8")


class FakeModel:
    pass


class WhisperReleaseTests(unittest.TestCase):
    def test_release_frees_the_model_only_when_callers_drop_it(self):
        engine = transcription.Engine()
        engine.model = model = FakeModel()
        alive = weakref.ref(model)
        engine.release()
        self.assertIsNotNone(alive(), "a caller's reference keeps the model alive")
        model = None
        gc.collect()
        self.assertIsNone(alive())

    def test_every_release_in_a_job_first_drops_the_jobs_model(self):
        tree = ast.parse(SOURCE)
        checked = 0
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef):
                continue
            loads_model = any(
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "model" for t in node.targets)
                and isinstance(node.value, ast.Call)
                and getattr(node.value.func, "attr", "") == "load"
                for node in ast.walk(function)
            )
            if not loads_model:
                continue
            for block in ast.walk(function):
                body = getattr(block, "body", None)
                for field in ("body", "orelse", "finalbody", "handlers"):
                    statements = getattr(block, field, None)
                    if not isinstance(statements, list):
                        continue
                    for index, statement in enumerate(statements):
                        call = getattr(statement, "value", None)
                        is_release = (
                            isinstance(statement, ast.Expr)
                            and isinstance(call, ast.Call)
                            and getattr(call.func, "attr", "") == "release"
                        )
                        if not is_release:
                            continue
                        checked += 1
                        previous = statements[index - 1] if index else None
                        with self.subTest(function=function.name, line=statement.lineno):
                            self.assertTrue(
                                isinstance(previous, ast.Assign)
                                and any(
                                    isinstance(t, ast.Name) and t.id == "model"
                                    for t in previous.targets
                                )
                                and isinstance(previous.value, ast.Constant)
                                and previous.value.value is None,
                                "set `model = None` right before engine.release()",
                            )
                del body
        # 3 in clip re-transcription + 2 in the main job.
        self.assertGreaterEqual(checked, 5)


if __name__ == "__main__":
    unittest.main()
