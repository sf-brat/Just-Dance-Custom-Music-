import json
import shutil
import subprocess
import sys
from pathlib import Path

PREMIERE_TICKS_PER_SEC = 254016000000


def load_ckd_json(path: Path):
    raw = Path(path).read_bytes().rstrip(b"\x00").decode("utf-8-sig")
    return json.loads(raw)


def extract_video_start_time(musictrack_path: Path) -> float:
    data = load_ckd_json(musictrack_path)

    def walk(obj):
        if isinstance(obj, dict):
            if "videoStartTime" in obj and obj["videoStartTime"] is not None:
                return float(obj["videoStartTime"])
            for v in obj.values():
                res = walk(v)
                if res is not None:
                    return res
        elif isinstance(obj, list):
            for v in obj:
                res = walk(v)
                if res is not None:
                    return res
        return None

    val = walk(data)
    if val is None:
        raise ValueError(f"Параметр videoStartTime не найден в {musictrack_path.name}")
    return val


def run_ffmpeg(cmd: list[str]):
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg завершился с кодом {proc.returncode}:\n{proc.stdout}")


def escape_jsx_path(p: Path) -> str:
    return str(p.resolve()).replace("\\", "/")

def _video_encode_args(encoder_mode: str) -> list[str]:
    mode = (encoder_mode or "cpu").lower()
    if mode == "nvidia":
        return ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "23", "-preset", "p4", "-pix_fmt", "yuv420p"]
    if mode == "amd":
        return ["-c:v", "h264_amf", "-quality", "balanced", "-rc", "cqp", "-qp_i", "23", "-qp_p", "23", "-pix_fmt", "yuv420p"]
    if mode == "intel":
        return ["-c:v", "h264_qsv", "-global_quality", "23", "-preset", "medium", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-crf", "23", "-preset", "fast", "-pix_fmt", "yuv420p"]

def build_jsx_script(video_out: Path, audio_out: Path, video_start_sec: float, audio_start_sec: float, jsx_out: Path):
    v_path = escape_jsx_path(video_out)
    a_path = escape_jsx_path(audio_out)

    # В Premiere Pro 1 секунда = 254016000000 тиков.
    # Задаём позиции в тиках, чтобы избежать округления к целым секундам.
    jsx_code = f"""// Сгенерировано автоматически для Premiere Pro 2022
// videoStartTime из musictrack: {video_start_sec} сек.
// Видео старт: {video_start_sec if video_start_sec >= 0 else 0.0} сек. | Аудио старт: {audio_start_sec} сек.

(function () {{
    var TICKS_PER_SEC = {PREMIERE_TICKS_PER_SEC};
    var videoPath = "{v_path}";
    var audioPath = "{a_path}";
    var videoStartSec = {0.0 if video_start_sec < 0 else video_start_sec};
    var audioStartSec = {audio_start_sec};

    if (!app.project || !app.project.activeSequence) {{
        alert("Откройте активную последовательность (Sequence) в Premiere Pro перед запуском скрипта.");
        return;
    }}

    var seq = app.project.activeSequence;
    var rootItem = app.project.rootItem;

    function importOrFind(filePath) {{
        var f = new File(filePath);
        if (!f.exists) {{
            alert("Файл не найден: " + filePath);
            return null;
        }}
        for (var i = 0; i < rootItem.children.numItems; i++) {{
            var child = rootItem.children[i];
            if (child && child.getMediaPath && child.getMediaPath().toLowerCase() === f.fsName.toLowerCase()) {{
                return child;
            }}
        }}
        app.project.importFiles([f.fsName], true, rootItem, false);
        for (var j = rootItem.children.numItems - 1; j >= 0; j--) {{
            var item = rootItem.children[j];
            if (item && item.getMediaPath && item.getMediaPath().toLowerCase() === f.fsName.toLowerCase()) {{
                return item;
            }}
        }}
        return null;
    }}

    function placeOnTrack(projectItem, track, startSec, isVideo) {{
        if (!projectItem || !track) return false;
        var targetTicks = Math.round(startSec * TICKS_PER_SEC);
        var timeObj = new Time();
        timeObj.ticks = String(targetTicks);

        // Пробуем вставить через overwriteClip / insertClip
        if (typeof track.overwriteClip === "function") {{
            track.overwriteClip(projectItem, timeObj);
            return true;
        }}
        return false;
    }}

    var vItem = importOrFind(videoPath);
    var aItem = importOrFind(audioPath);

    var vTrack = seq.videoTracks.numTracks > 0 ? seq.videoTracks[0] : null;
    var aTrack = seq.audioTracks.numTracks > 0 ? seq.audioTracks[0] : null;

    if (!vTrack || !aTrack) {{
        alert("В последовательности должна быть хотя бы одна видеодорожка (V1) и одна аудиодорожка (A1).");
        return;
    }}

    var okV = placeOnTrack(vItem, vTrack, videoStartSec, true);
    var okA = placeOnTrack(aItem, aTrack, audioStartSec, false);

    if (okV && okA) {{
        alert("Готово! Видео (" + videoStartSec.toFixed(3) + " с) и аудио (" + audioStartSec.toFixed(3) + " с) размещены на таймлайне.");
    }} else {{
        alert("Не удалось разместить один или оба клипа. Проверьте дорожки V1 и A1.");
    }}
}})();
"""
    jsx_out.write_text(jsx_code, encoding="utf-8")


def prepare_for_premiere(
    ffmpeg_bin: str,
    out_dir: Path,
    musictrack_path: Path | None,
    video_path: Path | None,
    audio_path: Path | None,
    encoder_mode: str = "cpu",
    log_fn=print,
) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not musictrack_path or not Path(musictrack_path).is_file():
        raise FileNotFoundError("Не найден файл *_musictrack.tpl.ckd.")
    if not video_path or not Path(video_path).is_file():
        raise FileNotFoundError("Не найден видеофайл проекта.")
    if not audio_path or not Path(audio_path).is_file():
        raise FileNotFoundError("Не найден аудиофайл проекта.")

    video_start = extract_video_start_time(Path(musictrack_path))
    if video_start < 0:
        video_pos = 0.0
        audio_pos = abs(video_start)
    else:
        video_pos = video_start
        audio_pos = 0.0

    stem = Path(musictrack_path).name.replace("_musictrack.tpl.ckd", "") or Path(video_path).stem
    video_out = out_dir / f"{stem}_premiere.mp4"
    audio_out = out_dir / f"{stem}_premiere.wav"
    jsx_out = out_dir / f"{stem}_premiere_timeline.jsx"

    log_fn(f"videoStartTime = {video_start:.3f} с -> видео: {video_pos:.3f} с, аудио: {audio_pos:.3f} с")

    encoder_args = _video_encode_args(encoder_mode)
    # Конвертируем видео в H.264 + AAC (.mp4) для надёжной работы в Premiere Pro 2022
    log_fn(f"Конвертация видео в {video_out.name}...")
    run_ffmpeg([
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        *encoder_args,
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(video_out),
    ])

    # Конвертируем аудио в WAV PCM 48kHz для точной синхронизации без задержек декодера
    log_fn(f"Конвертация аудио в {audio_out.name}...")
    run_ffmpeg([
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(audio_path),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "48000",
        str(audio_out),
    ])

    build_jsx_script(video_out, audio_out, video_start, audio_pos, jsx_out)
    log_fn(f"Создан скрипт таймлайна: {jsx_out.name}")
    return jsx_out