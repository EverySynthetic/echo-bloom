"""faster-whisper 1.2.1 passes PyAV an option that PyAV 19 (2026-09-29) removed, so on a fresh install every recording
failed with "Transcription failed". All five install lists must hold PyAV below 19, ahead of faster-whisper."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name,after", [("requirements.txt", "\nfaster-whisper"), ("install.sh", "\nfaster-whisper>="),
                                        ("companion/requirements.txt", "\nfaster-whisper"),
                                        ("install.ps1", "'faster-whisper'"), ("install_wizard.ps1", "'faster-whisper'")])
def test_pyav_is_held_below_19(name, after):
    text = (ROOT / name).read_text(encoding="utf-8-sig")
    assert "av>=11,<19" in text and text.index("av>=11,<19") < text.index(after)
