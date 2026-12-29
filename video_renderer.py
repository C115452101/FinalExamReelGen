import json
import math
import subprocess
import time
from pathlib import Path

from logger import setup_logger


BASE_DIR = Path(__file__).resolve().parent

WIDTH = 1080
HEIGHT = 1920
FPS = 30
IMAGE_ZOOM_AMOUNT = 0.07
FONT_SIZE = 60

SUBTITLE_MARGIN_LEFT = 100
SUBTITLE_MARGIN_RIGHT = 180
SUBTITLE_MARGIN_BOTTOM = 720

VIDEO_CRF = 20
VIDEO_PRESET = "fast"



def run_ffmpeg(command, project_folder, logger):

    result = subprocess.run(
        ["ffmpeg", "-y", "-nostdin", "-hide_banner",
         "-loglevel", "error", *command],
        cwd=str(project_folder),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=300,
    )

    if result.returncode != 0:

        logger.error(
            "FFmpeg error:\n%s",
            result.stderr,
        )

        raise RuntimeError("FFmpeg rendering failed.")


def format_ass_time(seconds):

    total = round(seconds * 100)

    hours, remainder = divmod(total, 360000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, centiseconds = divmod(remainder, 100)

    return (
        f"{hours}:{minutes:02d}:"
        f"{seconds:02d}.{centiseconds:02d}"
    )


def escape_ass_text(text):

    return (
        text.replace("\\", "＼")
        .replace("{", "（")
        .replace("}", "）")
        .replace("\n", " ")
    )


def create_ass_subtitles(
    subtitle_data,
    project_folder,
    logger,
):

    logger.info("Creating styled ASS subtitles.")

    language = subtitle_data["language"]

    font_name = (
        "Microsoft JhengHei"
        if language == "zh-TW"
        else "Arial"
    )

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 0

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,{font_name},{FONT_SIZE},&H00FFFFFF,&H0000FFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,5,1,2,{SUBTITLE_MARGIN_LEFT},{SUBTITLE_MARGIN_RIGHT},{SUBTITLE_MARGIN_BOTTOM},1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""

    lines = [header]

    captions = subtitle_data["captions"]

    for caption_index, caption in enumerate(captions):

        words = caption["words"]

        caption_end = caption["end"]

        if caption_index + 1 < len(captions):

            caption_end = min(
                caption_end,
                captions[caption_index + 1]["start"],
            )

        for index, active_word in enumerate(words):

            start = active_word["start"]

            if index + 1 < len(words):
                end = words[index + 1]["start"]
            else:
                end = caption_end

            end = min(end, caption_end)

            if end - start < 0.01:
                continue

            styled_text = ""

            for word_index, word in enumerate(words):

                text = escape_ass_text(word["word"])

                if word_index == index:

                    styled_text += (
                        r"{\c&H00FFFF&}"
                        + text
                        + r"{\c&HFFFFFF&}"
                    )

                else:

                    styled_text += text

            line = (
                f"Dialogue: 0,"
                f"{format_ass_time(start)},"
                f"{format_ass_time(end)},"
                f"Default,,0,0,0,,"
                f"{styled_text.strip()}"
            )

            lines.append(line)

    output_path = (
        project_folder
        / "render"
        / "subtitles.ass"
    )

    output_path.write_text(
        "\n".join(lines),
        encoding="utf-8",
    )

    logger.info(
        "Styled subtitles saved: %s",
        output_path,
    )


def render_scene(
    media,
    audio,
    project_folder,
    logger,
):

    scene_id = audio["scene_id"]
    media_type = media["media_type"]

    media_path = (
        project_folder / media["selected_path"]
    )

    if not media_path.is_file():
        raise FileNotFoundError(media_path)

    start_frame = math.ceil(
        audio["start_time"] * FPS
    )

    end_frame = math.ceil(
        audio["end_time"] * FPS
    )

    frame_count = max(
        1,
        end_frame - start_frame,
    )

    logger.info("=" * 50)

    logger.info(
        "Rendering scene %s | %.2f seconds",
        scene_id,
        audio["audio_duration"],
    )

    output_file = (
        f"render/scene_{scene_id:02d}.mp4"
    )

    # Prepare media input
    if media_type == "image":

        input_options = [
            "-framerate", str(FPS),
            "-i", str(media_path),
        ]

        logger.info(
            "Applying Ken Burns animation to image."
        )

    else:

        input_options = [
            "-stream_loop", "-1",
            "-i", str(media_path),
        ]

    # Create vertical canvas with blurred background
    base_filter = (
        "[0:v]split=2[bg][fg];"

        "[bg]scale=270:480:"
        "force_original_aspect_ratio=increase,"
        "crop=270:480,"
        "boxblur=12:2,"
        f"scale={WIDTH}:{HEIGHT},"
        "setsar=1[background];"

        f"[fg]scale={WIDTH}:{HEIGHT}:"
        "force_original_aspect_ratio=decrease:"
        "force_divisible_by=2,"
        "setsar=1[foreground];"

        "[background][foreground]"
        "overlay=(W-w)/2:(H-h)/2:shortest=1"
        "[canvas];"
    )

    # Apply slow zoom to static images
    if media_type == "image":

        zoom_steps = max(frame_count - 1, 1)

        video_filter = (
            base_filter
            + f"[canvas]scale={WIDTH * 2}:{HEIGHT * 2},"
            + "zoompan="
            + f"z='1+{IMAGE_ZOOM_AMOUNT}*on/{zoom_steps}':"
            + "x='iw/2-iw/zoom/2':"
            + "y='ih/2-ih/zoom/2':"
            + f"d={frame_count}:"
            + f"s={WIDTH}x{HEIGHT}:"
            + f"fps={FPS},"
            + "setsar=1,"
            + "format=yuv420p[v]"
        )

    # Play videos normally
    else:

        video_filter = (
            base_filter
            + f"[canvas]fps={FPS},"
            + "format=yuv420p[v]"
        )

    # Render scene
    command = [
        *input_options,

        "-filter_complex_threads", "1",
        "-filter_complex", video_filter,

        "-map", "[v]",
        "-frames:v", str(frame_count),

        "-an",
        "-c:v", "libx264",
        "-preset", VIDEO_PRESET,
        "-crf", str(VIDEO_CRF),

        output_file,
    ]

    run_ffmpeg(
        command,
        project_folder,
        logger,
    )

    logger.info(
        "Scene %s rendered.",
        scene_id,
    )

    return Path(output_file).name
def combine_scenes(
    rendered_scenes,
    audio_timing,
    project_folder,
    logger,
):

    logger.info("Combining all scenes.")

    scenes = audio_timing["scenes"]

    if len(rendered_scenes) != len(scenes):
        raise RuntimeError(
            "Video and audio scene count mismatch."
        )

    if not scenes:
        raise RuntimeError("No scenes available.")

    command = []
    filters = []
    concat_labels = []

    # New reels have one continuous narration. Legacy reels retain the
    # existing per-scene audio concatenation.
    master_path = audio_timing.get("narration_path")
    continuous = bool(master_path)
    if continuous:
        master_path = project_folder / master_path
        if not master_path.is_file():
            raise FileNotFoundError(master_path)
        logger.info("Using continuous narration: %s", master_path.name)

    for index, (video_file, scene) in enumerate(
        zip(rendered_scenes, scenes)
    ):

        video_path = (
            project_folder / "render" / video_file
        )

        audio_path = (
            project_folder / scene["audio_path"]
        )

        video_index = index if continuous else index * 2
        audio_index = index * 2 + 1

        command.extend(["-threads", "2", "-i", str(video_path)])
        if not continuous:
            command.extend(["-i", str(audio_path)])

        filters.append(
            f"[{video_index}:v]"
            "fps=30,"
            "setsar=1,"
            "format=yuv420p,"
            "setpts=PTS-STARTPTS"
            f"[v{index}]"
        )

        if continuous:
            concat_labels.append(f"[v{index}]")
        else:
            filters.append(
                f"[{audio_index}:a]"
                "aresample=48000,"
                "aformat=channel_layouts=stereo,"
                "asetpts=PTS-STARTPTS"
                f"[a{index}]"
            )
            concat_labels.append(f"[v{index}][a{index}]")

        logger.info(
            "Adding scene %s | %.3f seconds",
            scene["scene_id"],
            scene["audio_duration"],
        )

    if continuous:
        # Concatenate only the visual scenes, then mux the original audio
        # intact. This avoids inserting audio padding at rounded frame cuts.
        command.extend(["-i", str(master_path)])
        filters.append(
            "".join(concat_labels)
            + f"concat=n={len(scenes)}:v=1:a=0[combined_video]"
        )
        filters.append(
            f"[{len(scenes)}:a]aresample=48000,"
            "aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS[combined_audio]"
        )
    else:
        filters.append(
            "".join(concat_labels)
            + f"concat=n={len(scenes)}:v=1:a=1"
            + "[combined_video][combined_audio]"
        )

    filters.append(
        "[combined_video]"
        "ass=render/subtitles.ass"
        "[final_video]"
    )

    command.extend([
        "-filter_complex_threads", "1",
        "-filter_complex", ";".join(filters),

        "-map", "[final_video]",
        "-map", "[combined_audio]",

        "-c:v", "libx264",
        "-preset", VIDEO_PRESET,
        "-crf", str(VIDEO_CRF),
        "-pix_fmt", "yuv420p",
        "-r", str(FPS),

        "-c:a", "aac",
        "-b:a", "192k",

        "-movflags", "+faststart",

        "reel.tmp.mp4",
    ])

    run_ffmpeg(
        command,
        project_folder,
        logger,
    )

    temporary_path = (
        project_folder / "reel.tmp.mp4"
    )

    output_path = (
        project_folder / "reel.mp4"
    )

    # Validate final video and audio durations
    probe = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries",
            "stream=codec_type,duration",
            "-of", "json",
            str(temporary_path),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )

    stream_data = json.loads(probe.stdout)

    expected_duration = audio_timing["actual_duration"]

    durations = {
        stream["codec_type"]: float(stream["duration"])
        for stream in stream_data["streams"]
        if stream.get("duration") not in (None, "N/A")
    }

    logger.info(
        "Expected reel duration: %.3f seconds",
        expected_duration,
    )

    tolerance = max(0.5, len(scenes) * 0.05)

    for media_type in ("video", "audio"):

        actual_duration = durations.get(media_type)

        if actual_duration is None:
            raise RuntimeError(
                f"Missing {media_type} duration."
            )

        logger.info(
            "Actual %s duration: %.3f seconds",
            media_type,
            actual_duration,
        )

        if (
            not math.isfinite(actual_duration)
            or abs(
                actual_duration - expected_duration
            ) > tolerance
        ):

            raise RuntimeError(
                f"Incomplete {media_type} stream."
            )

    temporary_path.replace(output_path)

    logger.info(
        "Final reel saved: %s",
        output_path,
    )

    logger.info(
        "Final file size: %.2f MB",
        output_path.stat().st_size / 1024**2,
    )

    return output_path
def render_reel(project_folder, logger):

    start_time = time.time()

    logger.info("Starting final reel rendering.")

    render_folder = (
        project_folder / "render"
    )

    render_folder.mkdir(
        parents=True,
        exist_ok=True,
    )

    media_selection = json.loads(
        (project_folder / "media_selection.json")
        .read_text(encoding="utf-8")
    )

    audio_timing = json.loads(
        (project_folder / "audio_timing.json")
        .read_text(encoding="utf-8")
    )

    subtitle_data = json.loads(
        (project_folder / "subtitles.json")
        .read_text(encoding="utf-8")
    )

    if not audio_timing["scenes"]:
        raise RuntimeError("No audio scenes found.")

    media_by_scene = {
        item["scene_id"]: item["selected"]
        for item in media_selection
    }

    create_ass_subtitles(
        subtitle_data,
        project_folder,
        logger,
    )

    rendered_scenes = []

    for audio in audio_timing["scenes"]:

        scene_id = audio["scene_id"]

        media = media_by_scene.get(scene_id)

        if media is None:
            raise RuntimeError(
                f"No media available for scene {scene_id}"
            )

        rendered_scene = render_scene(
            media,
            audio,
            project_folder,
            logger,
        )

        rendered_scenes.append(rendered_scene)

    output_path = combine_scenes(
        rendered_scenes,
        audio_timing,
        project_folder,
        logger,
    )

    logger.info("=" * 50)
    logger.info("FINAL REEL COMPLETED")

    logger.info(
        "Total rendering time: %.2f seconds",
        time.time() - start_time,
    )

    return output_path


if __name__ == "__main__":

    required_files = [
        "media_selection.json",
        "audio_timing.json",
        "subtitles.json",
    ]

    projects = [
        folder
        for folder in (BASE_DIR / "output").iterdir()
        if folder.is_dir()
        and all(
            (folder / filename).exists()
            for filename in required_files
        )
    ]

    if not projects:
        raise RuntimeError(
            "No completed media, audio and subtitles found."
        )

    project_folder = max(
        projects,
        key=lambda p: p.name,
    )

    logger = setup_logger(project_folder).getChild(
        "video_renderer"
    )

    logger.info(
        "Using project: %s",
        project_folder.name,
    )

    render_reel(
        project_folder,
        logger,
    )