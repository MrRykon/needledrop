"""Stem separation engine (AI Demucs optional + instant bundled FFmpeg Fast DSP) and mix exporter."""

from __future__ import annotations

import importlib.util
import json
import logging
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from needledrop.config.paths import get_app_paths
from needledrop.downloader import (
    DownloadManager,
    inspect_url,
    read_embedded_tags,
    resolve_ffmpeg_path,
    sanitize_filename,
)
from needledrop.library import AUDIO_EXTENSIONS, _safe_resolve_inside, _unique_dest_path
from needledrop.models import (
    AudioFormat,
    StemEngineStatus,
    StemExportRequest,
    StemExportResponse,
    StemFileInfo,
    StemJobStatus,
    StemProject,
    StemSeparateRequest,
)

logger = logging.getLogger(__name__)

STEM_LABELS: dict[str, str] = {
    "vocals": "Vocals",
    "drums": "Drums",
    "bass": "Bass",
    "guitar": "Guitar",
    "piano": "Piano",
    "other": "Other / Synth",
}

_FAST_DSP_FILTERS_4: dict[str, str] = {
    "vocals": "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,highpass=f=200,lowpass=f=4600,equalizer=f=1800:t=q:w=1.2:g=2.5",
    "bass": "lowpass=f=210,lowpass=f=210",
    "drums": "asplit[a][b];[a]bandpass=f=110:width_type=h:w=90[k];[b]highpass=f=5000[h];[k][h]amix=inputs=2:normalize=0",
    "other": "highpass=f=210,lowpass=f=5000,pan=stereo|c0=0.75*c0-0.55*c1|c1=0.75*c1-0.55*c0",
}

_FAST_DSP_FILTERS_6: dict[str, str] = {
    "vocals": _FAST_DSP_FILTERS_4["vocals"],
    "bass": _FAST_DSP_FILTERS_4["bass"],
    "drums": _FAST_DSP_FILTERS_4["drums"],
    "guitar": "highpass=f=420,lowpass=f=3600,pan=stereo|c0=0.8*c0-0.6*c1|c1=0.8*c1-0.6*c0",
    "piano": "highpass=f=240,lowpass=f=2200,pan=stereo|c0=0.65*c0-0.35*c1|c1=0.65*c1-0.35*c0",
    "other": "highpass=f=2400,lowpass=f=7500,pan=stereo|c0=0.75*c0-0.55*c1|c1=0.75*c1-0.55*c0",
}

_STEM_ORDER = ["vocals", "drums", "bass", "guitar", "piano", "other"]


def detect_accelerator() -> Literal["cuda", "mps", "cpu"]:
    """Detect best available local compute accelerator for optional Demucs AI separation."""
    if sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}:
        return "mps"
    if shutil.which("nvidia-smi"):
        return "cuda"
    return "cpu"


def _managed_venv_dir() -> Path:
    return get_app_paths().data_dir / "stems_venv"


def _venv_python_path(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _python_has_demucs(python_bin: Path) -> bool:
    if not python_bin.exists():
        return False
    try:
        res = subprocess.run(
            [str(python_bin), "-c", "import demucs"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def find_demucs_python() -> Optional[str]:
    """Return Python executable that has Demucs installed (managed venv first, then current env)."""
    venv_py = _venv_python_path(_managed_venv_dir())
    if _python_has_demucs(venv_py):
        return str(venv_py)
    if importlib.util.find_spec("demucs") is not None:
        return sys.executable
    return None


def _codec_args(output_format: str) -> list[str]:
    fmt = output_format.lower()
    if fmt == "flac":
        return ["-c:a", "flac", "-compression_level", "5"]
    if fmt == "mp3":
        return ["-c:a", "libmp3lame", "-b:a", "320k"]
    return ["-c:a", "pcm_s16le"]


def _probe_duration(file_path: Path) -> Optional[float]:
    try:
        return read_embedded_tags(file_path).duration_sec
    except Exception:  # noqa: BLE001
        return None


def _sort_stems(stems: list[StemFileInfo]) -> list[StemFileInfo]:
    def _key(s: StemFileInfo) -> tuple[int, str]:
        try:
            idx = _STEM_ORDER.index(s.name.lower())
        except ValueError:
            idx = len(_STEM_ORDER)
        return idx, s.name.lower()

    return sorted(stems, key=_key)


class StemManager:
    """Manages optional Demucs installation, instant FFmpeg stem splitting, projects, and mix export."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, StemJobStatus] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nd-stems")
        self._install_status: Literal["idle", "installing", "installed", "error"] = "idle"
        self._install_message = ""

    def get_engine_status(self) -> StemEngineStatus:
        ffmpeg_path, _ = resolve_ffmpeg_path()
        demucs_py = find_demucs_python()
        ai_installed = demucs_py is not None
        with self._lock:
            install_status = self._install_status
            install_message = self._install_message
            if ai_installed and install_status == "idle":
                install_status = "installed"
        return StemEngineStatus(
            fast_dsp_available=ffmpeg_path is not None,
            ai_engine_installed=ai_installed,
            ai_engine_download_gb=2.0,
            accelerator=detect_accelerator(),
            install_status=install_status,
            install_message=install_message,
            models=["htdemucs", "htdemucs_6s"],
        )

    def start_engine_install(self) -> StemEngineStatus:
        """Install optional PyTorch/Demucs engine (~2 GB) into a private managed venv."""
        with self._lock:
            if self._install_status == "installing":
                return self.get_engine_status()
            if find_demucs_python() is not None:
                self._install_status = "installed"
                self._install_message = "Demucs AI engine is already installed."
                return self.get_engine_status()
            self._install_status = "installing"
            self._install_message = "Creating private Python environment for Demucs (~2 GB download)…"

        def _worker() -> None:
            venv_dir = _managed_venv_dir()
            try:
                venv_dir.parent.mkdir(parents=True, exist_ok=True)
                if not _venv_python_path(venv_dir).exists():
                    subprocess.run(
                        [sys.executable, "-m", "venv", str(venv_dir)],
                        check=True,
                        capture_output=True,
                        timeout=180,
                    )
                venv_py = _venv_python_path(venv_dir)
                with self._lock:
                    self._install_message = "Downloading PyTorch & Demucs (~2 GB one-time setup)…"
                subprocess.run(
                    [str(venv_py), "-m", "pip", "install", "--upgrade", "demucs"],
                    check=True,
                    capture_output=True,
                    timeout=1800,
                )
                with self._lock:
                    self._install_status = "installed"
                    self._install_message = "Demucs AI engine ready (htdemucs & htdemucs_6s)."
            except Exception as exc:  # noqa: BLE001
                logger.warning("Demucs AI engine install failed: %s", exc)
                with self._lock:
                    self._install_status = "error"
                    self._install_message = f"Install failed: {exc}"

        threading.Thread(target=_worker, name="nd-demucs-install", daemon=True).start()
        return self.get_engine_status()

    def get_job(self, job_id: str) -> Optional[StemJobStatus]:
        with self._lock:
            return self._jobs.get(job_id)

    def _update_job(self, job_id: str, **kwargs: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                self._jobs[job_id] = job.model_copy(update=kwargs)

    def list_projects(self, base_dir: Path) -> list[StemProject]:
        """List saved stem projects found under <base_dir>/Stems/*/manifest.json."""
        stems_root = base_dir.expanduser().resolve(strict=False) / "Stems"
        if not stems_root.exists():
            return []
        base_resolved = base_dir.expanduser().resolve(strict=False)
        projects: list[StemProject] = []
        for manifest_path in stems_root.glob("*/manifest.json"):
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                proj = StemProject.model_validate(raw)
                kept_stems: list[StemFileInfo] = []
                for stem in proj.stems:
                    try:
                        resolved = _safe_resolve_inside(base_resolved, stem.rel_path)
                    except ValueError:
                        continue
                    if resolved.exists() and resolved.is_file():
                        kept_stems.append(stem)
                if kept_stems:
                    proj.stems = _sort_stems(kept_stems)
                    projects.append(proj)
            except (OSError, ValueError) as exc:
                logger.debug("Skipping invalid stem manifest %s: %s", manifest_path, exc)
        projects.sort(key=lambda p: p.created_at, reverse=True)
        return projects

    def delete_project(self, base_dir: Path, project_id: str) -> bool:
        """Delete a stem project directory safely inside <base_dir>/Stems."""
        base_resolved = base_dir.expanduser().resolve(strict=False)
        stems_root = base_resolved / "Stems"
        if not stems_root.exists():
            return False
        for proj in self.list_projects(base_dir):
            if proj.id == project_id:
                target_dir = _safe_resolve_inside(base_resolved, proj.folder_rel_path)
                if target_dir.exists() and target_dir.is_dir():
                    # Guarantee target is strictly a child of Stems/
                    target_dir.resolve().relative_to(stems_root.resolve())
                    shutil.rmtree(target_dir)
                    return True
        return False

    def enqueue_separation(
        self,
        base_dir: Path,
        req: StemSeparateRequest,
        download_manager: DownloadManager,
    ) -> StemJobStatus:
        """Validate source and enqueue background stem separation."""
        if not (req.rel_path and req.rel_path.strip()) and not (req.url and req.url.strip()):
            raise ValueError("Provide either a library track path or a YouTube/Spotify URL.")

        if req.rel_path and req.rel_path.strip():
            resolved = _safe_resolve_inside(base_dir, req.rel_path.strip())
            if not resolved.exists() or not resolved.is_file():
                raise FileNotFoundError(f"Audio file not found: {req.rel_path}")
            if resolved.suffix.lower() not in AUDIO_EXTENSIONS:
                raise ValueError(f"Unsupported audio format: {resolved.suffix}")

        job_id = uuid.uuid4().hex[:12]
        status = StemJobStatus(
            job_id=job_id,
            status="queued",
            progress=5,
            stage_label="Queued for separation",
        )
        with self._lock:
            self._jobs[job_id] = status

        self._executor.submit(self._run_separation, job_id, base_dir, req, download_manager)
        return status

    def _run_separation(
        self,
        job_id: str,
        base_dir: Path,
        req: StemSeparateRequest,
        download_manager: DownloadManager,
    ) -> None:
        base_resolved = base_dir.expanduser().resolve(strict=False)
        ffmpeg_path, _ = resolve_ffmpeg_path()
        if not ffmpeg_path:
            self._update_job(
                job_id,
                status="error",
                error="FFmpeg was not found. Reinstall NeedleDrop or install FFmpeg.",
            )
            return

        tmp_ctx = tempfile.TemporaryDirectory(prefix="nd_stems_")
        try:
            tmp_dir = Path(tmp_ctx.name)
            source_rel_path: Optional[str] = None
            title = "Untitled"
            artist = ""

            if req.rel_path and req.rel_path.strip():
                source_rel_path = req.rel_path.strip()
                src_path = _safe_resolve_inside(base_resolved, source_rel_path)
                try:
                    tags = read_embedded_tags(src_path)
                    title = tags.title or src_path.stem
                    artist = ", ".join(tags.artists) if tags.artists else ""
                except Exception:  # noqa: BLE001
                    title = src_path.stem
            else:
                url = (req.url or "").strip()
                self._update_job(
                    job_id,
                    status="downloading",
                    progress=12,
                    stage_label="Inspecting link & downloading audio…",
                )
                inspected = inspect_url(url)
                if not inspected.tracks:
                    raise RuntimeError("No downloadable audio track found for that URL.")
                meta = inspected.tracks[0]
                title = meta.title or "Untitled"
                artist = ", ".join(meta.artists) if meta.artists else ""
                stem_name = sanitize_filename(f"{artist} - {title}" if artist else title, fallback="track")
                src_path = download_manager._download_single_track(  # noqa: SLF001
                    meta=meta,
                    dest_dir=tmp_dir,
                    stem=stem_name,
                    fmt=AudioFormat.wav,
                    bitrate="auto",
                    ffmpeg_path=ffmpeg_path,
                    on_converting=lambda: self._update_job(
                        job_id, progress=28, stage_label="Preparing WAV master…"
                    ),
                    job_id=None,
                )

            demucs_py = find_demucs_python() if req.engine in {"auto", "demucs"} else None
            if req.engine == "demucs" and not demucs_py:
                raise RuntimeError(
                    "Demucs AI engine (~2 GB) is not installed yet. Click 'Install AI Engine' or select Fast DSP."
                )

            safe_folder = sanitize_filename(f"{artist} - {title}" if artist else title, fallback="track")
            stems_root = base_resolved / "Stems"
            stems_root.mkdir(parents=True, exist_ok=True)
            project_dir = stems_root / safe_folder
            if project_dir.exists() and any(project_dir.iterdir()):
                idx = 2
                while (stems_root / f"{safe_folder} ({idx})").exists():
                    idx += 1
                project_dir = stems_root / f"{safe_folder} ({idx})"
            project_dir.mkdir(parents=True, exist_ok=True)

            out_ext = req.output_format.lower()
            codec_args = _codec_args(out_ext)
            stem_files: list[StemFileInfo] = []

            if demucs_py:
                model_name = "htdemucs_6s" if req.stem_count == 6 else "htdemucs"
                engine_used = f"demucs:{model_name}"
                self._update_job(
                    job_id,
                    status="separating",
                    progress=40,
                    engine_used=engine_used,
                    stage_label=f"Separating {req.stem_count} stems with AI ({model_name})…",
                )
                demucs_out = tmp_dir / "demucs_out"
                demucs_out.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [
                        demucs_py,
                        "-m",
                        "demucs",
                        "-n",
                        model_name,
                        "--out",
                        str(demucs_out),
                        str(src_path),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=1800,
                )
                produced = sorted(demucs_out.rglob("*.wav"))
                if not produced:
                    raise RuntimeError("Demucs did not output any stem WAV files.")
                for wav_in in produced:
                    stem_name = wav_in.stem.lower()
                    dest = project_dir / f"{stem_name}.{out_ext}"
                    if out_ext == "wav":
                        shutil.copy2(str(wav_in), str(dest))
                    else:
                        subprocess.run(
                            [ffmpeg_path, "-y", "-i", str(wav_in), *codec_args, str(dest)],
                            check=True,
                            capture_output=True,
                            timeout=180,
                        )
                    stem_files.append(
                        StemFileInfo(
                            name=stem_name,
                            label=STEM_LABELS.get(stem_name, stem_name.title()),
                            rel_path=dest.relative_to(base_resolved).as_posix(),
                            file_size_bytes=dest.stat().st_size,
                            duration_sec=_probe_duration(dest),
                        )
                    )
            else:
                engine_used = "fast_dsp"
                filters = _FAST_DSP_FILTERS_6 if req.stem_count == 6 else _FAST_DSP_FILTERS_4
                total_stems = len(filters)
                self._update_job(
                    job_id,
                    status="separating",
                    progress=38,
                    engine_used=engine_used,
                    stage_label=f"Generating {total_stems} stems with bundled FFmpeg Fast DSP…",
                )
                for i, (stem_name, filter_expr) in enumerate(filters.items(), start=1):
                    pct = 38 + int((i / total_stems) * 56)
                    self._update_job(
                        job_id,
                        progress=min(94, pct),
                        stage_label=f"Rendering {STEM_LABELS.get(stem_name, stem_name)} stem ({i}/{total_stems})…",
                    )
                    dest = project_dir / f"{stem_name}.{out_ext}"
                    cmd = [
                        ffmpeg_path,
                        "-y",
                        "-i",
                        str(src_path),
                        "-vn",
                        "-af" if ";" not in filter_expr else "-filter_complex",
                        filter_expr,
                        "-ar",
                        "44100",
                        "-ac",
                        "2",
                        *codec_args,
                        str(dest),
                    ]
                    subprocess.run(cmd, check=True, capture_output=True, timeout=180)
                    if not dest.exists() or dest.stat().st_size == 0:
                        raise RuntimeError(f"FFmpeg produced an empty {stem_name} stem.")
                    stem_files.append(
                        StemFileInfo(
                            name=stem_name,
                            label=STEM_LABELS.get(stem_name, stem_name.title()),
                            rel_path=dest.relative_to(base_resolved).as_posix(),
                            file_size_bytes=dest.stat().st_size,
                            duration_sec=_probe_duration(dest),
                        )
                    )

            project = StemProject(
                id=uuid.uuid4().hex[:12],
                title=title,
                artist=artist,
                source_rel_path=source_rel_path,
                engine_used=engine_used,
                stem_count=len(stem_files),
                output_format=out_ext,
                folder_rel_path=project_dir.relative_to(base_resolved).as_posix(),
                created_at=datetime.now(timezone.utc).isoformat(),
                stems=_sort_stems(stem_files),
            )
            manifest_path = project_dir / "manifest.json"
            manifest_path.write_text(
                json.dumps(project.model_dump(mode="json"), indent=2),
                encoding="utf-8",
            )
            self._update_job(
                job_id,
                status="completed",
                progress=100,
                stage_label=f"Ready — {len(stem_files)} stems saved",
                engine_used=engine_used,
                project=project,
                error=None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Stem separation job %s failed", job_id)
            self._update_job(
                job_id,
                status="error",
                stage_label="Separation failed",
                error=str(exc) or "Could not separate stems.",
            )
        finally:
            tmp_ctx.cleanup()

    def export_mix(self, base_dir: Path, req: StemExportRequest) -> StemExportResponse:
        """Mix selected stems with custom volume gains into a WAV, FLAC, or MP3 file."""
        ffmpeg_path, _ = resolve_ffmpeg_path()
        if not ffmpeg_path:
            raise RuntimeError("FFmpeg was not found. Reinstall NeedleDrop or install FFmpeg.")

        project = next((p for p in self.list_projects(base_dir) if p.id == req.project_id), None)
        if project is None:
            raise FileNotFoundError(f"Stem project '{req.project_id}' not found.")

        base_resolved = base_dir.expanduser().resolve(strict=False)
        active_inputs: list[tuple[Path, float]] = []
        for stem in project.stems:
            raw_gain = req.gains.get(stem.name, 1.0)
            gain = max(0.0, min(2.0, float(raw_gain)))
            if gain <= 0.001:
                continue
            resolved = _safe_resolve_inside(base_resolved, stem.rel_path)
            if resolved.exists() and resolved.is_file():
                active_inputs.append((resolved, gain))

        if not active_inputs:
            raise ValueError("Unmute at least one stem before exporting a mix.")

        project_dir = _safe_resolve_inside(base_resolved, project.folder_rel_path)
        project_dir.mkdir(parents=True, exist_ok=True)
        out_ext = req.output_format.lower()
        safe_title = sanitize_filename(project.title, fallback="mix")
        safe_preset = sanitize_filename(req.preset_name, fallback="Custom Mix")
        dest = _unique_dest_path(project_dir, f"{safe_title} ({safe_preset}).{out_ext}")

        cmd = [ffmpeg_path, "-y"]
        for path, _ in active_inputs:
            cmd.extend(["-i", str(path)])

        filter_parts: list[str] = []
        mix_labels: list[str] = []
        for idx, (_, gain) in enumerate(active_inputs):
            lbl = f"s{idx}"
            filter_parts.append(f"[{idx}:a]volume={gain:.3f}[{lbl}]")
            mix_labels.append(f"[{lbl}]")

        if len(active_inputs) == 1:
            filter_complex = filter_parts[0]
            map_label = mix_labels[0]
        else:
            joined = "".join(mix_labels)
            filter_complex = ";".join(filter_parts) + f";{joined}amix=inputs={len(active_inputs)}:normalize=0:dropout_transition=0[mixout]"
            map_label = "[mixout]"

        cmd.extend(
            [
                "-filter_complex",
                filter_complex,
                "-map",
                map_label,
                "-ar",
                "44100",
                "-ac",
                "2",
                *_codec_args(out_ext),
                str(dest),
            ]
        )
        subprocess.run(cmd, check=True, capture_output=True, timeout=180)
        if not dest.exists() or dest.stat().st_size == 0:
            raise RuntimeError("FFmpeg produced an empty exported mix.")

        return StemExportResponse(
            rel_path=dest.relative_to(base_resolved).as_posix(),
            filename=dest.name,
            file_size_bytes=dest.stat().st_size,
            output_format=out_ext,
        )
