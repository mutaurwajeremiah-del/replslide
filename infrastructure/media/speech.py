"""Offline narration for Lesson-to-Clip Studio (P4-31).

On Windows the built-in voices (SAPI via .NET ``System.Speech``) speak each scene into a WAV
file through a PowerShell child process: local, no download, no cloud. Elsewhere, or when it
fails, narration falls back to captions only (silent audio track).
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import wave
from typing import Optional, Sequence, Tuple


def wav_seconds(path: str) -> Optional[float]:
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except (OSError, wave.Error, EOFError):
        return None


# User text never becomes PowerShell source: PowerShell treats the Unicode quotes U+2018..U+201B
# as single-quote delimiters too, so escaping only ASCII ' lets speaker notes break out of a
# literal. The script reads text, output path and voice from environment variables instead.
ENV_TEXT = "PW_TTS_TEXT"
ENV_WAV = "PW_TTS_WAV"
ENV_VOICE = "PW_TTS_VOICE"


def sapi_script(rate: int = 0, use_voice: bool = False) -> str:
    """PowerShell that speaks ``$env:PW_TTS_TEXT`` to ``$env:PW_TTS_WAV``. Contains no user data."""
    sel = f"$s.SelectVoice($env:{ENV_VOICE});" if use_voice else ""
    return ("Add-Type -AssemblyName System.Speech;"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"{sel}$s.Rate = {max(-10, min(10, int(rate)))};"
            f"$s.SetOutputToWaveFile($env:{ENV_WAV});"
            f"$s.Speak($env:{ENV_TEXT});$s.Dispose()")


def sapi_env(text: str, out_wav: str, voice: str = "", base: Optional[dict] = None) -> dict:
    """Environment for :func:`sapi_command`'s child: the inherited environment plus the inputs."""
    env = dict(os.environ if base is None else base)
    env[ENV_TEXT] = text
    env[ENV_WAV] = out_wav
    if voice:
        env[ENV_VOICE] = voice
    else:
        env.pop(ENV_VOICE, None)
    return env


def sapi_command(*, powershell: str = "powershell", rate: int = 0, voice: str = "") -> list:
    script = sapi_script(rate, use_voice=bool(voice))
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")  # no quoting issues on the command line
    return [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc]


class SystemVoice:
    name = "Windows voice"

    def __init__(self, *, which=shutil.which, run=subprocess.run, is_windows: bool = os.name == "nt") -> None:
        self._ps = (which("powershell") or which("pwsh")) if is_windows else None
        self._run = run

    def available(self) -> Tuple[bool, str]:
        if not self._ps:
            return False, "Spoken narration uses the Windows voices; on this system clips get captions only."
        return True, ""

    def speak(self, text: str, out_wav: str, rate: int = 0) -> Optional[float]:
        if not self._ps or not text.strip():
            return None
        try:
            res = self._run(sapi_command(powershell=self._ps, rate=rate), capture_output=True,
                            env=sapi_env(text, out_wav), timeout=120,
                            creationflags=0x08000000 if os.name == "nt" else 0)
        except (OSError, subprocess.SubprocessError):
            return None
        if getattr(res, "returncode", 1) != 0:
            return None
        return wav_seconds(out_wav)


class NoVoice:
    name = "Captions only"

    def available(self) -> Tuple[bool, str]:
        return False, "Narration is off: clips get captions only."

    def speak(self, text: str, out_wav: str, rate: int = 0) -> Optional[float]:
        return None


def speak_all(voice, texts: Sequence[str], folder: str) -> list:
    """[(wav path, seconds) or None] per scene."""
    out = []
    for i, t in enumerate(texts):
        if not t.strip():
            out.append(None)
            continue
        p = os.path.join(folder, f"scene_{i:03d}.wav")
        d = voice.speak(t, p)
        out.append((p, d) if d else None)
    return out
