"""Ключевые кадры ролика (MEM-58, часть 1 поиска по изображению; кадры нужны и MEM-87).

Видео скачивается yt-dlp во временный каталог в минимальном качестве (для OCR и
векторов кадров хватает 480–720 px), кадры выбираются по смене сцены ffmpeg, после
чего видео удаляется — по НФТ-8 видео не хранится, остаются только кадры (JPEG).

Выбор кадров: все смены сцены с порогом ``SCENE_THRESHOLD`` плюс кадр в начале
(``FIRST_FRAME_T``); если их меньше ``N_MIN`` — добавляются кадры на 25/50/75 %
длительности; если больше ``N_MAX`` — берутся равномерно по времени.
"""

import re
import subprocess
import tempfile
from pathlib import Path

SCENE_THRESHOLD = 0.3
FIRST_FRAME_T = 0.5
N_MIN, N_MAX = 3, 5
MIN_GAP_S = 1.0
# Звук для кадров не нужен: только видеодорожка, минимальная с высотой от 480 px.
FORMAT = "worstvideo[height>=480]/worst[height>=480]/bestvideo[height<=720]/best[height<=720]/best"

_PTS = re.compile(r"pts_time:([0-9.]+)")
_DURATION = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")


def download_video(url, directory, *, yt_dlp="yt-dlp", proxy=None, cookies=None, timeout=300):
    """Скачать ролик в ``directory`` и вернуть путь к файлу (вызывающий удаляет каталог)."""
    template = str(Path(directory) / "video.%(ext)s")
    # yt_dlp — исполняемый файл yt-dlp или Python окружения с пакетами yt-dlp и curl_cffi
    # (curl_cffi обязателен для TikTok, см. research/download/README.md).
    runner = (
        [yt_dlp, "-m", "yt_dlp"] if Path(yt_dlp).stem.lower().startswith("python") else [yt_dlp]
    )
    command = [
        *runner,
        "--no-playlist",
        "--no-progress",
        # Доверять хранилищу сертификатов ОС, а не встроенному certifi: на машинах с
        # TLS-инспекцией (антивирус, корпоративный прокси) иначе CERTIFICATE_VERIFY_FAILED.
        "--compat-options",
        "no-certifi",
        # Файл качает curl: при TLS-инспекции Python-соединения CDN TikTok даёт
        # CERTIFICATE_VERIFY_FAILED, а curl проверяет сертификат по хранилищу ОС.
        "--downloader",
        "curl",
        "--quiet",
        "--retries",
        "3",
        "-f",
        FORMAT,
        "-o",
        template,
    ]
    if proxy:
        command += ["--proxy", proxy]
    if cookies:
        command += ["--cookies", str(cookies)]
    result = subprocess.run(
        [*command, url], capture_output=True, timeout=timeout, check=False, text=True
    )
    files = sorted(Path(directory).glob("video.*"))
    if result.returncode or not files:
        message = (result.stderr or result.stdout or "no file").strip().splitlines()[-1:]
        raise RuntimeError(f"yt-dlp failed: {' '.join(message)}")
    return files[0]


def probe(video, ffmpeg="ffmpeg"):
    """(длительность, времена смен сцены) одним проходом ffmpeg."""
    command = [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-i",
        str(video),
        "-an",
        "-vf",
        f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(command, capture_output=True, check=False, text=True, errors="replace")
    if result.returncode:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.strip().splitlines()[-1:]}")
    match = _DURATION.search(result.stderr)
    if not match:
        raise ValueError("unknown video duration")
    hours, minutes, seconds = match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    scenes = [float(t) for t in _PTS.findall(result.stderr)]
    return duration, scenes


def choose_times(duration, scenes, n_min=N_MIN, n_max=N_MAX):
    """Моменты кадров: смены сцены + начало; дополнить до n_min, проредить до n_max."""
    if duration <= 0:
        raise ValueError("duration must be positive")
    candidates = sorted({min(FIRST_FRAME_T, duration / 2), *(t for t in scenes if t < duration)})
    times = []
    for t in candidates:  # смены сцены чаще раза в секунду — одна сцена, берётся первая
        if not times or t - times[-1] >= MIN_GAP_S:
            times.append(t)
    for share in (0.5, 0.25, 0.75):
        if len(times) >= n_min:
            break
        t = duration * share
        if all(abs(t - x) >= MIN_GAP_S for x in times):
            times.append(t)
    times.sort()
    if len(times) > n_max:
        step = (len(times) - 1) / (n_max - 1)
        times = [times[round(i * step)] for i in range(n_max)]
    return [round(t, 2) for t in times]


def extract_frames(video, times, directory, ffmpeg="ffmpeg", width=720):
    """Сохранить кадры JPEG ``{directory}/{index}.jpg``; вернуть [{'t', 'path'}]."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    frames = []
    for index, t in enumerate(times):
        path = directory / f"{index}.jpg"
        command = [
            ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-ss",
            f"{t:.2f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            f"scale='min({width},iw)':-2",
            "-q:v",
            "3",
            str(path),
        ]
        result = subprocess.run(command, capture_output=True, check=False)
        if result.returncode == 0 and path.exists() and path.stat().st_size:
            frames.append({"t": t, "path": path})
    if not frames:
        raise RuntimeError("no frames extracted")
    return frames


def keyframes_from_url(url, frames_dir, *, ffmpeg="ffmpeg", yt_dlp="yt-dlp", proxy=None):
    """Скачать, выбрать и сохранить кадры; видео удаляется в любом случае."""
    with tempfile.TemporaryDirectory(prefix="memsearch_video_") as tmp:
        video = download_video(url, tmp, yt_dlp=yt_dlp, proxy=proxy)
        duration, scenes = probe(video, ffmpeg)
        frames = extract_frames(video, choose_times(duration, scenes), frames_dir, ffmpeg)
    return {"duration": round(duration, 2), "scenes": len(scenes), "frames": frames}
