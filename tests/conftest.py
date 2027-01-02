import wave

import numpy as np
import pytest

RATE = 44100


def write_wav(path, samples: np.ndarray, rate: int = RATE) -> None:
    """Grava float (-1..1; shape (n,) ou (n, canais)) como WAV PCM 16-bit."""
    data = np.clip(samples, -1, 1)
    pcm = (data * 32767).astype("<i2")
    channels = 1 if pcm.ndim == 1 else pcm.shape[1]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def sine(freq: float, seconds: float = 1.0, amp: float = 1.0) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return amp * np.sin(2 * np.pi * freq * t)


@pytest.fixture(autouse=True)
def no_game_model(monkeypatch):
    """Nenhum teste baixa o GAME: a voz cantada é lida pelo medidor de altura, salvo se o teste
    disser o contrário."""
    from coil_prep import game

    monkeypatch.setattr(game, "available", lambda: False)


@pytest.fixture(autouse=True)
def no_hspe_download(monkeypatch):
    """Nenhum teste vai à rede buscar o HSPE: a altura é medida pelo SwiftF0 (que vem no pacote),
    salvo se o teste trocar `voice.fetch`."""
    from coil_prep import voice

    def offline(url, dst, size=None, attempts=None):
        raise RuntimeError("os testes não baixam modelos")

    monkeypatch.setattr(voice, "fetch", offline)


@pytest.fixture
def hot_stereo(tmp_path):
    """Seno 440 Hz estéreo com amplitude 3x, clipado em ±1 (pior caso)."""
    mono = sine(440, amp=3.0)
    path = tmp_path / "hot.wav"
    write_wav(path, np.stack([mono, mono], axis=1))
    return path
