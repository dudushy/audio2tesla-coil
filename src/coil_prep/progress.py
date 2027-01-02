"""Andamento de um job: etapas com peso, fração real quando a ferramenta informa e previsão de fim.

Cada etapa tem um custo esperado `base + taxa * duração da música`. A taxa é aprendida na própria
máquina (média móvel em `timings.json`): o shyver e o Pi têm velocidades bem diferentes. A base
(carregar o modelo, abrir processos) fica fixa.
"""

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

DEFAULT_AUDIO_S = 200.0  # duração suposta antes de saber (link ainda não baixado)
MIN_AUDIO_S = 20.0  # trecho curto: o custo fixo domina, a taxa não deve ir a zero
ALPHA = 0.3  # peso da medição nova na média móvel
MAX_SHOWN = 0.99  # a barra só chega a 100% quando o job termina

# (base em s, taxa em s por s de música): medidos numa música de 3 min numa CPU de 8 núcleos, com
# folga de 1,5x para máquinas mais lentas. A taxa se ajusta sozinha depois da primeira vez.
DEFAULTS: dict[str, tuple[float, float]] = {
    "download": (4.0, 0.05),
    "trim": (0.5, 0.005),
    "separate.htdemucs": (4.0, 0.35),
    "separate.htdemucs_6s": (5.0, 0.4),
    "separate.htdemucs_ft": (12.0, 1.4),
    "separate.roformer": (15.0, 1.5),
    "separate.band": (4.0, 0.35),
    "voice": (1.0, 0.02),
    "sung": (3.0, 0.15),  # GAME: 0,08 s/s medido com 4 threads
    "rmvpe": (5.0, 0.3),
    "mt3": (20.0, 3.0),
    "fft": (0.5, 0.01),
    "transcribe": (1.5, 0.03),
    "grade": (0.5, 0.01),
    "render": (1.0, 0.02),
}
TRUST_AFTER = 0.2  # fração real a partir da qual a previsão da etapa segue só a ferramenta


class Timings:
    """Taxas aprendidas por etapa, gravadas em JSON (sobrevivem a reinícios do container)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._rates: dict[str, float] = {}
        if path is not None and path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                self._rates = {k: float(v) for k, v in raw.items() if k in DEFAULTS}
            except (OSError, ValueError, TypeError, AttributeError):
                self._rates = {}  # arquivo corrompido: volta aos padrões

    def expect(self, key: str, audio_s: float) -> float:
        base, rate = DEFAULTS.get(key, (1.0, 0.02))
        with self._lock:
            rate = self._rates.get(key, rate)
        return base + rate * max(audio_s, MIN_AUDIO_S)

    def record(self, key: str, seconds: float, audio_s: float) -> None:
        if key not in DEFAULTS:
            return
        base, default = DEFAULTS[key]
        measured = max(seconds - base, 0.0) / max(audio_s, MIN_AUDIO_S)
        with self._lock:
            old = self._rates.get(key, default)
            self._rates[key] = round(old + ALPHA * (measured - old), 5)
            data = dict(self._rates)
        if self.path is not None:
            try:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
                tmp.replace(self.path)
            except OSError:
                pass  # sem disco: a previsão continua na memória

    def estimate(self, keys: list[str], audio_s: float) -> float:
        return sum(self.expect(k, audio_s) for k in keys)


class Tracker:
    """Recebe as etapas do pipeline e calcula andamento (0..1) e segundos restantes.

    Também serve de `progress` comum: chamado com um texto, só troca a mensagem.
    """

    def __init__(
        self,
        timings: Timings | None = None,
        on_message: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.timings = timings or Timings()
        self.on_message = on_message or (lambda _m: None)
        self.clock = clock
        self._lock = threading.Lock()
        self.started = clock()
        self.audio_s: float | None = None
        self.plan: list[str] = []
        self.done: list[tuple[str, float]] = []  # (etapa, segundos que levou)
        self.stage: str | None = None
        self.stage_started = self.started
        self.fraction: float | None = None  # fração real da etapa, se a ferramenta informa
        self.first: tuple[float, float] | None = None  # (s na etapa, fração) do 1º aviso
        self.shown = 0.0  # maior andamento já mostrado (a barra nunca volta)

    def __call__(self, message: str) -> None:
        self.on_message(message)

    def set_plan(self, keys: list[str]) -> None:
        """Etapas que ainda vão rodar (as já feitas e a atual ficam como estão)."""
        with self._lock:
            finished = {k for k, _ in self.done} | {self.stage}
            self.plan = [k for k in keys if k not in finished]

    def set_audio(self, seconds: float) -> None:
        with self._lock:
            self.audio_s = max(float(seconds), 1.0)

    def begin(self, key: str, message: str) -> None:
        """Fecha a etapa atual (registra o tempo) e abre `key`; etapas puladas saem do plano."""
        now = self.clock()
        with self._lock:
            self._close(now)
            if key in self.plan:
                self.plan = self.plan[self.plan.index(key) + 1 :]
            self.stage, self.stage_started, self.fraction, self.first = key, now, None, None
        self.on_message(message)

    def step(self, fraction: float) -> None:
        with self._lock:
            self.fraction = min(max(float(fraction), 0.0), 1.0)
            if self.first is None and self.stage is not None:
                # o 1º aviso marca o fim da carga do modelo: a velocidade conta a partir dele
                self.first = (self.clock() - self.stage_started, self.fraction)

    def finish(self) -> None:
        with self._lock:
            self._close(self.clock())
            self.plan = []
            self.shown = 1.0

    def _close(self, now: float) -> None:
        if self.stage is None:
            return
        took = now - self.stage_started
        self.done.append((self.stage, took))
        # separação que voltou na hora veio do cache: não ensina nada sobre a velocidade
        if not (self.stage.startswith("separate.") and took < 1.0):
            self.timings.record(self.stage, took, self._audio())
        self.stage = None

    def _audio(self) -> float:
        return self.audio_s if self.audio_s is not None else DEFAULT_AUDIO_S

    def remaining(self) -> float:
        """Segundos que faltam: o resto da etapa atual mais as etapas planejadas."""
        with self._lock:
            return self._remaining(self.clock())

    def _remaining(self, now: float) -> float:
        audio = self._audio()
        rest = sum(self.timings.expect(k, audio) for k in self.plan)
        if self.stage is None:
            return rest
        took = now - self.stage_started
        left = self.timings.expect(self.stage, audio) - took
        if self.first is not None and self.fraction is not None:
            t0, f0 = self.first
            gained = self.fraction - f0
            if gained > 0.01:  # a ferramenta disse quanto já fez: segue a velocidade dela
                measured = (took - t0) * (1 - self.fraction) / gained
                weight = min(gained / TRUST_AFTER, 1.0)
                left = weight * measured + (1 - weight) * left
        # passou do esperado: diz que falta pouco, sem cravar zero
        return rest + max(left, 0.1 * took, 0.5)

    def snapshot(self) -> dict:
        with self._lock:
            now = self.clock()
            elapsed = now - self.started
            if self.shown >= 1.0:
                return {"value": 1.0, "eta": 0, "elapsed": round(elapsed), "stage": None}
            eta = self._remaining(now)
            started = self.stage is not None or bool(self.done)
            value = elapsed / (elapsed + eta) if started and elapsed + eta > 0 else 0.0
            self.shown = max(self.shown, min(value, MAX_SHOWN))
            return {
                "value": round(self.shown, 3),
                "eta": round(eta) if started else None,  # None = ainda calculando
                "elapsed": round(elapsed),
                "stage": self.stage,
                "rough": self.audio_s is None,  # duração da música ainda desconhecida
            }


def stage(progress: Callable[[str], None], key: str, message: str) -> None:
    """Abre uma etapa no Tracker; com um `progress` simples (testes, CLI), só passa a mensagem."""
    begin = getattr(progress, "begin", None)
    if begin is not None:
        begin(key, message)
    else:
        progress(message)


def stepper(progress: Callable[[str], None]) -> Callable[[float], None] | None:
    """Função que informa a fração da etapa atual, ou None se o `progress` não acompanha."""
    return getattr(progress, "step", None)
