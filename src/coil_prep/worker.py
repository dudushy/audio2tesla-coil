"""Roda cada geração num processo à parte: a memória dos modelos volta ao sistema quando ele sai.

Os modelos que rodam dentro do pipeline (Basic Pitch, RMVPE, bibliotecas de áudio) deixavam o
servidor com 300 MB a 1 GB ocupados depois da primeira geração, mesmo parado. Aqui o servidor só
guarda o resultado: o processo filho importa tudo, gera, devolve o `Result` e termina.

Conversa entre os dois por um pipe próprio (a saída padrão fica livre para o que as bibliotecas
imprimem), em mensagens com tamanho na frente:
- ("call", nome, args): andamento (`__call__`, `set_plan`, `set_audio`, `begin`, `step`),
  repassado ao `progress` do servidor;
- ("result", Result) ou ("error", exceção): fim.

Se o filho morre sem responder (ex.: passou do limite de memória, código -9), o job vira erro e o
servidor continua de pé.
"""

import os
import pickle
import struct
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

CALLS = ("__call__", "set_plan", "set_audio", "begin", "step")
HEADER = struct.Struct(">I")


class _Channel:
    """Lado do filho: envia mensagens pelo pipe (o Demucs informa o andamento de outra thread)."""

    def __init__(self, fd: int) -> None:
        self._out = os.fdopen(fd, "wb", buffering=0)
        self._lock = threading.Lock()

    def send(self, message: tuple) -> None:
        data = pickle.dumps(message)
        with self._lock:
            self._out.write(HEADER.pack(len(data)) + data)


class _Progress:
    """Imita o `Tracker` dentro do filho: cada chamada vira uma mensagem para o servidor."""

    def __init__(self, channel: _Channel) -> None:
        self._channel = channel

    def __call__(self, message: str) -> None:
        self._channel.send(("call", "__call__", (message,)))

    def set_plan(self, keys: list[str]) -> None:
        self._channel.send(("call", "set_plan", (list(keys),)))

    def set_audio(self, seconds: float) -> None:
        self._channel.send(("call", "set_audio", (seconds,)))

    def begin(self, key: str, message: str) -> None:
        self._channel.send(("call", "begin", (key, message)))

    def step(self, fraction: float) -> None:
        self._channel.send(("call", "step", (fraction,)))


def run(
    source: str,
    workdir: Path,
    profile,
    stem: str = "other",
    progress=lambda _msg: None,
    **kwargs,
):
    """Mesma assinatura de `pipeline.process`, num processo filho."""
    read_fd, write_fd = os.pipe()
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "coil_prep.worker", str(write_fd)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            pass_fds=(write_fd,),
        )
    finally:
        os.close(write_fd)  # o filho tem a própria cópia; sem isso o fim do pipe nunca chega
    tail: deque[str] = deque(maxlen=20)  # fim do stderr, para explicar uma queda
    reader = threading.Thread(target=_drain, args=(proc.stderr, tail), daemon=True)
    reader.start()
    result, error = None, None
    with os.fdopen(read_fd, "rb") as pipe:
        try:
            proc.stdin.write(pickle.dumps((source, workdir, profile, stem, kwargs)))
            proc.stdin.close()
        except BrokenPipeError:
            pass  # o filho caiu antes de ler; o motivo aparece abaixo
        while (message := _receive(pipe)) is not None:
            if message[0] == "call":
                _, name, args = message
                target = progress if name == "__call__" else getattr(progress, name, None)
                if name in CALLS and target is not None:
                    target(*args)
            elif message[0] == "result":
                result = message[1]
            elif message[0] == "error":
                error = message[1]
    code = proc.wait()
    reader.join(timeout=5)
    if error is not None:
        raise error
    if result is None:
        reason = "sem memória" if code in (-9, 137) else f"código {code}"
        detail = tail[-1] if tail else ""
        raise RuntimeError(f"a geração parou sem resposta ({reason}) {detail}".strip())
    return result


def _receive(pipe) -> tuple | None:
    head = pipe.read(HEADER.size)
    if len(head) < HEADER.size:
        return None
    (size,) = HEADER.unpack(head)
    data = pipe.read(size)
    if len(data) < size:
        return None
    return pickle.loads(data)


def _drain(stream, tail: deque) -> None:
    for line in iter(stream.readline, b""):
        text = line.decode("utf-8", "replace").strip()
        if text:
            tail.append(text)
    stream.close()


def main() -> None:
    channel = _Channel(int(sys.argv[1]))
    source, workdir, profile, stem, kwargs = pickle.load(sys.stdin.buffer)
    from .pipeline import process

    try:
        result = process(source, workdir, profile, stem, progress=_Progress(channel), **kwargs)
    except Exception as e:  # noqa: BLE001 - o servidor decide o que fazer com cada erro
        try:
            channel.send(("error", e))
        except Exception:  # noqa: BLE001 - exceção que não vira pickle: vai o texto
            channel.send(("error", RuntimeError(f"{type(e).__name__}: {e}")))
        sys.exit(1)
    channel.send(("result", result))


if __name__ == "__main__":
    main()
