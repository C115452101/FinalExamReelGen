import asyncio
import base64
import hashlib
import json
import math
import subprocess
import wave
from pathlib import Path

import requests
from dotenv import dotenv_values

from logger import setup_logger


BASE_DIR = Path(__file__).resolve().parent

TTS_MODEL = "gemini-3.8-flash-tts"

TTS_STYLE = (
    "Speak like an engaging educational documentary narrator. "
    "Sound natural, curious and knowledgeable. "
    "Use expressive intonation and natural pauses. "
    "Emphasize important technical terms. "
    "Maintain a slightly energetic but comfortable speaking pace. "
    "Avoid robotic speech and exaggerated excitement. "
    "Read the provided narration exactly, in order. "
    "Use brief natural pauses between paragraphs. Do not add scene labels or extra words."
)

GEMINI_VOICES = {
    "de": "Puck",
    "en": "Charon",
    "zh-TW": "Charon",
}

GEMINI_VOICE_OPTIONS = {
    "de": ["Charon", "Puck", "Kore", "Algieba", "Iapetus"],
    "en": ["Charon", "Puck", "Kore", "Algieba", "Iapetus"],
    "zh-TW": ["Charon", "Puck", "Kore", "Algieba", "Iapetus"],
}

# Edge uses the same known voices as the original project.
EDGE_VOICES = {
    "de": "de-DE-ChristophNeural",
    "en": "en-US-JennyNeural",
    "zh-TW": "zh-TW-HsiaoChenNeural",
}
EDGE_VOICE_OPTIONS = {language: [voice] for language, voice in EDGE_VOICES.items()}
SPEECH_RATE = "+0%"
# Keep the original public dictionaries for pipeline.py and its CLI.
VOICES = EDGE_VOICES.copy()
VOICE_OPTIONS = {
    language: EDGE_VOICE_OPTIONS[language] + GEMINI_VOICE_OPTIONS[language]
    for language in VOICES
}


def voice_engine(voice):
    if any(voice in choices for choices in EDGE_VOICE_OPTIONS.values()):
        return "edge"
    if any(voice in choices for choices in GEMINI_VOICE_OPTIONS.values()):
        return "gemini"
    raise ValueError(f"Unknown narrator voice: {voice}")


def choices_for_engine(language, engine):
    if engine == "edge":
        return EDGE_VOICE_OPTIONS[language], EDGE_VOICES[language]
    if engine == "gemini":
        return GEMINI_VOICE_OPTIONS[language], GEMINI_VOICES[language]
    raise ValueError(f"Unknown TTS engine: {engine}")


MAX_ATTEMPTS = 3
def get_audio_duration(audio_path):

    command = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )

    duration = float(result.stdout.strip())

    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid audio duration.")

    return duration

def generate_gemini_audio(text, voice, destination):

    env = dotenv_values(BASE_DIR / ".env")
    api_key = env.get("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing.")

    response = requests.post(
        "https://generativelanguage.googleapis.com/v1beta/interactions",
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
        json={
            "model": TTS_MODEL,
            "input": [
                {
                    "type": "user_input",
                    "content": [
                        {
                            "type": "text",
                            "text": text,
                            "annotations": [
                                {
                                    "type": "speech_metadata",
                                    "style": TTS_STYLE,
                                }
                            ],
                        }
                    ],
                }
            ],
            "response_format": {
                "type": "audio",
            },
            "generation_config": {
                "speech_config": [
                    {
                        "voice": voice,
                    }
                ],
            },
        },
        timeout=120,
    )

    response.raise_for_status()

    result = response.json()

    audio_blocks = [
        content["data"]
        for step in result.get("steps", [])
        if step.get("type") == "model_output"
        for content in step.get("content", [])
        if content.get("type") == "audio"
        and content.get("data")
    ]

    if not audio_blocks:
        raise RuntimeError("Gemini returned no audio.")

    audio_data = base64.b64decode(audio_blocks[-1])

    # Decode the complete response to PCM WAV (no lossy scene-by-scene encoding).

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v", "error",
            "-i", "pipe:0",
            "-c:a", "pcm_s16le",
            "-ar", "48000",
            "-ac", "1",
            str(destination),
        ],
        input=audio_data,
        capture_output=True,
        check=True,
        timeout=60,
    )

async def generate_edge_audio(text, voice, destination):
    """Generate one continuous narration without using the Gemini API."""
    try:
        import edge_tts
    except ImportError as error:
        raise RuntimeError("Edge TTS is missing. Run: python -m pip install edge-tts") from error

    mp3_path = destination.with_suffix(".mp3")
    try:
        communicate = edge_tts.Communicate(text=text, voice=voice, rate=SPEECH_RATE)
        await asyncio.wait_for(communicate.save(str(mp3_path)), timeout=120)
        await asyncio.to_thread(
            subprocess.run,
            ["ffmpeg", "-y", "-v", "error", "-i", str(mp3_path),
             "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1", str(destination)],
            capture_output=True, check=True, timeout=60,
        )
    finally:
        mp3_path.unlink(missing_ok=True)


def read_wave_info(path):
    with wave.open(str(path), "rb") as audio:
        if audio.getcomptype() != "NONE" or audio.getnframes() <= 0:
            raise ValueError("Invalid PCM narration.")
        return audio.getframerate(), audio.getnframes()


async def generate_master_audio(text, voice, project_folder, logger):
    audio_folder = project_folder / "audio"
    audio_folder.mkdir(parents=True, exist_ok=True)
    engine = voice_engine(voice)
    # Keep existing Gemini cache keys. Edge has its own independent cache.
    config = [TTS_MODEL, voice, TTS_STYLE, text] if engine == "gemini" else [
        "edge_tts", voice, SPEECH_RATE, text,
    ]
    fingerprint = hashlib.sha256(
        json.dumps(config, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:12]
    audio_path = audio_folder / f"narration_{fingerprint}.wav"
    temporary = audio_path.with_suffix(".tmp.wav")
    if audio_path.exists():
        try:
            read_wave_info(audio_path)
            logger.info("Using cached full narration: %s", audio_path.name)
            return audio_path
        except (OSError, ValueError, EOFError, wave.Error):
            audio_path.unlink(missing_ok=True)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            if engine == "edge":
                logger.info("Generating full narration with Edge TTS (attempt %s/%s). No Gemini TTS request.",
                            attempt, MAX_ATTEMPTS)
                await generate_edge_audio(text, voice, temporary)
            else:
                logger.info("Sending one Gemini TTS request for the complete reel (attempt %s/%s).",
                            attempt, MAX_ATTEMPTS)
                await asyncio.to_thread(generate_gemini_audio, text, voice, temporary)
            read_wave_info(temporary)
            temporary.replace(audio_path)
            return audio_path
        except Exception as error:
            temporary.unlink(missing_ok=True)
            if engine == "edge":
                logger.warning("Edge TTS attempt %s/%s failed: %s", attempt, MAX_ATTEMPTS,
                               type(error).__name__)
                if isinstance(error.__cause__, ImportError) or attempt == MAX_ATTEMPTS:
                    raise RuntimeError(f"Edge TTS failed: {error}") from error
                await asyncio.sleep(3 * attempt)
                continue

            response = error.response if isinstance(error, requests.HTTPError) else None
            status = response.status_code if response is not None else None
            logger.warning("TTS attempt %s/%s failed: %s; HTTP status: %s",
                           attempt, MAX_ATTEMPTS, type(error).__name__, status)
            if status == 429:
                detail = response.text.lower()
                if any(term in detail for term in
                       ("perday", "per_day", "per day", "daily quota", "daily limit")):
                    raise RuntimeError(
                        "Gemini TTS daily quota reached. Wait for the quota reset."
                    ) from error
                if attempt < MAX_ATTEMPTS:
                    logger.warning("Gemini rate limit reached. Next attempt after 65 seconds.")
            elif status is not None and 400 <= status < 500 and status != 408:
                raise RuntimeError(f"Gemini rejected the TTS request (HTTP {status}).") from error
            if attempt == MAX_ATTEMPTS:
                raise RuntimeError("TTS failed for the complete reel.") from error
            await asyncio.sleep(65 if status == 429 else 5)


def split_narration(master, scenes, groups, logger):
    # Cut exactly once at each boundary, midway between adjacent spoken scenes.
    # The renderer still gets its original per-scene audio file interface.
    rate, total = read_wave_info(master)
    boundaries = [0]
    for left, right in zip(scenes, scenes[1:]):
        end = groups[left["id"]][-1]["end"]
        start = groups[right["id"]][0]["start"]
        cut = round((end + start) / 2 * rate)
        if not boundaries[-1] < cut < total:
            raise RuntimeError("Invalid Whisper scene boundary.")
        boundaries.append(cut)
    boundaries.append(total)

    results = []
    with wave.open(str(master), "rb") as source:
        params = source.getparams()
        for scene, start, end in zip(scenes, boundaries, boundaries[1:]):
            if end - start < rate * 0.10:
                raise RuntimeError(f"Scene {scene['id']} is too short after alignment.")
            path = master.parent / f"scene_{scene['id']:02d}_{master.stem}.wav"
            temp = path.with_suffix(".tmp.wav")
            with wave.open(str(temp), "wb") as target:
                target.setparams(params)
                source.setpos(start)
                target.writeframes(source.readframes(end - start))
            temp.replace(path)
            start_time = start / rate
            end_time = end / rate
            words = []
            for word in groups[scene["id"]]:
                # Keep subtitles within their own scene even after interpolation.
                ws = max(start_time, min(end_time, word["start"]))
                we = max(ws, min(end_time, word["end"]))
                words.append({**word, "start": round(ws, 3), "end": round(we, 3)})
            results.append({
                "scene_id": scene["id"],
                "text": scene["text"],
                "planned_duration": scene["duration"],
                "audio_duration": (end-start)/rate,
                "start_time": start_time,
                "end_time": end_time,
                "audio_path": path.relative_to(master.parent.parent).as_posix(),
                "words": words,
            })
            logger.info("Scene %s | %.3f - %.3f s | duration %.3f s",
                        scene["id"], start_time, end_time, end_time-start_time)
    return results


async def generate_all_audio(storyboard, project_folder, logger, voice=None):
    project_folder = Path(project_folder)
    language = storyboard["language"]
    if language not in VOICES:
        raise ValueError(f"Unsupported language: {language}")
    voice = voice or VOICES[language]
    if voice not in VOICE_OPTIONS[language]:
        raise ValueError(f"Invalid voice for language {language}: {voice}")
    scenes = storyboard["scenes"]
    if not scenes or len({scene["id"] for scene in scenes}) != len(scenes):
        raise ValueError("Storyboard must contain unique scenes.")
    if any(not scene["text"].strip() for scene in scenes):
        raise ValueError("Every scene requires narration.")

    engine = voice_engine(voice)
    logger.info("Starting continuous text-to-speech.")
    logger.info("Language: %s | voice: %s | engine: %s", language, voice, engine)
    if engine == "gemini":
        logger.info("Gemini TTS model: %s", TTS_MODEL)
    text = "\n\n".join(scene["text"].strip() for scene in scenes)
    master = await generate_master_audio(text, voice, project_folder, logger)
    rate, frame_count = read_wave_info(master)
    duration = frame_count / rate
    logger.info("Full narration: %s | %.3f seconds", master.name, duration)

    # Import lazily so a missing Whisper dependency does not prevent GUI startup.
    from subtitle_generator import align_full_narration
    logger.info("Aligning all scenes with one Whisper transcription.")
    groups = await asyncio.to_thread(
        align_full_narration, scenes, language, master, duration, logger
    )
    results = await asyncio.to_thread(split_narration, master, scenes, groups, logger)
    for item in results:
        item["voice"] = voice
    audio_timing = {
        "language": language,
        "voice": voice,
        "tts_engine": engine,
        "target_duration": storyboard["target_duration"],
        "actual_duration": duration,
        "narration_mode": "single_request",
        "narration_path": master.relative_to(project_folder).as_posix(),
        "scenes": results,
    }
    output_path = project_folder / "audio_timing.json"
    output_path.write_text(json.dumps(audio_timing, indent=2, ensure_ascii=False),
                           encoding="utf-8")
    logger.info("TEXT-TO-SPEECH COMPLETED | %.3f seconds | %s scenes",
                duration, len(results))
    logger.info("Audio timing saved: %s", output_path)
    return audio_timing


if __name__ == "__main__":

    projects = [
        folder
        for folder in (BASE_DIR / "output").iterdir()
        if folder.is_dir()
        and (folder / "storyboard.json").exists()
        and (folder / "media_selection.json").exists()
    ]

    if not projects:
        raise RuntimeError(
            "No completed media selection found."
        )

    project_folder = max(
        projects,
        key=lambda p: p.name,
    )

    logger = setup_logger(project_folder).getChild(
        "tts_generator"
    )

    logger.info(
        "Using project: %s",
        project_folder.name,
    )

    storyboard = json.loads(
        (project_folder / "storyboard.json").read_text(
            encoding="utf-8"
        )
    )

    asyncio.run(
        generate_all_audio(
            storyboard,
            project_folder,
            logger,
        )
    )