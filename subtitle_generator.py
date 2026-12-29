import json
import time
import re
import unicodedata
from pathlib import Path
from difflib import SequenceMatcher
from faster_whisper import WhisperModel
from opencc import OpenCC

from logger import setup_logger


BASE_DIR = Path(__file__).resolve().parent

WHISPER_MODEL = "base"

MAX_CAPTION_DURATION = 2.5
MAX_CAPTION_CHARACTERS = 36
MAX_CAPTION_CHARACTERS_ZH = 14

LANGUAGES = {
    "de": "de",
    "en": "en",
    "zh-TW": "zh",
}


def load_whisper(logger):

    logger.info(
        "Loading Faster Whisper model: %s",
        WHISPER_MODEL,
    )

    logger.info("Device: CPU")
    logger.info("Compute type: INT8")

    start_time = time.time()

    model = WhisperModel(
        WHISPER_MODEL,
        device="cpu",
        compute_type="int8",
    )

    logger.info(
        "Whisper loaded in %.2f seconds.",
        time.time() - start_time,
    )

    return model


def transcribe_scene(
    scene,
    language,
    project_folder,
    model,
    logger,
    correct_original=True,
):

    scene_id = scene["scene_id"]

    audio_path = (
        project_folder / scene["audio_path"]
    )

    scene_start = scene["start_time"]
    audio_duration = scene["audio_duration"]

    logger.info("=" * 50)
    logger.info("Transcribing scene %s", scene_id)

    options = {
        "language": LANGUAGES[language],
        "task": "transcribe",
        "word_timestamps": True,
        "beam_size": 5,
        "condition_on_previous_text": False,
    }

    converter = None

    if language == "zh-TW":

        converter = OpenCC("s2tw")

        options["initial_prompt"] = (
            "以下是臺灣繁體中文的語音內容。"
        )

    segments, info = model.transcribe(
        str(audio_path),
        **options,
    )

    words = []
    recognized_text = []

    for segment in segments:

        segment_text = segment.text

        if converter:
            segment_text = converter.convert(segment_text)

        recognized_text.append(segment_text)

        for word in segment.words or []:

            text = word.word

            if converter:
                text = converter.convert(text)

            local_start = max(
                0.0,
                min(word.start, audio_duration),
            )

            local_end = max(
                0.0,
                min(word.end, audio_duration),
            )

            if local_end <= local_start:
                continue

            words.append({
                "scene_id": scene_id,
                "word": text,
                "start": round(
                    scene_start + local_start,
                    3,
                ),
                "end": round(
                    scene_start + local_end,
                    3,
                ),
            })

    logger.info(
        "Original text: %s",
        scene["text"],
    )

    logger.info(
        "Whisper text: %s",
        "".join(recognized_text).strip(),
    )

    logger.info(
        "Words recognized: %s",
        len(words),
    )

    if not words:
        raise RuntimeError(
            f"No subtitle words recognized in scene {scene_id}"
        )

    # Align Whisper timestamps with the original narration

    if correct_original and language in ("de", "en"):

        original_words = scene["text"].split()

        recognized_words = [
            word["word"].strip()
            for word in words
        ]

        def normalize(text):
            return "".join(
                char for char in text.casefold()
                if char.isalnum()
            )

        matcher = SequenceMatcher(
            None,
            [normalize(word) for word in recognized_words],
            [normalize(word) for word in original_words],
            autojunk=False,
        )

        blocks = []

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():

            if i2 - i1 == j2 - j1:

                for offset in range(i2 - i1):

                    blocks.append([
                        i1 + offset,
                        i1 + offset + 1,
                        j1 + offset,
                        j1 + offset + 1,
                    ])

            else:

                blocks.append([i1, i2, j1, j2])

        # Handle words missing from Whisper

        merged_blocks = []
        pending_start = None

        for block in blocks:

            i1, i2, j1, j2 = block

            if i1 == i2:

                if merged_blocks:
                    merged_blocks[-1][3] = j2
                else:
                    pending_start = j1

                continue

            if pending_start is not None:
                block[2] = pending_start
                pending_start = None

            merged_blocks.append(block)

        corrected_words = []

        for i1, i2, j1, j2 in merged_blocks:

            # Remove words that are not in the original
            if j1 == j2:
                continue

            original_group = original_words[j1:j2]

            start = words[i1]["start"]
            end = words[i2 - 1]["end"]

            number_of_words = len(original_group)

            # Distribute timestamps according to word length
            weights = [
                max(1, len(normalize(word)))
                for word in original_group
            ]

            total_weight = sum(weights)
            current_weight = 0

            for original_word, weight in zip(
                original_group, weights
            ):

                word_start = start + (
                    (end - start)
                    * current_weight
                    / total_weight
                )

                current_weight += weight

                word_end = start + (
                    (end - start)
                    * current_weight
                    / total_weight
                )

                corrected_words.append({
                    "scene_id": scene_id,
                    "word": (
                        (" " if corrected_words else "")
                        + original_word
                    ),
                    "start": round(word_start, 3),
                    "end": round(word_end, 3),
                })

        if [
            word["word"].strip()
            for word in corrected_words
        ] == original_words:

            words = corrected_words

            logger.info(
                "Corrected subtitles: %s",
                "".join(
                    word["word"] for word in words
                ),
            )

        else:

            logger.warning(
                "Subtitle alignment incomplete. "
                "Keeping Whisper transcription."
            )

    return words



def align_full_narration(scenes, language, audio_path, duration, logger):
    """Transcribe once and map the original script to a common timeline.

    Character alignment handles spelling errors, merged words and Chinese
    text without requiring the original and recognized word counts to match.
    """
    model = load_whisper(logger)
    master_scene = {
        "scene_id": 0,
        "text": " ".join(scene["text"].strip() for scene in scenes),
        "audio_path": audio_path.name,
        "start_time": 0.0,
        "audio_duration": duration,
    }
    heard = transcribe_scene(
        master_scene, language, audio_path.parent, model, logger,
        correct_original=False,
    )
    converter = OpenCC("s2tw") if language == "zh-TW" else None

    def normalize(text):
        if converter:
            text = converter.convert(text)
        return "".join(
            c for c in unicodedata.normalize("NFKC", text).casefold()
            if c.isalnum()
        )

    # Each original token remembers its scene and character interval.
    reference = []
    tokens = []
    scene_ranges = []
    for scene in scenes:
        text = " ".join(scene["text"].split())
        # Chinese characters are caption tokens; keep Latin words together.
        pattern = (r"\s*(?:[A-Za-z0-9]+|[^\s])"
                   if language == "zh-TW" else r"\s*\S+")
        first = len(reference)
        scene_tokens = []
        prefix = ""
        for raw in re.findall(pattern, text):
            norm = normalize(raw)
            if not norm:
                if scene_tokens:
                    scene_tokens[-1]["word"] += raw
                else:
                    prefix += raw
                continue
            start = len(reference)
            reference.extend(norm)
            scene_tokens.append({
                "scene_id": scene["id"], "word": prefix + raw,
                "char_start": start, "char_end": len(reference),
            })
            prefix = ""
        if not scene_tokens:
            raise RuntimeError(f"Scene {scene['id']} has no speakable text.")
        tokens.extend(scene_tokens)
        scene_ranges.append((first, len(reference)))

    recognized = []
    timings = []
    previous_end = 0.0
    for word in heard:
        norm = normalize(word["word"])
        if not norm:
            continue
        start = min(duration, max(previous_end, word["start"]))
        end = min(duration, max(start, word["end"]))
        # Whisper times are word-level; interpolate inside each spoken word.
        for i, ch in enumerate(norm):
            recognized.append(ch)
            timings.append((
                start + (end-start)*i/len(norm),
                start + (end-start)*(i+1)/len(norm),
            ))
        previous_end = end

    if not recognized:
        raise RuntimeError("Whisper did not return usable narration timestamps.")

    matcher = SequenceMatcher(None, reference, recognized, autojunk=False)
    matched = [False] * len(reference)
    aligned = [None] * len(reference)
    for tag, a, b, c, d in matcher.get_opcodes():
        if tag == "equal":
            aligned[a:b] = timings[c:d]
            matched[a:b] = [True] * (b-a)
        elif b > a:
            if d > c:  # imperfect recognition, same section of spoken audio
                start, end = timings[c][0], timings[d-1][1]
            else:      # original characters missing from recognition
                start = timings[c-1][1] if c else 0.0
                end = timings[c][0] if c < len(timings) else duration
            end = max(start, end)
            for i in range(a, b):
                aligned[i] = (start + (end-start)*(i-a)/(b-a),
                              start + (end-start)*(i-a+1)/(b-a))

    coverage = sum(matched) / len(reference)
    logger.info("Full narration character alignment: %.1f%%", coverage * 100)
    # Avoid silently making up scene times when speech is substantially absent.
    if coverage < 0.65:
        raise RuntimeError("Narration alignment too uncertain. Check full audio.")
    for scene, (a, b) in zip(scenes, scene_ranges):
        score = sum(matched[a:b]) / (b-a)
        logger.info("Scene %s alignment: %.1f%%", scene["id"], score * 100)
        if score < 0.40 or aligned[b-1][1] - aligned[a][0] < 0.20:
            raise RuntimeError(
                f"Scene {scene['id']} could not be aligned reliably. "
                "Check the saved full narration."
            )

    groups = {scene["id"]: [] for scene in scenes}
    for token in tokens:
        groups[token["scene_id"]].append({
            "scene_id": token["scene_id"],
            "word": token["word"],
            "start": round(aligned[token["char_start"]][0], 3),
            "end": round(aligned[token["char_end"]-1][1], 3),
        })
    return groups


def create_captions(words, language):

    max_characters = (
        MAX_CAPTION_CHARACTERS_ZH
        if language == "zh-TW"
        else MAX_CAPTION_CHARACTERS
    )

    captions = []
    current_words = []

    for word in words:

        if current_words:

            combined_text = "".join(
                item["word"]
                for item in current_words + [word]
            ).strip()

            duration = (
                word["end"]
                - current_words[0]["start"]
            )

            if (
                len(combined_text) > max_characters
                or duration > MAX_CAPTION_DURATION
            ):

                captions.append({
                    "start": current_words[0]["start"],
                    "end": current_words[-1]["end"],
                    "text": "".join(
                        item["word"]
                        for item in current_words
                    ).strip(),
                    "words": current_words,
                })

                current_words = []

        current_words.append(word)

    if current_words:

        captions.append({
            "start": current_words[0]["start"],
            "end": current_words[-1]["end"],
            "text": "".join(
                item["word"]
                for item in current_words
            ).strip(),
            "words": current_words,
        })

    return captions


def format_srt_time(seconds):

    total_ms = round(seconds * 1000)

    hours, remaining = divmod(
        total_ms,
        3600000,
    )

    minutes, remaining = divmod(
        remaining,
        60000,
    )

    seconds, milliseconds = divmod(
        remaining,
        1000,
    )

    return (
        f"{hours:02d}:{minutes:02d}:"
        f"{seconds:02d},{milliseconds:03d}"
    )


def save_srt(captions, output_path):

    lines = []

    for index, caption in enumerate(
        captions,
        start=1,
    ):

        start = format_srt_time(
            caption["start"]
        )

        end = format_srt_time(
            caption["end"]
        )

        lines.extend([
            str(index),
            f"{start} --> {end}",
            caption["text"],
            "",
        ])

    output_path.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )


def generate_subtitles(
    audio_timing,
    project_folder,
    logger,
):

    language = audio_timing["language"]

    if language not in LANGUAGES:
        raise ValueError(
            f"Unsupported language: {language}"
        )

    prealigned = audio_timing.get("narration_mode") == "single_request"
    model = None if prealigned else load_whisper(logger)
    if prealigned:
        logger.info("Using the existing full-narration Whisper timestamps.")

    start_time = time.time()

    all_words = []
    all_captions = []

    for scene in audio_timing["scenes"]:

        if prealigned:
            words = scene["words"]
        else:
            words = transcribe_scene(
                scene,
                language,
                project_folder,
                model,
                logger,
            )

        captions = create_captions(
            words,
            language,
        )

        all_words.extend(words)
        all_captions.extend(captions)

    subtitle_data = {
        "language": language,
        "model": WHISPER_MODEL,
        "words": all_words,
        "captions": all_captions,
    }

    json_path = (
        project_folder / "subtitles.json"
    )

    json_path.write_text(
        json.dumps(
            subtitle_data,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    srt_path = project_folder / "subtitles.srt"

    save_srt(all_captions, srt_path)

    logger.info("=" * 50)
    logger.info("SUBTITLE GENERATION COMPLETED")

    logger.info(
        "Total recognized words: %s",
        len(all_words),
    )

    logger.info(
        "Total captions: %s",
        len(all_captions),
    )

    logger.info(
        "Processing time: %.2f seconds",
        time.time() - start_time,
    )

    logger.info(
        "JSON subtitles saved: %s",
        json_path,
    )

    logger.info(
        "SRT subtitles saved: %s",
        srt_path,
    )

    return subtitle_data


if __name__ == "__main__":

    projects = [
        folder
        for folder in (BASE_DIR / "output").iterdir()
        if folder.is_dir()
        and (folder / "audio_timing.json").exists()
    ]

    if not projects:
        raise RuntimeError(
            "No generated audio found."
        )

    project_folder = max(
        projects,
        key=lambda p: p.name,
    )

    logger = setup_logger(project_folder).getChild(
        "subtitle_generator"
    )

    logger.info(
        "Using project: %s",
        project_folder.name,
    )

    audio_timing = json.loads(
        (project_folder / "audio_timing.json").read_text(
            encoding="utf-8"
        )
    )

    generate_subtitles(
        audio_timing,
        project_folder,
        logger,
    )