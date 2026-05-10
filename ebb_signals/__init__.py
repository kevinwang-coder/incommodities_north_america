"""EBB trading signal pipeline package."""

from pathlib import Path

__version__ = "1.0.0"

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:
    pass
