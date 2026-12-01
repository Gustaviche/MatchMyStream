"""Configuration des tests : chemins et, si Streamlit n'est pas installé, un faux module minimal."""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

try:
    import streamlit  # noqa: F401
except ImportError:
    def _passthrough(*args, **kwargs):
        return args[0] if args and callable(args[0]) else (lambda func: func)

    fake = types.ModuleType("streamlit")
    fake.cache_data = fake.cache_resource = _passthrough
    fake.secrets, fake.session_state = {}, {}
    sys.modules["streamlit"] = fake
