"""Fluxo único: URL ou arquivo -> (stem) -> melodia -> onda quadrada -> WAV para a bobina."""

import math
import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import arrange, beatgrid, fidelity, game, mt3, rmvpe
from . import grade as grading
from . import notes as notes_mod
from .analysis import analyze
from .calibrate import write_mono_wav
from .fetch import fetch, is_url
from .ffmpeg import decode_mono, trim_audio
from .midi import (
    ALL_PARTS,
    RATE,
    Note,
    beat_period,
    best_shift,
    clip_notes,
    combine_parts,
    contour_fold,
    coverage,
    drop_ghost_notes,
    fill_pauses,
    lead_line,
    median_note_ms,
    notes_from,
    out_of_range_fraction,
    overlap_fraction,
    render,
    select_part,
    skyline,
    tempo_grid,
    to_grid,
    transpose,
    write_midi,
)
from .noteblock import NOTE_EXTS, fft_notes, nbs_tick, noteblock_style, read_parts
from .profile import Profile
from .progress import stage, stepper
from .separate import (
    SEPARATOR_CHOICES,
    can_separate,
    model_for,
    separate,
    separate_band,
    stem_path,
)
from .voice import voice_notes

STEM_CHOICES = ("other", "vocals", "piano", "guitar", "mix")  # "mix" = sem separação
STYLE_CHOICES = ("auto", *fidelity.PRESETS)
# formas de converter: melody = transcrição de notas (áudio) / trilhas do arquivo (.mid, .nbs);
# exact = frequência exata de uma voz ou instrumento solo (só áudio);
# noteblock = como os conversores de Minecraft: uma batida por tique, nas 25 notas do note block
# vocalpitch = melodia cantada medida direto na música pelo RMVPE (só áudio)
# mt3 = transcrição de vários instrumentos com o YourMT3+ (só áudio)
# auto = se a música é cantada, a voz separada com os instrumentos nas pausas; senão, transcrição
# melobass = arranjo "melodia + baixo": como a auto, com a melodia limpa e toques do baixo no meio
# beatmap = transcrição recortada nos ataques de um mapa do Beat Saber (só áudio baixado do BeatSaver)
METHOD_CHOICES = (
    "melody",
    "exact",
    "noteblock",
    "vocalpitch",
    "mt3",
    "auto",
    "melobass",
    "beatmap",
)
AUDIO_ONLY = ("exact", "vocalpitch", "mt3", "auto", "beatmap")
KEEP_PITCH = (
    "exact",
    "vocalpitch",
)  # altura medida na voz: nenhuma nota sai do lugar se cabe  # "auto" = melhor score da busca duty x gate
PEAK_DB = -8.0  # nível que a bobina tocou bem (referência Mario)
FALLBACK_RANGE = (100.0, 800.0)
TRIM_PAD = 1.0  # s de áudio além do trecho pedido, de cada lado, para separar e transcrever
OVERLAP_WARN = 0.3  # acima disso a transcrição é muito polifônica para uma bobina
MAX_PEAK = -3.0
OUT_OF_RANGE_WARN = 0.2  # mesmo após transpor, muita nota fora da faixa vira salto de oitava
MOVED_WARN = 0.05  # acima disso avisa que parte da melodia mudou de oitava para caber na faixa
FAST_NOTE_MS = 100  # mediana abaixo disso: o arco não tem tempo de formar (Mario ~140 ms)

# modo automático: a música é cantada se a voz separada tem pelo menos esta energia (dB em relação à
# mixagem). Medido com o Demucs: 13 faixas instrumentais ficaram entre -61 e -28; 6 cantadas, >= -1
SUNG_DB = -15.0

Progress = Callable[[str], None]
# forma de conversão -> etapa que extrai as notas (o resto usa a transcrição do Basic Pitch)
EXTRACT_STAGE = {"exact": "voice", "vocalpitch": "rmvpe", "noteblock": "fft", "mt3": "mt3"}


def _extract_stage(method: str, stem: str) -> str:
    """Etapa que extrai as notas. A voz separada da música é lida como canto (`sung_notes`),
    bem mais lenta que o medidor de altura: tem etapa própria para a previsão de tempo."""
    if method == "exact" and stem == "vocals":
        return "sung"
    return EXTRACT_STAGE.get(method, "transcribe")


def stage_plan(
    method: str,
    stem: str,
    separator: str = "demucs",
    *,
    is_midi: bool,
    is_url: bool = False,
    trimmed: bool = False,
    graded: bool = False,
) -> list[tuple[str, str | None]]:
    """Etapas que `process` vai abrir, em ordem: (etapa, separação ou None).

    A separação ("modelo:parte") identifica o que fica em cache: quem já tem o stem pula a etapa.
    Segue os mesmos ramos de `process`; se um mudar, o outro muda junto.
    """
    plan: list[tuple[str, str | None]] = []
    if is_url:
        plan.append(("download", None))
    if trimmed and not is_midi:
        plan.append(("trim", None))
    if is_midi:
        if graded:
            plan.append(("grade", None))
        return [*plan, ("render", None)]
    sep_ok = can_separate()
    if stem != "mix":
        model = model_for(stem, separator)
        plan.append((f"separate.{model}", f"{model}:{stem}"))
    if method == "auto":
        if sep_ok:
            plan += [("separate.htdemucs", "htdemucs:vocals"), ("sung", None)]
        plan.append(("transcribe", None))
    elif method == "melobass":
        plan += [("separate.band", "htdemucs:band"), ("sung", None), ("transcribe", None)]
    else:
        plan.append((_extract_stage(method, stem), None))
    if graded:
        if sep_ok and method != "melobass":
            plan.append(("separate.htdemucs", "htdemucs:vocals"))
        plan.append(("grade", None))
    plan.append(("render", None))
    done: set[str] = set()  # cada separação roda uma vez só; depois vem do cache
    unique = []
    for key, sep in plan:
        if sep is not None:
            if sep in done:
                continue
            done |= covered(sep)
        unique.append((key, sep))
    return unique


BAND = ("vocals", "drums", "bass", "other")


def covered(sep: str) -> set[str]:
    """Separações que `sep` deixa prontas: as 4 partes juntas trazem cada uma delas."""
    model, part = sep.split(":")
    return {sep, *(f"{model}:{x}" for x in BAND)} if part == "band" else {sep}


def is_cached(sep: str, audio: Path, workdir: Path) -> bool:
    """A separação `sep` ("modelo:parte" ou "htdemucs:band") já está no disco para `audio`?"""
    model, part = sep.split(":")
    out = workdir / "separated"
    parts = BAND if part == "band" else (part,)
    return all(stem_path(audio, x, out, model).exists() for x in parts)


def _replan(
    progress: Progress, plan: list[tuple[str, str | None]], audio: Path, workdir: Path
) -> None:
    set_plan = getattr(progress, "set_plan", None)
    if set_plan is not None:
        set_plan([k for k, sep in plan if sep is None or not is_cached(sep, audio, workdir)])


def _sep_stage(
    progress: Progress, key: str, sep: str, audio: Path, workdir: Path, message: str
) -> None:
    """Abre a etapa de separação, a não ser que o stem já esteja em cache (aí só avisa)."""
    if is_cached(sep, audio, workdir):
        progress(message)
    else:
        stage(progress, key, message)


def _set_audio(progress: Progress, audio: Path) -> None:
    set_audio = getattr(progress, "set_audio", None)
    if set_audio is not None:
        try:
            set_audio(_duration(audio))
        except Exception:  # noqa: BLE001, S110 - a duração só melhora a previsão
            pass


def _duration(path: Path) -> float:
    if path.suffix.lower() == ".wav":
        import wave

        with wave.open(str(path)) as w:
            return w.getnframes() / w.getframerate()
    return len(decode_mono(path, 8000)) / 8000


@dataclass(frozen=True)
class Result:
    wav: Path
    notes_file: Path  # JSON com as notas geradas e as editadas
    original: Path | None  # áudio de origem (None se a entrada foi .mid)
    stem: str
    min_hz: float
    max_hz: float
    notes: int
    segments: int
    overlap: float
    shift: int  # semitons aplicados à música inteira para caber na faixa
    out_of_range: float  # fração do tempo fora da faixa depois do shift (antes de dobrar)
    median_note_ms: float
    moved: float  # fração do tempo em notas que saíram da oitava original para caber na faixa
    peak_db: float
    clipped: bool
    parts: tuple = ()  # .mid: trilhas disponíveis (dicts id/name/notes/lo/hi/chosen) para o usuário trocar
    part: int | None = None  # .mid: id da trilha usada
    duty: float = 0.5  # ciclo de trabalho da onda (0.5 = quadrada simétrica)
    gate: float = 1.0  # fração de cada nota que soa (1.0 = legato)
    style: str = "classic"  # preset escolhido (STYLE_CHOICES)
    fidelity: dict = field(default_factory=dict)  # ver `fidelity_info`
    bpm: float | None = (
        None  # áudio com pulso firme: tempo da grade em que as notas foram encaixadas
    )
    lead: str = ""  # modo automático: "voice" ou "instrument" (de onde veio a melodia)
    grade: float | None = None  # nota comum entre as formas (ver `grade.py`); None = não medida

    @property
    def midi(self) -> Path:
        """.mid das notas atuais (regravado a cada edição), ao lado do WAV."""
        return self.wav.with_suffix(".mid")

    @property
    def ok(self) -> bool:
        return self.peak_db <= MAX_PEAK and not self.clipped


def process(
    source: str,
    workdir: Path,
    profile: Profile | None,
    stem: str = "other",
    progress: Progress = lambda _msg: None,
    part: int | None = None,
    style: str = "classic",
    start: float = 0.0,
    end: float | None = None,
    method: str = "melody",
    separator: str = "demucs",
    graded: bool = False,
) -> Result:
    """`source` é URL http(s) ou caminho de áudio/.mid. Saída em workdir/output/<nome>.wav.

    `part` (só .mid): id da trilha (trilha*16+canal); -1 = todas; None = combina automaticamente
    as trilhas que parecem melodia (a melhor manda, as outras preenchem as pausas dela).
    `start`/`end` (s): processa só esse trecho da música (o tempo da saída começa em `start`).
    `style`: o padrão é a quadrada de 50% que a bobina já tocou bem; "auto" usa a busca de estilo.
    `method` (ver METHOD_CHOICES): "exact" é para uma voz só (cantarolar, assobiar) e mede a
    frequência exata de cada nota (sem transcritor, grade rítmica ou arredondar para o semitom);
    "noteblock" converte como os conversores de músicas para Minecraft.
    `graded`: mede a nota comum entre as formas (no áudio, separa a voz se ainda não separou).
    """
    if method not in METHOD_CHOICES:
        raise ValueError(f"forma de conversão inválida: {method}")
    if separator not in SEPARATOR_CHOICES:
        raise ValueError(f"separador inválido: {separator}")
    if stem not in STEM_CHOICES:
        raise ValueError(f"stem inválido: {stem}")
    if style not in STYLE_CHOICES:
        raise ValueError(f"estilo inválido: {style}")
    if start < 0 or (end is not None and end - start < 1):
        raise ValueError("trecho inválido: o fim precisa ser pelo menos 1 s depois do início")
    trimmed = start > 0 or end is not None
    min_hz, max_hz = (profile.min_hz, profile.max_hz) if profile else FALLBACK_RANGE
    url = is_url(source)
    plan = stage_plan(
        method,
        stem,
        separator,
        is_midi=not url and Path(source).suffix.lower() in NOTE_EXTS,
        is_url=url,
        trimmed=trimmed,
        graded=graded,
    )
    getattr(progress, "set_plan", lambda _k: None)([k for k, _ in plan])

    if url:
        stage(progress, "download", "Baixando áudio...")
        original = fetch(
            source,
            workdir / "input",
            cookies=workdir / "cookies.txt",
            on_progress=stepper(progress),
        )
    else:
        original = Path(source).expanduser()
        if not original.is_file():
            raise ValueError(f"arquivo não encontrado: {original}")
    is_midi = original.suffix.lower() in NOTE_EXTS  # .mid ou .nbs: já traz as notas
    source_audio, pre = original, 0.0  # áudio que é separado/transcrito; margem antes do trecho
    if trimmed and not is_midi:  # corta antes de separar: o Demucs só roda no trecho
        stage(progress, "trim", "Cortando o trecho...")
        # com margem: o Demucs e o Basic Pitch perdem notas no último ~0,5 s de um arquivo
        pre = min(TRIM_PAD, start)
        stop = None if end is None else end + TRIM_PAD
        source_audio = trim_audio(original, start - pre, stop, workdir / "input")
        original = trim_audio(original, start, end, workdir / "input")  # o que o usuário ouve

    origin = source_audio
    if not is_midi:
        _set_audio(progress, source_audio)
        _replan(progress, plan, source_audio, workdir)
    if method in AUDIO_ONLY and is_midi:
        raise ValueError(f"'{method}' é para áudio, não para arquivo de notas")
    beats = beatgrid.load(Path(source)) if method == "beatmap" else None
    if method == "beatmap" and beats is None:
        raise ValueError("'ritmo do Beat Saber' só vale para música baixada do BeatSaver")
    if stem != "mix" and not is_midi:
        engine = {"demucs": "Demucs", "demucs_hq": "Demucs fino", "roformer": "RoFormer"}[separator]
        if stem in ("piano", "guitar"):
            engine = "Demucs de 6 partes"
        elif separator == "roformer" and stem != "vocals":
            engine = "Demucs"
        model = model_for(stem, separator)
        _sep_stage(
            progress,
            f"separate.{model}",
            f"{model}:{stem}",
            source_audio,
            workdir,
            f"Isolando '{stem}' com {engine} (CPU, pode levar minutos na 1ª vez)...",
        )
        origin = separate(
            source_audio, stem, workdir / "separated", separator, on_progress=stepper(progress)
        )

    if is_midi or method in ("auto", "melobass"):
        progress("Extraindo a melodia...")
    else:
        stage(progress, _extract_stage(method, stem), "Extraindo a melodia...")
    parts_info, chosen_part, bpm, lead = (), None, None, ""
    bass: list[tuple] = []  # só na forma "melobass"
    melody_audio = origin  # de onde sai a melodia tocada por instrumentos
    if method == "auto":
        sung, backing, length = _find_voice(source_audio, workdir, progress)
        # sem o Demucs não se sabe se há voz: `lead` fica vazio
        lead = "voice" if sung else "instrument" if can_separate() else ""
        stage(progress, "transcribe", "Extraindo a melodia...")
    elif method == "melobass" and not is_midi:
        if not can_separate():
            raise ValueError("'melodia + baixo' precisa do Demucs (versão completa do app)")
        _sep_stage(
            progress,
            "separate.band",
            "htdemucs:band",
            source_audio,
            workdir,
            "Separando voz, baixo e instrumentos com Demucs (pode levar minutos)...",
        )
        band = separate_band(source_audio, workdir / "separated", on_progress=stepper(progress))
        sung, _, length = _find_voice(source_audio, workdir, progress)
        backing = melody_audio = band["other"]
        bass = arrange.bass_notes(band["bass"])
        lead = "voice" if sung else "instrument"
        stage(progress, "transcribe", "Extraindo a melodia...")
    if is_midi:
        parts = read_parts(origin)
        if trimmed:
            for p in parts:
                p.notes = clip_notes(p.notes, start, end)
            parts = [p for p in parts if p.notes]
        if part is None:  # automático: melodia combinada de várias trilhas
            notes, used = combine_parts(parts)
        else:
            chosen = select_part(parts, part)
            chosen_part, notes = chosen.id, chosen.notes
            used = {p.id: coverage(p.notes)[0] for p in parts} if part == ALL_PARTS else {}
            used = used or {chosen.id: coverage(notes)[0]}
        parts_info = tuple(
            {
                "id": p.id,
                "name": p.name,
                "notes": len(p.notes),
                "lo": min((n.pitch for n in p.notes), default=0),
                "hi": max((n.pitch for n in p.notes), default=0),
                "used": round(used.get(p.id, 0.0), 1),  # segundos desta trilha na melodia final
            }
            for p in parts
        )
        # .mid tem notas limpas e a voz mais aguda é a melodia (baixo/raiz sustentado fica
        # abaixo); a pontuação por amplitude serve para notas transcritas de áudio, não para
        # velocity de MIDI (raízes de violão, longas e fortes, ganhavam do riff: 29% do tempo no Blue)
        segments = skyline(drop_ghost_notes(notes), 1, 0.06, 0.02)
        if method == "noteblock":
            segments = noteblock_style(segments, nbs_tick(origin))
        elif method == "melobass":  # as notas do arquivo são exatas: só entra o baixo, sem limpeza
            main = chosen_part if part is not None else max(used, key=used.get, default=None)
            low = arrange.bass_part(parts, main)
            bass = arrange.lowest_line(low.notes) if low else []
    elif method in ("exact", "noteblock", "vocalpitch") or lead == "voice":
        if lead == "voice":  # a voz manda; introdução, solo e ponte vêm da transcrição
            if method == "melobass":
                sung = arrange.clean_melody(sung)
            segments = fill_pauses(sung, lead_line(notes_from(backing)), length)
        elif method == "exact":
            # a voz separada de uma música é canto: o GAME acha as notas melhor que as regras
            segments = sung_notes(origin, progress) if stem == "vocals" else voice_notes(origin)
        elif method == "vocalpitch":
            progress("Medindo a melodia cantada (RMVPE; 1ª vez baixa o modelo, 362 MB)...")
            segments = rmvpe.voice_notes(origin)
        else:
            segments = noteblock_style(fft_notes(origin))
        notes = [Note(a, b, p[0]) for a, b, p in segments]
        if pre or end is not None:  # tira a margem do trecho, como no áudio
            segments = _cut_margin(segments, pre, start, end)
    else:
        if method == "mt3":
            progress("Transcrevendo com o YourMT3+ (lento em CPU; 1ª vez baixa o modelo)...")
            notes = mt3.transcribe_notes(origin)
        else:
            notes = notes_from(melody_audio)
        segments = lead_line(notes)
        if method == "melobass":
            segments = arrange.clean_melody(segments)
        grid = None
        if beats:  # ataques marcados à mão no mapa: o áudio cortado começa em `start - pre`
            segments = beatgrid.to_beats(segments, [t - (start - pre) for t in beats["onsets"]])
            bpm = beats["bpm"]
        else:
            # transcrição de áudio: o ritmo sai torto (início das notas ±50 ms, notas quebradas
            # ao acaso); se a música tem pulso firme, as notas são encaixadas na grade dele
            grid = tempo_grid(notes, beat_period(source_audio)) if segments else None
        if grid:
            segments = to_grid(segments, *grid)
            bass = to_grid(bass, *grid)
            bpm = 60.0 / grid[0]
            while bpm >= 180:  # a grade é uma subdivisão da batida; BPM plausível para o .mid
                bpm /= 2
        if pre or end is not None:  # tira a margem: o tempo volta a contar do início do trecho
            segments = _cut_margin(segments, pre, start, end)
    if not segments:
        raise ValueError("nenhuma nota detectada; tente outro som (stem) ou outro arquivo")
    shift = best_shift(segments, min_hz, max_hz)
    segments = transpose(segments, shift)
    out_of_range = out_of_range_fraction(segments, min_hz, max_hz)
    shifted = segments
    # voz dentro da faixa: nenhuma nota sai do lugar
    if out_of_range or (method not in KEEP_PITCH and lead != "voice"):
        segments = contour_fold(segments, min_hz, max_hz, profile.notes if profile else ())
    moved = _moved_fraction(shifted, segments)
    if bass:
        if not is_midi and (pre or end is not None):
            bass = _cut_margin(bass, pre, start, end)
        bass = arrange.fold_bass(bass, min_hz, max_hz, profile.notes if profile else ())
        segments = arrange.weave_bass(segments, bass, on_grid=bpm is not None)

    grade = None
    if graded:
        if not is_midi and can_separate():
            _sep_stage(
                progress,
                "separate.htdemucs",
                "htdemucs:vocals",
                source_audio,
                workdir,
                "Separando a voz para dar a nota...",
            )
            separate(source_audio, "vocals", workdir / "separated", on_progress=stepper(progress))
        stage(progress, "grade", "Dando a nota...")
        if is_midi:
            auto_notes, _ = combine_parts(parts)
            ref = grading.reference_notes(skyline(drop_ghost_notes(auto_notes), 1, 0.06, 0.02))
        else:
            span = None if end is None else end - start
            ref = grading.reference_audio(_melody_reference(source_audio, workdir), pre, span)
        grade = round(grading.score(ref, segments), 3)

    stage(progress, "render", "Gerando a onda quadrada...")
    suffix = f".t{chosen_part}" if chosen_part is not None and part is not None else ""
    if method != "melody":  # cada forma de conversão tem o próprio arquivo
        suffix += f".{method}"
    if separator != "demucs" and stem != "mix" and not is_midi:
        suffix += f".{separator}"
    if trimmed and is_midi:  # no áudio o trecho já está no nome do arquivo cortado
        suffix += f".{start:g}-{'fim' if end is None else format(end, 'g')}"
    out = workdir / "output" / f"{original.stem}.{stem}{suffix}.wav"  # um arquivo por stem/trilha
    out.parent.mkdir(parents=True, exist_ok=True)
    progress("Medindo a fidelidade ao original...")
    ref = (
        fidelity.reference_from_notes(skyline(notes, 1, 0.06, 0.0))
        if is_midi
        else fidelity.reference_from_audio(
            decode_mono(origin, RATE)[int(pre * RATE) :], min_hz, max_hz
        )
    )
    chosen, table = fidelity.search(ref, segments, min_hz, max_hz)
    info = fidelity_info(table, chosen)
    key, duty, gate = pick_style(info, style)
    write_mono_wav(out, render(segments, min_hz, max_hz, PEAK_DB, duty, gate), RATE)
    editable = notes_mod.from_segments(segments)
    notes_file = out.with_suffix(".notes.json")
    notes_mod.save(notes_file, min_hz, max_hz, editable, editable)
    write_midi(out.with_suffix(".mid"), segments, bpm)
    report = analyze(decode_mono(out))
    return Result(
        wav=out,
        notes_file=notes_file,
        original=None if is_midi else original,
        stem="mix" if (stem == "mix" or is_midi) else stem,
        min_hz=min_hz,
        max_hz=max_hz,
        notes=len(notes),
        segments=len(segments),
        overlap=0.0 if is_midi else overlap_fraction(notes),
        shift=shift,
        out_of_range=out_of_range,
        median_note_ms=median_note_ms(segments),
        moved=moved,
        peak_db=report.peak_db,
        clipped=report.clipped,
        parts=parts_info,
        part=chosen_part,
        duty=duty,
        gate=gate,
        style=key,
        fidelity=info,
        bpm=bpm,
        lead=lead,
        grade=grade,
    )


def _cut_margin(segments: list[tuple], pre: float, start: float, end: float | None) -> list[tuple]:
    """Tira a margem cortada além do trecho pedido: o tempo volta a contar do início do trecho."""
    stop = math.inf if end is None else end - start
    return [
        (max(a - pre, 0.0), min(b - pre, stop), p)
        for a, b, p in segments
        if min(b - pre, stop) - max(a - pre, 0.0) >= 0.03
    ]


def _find_voice(audio: Path, workdir: Path, progress: Progress) -> tuple[list, Path, float]:
    """(notas cantadas, áudio sem a voz, duração em s); sem notas se a música é instrumental.

    Sem o Demucs (imagem lite) não dá para saber se há voz: um medidor de altura rodando na
    mixagem acha "voz" também em música instrumental. Aí fica a transcrição de sempre.
    """
    if not can_separate():
        return [], audio, 0.0
    _sep_stage(
        progress,
        "separate.htdemucs",
        "htdemucs:vocals",
        audio,
        workdir,
        "Separando a voz com Demucs (CPU, pode levar minutos)...",
    )
    voice = separate(audio, "vocals", workdir / "separated", on_progress=stepper(progress))
    sung, length = _is_sung(voice, audio)
    if not sung:
        return [], audio, length
    stage(progress, "sung", "Lendo as notas cantadas...")
    return sung_notes(voice, progress), voice.with_name("no_vocals.wav"), length


def sung_notes(voice: Path, progress: Progress = lambda _msg: None) -> list[tuple]:
    """Notas (início, fim, (altura,)) da voz cantada já separada da música.

    Usa o GAME, treinado para achar onde cada nota cantada começa e acaba. Em 13 músicas do
    MIR-ST500 (voz separada pelo Demucs) acertou 68% das notas e 86% do tempo, contra 35% e 69%
    do medidor de altura com regras (`voice_notes`), que fica como reserva: sem o onnxruntime,
    com `COIL_GAME=off` ou se o modelo não puder ser baixado. `COIL_GAME` também escolhe o
    tamanho (small, medium, large); o pequeno rendeu o mesmo que os maiores.
    """
    size = os.environ.get("COIL_GAME", game.DEFAULT).strip().lower()
    if size in game.MODELS and game.available():
        try:
            if not game.downloaded(size):
                mb = round(game.MODELS[size] / 1e6)
                progress(f"Baixando o modelo de notas cantadas (GAME, {mb} MB, só na 1ª vez)...")
            return game.voice_notes(voice, size)
        except (RuntimeError, OSError, ValueError, MemoryError) as e:
            progress(f"GAME indisponível ({e}); lendo as notas pelo medidor de altura...")
    return voice_notes(voice)


def _is_sung(voice: Path, audio: Path) -> tuple[bool, float]:
    """(a voz separada tem energia de canto, duração da música em s)."""
    sung, mix = (decode_mono(p, 16000) for p in (voice, audio))
    energy, total = float(np.mean(sung**2)), float(np.mean(mix**2))
    return energy > total * 10 ** (SUNG_DB / 10), len(mix) / 16000


def _melody_reference(audio: Path, workdir: Path) -> Path:
    """Referência da nota comum: a voz separada se a música é cantada; senão, a mixagem."""
    if not can_separate():
        return audio
    voice = separate(audio, "vocals", workdir / "separated")
    return voice if _is_sung(voice, audio)[0] else audio


def fidelity_info(table: list, auto: "fidelity.Style") -> dict:
    """Resultado da busca em formato JSON: o estilo automático e o score de cada preset."""
    rows = {(st.duty, st.gate): sc for st, sc in table}
    presets = [
        {
            "id": "auto",
            "label": "Automático (melhor score)",
            "duty": auto.duty,
            "gate": auto.gate,
            "scores": rows[(auto.duty, auto.gate)].to_dict(),
        }
    ]
    for key, (label, duty, gate) in fidelity.PRESETS.items():
        sc = rows.get((duty, gate))
        presets.append(
            {
                "id": key,
                "label": label,
                "duty": duty,
                "gate": gate,
                "scores": sc.to_dict() if sc else None,
            }
        )
    return {
        "auto": {"duty": auto.duty, "gate": auto.gate},
        "presets": presets,
        "measured_brightness": any(sc.brightness is not None for _, sc in table),
    }


def pick_style(info: dict, style: str) -> tuple[str, float, float]:
    """(preset, duty, gate) do preset pedido; 'auto' usa o melhor da busca."""
    for p in info["presets"]:
        if p["id"] == style:
            return style, p["duty"], p["gate"]
    raise ValueError(f"estilo inválido: {style}")


def restyle(result: Result, style: str) -> Result:
    """Re-renderiza as notas atuais (editadas ou não) com outro preset de duty/gate."""
    if style not in STYLE_CHOICES:
        raise ValueError(f"estilo inválido: {style}")
    key, duty, gate = pick_style(result.fidelity, style)
    current = notes_mod.load(result.notes_file)["current"]
    samples = render(
        notes_mod.to_segments(current), result.min_hz, result.max_hz, PEAK_DB, duty, gate
    )
    write_mono_wav(result.wav, samples, RATE)
    report = analyze(decode_mono(result.wav))
    return replace(
        result, duty=duty, gate=gate, style=key, peak_db=report.peak_db, clipped=report.clipped
    )


def _moved_fraction(before: list[tuple], after: list[tuple]) -> float:
    total = sum(b - a for a, b, _ in before)
    moved = sum(b - a for (a, b, p), (_, _, q) in zip(before, after, strict=True) if p != q)
    return moved / total if total else 0.0


def apply_edit(result: Result, raw_notes: list[dict]) -> tuple[Result, list[notes_mod.EditNote]]:
    """Valida as notas editadas, re-renderiza o WAV (mesmo `render` do pipeline) e salva o JSON."""
    saved = notes_mod.load(result.notes_file)
    cleaned = notes_mod.validate(raw_notes, result.min_hz, result.max_hz)
    if not cleaned:
        raise ValueError("nenhuma nota: o resultado ficaria em silêncio")
    samples = render(
        notes_mod.to_segments(cleaned),
        result.min_hz,
        result.max_hz,
        PEAK_DB,
        result.duty,
        result.gate,
    )
    write_mono_wav(result.wav, samples, RATE)
    notes_mod.save(result.notes_file, result.min_hz, result.max_hz, saved["generated"], cleaned)
    write_midi(result.midi, notes_mod.to_segments(cleaned), result.bpm)
    report = analyze(decode_mono(result.wav))
    updated = replace(result, segments=len(cleaned), peak_db=report.peak_db, clipped=report.clipped)
    return updated, cleaned
