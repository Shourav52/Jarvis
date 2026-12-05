"""Test helper: mic/speaker/network library stub kore, tai test gulo hardware chhara-i cholbe.

Eta shobar age import korte hobe (jarvis import korar age).
"""
import os
import shutil
import sys
import tempfile
import types


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod


class _Music:
    def load(self, path): pass
    def play(self): pass
    def stop(self): pass
    def get_busy(self): return False
    def unload(self): pass


_stub("sounddevice")
_stub("edge_tts")
_stub("pygame", mixer=types.SimpleNamespace(init=lambda: None, music=_Music()), error=Exception)
_stub("openai", OpenAI=lambda **kwargs: None)
_stub("dotenv", load_dotenv=lambda *a, **k: None)
os.environ.update(TTS_BACKEND="groq", LLM_BASE_URL="https://api.groq.com/openai/v1")
for _k in ("EMAIL_APP", "EMOTION_TAGS", "JARVIS_TOKEN", "TAVILY_API_KEY", "GMAIL_APP_PASSWORD", "GMAIL_ADDRESS",
           "JARVIS_ALLOWED_ORIGINS", "LLM_API_KEY", "JOB_LOCATION", "RESUME_PATH", "WAKE_MODE"):
    os.environ.pop(_k, None)

import tools.common as common  # noqa: E402
from tools.events import bus  # noqa: E402

TMP = tempfile.mkdtemp(prefix="jarvis_tests_")
common.DOCS_DIR = os.path.join(TMP, "documents")
common.DATA_DIR = os.path.join(TMP, "data")
common.POST_CREATE = "none"


def reset():
    """Prottek test er age: data folder ar bus fresh."""
    for folder in (common.DATA_DIR, common.DOCS_DIR):
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, exist_ok=True)
    bus.state, bus.muted, bus.shutdown, bus.server_mode = "idle", False, False, False
    bus._commands.clear()
    bus._history.clear()
    bus._subs.clear()
    bus.info.clear()
    bus.clear_stop()
    common.USER_TEXTS.clear()
    common.LAST_LINKS.clear()
    common.SEEN_LINKS.clear()
    common.TURN, common.LAST_USER_TEXT = 0, ""

    