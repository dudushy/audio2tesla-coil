"""Regressão da escolha da melodia: cenas sintéticas (sem áudio) pontuadas com `evaluate.compare`.

Cada cena é uma melodia conhecida (referência) misturada com o que um transcritor polifônico
costuma devolver: baixo longo e forte, acordes, chiado agudo fraco, melodia quebrada em pedaços
e início torto. O resultado de `lead_line` é comparado nota a nota (mir_eval) com a melodia.
Serve para provar que uma mudança em `melody_line`/`lead_line` melhorou ou piorou, em vez de
ajustar pesos de ouvido. As faixas são geradas com semente fixa: o score é determinístico.
"""

import random

import pytest

from coil_prep.midi import Note, lead_line

pytest.importorskip("mir_eval")
from coil_prep import evaluate

SCALE = (0, 2, 4, 5, 7, 9, 11)


def melody(rng: random.Random, notes: int = 40, lo: int = 62, hi: int = 79) -> list[tuple]:
    """Melodia diatônica por graus conjuntos (com saltos raros), notas de 150-450 ms e pausas."""
    out, t, pitch = [], 0.0, rng.choice(range(66, 74))
    for _ in range(notes):
        step = rng.choice((-2, -1, -1, 0, 1, 1, 2, rng.choice((-5, 5))))
        pitch = min(max(pitch + step, lo), hi)
        while pitch % 12 not in SCALE:
            pitch += 1
        dur = rng.choice((0.15, 0.3, 0.3, 0.45))
        out.append((round(t, 3), round(t + dur, 3), pitch))
        t += dur + rng.choice((0.0, 0.0, 0.05, 0.15))
    return out


def transcribe(ref: list[tuple], rng: random.Random, bass: bool, chords: bool, hiss: bool):
    """O que um transcritor devolveria para a mistura: a melodia imperfeita mais o acompanhamento."""
    notes = []
    for a, b, p in ref:
        a, b = a + rng.uniform(-0.03, 0.03), b + rng.uniform(-0.03, 0.03)
        if b - a > 0.3 and rng.random() < 0.3:  # nota quebrada em dois pedaços
            mid = (a + b) / 2
            notes += [Note(a, mid - 0.02, p, rng.uniform(0.5, 0.9)),
                      Note(mid + 0.02, b, p, rng.uniform(0.5, 0.9))]  # fmt: skip
        else:
            notes.append(Note(a, b, p, rng.uniform(0.5, 0.9)))
    end = ref[-1][1]
    t = 0.0
    while bass and t < end:  # baixo: notas longas e fortes, 2-3 oitavas abaixo da melodia
        dur = rng.choice((0.6, 0.9, 1.2))
        notes.append(Note(t, t + dur, rng.choice((36, 38, 41, 43, 45)), rng.uniform(0.8, 1.0)))
        t += dur
    t = 0.0
    while chords and t < end:  # acordes: três notas médias, mais fracas que a melodia
        dur = rng.choice((0.6, 0.9))
        root = rng.choice((55, 57, 60, 62))
        notes += [Note(t, t + dur, root + i, rng.uniform(0.3, 0.6)) for i in (0, 4, 7)]
        t += dur
    t = 0.0
    while hiss and t < end:  # chiado agudo (hi-hat): curto e fraco
        notes.append(Note(t, t + 0.05, rng.choice((84, 86, 88)), rng.uniform(0.1, 0.3)))
        t += rng.choice((0.25, 0.5))
    return notes


SCENES = {
    "so-melodia": {"bass": False, "chords": False, "hiss": False},
    "com-baixo": {"bass": True, "chords": False, "hiss": False},
    "com-acordes": {"bass": False, "chords": True, "hiss": False},
    "com-chiado": {"bass": False, "chords": False, "hiss": True},
    "mixagem": {"bass": True, "chords": True, "hiss": True},
}


def score(select=lead_line, seeds: range = range(8)) -> dict[str, tuple[float, float]]:
    """Por cena: (F1 por nota, tempo com a nota certa), médias das sementes."""
    out = {}
    for name, kw in SCENES.items():
        f1 = time = 0.0
        for seed in seeds:
            rng = random.Random(seed)
            ref = melody(rng)
            got = [(a, b, p[0]) for a, b, p in select(transcribe(ref, rng, **kw))]
            c = evaluate.compare(ref, got, max_offset=0.2)
            f1, time = f1 + c.f1 / len(seeds), time + c.time_correct / len(seeds)
        out[name] = (f1, time)
    return out


def test_scene_scores_do_not_regress():
    """Pisos ligeiramente abaixo do que o algoritmo atual obtém (medido com estas sementes).

    Experimento (2026-11): trocar a escolha gulosa por Viterbi (melody_line como sequência de
    maior pontuação) não mudou o F1 (0,848 nas duas, 32 sementes); o ganho só vinha de pesos
    que favorecem a altura, o que é viés da própria cena sintética. Por isso não foi adotado.
    """
    for name, (f1, time) in score().items():
        floor_f1, floor_time = FLOORS[name]
        assert f1 >= floor_f1, f"{name}: F1 {f1:.3f} < {floor_f1}"
        assert time >= floor_time, f"{name}: tempo certo {time:.3f} < {floor_time}"


# (F1, tempo certo) medidos com `lead_line` guloso (sementes 0-7) menos ~0,03 de folga
FLOORS = {
    "so-melodia": (0.86, 0.88),
    "com-baixo": (0.59, 0.58),
    "com-acordes": (0.68, 0.75),
    "com-chiado": (0.86, 0.88),
    "mixagem": (0.62, 0.68),
}


if __name__ == "__main__":
    for name, (f1, time) in score().items():
        print(f"{name:12s} F1 {f1:.3f}  tempo certo {time:.3f}")
