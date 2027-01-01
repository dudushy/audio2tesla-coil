"""API web do coil-prep: recebe link ou arquivo, gera a melodia em onda quadrada e serve o áudio."""

import hashlib
import json
import os
import re
import threading
import time
import uuid
from dataclasses import asdict, replace
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import (
    backup,
    beatgrid,
    beatsaver,
    bimmuda,
    bitmidi,
    bmpmidi,
    buzzersongs,
    chordpacks,
    coilmidi,
    encore,
    feedback,
    history,
    importers,
    lakh,
    learn,
    library,
    midis101,
    midiworld,
    nbssongs,
    openscore,
    recording,
    ringtones,
    rockcorpus,
    scores,
    spotify,
    xivmidi,
)
from .. import notes as notes_mod
from ..calibrate import write_mono_wav
from ..fetch import is_url
from ..ffmpeg import FfmpegError, wav_to_mp3
from ..midi import RATE, render, write_midi
from ..noteblock import NOTE_EXTS, write_nbs
from ..pipeline import (
    FALLBACK_RANGE,
    METHOD_CHOICES,
    PEAK_DB,
    STEM_CHOICES,
    STYLE_CHOICES,
    apply_edit,
    restyle,
)
from ..profile import (
    COIL_HIGH,
    COIL_LOW,
    Profile,
    load_profile,
    profile_from_notes,
    save_profile,
)
from ..separate import SEPARATOR_CHOICES, can_separate, model_for
from .jobs import JobManager

# build do frontend Angular (`npm run build` em frontend/); não vai para o Git
STATIC = Path(__file__).parent / "static"
NOT_BUILT = (
    "<!doctype html><html lang='pt-BR'><meta charset='utf-8'><title>coil-prep</title>"
    "<h1>coil-prep: falta compilar o frontend</h1>"
    "<p>Na pasta <code>frontend/</code>, rode <code>npm ci</code> e <code>npm run build</code> "
    "e recarregue esta página. A API já está no ar.</p></html>"
)
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".opus", ".m4a", ".webm"}
# partituras e melodias em texto (MusicXML, ABC, RTTTL, .txt do UltraStar) viram .mid ao chegar
KAR_EXT = ".kar"  # karaokê: é um MIDI com a letra, guardado como .mid
UPLOAD_EXTS = AUDIO_EXTS | NOTE_EXTS | importers.EXTS | {KAR_EXT}
# formatos que gravadores de navegador/celular produzem (aceitos só como gravação)
RECORDING_EXTS = AUDIO_EXTS | {".mp4", ".aac", ".3gp", ".amr"}
MAX_SCORE = 20 * 1024 * 1024  # partitura: bem menos que o teto de áudio
MAX_UPLOAD = 100 * 1024 * 1024  # 100 MB


class FeedbackIn(BaseModel):
    rating: int
    tag: str | None = None


class BestIn(BaseModel):
    job_id: str  # variação que soou melhor no lote


class NoteIn(BaseModel):
    id: int | None = None
    start: float
    end: float
    pitch: float  # fracionária = afinação exata (gravação de voz)


class NotesIn(BaseModel):
    notes: list[NoteIn]


class PartIn(BaseModel):
    part: int | None = None  # None = automático; -1 = todas as trilhas


class StyleIn(BaseModel):
    style: str


class LiveIn(BaseModel):
    format: str  # wav | mid | mp3
    notes: list[NoteIn]
    fit: bool = True  # True = dobra por oitavas para a faixa calibrada (o que a bobina toca)


METHOD_LABELS = {
    "melody": "transcrição",
    "exact": "afinação exata",
    "noteblock": "estilo Note Block",
    "vocalpitch": "voz da música (RMVPE)",
    "auto": "automático",
    "melobass": "melodia + baixo",
    "mt3": "YourMT3+",
    "beatmap": "ritmo do Beat Saber",
}


SEPARATOR_LABELS = {"demucs": "Demucs", "demucs_hq": "Demucs fino", "roformer": "RoFormer"}

# "inteligente": gera as formas que mais acertaram nos testes e dá a mesma nota a todas
# (ver grade.py); a interface destaca a maior. Sem o Demucs só sobram as que usam a mixagem.
SMART = "smart"
SMART_AUDIO = (
    ("mix", "auto"),
    ("mix", "melobass"),
    ("vocals", "exact"),
    ("vocals", "melody"),
    ("other", "melody"),
    ("mix", "noteblock"),
)
SMART_LITE = (("mix", "melody"), ("mix", "exact"), ("mix", "noteblock"))
SMART_NOTES = ("melody", "all", "noteblock", "melobass")
# áudio que veio com mapa do Beat Saber: a transcrição recortada nos ataques entra na disputa.
# Na voz não: o mapa marca bateria e instrumentos, e recortar as sílabas nele piorou a nota
SMART_BEATS = (("other", "beatmap"), ("mix", "beatmap"))
SMART_BEATS_LITE = (("mix", "beatmap"),)


def smart_plan(is_notes: bool, beats: bool = False) -> list[tuple]:
    if is_notes:
        return batch_plan(True, ["mix"], list(SMART_NOTES))
    plan = []
    chosen = SMART_AUDIO if can_separate() else SMART_LITE
    if beats:
        chosen = (*chosen, *(SMART_BEATS if can_separate() else SMART_BEATS_LITE))
    for stem, method in chosen:
        whole = method in ("auto", "melobass")
        label = METHOD_LABELS[method] if whole else f"{stem} · {METHOD_LABELS[method]}"
        plan.append((stem, None, method, "demucs", label))
    return plan


def batch_plan(
    is_notes: bool,
    stems: list[str],
    methods: list[str],
    separators: tuple = ("demucs",),
    beats: bool = False,
) -> list[tuple]:
    """(stem, trilha, forma de conversão, separador, rótulo) de cada variação de um lote.

    Áudio: cada parte x cada forma x cada separador (variações que dariam o mesmo resultado,
    como piano com dois separadores, saem uma vez só). Arquivo de notas (.mid/.nbs): "melody"
    vira trilhas automáticas e "all" (todas as trilhas misturadas); "exact" não se aplica.
    """
    if SMART in methods:  # o inteligente já escolhe as formas e as partes
        return smart_plan(is_notes, beats)
    if is_notes:
        names = {
            "melody": [(None, "melody", "trilhas automáticas")],
            "all": [(-1, "melody", "todas as trilhas")],
            "noteblock": [(None, "noteblock", "estilo Note Block")],
            "melobass": [(None, "melobass", "melodia + baixo")],
        }
        plan = [("mix", p, m, "demucs", lb) for k in methods for p, m, lb in names.get(k, [])]
        if not plan:
            raise HTTPException(
                422,
                "para .mid/.nbs escolha transcrição, melodia + baixo, todas as trilhas ou Note Block",
            )
        return plan
    methods = [m for m in methods if m != "all"]
    if not methods:  # (exact, vocalpitch e mt3 só valem para áudio; .mid/.nbs ficou acima)
        raise HTTPException(422, "escolha pelo menos uma forma de conversão para áudio")

    show_sep = list(separators) != ["demucs"]

    def label(stem: str, method: str, sep: str) -> str:
        if methods == ["melody"]:
            text = stem  # como antes: só o stem
        elif len(stems) == 1 and stem == "mix":
            text = METHOD_LABELS[method]
        else:
            text = f"{stem} · {METHOD_LABELS[method]}"
        return f"{text} · {SEPARATOR_LABELS[sep]}" if show_sep and stem != "mix" else text

    plan, seen = [], set()
    for m in ("auto", "melobass"):  # separam por conta própria: uma variação só, qualquer a parte
        if m in methods:
            plan.append(("mix", None, m, "demucs", METHOD_LABELS[m]))
    methods = [m for m in methods if m not in ("auto", "melobass")]
    for s in stems:
        for sep in separators:
            # mesmo modelo = mesmo resultado: mix não separa; piano/guitarra só têm um modelo
            key = (s, "none" if s == "mix" else model_for(s, sep))
            for m in methods:
                if (key, m) in seen:
                    continue
                seen.add((key, m))
                plan.append((s, None, m, sep if s != "mix" else "demucs", label(s, m, sep)))
    return plan


class HistoryIn(BaseModel):
    methods: str = ""  # vazio = o padrão de Gerar; "smart" = inteligente


class ProfileIn(BaseModel):
    min_hz: float | None = None
    max_hz: float | None = None
    notes: list[int] | None = None  # notas ouvidas na calibragem (dispensa min/max)


class NbsSongIn(BaseModel):
    name: str  # nome do arquivo no acervo (ver nbssongs.songs)
    methods: str = "melody,noteblock,all"


class LakhIn(BaseModel):
    path: str  # "Artista/Título.mid" do índice (ver lakh.index)
    methods: str = "melody,all"


class XivMidiIn(BaseModel):
    id: str
    title: str = ""
    artist: str = ""
    methods: str = "melody,all"


class RingtoneIn(BaseModel):
    id: str  # ver ringtones.index
    methods: str = "melody,all"


class PasteIn(BaseModel):
    text: str  # toque RTTTL ou música em ABC, como copiado de um site
    title: str = ""
    methods: str = "melody,all"


class BimmudaIn(BaseModel):
    path: str  # "bimmuda_dataset/<ano>/<pos>/<ano>_<pos>_full.mid" (ver bimmuda.index)
    methods: str = "melody,all"


class BmpMidiIn(BaseModel):
    id: int  # número da música no Bard Music Player
    methods: str = "melody,all"


class BuzzerIn(BaseModel):
    source: str  # "robsoncouto" ou "hibit" (ver buzzersongs.REPOS)
    path: str
    methods: str = "melody,all"


class RockCorpusIn(BaseModel):
    id: str  # ver rockcorpus.index
    methods: str = "melody,all"


class LiederIn(BaseModel):
    path: str  # "scores/<compositor>/<coleção>/<canção>/<id>.mxl" (ver openscore.index)
    methods: str = "melody,all"


class CoilMidiIn(BaseModel):
    source: str  # "tesla" ou "floppy" (ver coilmidi.REPOS)
    path: str
    methods: str = "melody,all"


class Midis101In(BaseModel):
    slug: str  # "91158-dancing-queen"
    title: str = ""
    methods: str = "melody,all"


class ChordsIn(BaseModel):
    id: str  # "modo:índice" (ver chordpacks.catalog)
    key: str = "C"
    style: str = "arpeggio"  # ou "root"
    methods: str = "melody,all"


class BeatSaverIn(BaseModel):
    id: str  # chave do mapa ("3d9af")
    title: str = ""
    artist: str = ""
    methods: str = "smart"  # o inteligente compara o ritmo do mapa com as outras formas


class EncoreIn(BaseModel):
    md5: str
    version: int = 0
    video: bool = False
    title: str = ""
    artist: str = ""
    methods: str = "melody,all"


class MidiWorldIn(BaseModel):
    id: int
    title: str = ""
    artist: str = ""
    methods: str = "melody,all"


class ScoreIn(BaseModel):
    file: str  # caminho no Mutopia: .mid ou -mids.zip
    title: str = ""
    member: str | None = None  # .mid escolhido dentro do .zip
    part: int | None = None  # trilha da melodia (peças em destaque)


def safe_name(filename: str) -> tuple[str, str]:
    """(nome limpo, extensão minúscula): remove diretórios e caracteres fora de [\\w.-]."""
    path = Path(filename.replace("\\", "/")).name
    stem = re.sub(r"[^\w.-]+", "_", Path(path).stem).strip("._")[:60] or "audio"
    return stem, Path(path).suffix.lower()


def pretty_title(job) -> str:
    """Nome legível para os downloads: "A Little Piece of Heaven - estilo Note Block".

    Tira o hash que o app põe no nome do arquivo enviado (-1a2b3c4d), extensões e "_".
    """
    stem = job.result.wav.stem if job.result else Path(job.source).stem
    # "<nome>-1a2b3c4d.rec.mix.t-1.noteblock" -> "<nome>": só os sufixos que o app acrescenta
    stem = re.sub(r"\.(mix|other|vocals)(\.[\w.-]*)?$", "", stem)
    stem = re.sub(r"(-[0-9a-f]{8})?(\.rec)?$", "", stem)
    stem = stem.replace("_", " ").strip() or "melodia"
    return f"{stem} - {job.variant}" if job.variant else stem


def display_title(name: str) -> str:
    """Nome de arquivo do app -> título: "Blue_(Da_Ba_Dee)-1a2b3c4d.mid" -> "Blue (Da Ba Dee)".

    Também tira o id do vídeo ("[dQw4w9WgXcQ]"), a marca de gravação e o trecho cortado.
    """
    stem = Path(name).stem
    stem = re.sub(r"\.[\d.]+-(fim|[\d.]+)$", "", stem)  # trecho: "<nome>.30-90"
    stem = re.sub(r"(-[0-9a-f]{8})?(\.rec)?$", "", stem)
    stem = re.sub(r"\s*\[[\w-]+\]$", "", stem)
    return stem.replace("_", " ").strip() or "melodia"


def profile_payload(p: Profile) -> dict:
    data = {"min_hz": p.min_hz, "max_hz": p.max_hz}
    return data | {"notes": list(p.notes)} if p.notes else data


def create_app(data_dir: Path, manager: JobManager | None = None, static: Path = STATIC) -> FastAPI:
    data_dir.mkdir(parents=True, exist_ok=True)
    jobs = manager or JobManager(data_dir)
    edit_lock = threading.Lock()
    picked: dict[str, str] = {}  # lote -> variação marcada como a que soou melhor

    def arm_for(job) -> str:
        """Forma de conversão da variação, no formato do modelo (ver learn.arm_of)."""
        notes = not is_url(job.origin) and Path(job.origin).suffix.lower() in NOTE_EXTS
        part = job.result.part if job.result is not None else None
        return learn.arm_of(
            "notes" if notes else "audio", job.stem, job.method, job.separator, part
        )

    def described(job) -> dict:
        return {"job_id": job.id, "arm": arm_for(job), "metrics": learn.metrics(job.result)}

    app = FastAPI(title="coil-prep", docs_url=None, redoc_url=None)

    # telas do app Angular: todas abrem o mesmo index.html e o roteador do navegador escolhe.
    # no-cache: os arquivos do build têm hash no nome, então só o index precisa ser conferido
    @app.get("/", include_in_schema=False)
    @app.get("/track/{job_id}", include_in_schema=False)
    @app.get("/soundpad", include_in_schema=False)
    @app.get("/calibrate", include_in_schema=False)
    @app.get("/scores", include_in_schema=False)
    def page():
        index = static / "index.html"
        if not index.is_file():
            return HTMLResponse(NOT_BUILT, status_code=503)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    # endereços antigos (favoritos salvos) levam aos novos
    def moved(new: str):
        return lambda: RedirectResponse(new, status_code=308)

    for old, new in (("teclado", "soundpad"), ("calibrar", "calibrate"), ("partituras", "scores")):
        app.get(f"/{old}", include_in_schema=False)(moved(f"/{new}"))

    @app.get("/faixa/{job_id}", include_in_schema=False)
    def old_track(job_id: str):
        return RedirectResponse(f"/track/{quote(job_id)}", status_code=308)

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon():
        return FileResponse(static / "favicon.svg", media_type="image/svg+xml")

    @app.get("/api/bitmidi/search")
    def bitmidi_search(q: str, page: int = 0):
        try:
            return bitmidi.search(q, page)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui consultar o BitMidi agora") from None

    async def save_source(
        url: str, file: UploadFile | None, is_recording: bool = False
    ) -> tuple[str, bool]:
        """Valida link OU arquivo e devolve (fonte, é .mid). O arquivo vai para data/input."""
        url = url.strip()
        if bool(url) == (file is not None and bool(file.filename)):
            raise HTTPException(422, "envie um link OU um arquivo")
        if url:
            if not is_url(url):
                raise HTTPException(422, "o link precisa começar com http:// ou https://")
            if spotify.is_spotify(url):  # vira o link do YouTube antes de entrar na fila
                try:
                    found = await run_in_threadpool(spotify.find, url, data_dir / "cookies.txt")
                except ValueError as e:
                    raise HTTPException(422, str(e)) from None
                except OSError:
                    raise HTTPException(
                        502, "não consegui consultar o Spotify ou o YouTube agora"
                    ) from None
                return found.url, False
            return url, False
        name, ext = safe_name(file.filename)
        if ext not in (RECORDING_EXTS if is_recording else UPLOAD_EXTS):
            raise HTTPException(422, f"formato não suportado: {ext or '(sem extensão)'}")
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "arquivo maior que 100 MB")
        if ext == KAR_EXT and not is_recording:
            if not data.startswith(b"MThd"):
                raise HTTPException(422, "este .kar não é um karaokê em MIDI")
            ext = ".mid"
        # hash no nome: o mesmo arquivo reaproveita o cache do Demucs ao testar outro stem
        if ext in importers.EXTS and not is_recording:  # partitura ou melodia em texto
            if len(data) > MAX_SCORE:
                raise HTTPException(413, "partitura maior que 20 MB")
            try:
                data, ext = await run_in_threadpool(importers.convert, data, ext), ".mid"
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
        dest = data_dir / "input" / f"{name}-{hashlib.sha1(data).hexdigest()[:8]}{ext}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if is_recording:  # vira WAV, como o áudio baixado de um link
            try:
                dest = recording.to_wav(dest, dest.with_name(f"{dest.stem}.rec.wav"))
            except FfmpegError:
                raise HTTPException(422, "não consegui ler o áudio gravado") from None
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
        return str(dest), ext in NOTE_EXTS

    def check_span(start: float, end: float | None) -> None:
        if start < 0 or (end is not None and end - start < 1):
            raise HTTPException(422, "trecho inválido: o fim precisa ser depois do início")

    @app.post("/api/jobs")
    async def create_job(
        stem: str = Form("other"),
        url: str = Form(""),
        part: int | None = Form(None),  # .mid: trilha escolhida (-1 = todas); vazio = automático
        start: float = Form(0.0),  # trecho da música, em segundos; sem `end` = até o fim
        end: float | None = Form(None),
        file: UploadFile | None = File(None),  # noqa: B008
    ):
        if stem not in STEM_CHOICES:
            raise HTTPException(422, f"stem inválido: {stem}")
        check_span(start, end)
        source, _ = await save_source(url, file)
        return jobs.submit(source, stem, part, start, end).to_dict()

    @app.post("/api/batches")
    async def create_batch(
        stems: str = Form(
            ",".join(STEM_CHOICES)
        ),  # áudio: quais stems gerar, separados por vírgula
        url: str = Form(""),
        start: float = Form(0.0),
        end: float | None = Form(None),
        is_recording: bool = Form(False, alias="recording"),  # o arquivo veio do microfone
        methods: str = Form(""),  # formas de conversão, separadas por vírgula (vazio = padrão)
        separators: str = Form("demucs"),  # separadores das partes, por vírgula
        voice: bool = Form(False),  # atalho antigo para methods=exact
        file: UploadFile | None = File(None),  # noqa: B008
    ):
        """Gera todas as variações de uma vez: stems x formas de conversão (áudio) ou modos de
        trilha x formas (.mid/.nbs)."""
        wanted = list(dict.fromkeys(s.strip() for s in stems.split(",") if s.strip()))
        if any(s not in STEM_CHOICES for s in wanted) or (not wanted):
            raise HTTPException(422, f"stems inválidos: {stems}")
        check_span(start, end)
        source, is_midi = await save_source(url, file, is_recording)
        chosen = list(dict.fromkeys(m.strip() for m in methods.split(",") if m.strip()))
        if voice:  # atalho antigo: a voz gravada vira uma variação só
            chosen, wanted = ["exact"], ["mix"]
        if any(m not in (*METHOD_CHOICES, "all", SMART) for m in chosen):
            raise HTTPException(422, f"formas de conversão inválidas: {methods}")
        if not chosen:  # padrão de antes: transcrição (+ todas as trilhas em .mid/.nbs)
            chosen = ["melody", "all"] if is_midi else ["melody"]
        seps = tuple(dict.fromkeys(x.strip() for x in separators.split(",") if x.strip()))
        if not seps or any(x not in SEPARATOR_CHOICES for x in seps):
            raise HTTPException(422, f"separadores inválidos: {separators}")
        prefix = ""
        if chosen == ["auto"] and wanted == ["mix"] and not is_midi and not is_recording:
            candidates = [
                learn.arm_of("audio", st, m)
                for st, m in (SMART_AUDIO if can_separate() else SMART_LITE)
            ]
            arm = learn.choose(
                learn.model_for(data_dir), candidates, learn.arm_of("audio", "mix", "auto")
            )
            if arm is not None:  # as avaliações mostraram uma forma que agrada mais
                stem, method = learn.split_arm(arm)
                chosen, wanted, prefix = [method], [stem], "aprendido · "
        batch = submit_batch(source, is_midi, wanted, chosen, seps, start, end, prefix)
        if is_recording:
            kind, title = "gravação", "Gravação de " + time.strftime("%d/%m às %H:%M")
        elif url.strip():
            kind, title = "link", source  # o do Spotify já virou o do YouTube
        else:
            kind, title = "arquivo", display_title(Path(source).name)
        history.record(data_dir, kind, source, title)
        return batch

    @app.get("/api/batches")
    def recent_batches():
        """Últimos lotes: a página reencontra um lote se a conexão caiu antes da resposta."""
        return {"now": time.time(), "batches": jobs.recent_batches()}

    @app.post("/api/batches/{batch_id}/cancel")
    def cancel_batch(batch_id: str):
        if not jobs.batch_jobs(batch_id):
            raise HTTPException(404, "lote não encontrado")
        return {"canceled": jobs.cancel_batch(batch_id)}

    @app.get("/api/batches/{batch_id}")
    def batch_status(batch_id: str):
        made = jobs.batch_jobs(batch_id)
        if not made:
            raise HTTPException(404, "lote não encontrado")
        first = made[0]
        original = first.result.original if first.result else None
        title = display_title(original.name if original else first.source)
        if is_url(first.source) and not original:
            title = ""  # o título do vídeo só se sabe depois de baixar
        model = learn.model_for(data_dir)
        done = [j for j in made if j.status == "done" and j.result is not None]
        learned = {}
        if model is not None and model.ready and len(done) > 1:
            learned = {
                j.id: round(model.prob(arm_for(j), learn.metrics(j.result)), 3) for j in done
            }
        return {
            "id": batch_id,
            "source": first.source,
            "title": title,
            "jobs": [j.to_dict() for j in made],
            "progress": jobs.batch_progress(batch_id),
            "picked": picked.get(batch_id),
            "learned": learned,  # chance de 👍 que o modelo dá a cada variação pronta
        }

    @app.post("/api/batches/{batch_id}/best")
    def batch_best(batch_id: str, body: BestIn):
        """Marca a variação que soou melhor: ela "vence" cada uma das outras prontas do lote."""
        made = jobs.batch_jobs(batch_id)
        if not made:
            raise HTTPException(404, "lote não encontrado")
        done = [j for j in made if j.status == "done" and j.result is not None]
        winner = next((j for j in done if j.id == body.job_id), None)
        if winner is None:
            raise HTTPException(422, "esta variação não está pronta neste lote")
        if len(done) < 2:
            raise HTTPException(
                422, "é preciso ter pelo menos duas variações prontas para comparar"
            )
        with edit_lock:
            if batch_id in picked:
                raise HTTPException(409, "este lote já tem uma escolhida")
            picked[batch_id] = winner.id
        feedback.record(
            data_dir,
            {
                "kind": "compare",
                "batch": batch_id,
                "source": winner.source,
                "winner": described(winner),
                "others": [described(j) for j in done if j is not winner],
            },
        )
        return {"ok": True, "picked": winner.id, "compared": len(done) - 1}

    @app.post("/api/jobs/{job_id}/part")
    def redo_with_part(job_id: str, body: PartIn):
        """Refaz um .mid com outra trilha (novo job no mesmo lote; o original fica para comparar)."""
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "job não encontrado")
        label = "trilhas automáticas" if body.part is None else f"trilha {body.part}"
        if body.part == -1:
            label = "todas as trilhas"
        return jobs.submit(
            job.origin,
            job.stem,
            body.part,
            job.start,
            job.end,
            job.batch,
            label,
            job.method,
            job.separator,
            job.graded,
        ).to_dict()

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "job não encontrado")
        return job.to_dict()

    def render_speed(job, wav: Path, speed: float) -> Path:
        """Re-renderiza as notas atuais com os tempos esticados (mantém o tom; sem time-stretch)."""
        out = wav.with_name(f"{wav.stem}.x{speed:g}.wav")
        r = job.result
        with edit_lock:
            current = notes_mod.load(r.notes_file)["current"]
            segs = [(n.start / speed, n.end / speed, (n.pitch,)) for n in current]
            write_mono_wav(out, render(segs, r.min_hz, r.max_hz, PEAK_DB, r.duty, r.gate), RATE)
        return out

    @app.get("/api/jobs/{job_id}/audio/{which}")
    def job_audio(
        job_id: str, which: str, download: bool = False, format: str = "wav", speed: float = 1.0
    ):
        job = jobs.get(job_id)
        if job is None or job.result is None:
            raise HTTPException(404, "áudio indisponível")
        path = {"result": job.result.wav, "original": job.result.original}.get(which)
        if path is None or not path.is_file():
            raise HTTPException(404, "áudio indisponível")
        if format not in ("wav", "mp3"):
            raise HTTPException(422, "format deve ser wav ou mp3")
        if format == "mp3":
            if which != "result":
                raise HTTPException(422, "MP3 só para o resultado")
            mp3 = path.with_suffix(".mp3")  # regenerado a cada pedido: o WAV pode ter sido editado
            with edit_lock:
                wav_to_mp3(path, mp3)
            if download:
                record_edit(job)
            return FileResponse(
                mp3,
                media_type="audio/mpeg",
                filename=f"{pretty_title(job)}.mp3" if download else None,
            )
        if which == "result" and speed != 1.0:
            if not 0.5 <= speed <= 2.0:
                raise HTTPException(422, "speed deve estar entre 0.5 e 2")
            path = render_speed(job, path, speed)
        if download and which == "result":
            record_edit(job)
        name = f"{pretty_title(job)}.wav" if which == "result" else path.name
        return FileResponse(path, filename=name if download else None)

    @app.get("/api/jobs/{job_id}/midi")
    def job_midi(job_id: str):
        """.mid das notas atuais (1 voz, já na faixa da bobina): regravado a cada edição."""
        job = jobs.get(job_id)
        if job is None or job.result is None or not job.result.midi.is_file():
            raise HTTPException(404, "MIDI indisponível")
        record_edit(job)
        midi = job.result.midi
        return FileResponse(midi, media_type="audio/midi", filename=f"{pretty_title(job)}.mid")

    @app.get("/api/jobs/{job_id}/nbs")
    def job_nbs(job_id: str):
        """.nbs (Minecraft) das notas atuais: harpa, 25 notas, 10 tiques por segundo."""
        job = jobs.get(job_id)
        if job is None or job.result is None:
            raise HTTPException(404, "notas indisponíveis")
        record_edit(job)
        r = job.result
        out = r.wav.with_suffix(".nbs")
        with edit_lock:
            current = notes_mod.load(r.notes_file)["current"]
            write_nbs(out, notes_mod.to_segments(current), pretty_title(job))
        return FileResponse(
            out, media_type="application/octet-stream", filename=f"{pretty_title(job)}.nbs"
        )

    def record_edit(job) -> bool:
        """Registra no feedback o diff gerado x final (uma vez por estado das notas)."""
        r = job.result
        data = notes_mod.load(r.notes_file)
        diff = feedback.diff_notes(data["generated"], data["current"])
        if not feedback.has_changes(diff):
            return False
        key = hashlib.sha1(json.dumps([asdict(n) for n in data["current"]]).encode()).hexdigest()
        if job.last_edit == key:
            return False
        job.last_edit = key
        sidecar = data_dir / "feedback" / f"{job.id}.json"
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(
            json.dumps(
                {
                    "job_id": job.id,
                    "source": job.source,
                    "stem": r.stem,
                    "min_hz": r.min_hz,
                    "max_hz": r.max_hz,
                    "generated": [asdict(n) for n in data["generated"]],
                    "final": [asdict(n) for n in data["current"]],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        feedback.record(
            data_dir,
            {
                "kind": "edit",
                "job_id": job.id,
                "source": job.source,
                "stem": r.stem,
                "min_hz": r.min_hz,
                "max_hz": r.max_hz,
                **diff,
                "notes_file": f"feedback/{job.id}.json",
            },
        )
        return True

    def notes_payload(job, generated, current):
        r = job.result
        low, high = notes_mod.pitch_range(r.min_hz, r.max_hz)
        return {
            "min_hz": r.min_hz,
            "max_hz": r.max_hz,
            "min_pitch": low,
            "max_pitch": high,
            "generated": [asdict(n) for n in generated],
            "notes": [asdict(n) for n in current],
            "peak_db": round(r.peak_db, 1),
            "ok": r.ok,
        }

    @app.get("/api/jobs/{job_id}/notes")
    def get_notes(job_id: str):
        job = jobs.get(job_id)
        if job is None or job.result is None:
            raise HTTPException(404, "notas indisponíveis")
        data = notes_mod.load(job.result.notes_file)
        return notes_payload(job, data["generated"], data["current"])

    @app.put("/api/jobs/{job_id}/notes")
    def put_notes(job_id: str, body: NotesIn):
        job = jobs.get(job_id)
        if job is None or job.result is None:
            raise HTTPException(404, "notas indisponíveis")
        with edit_lock:
            try:
                job.result, cleaned = apply_edit(job.result, [n.model_dump() for n in body.notes])
            except ValueError as e:
                raise HTTPException(422, str(e)) from None
            generated = notes_mod.load(job.result.notes_file)["generated"]
        return notes_payload(job, generated, cleaned)

    @app.put("/api/jobs/{job_id}/style")
    def put_style(job_id: str, body: StyleIn):
        job = jobs.get(job_id)
        if job is None or job.result is None:
            raise HTTPException(404, "job não encontrado ou ainda sem resultado")
        if body.style not in STYLE_CHOICES:
            raise HTTPException(422, f"estilo inválido: {body.style}")
        with edit_lock:
            job.result = restyle(job.result, body.style)
        r = job.result
        return {"style": r.style, "duty": r.duty, "gate": r.gate, "peak_db": round(r.peak_db, 1)}

    @app.post("/api/jobs/{job_id}/feedback")
    def job_feedback(job_id: str, body: FeedbackIn):
        job = jobs.get(job_id)
        if job is None or job.result is None:
            raise HTTPException(404, "job não encontrado ou ainda sem resultado")
        if body.rating not in (1, -1):
            raise HTTPException(422, "rating deve ser 1 ou -1")
        if body.tag is not None and body.tag not in feedback.TAGS:
            raise HTTPException(422, "tag inválida")
        if job.rated:
            raise HTTPException(409, "este resultado já foi avaliado")
        job.rated = True
        r = job.result
        edited = record_edit(job)
        feedback.record(
            data_dir,
            {
                "kind": "rating",
                "job_id": job.id,
                "source": job.source,
                "batch": job.batch or None,
                "arm": arm_for(job),
                "method": job.method,
                "separator": job.separator,
                "metrics": learn.metrics(r),
                "stem": r.stem,
                "min_hz": r.min_hz,
                "max_hz": r.max_hz,
                "notes": r.notes,
                "overlap": round(r.overlap, 3),
                "style": r.style,
                "duty": r.duty,
                "gate": r.gate,
                "rating": body.rating,
                "tag": body.tag if body.rating == -1 else None,
            },
        )
        return {"ok": True, "edit_recorded": edited}

    @app.get("/api/state")
    def state():
        try:
            p = load_profile(data_dir / "device.json")
            profile = profile_payload(p)
        except ValueError:
            profile = None
        history = feedback.load(data_dir)
        learned = learn.model_for(data_dir)
        return {
            "profile": profile,
            "coil_notes": [COIL_LOW, COIL_HIGH],  # notas do soundpad e da calibragem
            "suggestion": feedback.suggest_stem(history),
            "ratings": feedback.count_ratings(history),
            "learning": {"labels": learned.labels if learned else 0, "needed": learn.MIN_LABELS},
            "peak_db": PEAK_DB,  # nível do teclado ao vivo = o da saída (referência Mario)
            "tags": list(feedback.TAGS),
        }

    @app.post("/api/live/export")
    def live_export(body: LiveIn):
        """Exporta a gravação do soundpad (com acordes) como WAV/MID/MP3 pela render do pipeline."""
        import tempfile

        if body.format not in ("wav", "mid", "mp3", "nbs"):
            raise HTTPException(422, "formato deve ser wav, mid, mp3 ou nbs")
        try:
            p = load_profile(data_dir / "device.json")
            lo_hz, hi_hz, heard = p.min_hz, p.max_hz, p.notes
        except ValueError:
            (lo_hz, hi_hz), heard = FALLBACK_RANGE, ()
        # fit=False: grava as notas como tocadas (faixa larga, sem dobrar)
        wide = (30.0, 8000.0)  # cobre C1..B8
        low, high = notes_mod.pitch_range(lo_hz, hi_hz)
        raw = [n.model_dump() for n in body.notes]
        if body.fit:
            for n in raw:
                n["pitch"] = notes_mod.fold_pitch(n["pitch"], low, high, heard)
        try:
            notes = notes_mod.validate_poly(raw, *(wide if not body.fit else (lo_hz, hi_hz)))
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if not notes:
            raise HTTPException(422, "nenhuma nota gravada")
        t0 = notes[0].start  # corta o silêncio inicial
        notes = [replace(n, start=n.start - t0, end=n.end - t0) for n in notes]
        rng = (lo_hz, hi_hz) if body.fit else wide
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / f"soundpad.{body.format}"
            if body.format == "mid":
                write_midi(out, notes_mod.to_segments(notes))  # um evento por nota
            elif body.format == "nbs":
                write_nbs(out, notes_mod.to_segments(notes), "soundpad")
            else:
                wav = out if body.format == "wav" else Path(tmp) / "soundpad.wav"
                write_mono_wav(wav, render(notes_mod.to_chords(notes), *rng, PEAK_DB), RATE)
                if body.format == "mp3":
                    try:
                        wav_to_mp3(wav, out)
                    except FfmpegError as e:
                        raise HTTPException(500, str(e)) from None
            data = out.read_bytes()
        mime = {
            "wav": "audio/wav",
            "mid": "audio/midi",
            "mp3": "audio/mpeg",
            "nbs": "application/octet-stream",
        }[body.format]
        return Response(
            data,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="soundpad.{body.format}"'},
        )

    @app.put("/api/profile")
    def save_profile_route(body: ProfileIn):
        try:
            if body.notes is not None:
                profile = profile_from_notes(body.notes)
            elif body.min_hz is not None and body.max_hz is not None:
                profile = Profile(body.min_hz, body.max_hz)
            else:
                raise ValueError("envie as notas ouvidas ou a faixa (menor e maior Hz)")
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if profile.max_hz < 2 * profile.min_hz:
            raise HTTPException(422, "a faixa precisa ter pelo menos 1 oitava (máx >= 2x mín)")
        save_profile(profile, data_dir / "device.json")
        return profile_payload(profile)

    @app.get("/api/nbs-songs/search")
    def nbs_songs_search(q: str = "", page: int = 0):
        try:
            return nbssongs.search(q, page)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(
                502, "não consegui consultar o acervo de note block agora"
            ) from None

    @app.post("/api/nbs-songs/generate")
    def nbs_songs_generate(body: NbsSongIn):
        """Baixa a música do acervo (MC Utils / GitHub) e gera as variações, como um .nbs enviado."""
        try:
            data = nbssongs.download(body.name)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        return notes_batch(data, Path(body.name).stem, ".nbs", body.methods, "MC Utils")

    def notes_batch(
        data: bytes, title: str, ext: str, methods: str, origin: str = "", kind: str = "acervo"
    ) -> dict:
        """Salva um arquivo de notas baixado de um acervo e gera as variações pedidas."""
        chosen = [m.strip() for m in methods.split(",") if m.strip()]
        if any(m not in (*METHOD_CHOICES, "all", SMART) for m in chosen):
            raise HTTPException(422, f"formas de conversão inválidas: {methods}")
        name, _ = safe_name(re.sub(r"[/\\]", " - ", title) + ext)
        dest = data_dir / "input" / f"{name}-{hashlib.sha1(data).hexdigest()[:8]}{ext}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        history.record(data_dir, kind, str(dest), title, origin)
        return submit_batch(str(dest), True, ["mix"], chosen or ["melody"])

    def submit_batch(
        source: str,
        is_notes: bool,
        stems: list[str],
        chosen: list[str],
        seps: tuple = ("demucs",),
        start: float = 0.0,
        end: float | None = None,
        prefix: str = "",
    ) -> dict:
        beats = not is_notes and not is_url(source) and beatgrid.has_grid(source)
        if "beatmap" in chosen and not beats:
            raise HTTPException(
                422, "'ritmo do Beat Saber' só vale para música baixada do BeatSaver"
            )
        batch_id = uuid.uuid4().hex
        made = [
            jobs.submit(
                source,
                s,
                p,
                start,
                end,
                batch_id,
                prefix + label,
                method=m,
                separator=sep,
                graded=SMART in chosen,
            )
            for s, p, m, sep, label in batch_plan(is_notes, stems, chosen, seps, beats)
        ]
        return {"id": batch_id, "jobs": [j.to_dict() for j in made]}

    @app.get("/api/library/popular")
    def library_popular():
        """Biblioteca sem busca: o que é mais baixado em cada acervo, em prateleiras."""
        return library.popular()

    @app.get("/api/library/search")
    def library_search(q: str, source: str | None = None, page: int = 0):
        """Busca única: todos os acervos de uma vez (ou uma fonte, para ver mais páginas)."""
        try:
            return library.search(q, source, page)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.post("/api/midiworld/generate")
    def midiworld_generate(body: MidiWorldIn):
        """Baixa o .mid do MIDIWorld e gera as variações."""
        try:
            data = midiworld.download(body.id)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        title = " - ".join(x for x in (body.artist.strip(), body.title.strip()) if x)
        return notes_batch(
            data, title[:80] or f"midiworld {body.id}", ".mid", body.methods, "MIDIWorld"
        )

    @app.post("/api/beatsaver/generate")
    def beatsaver_generate(body: BeatSaverIn):
        """Baixa o mapa do BeatSaver: o áudio vai para a transcrição e os blocos viram a grade."""
        chosen = [m.strip() for m in body.methods.split(",") if m.strip()]
        if not chosen or any(m not in (*METHOD_CHOICES, SMART) for m in chosen):
            raise HTTPException(422, f"formas de conversão inválidas: {body.methods}")
        try:
            song = beatsaver.download(body.id)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar o mapa agora") from None
        artist = body.artist.strip() or song["artist"]
        title = " - ".join(x for x in (artist, body.title.strip() or song["title"]) if x)
        title = title[:80] or f"beatsaver {body.id}"
        name, _ = safe_name(re.sub(r"[/\\]", " - ", title) + song["ext"])
        audio = song["audio"]
        dest = data_dir / "input" / f"{name}-{hashlib.sha1(audio).hexdigest()[:8]}{song['ext']}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(audio)
        beatgrid.save(dest, song["onsets"], song["bpm"], f"beatsaver:{body.id}")
        history.record(data_dir, "acervo", str(dest), title, "BeatSaver")
        return submit_batch(str(dest), False, ["mix"], chosen)

    @app.post("/api/encore/generate")
    def encore_generate(body: EncoreIn):
        """Lê só o notes.mid do chart (voz e teclado com altura) e gera as variações."""
        try:
            data = encore.download(body.md5, body.version, body.video)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar o chart agora") from None
        title = " - ".join(x for x in (body.artist.strip(), body.title.strip()) if x)
        return notes_batch(
            data, title[:80] or f"encore {body.md5[:8]}", ".mid", body.methods, "Chorus Encore"
        )

    @app.post("/api/xivmidi/generate")
    def xivmidi_generate(body: XivMidiIn):
        """Baixa o .mid do XIVMIDI e gera as variações."""
        try:
            data = xivmidi.download(body.id)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        title = " - ".join(x for x in (body.artist.strip(), body.title.strip()) if x)
        return notes_batch(
            data, title[:80] or f"xivmidi {body.id[:8]}", ".mid", body.methods, "XIVMIDI"
        )

    @app.post("/api/ringtones/generate")
    def ringtones_generate(body: RingtoneIn):
        """Converte o toque RTTTL em .mid de uma voz e gera as variações."""
        try:
            title, text = ringtones.get(body.id)
            data = ringtones.to_midi(text)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar o toque agora") from None
        return notes_batch(data, title[:80] or "toque", ".mid", body.methods, "Toques de celular")

    @app.post("/api/paste/generate")
    def paste_generate(body: PasteIn):
        """Converte a melodia colada (RTTTL, ABC, Arduino, beep ou M300) em .mid e gera."""
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "cole a melodia antes de gerar")
        if len(text) > importers.MAX_TEXT:
            raise HTTPException(413, "texto grande demais")
        try:
            data = importers.text_to_midi(text)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        title = " ".join(body.title.split())[:80] or importers.title_of(text) or "Melodia colada"
        return notes_batch(data, title, ".mid", body.methods, "Texto colado", kind="arquivo")

    @app.post("/api/bimmuda/generate")
    def bimmuda_generate(body: BimmudaIn):
        """Baixa a melodia (1 voz) de um sucesso da Billboard e gera as variações."""
        try:
            song, data = bimmuda.download(body.path)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        title = " - ".join(x for x in (song["artist"], song["title"]) if x)
        return notes_batch(data, title[:80], ".mid", body.methods, "Sucessos da Billboard")

    @app.post("/api/bmpmidi/generate")
    def bmpmidi_generate(body: BmpMidiIn):
        """Baixa o .mid do Bard Music Player e gera as variações."""
        try:
            song, data = bmpmidi.download(body.id)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        title = " - ".join(x for x in (song["artist"], song["title"]) if x)
        return notes_batch(data, title[:80], ".mid", body.methods, "Bard Music Player")

    @app.post("/api/buzzer/generate")
    def buzzer_generate(body: BuzzerIn):
        """Baixa a melodia de buzzer (.ino do Arduino), converte em .mid e gera as variações."""
        try:
            title, data = buzzersongs.download(body.source, body.path)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        return notes_batch(data, title[:80], ".mid", body.methods, "Músicas de buzzer")

    @app.post("/api/rockcorpus/generate")
    def rockcorpus_generate(body: RockCorpusIn):
        """Monta o .mid da melodia vocal transcrita no Rock Corpus e gera as variações."""
        try:
            song, data = rockcorpus.download(body.id)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        title = " - ".join(x for x in (song["artist"], song["title"]) if x)
        return notes_batch(data, title[:80], ".mid", body.methods, "Rock Corpus")

    @app.post("/api/lieder/generate")
    def lieder_generate(body: LiederIn):
        """Baixa a partitura (.mxl) do OpenScore Lieder, converte em .mid e gera as variações."""
        try:
            song, data = openscore.download(body.path)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a partitura agora") from None
        title = " - ".join(x for x in (song["composer"], song["title"]) if x)
        return notes_batch(data, title[:80], ".mid", body.methods, "OpenScore Lieder")

    @app.post("/api/coilmidi/generate")
    def coilmidi_generate(body: CoilMidiIn):
        """Baixa o MIDI arranjado para bobina/disquete e gera as variações."""
        try:
            title, data = coilmidi.download(body.source, body.path)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        return notes_batch(
            data, title[:80] or "midi", ".mid", body.methods, "MIDIs para bobina e disquete"
        )

    @app.post("/api/midis101/generate")
    def midis101_generate(body: Midis101In):
        """Baixa o .mid do Midis101 e gera as variações."""
        try:
            data = midis101.download(body.slug)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        return notes_batch(
            data, body.title.strip()[:80] or body.slug, ".mid", body.methods, "Midis101"
        )

    @app.post("/api/chords/generate")
    def chords_generate(body: ChordsIn):
        """Monta a progressão do free-midi-chords como melodia de 1 voz e gera as variações."""
        try:
            p = chordpacks.get(body.id)
            data = chordpacks.midi_bytes(body.id, body.key, body.style)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return notes_batch(
            data,
            chordpacks.title(p, body.key, body.style),
            ".mid",
            body.methods,
            "Free MIDI Chords",
        )

    @app.get("/api/lakh/search")
    def lakh_search(q: str, page: int = 0):
        try:
            return lakh.search(q, page)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui consultar o acervo de MIDI agora") from None

    @app.post("/api/lakh/generate")
    def lakh_generate(body: LakhIn):
        """Baixa o .mid do Lakh MIDI Dataset e gera as variações."""
        try:
            data = lakh.download(body.path)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a música agora") from None
        song = next(s for s in lakh.index() if s["path"] == body.path)
        title = f"{song['artist']} - {song['title']}"
        if song["version"] > 1:
            title += f" - versão {song['version']}"
        return notes_batch(data, title, ".mid", body.methods, "Lakh MIDI Dataset")

    @app.get("/api/scores/featured")
    def scores_featured():
        return {"results": scores.FEATURED}

    @app.get("/api/scores/search")
    def scores_search(q: str, start: int = 0):
        try:
            return scores.search(q, start)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui consultar o Mutopia agora") from None

    @app.get("/api/scores/movements")
    def scores_movements(file: str):
        try:
            return {"members": scores.movements(file)}
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a partitura agora") from None

    @app.post("/api/scores/generate")
    def scores_generate(body: ScoreIn):
        """Baixa o .mid da partitura no Mutopia e gera a melodia (um lote, como no envio de .mid)."""
        try:
            data = scores.midi_bytes(body.file, body.member)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except OSError:
            raise HTTPException(502, "não consegui baixar a partitura agora") from None
        title = body.title or Path(body.member or body.file).stem
        name, _ = safe_name(re.sub(r"[/\\.]", " ", title) + ".mid")
        dest = data_dir / "input" / f"{name}-{hashlib.sha1(data).hexdigest()[:8]}.mid"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        history.record(data_dir, "acervo", str(dest), title, "Mutopia Project")
        plan = [(None, "trilhas automáticas"), (-1, "todas as trilhas")]
        if body.part is not None:  # peça em destaque: a trilha da melodia já é conhecida
            plan = [(body.part, "melodia principal"), plan[0]]
        batch_id = uuid.uuid4().hex
        made = [jobs.submit(str(dest), "mix", p, 0.0, None, batch_id, label) for p, label in plan]
        return {"id": batch_id, "jobs": [j.to_dict() for j in made]}

    def remember_link(job) -> None:
        """Link baixado: o histórico passa a gerar do WAV local, com o título do vídeo."""
        if is_url(job.origin) and job.result and job.result.original:
            history.resolve_link(data_dir, job.origin, job.result.original)

    jobs.on_done.append(remember_link)

    @app.get("/api/backup")
    def backup_export():
        """Avaliações, histórico e calibragem num JSON só (o /data não tem backup)."""
        body = json.dumps(backup.export(data_dir), ensure_ascii=False).encode("utf-8")
        if len(body) > backup.MAX_BYTES:  # um backup que não daria para restaurar não serve
            raise HTTPException(507, "dados grandes demais para um arquivo de backup")
        name = f"coil-prep-backup-{time.strftime('%Y-%m-%d')}.json"
        return Response(
            body,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.post("/api/backup")
    async def backup_restore(file: UploadFile = File(...)):  # noqa: B008
        """Junta um backup aos dados atuais, sem apagar nada (ver backup.py)."""
        raw = await file.read(backup.MAX_BYTES + 1)
        try:
            return await run_in_threadpool(backup.restore, data_dir, raw)
        except backup.BackupError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/history")
    def history_list():
        return {"entries": history.load(data_dir)}

    @app.delete("/api/history/{entry}")
    def history_remove(entry: str):
        if not history.remove(data_dir, entry):
            raise HTTPException(404, "música não está no histórico")
        return {"ok": True}

    @app.post("/api/history/{entry}/generate")
    def history_generate(entry: str, body: HistoryIn):
        """Gera de novo a partir do arquivo já salvo (o link só é baixado se ainda não foi)."""
        try:
            found, source = history.source_of(data_dir, entry)
        except KeyError:
            raise HTTPException(404, "música não está no histórico") from None
        except ValueError as e:
            raise HTTPException(410, str(e)) from None
        is_notes = Path(source).suffix.lower() in NOTE_EXTS and not is_url(source)
        chosen = [m.strip() for m in body.methods.split(",") if m.strip()]
        if any(m not in (*METHOD_CHOICES, "all", SMART) for m in chosen):
            raise HTTPException(422, f"formas de conversão inválidas: {body.methods}")
        if not chosen:  # o padrão de cada tipo, como em Gerar
            chosen = ["melody", "all"] if is_notes else ["auto"]
        history.record(data_dir, found["kind"], found["source"], found.get("title", ""))
        return submit_batch(source, is_notes, ["mix"], chosen)

    app.mount("/static", StaticFiles(directory=static, check_dir=False), name="static")
    return app


def create_default_app() -> FastAPI:
    """Fábrica para o uvicorn (`--factory`): COIL_DATA define a pasta de dados."""
    return create_app(Path(os.environ.get("COIL_DATA", "data")))
