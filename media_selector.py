import json
from pathlib import Path
import subprocess
import shutil
from PIL import Image
import math
from logger import setup_logger
from pixabay_collector import download_media


BASE_DIR = Path(__file__).resolve().parent

MAX_FINAL_DOWNLOAD_MB = 100
MAX_VIDEO_DURATION = 10
def download_video_clip(
    url,
    destination,
    logger,
    clip_duration=MAX_VIDEO_DURATION,
):

    if not shutil.which("ffmpeg"):
        raise RuntimeError(
            "FFmpeg is not installed or not available in PATH."
        )

    if not url:
        logger.warning("Missing video URL.")
        return False

    if destination.exists() and destination.stat().st_size > 0:

        logger.info(
            "Using existing video: %s",
            destination.name,
        )

        return True

    temporary_file = destination.with_suffix(".tmp.mp4")

    logger.info(
        "Downloading video clip: maximum %s seconds",
        clip_duration,
    )

    command = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",

        "-rw_timeout", "30000000",

        "-t", str(clip_duration),
        "-i", url,

        "-map", "0:v:0",
        "-t", str(clip_duration),

        "-an",

        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",

        "-movflags", "+faststart",

        str(temporary_file),
    ]

    try:

        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=180,
            errors="replace",
        )

        if result.returncode != 0:
            logger.warning("FFmpeg returned an error.")
            return False

        if not temporary_file.exists():
            logger.warning("FFmpeg created no output file.")
            return False

        if temporary_file.stat().st_size == 0:
            logger.warning("FFmpeg created an empty file.")
            return False

        temporary_file.replace(destination)

        logger.info(
            "Video clip saved: %s | %.2f MB",
            destination.name,
            destination.stat().st_size / 1024**2,
        )

        return True

    except (OSError, subprocess.TimeoutExpired) as error:

        logger.warning(
            "Video processing failed: %s",
            type(error).__name__,
        )

        return False

    finally:

        temporary_file.unlink(missing_ok=True)
def download_selected_media(
    candidate,
    scene_id,
    project_folder,
    logger,
    clip_duration=MAX_VIDEO_DURATION,
):

    selected_folder = (
        project_folder / "media" / "selected"
    )

    selected_folder.mkdir(
        parents=True,
        exist_ok=True,
    )

    media_type = candidate["media_type"]
    media_id = candidate["media_id"]

    if media_type == "video":

        destination = selected_folder / (
            f"scene_{scene_id:02d}_{media_id}"
            f"_{clip_duration}s.mp4"
        )

    else:

        destination = selected_folder / (
            f"scene_{scene_id:02d}_{media_id}.jpg"
        )

    logger.info(
        "Downloading selected %s: %s",
        media_type,
        media_id,
    )

    if media_type == "video":

        success = download_video_clip(
            candidate["full_url"],
            destination,
            logger,
            clip_duration=clip_duration,
        )

    else:

        success = download_media(
            candidate["full_url"],
            destination,
            logger,
            max_download_mb=MAX_FINAL_DOWNLOAD_MB,
        )

    if not success:
        return None

    # Validate downloaded media
    try:

        if media_type == "image":

            with Image.open(destination) as image:
                image.verify()

        else:

            with destination.open("rb") as file:
                header = file.read(32)

            if b"ftyp" not in header:
                raise ValueError("Invalid MP4 header.")

    except (OSError, ValueError):

        destination.unlink(missing_ok=True)

        logger.warning(
            "Downloaded media is invalid: %s",
            media_id,
        )

        return None

    logger.info(
        "Media successfully prepared: %s",
        destination.name,
    )

    return {
        **candidate,
        "selected_path": destination.relative_to(
            project_folder
        ).as_posix(),
        "file_size_mb": round(
            destination.stat().st_size / 1024**2,
            2,
        ),
    }

    selected_folder = (
        project_folder / "media" / "selected"
    )

    selected_folder.mkdir(
        parents=True,
        exist_ok=True,
    )

    media_type = candidate["media_type"]
    media_id = candidate["media_id"]

    extension = (
        ".mp4" if media_type == "video" else ".jpg"
    )

    destination = selected_folder / (
        f"scene_{scene_id:02d}_{media_id}{extension}"
    )

    logger.info(
        "Downloading selected %s: %s",
        media_type,
        media_id,
    )

    success = download_media(
        candidate["full_url"],
        destination,
        logger,
        max_download_mb=MAX_FINAL_DOWNLOAD_MB,
    )

    if not success:
        return None

    # Validate downloaded media
    try:

        if media_type == "image":

            with Image.open(destination) as image:
                image.verify()

        else:

            with destination.open("rb") as file:
                header = file.read(32)

            if b"ftyp" not in header:
                raise ValueError("Invalid MP4 header.")

    except (OSError, ValueError):

        destination.unlink(missing_ok=True)

        logger.warning(
            "Downloaded media is invalid: %s",
            media_id,
        )

        return None

    logger.info(
        "Media successfully downloaded: %s",
        destination.name,
    )

    return {
        **candidate,
        "selected_path": destination.relative_to(
            project_folder
        ).as_posix(),
        "file_size_mb": round(
            destination.stat().st_size / 1024**2,
            2,
        ),
    }


def select_scene_media(
    scene_id,
    candidates,
    project_folder,
    logger,
    clip_duration=MAX_VIDEO_DURATION,
    used_media=None,
):

    if used_media is None:
        used_media = set()

    # Sort candidates by CLIP score
    ranked_candidates = sorted(
        candidates,
        key=lambda item: (
            (item["media_type"], item["media_id"])
            not in used_media,
            item["clip_score"],
        ),
        reverse=True,
    )

    for candidate in ranked_candidates:

        logger.info(
            "Trying candidate %s | "
            "CLIP rank: %s | "
            "Pixabay rank: %s | "
            "Score: %.4f",
            candidate["media_id"],
            candidate["clip_rank"],
            candidate["pixabay_rank"],
            candidate["clip_score"],
        )

        selected = download_selected_media(
            candidate,
            scene_id,
            project_folder,
            logger,
            clip_duration=clip_duration,
        )

        if selected is not None:

            media_key = (
                selected["media_type"],
                selected["media_id"],
            )

            if media_key in used_media:
                logger.warning(
                    "Scene %s: Reusing media %s because no unused candidate could be downloaded.",
                    scene_id,
                    selected["media_id"],
                )

            used_media.add(media_key)

            logger.info(
                "Scene %s: selected candidate %s",
                scene_id,
                selected["media_id"],
            )

            return selected

        logger.warning(
            "Download failed. Trying next candidate."
        )

    logger.error(
        "No media could be downloaded for scene %s.",
        scene_id,
    )

    return None


def cleanup_previews(
    selections,
    project_folder,
    logger,
):

    logger.info("Starting preview cleanup.")

    preview_folder = (
        project_folder / "media" / "previews"
    ).resolve()

    removed_files = 0
    saved_bytes = 0

    processed_paths = set()

    for scene in selections:

        for candidate in scene["candidates"]:

            path = (
                project_folder
                / candidate["local_path"]
            ).resolve()

            # Only delete files inside the preview folder
            if path.parent != preview_folder:
                continue

            # Prevent duplicate deletion attempts
            if path in processed_paths:
                continue

            processed_paths.add(path)

            if not path.is_file():
                continue

            try:

                file_size = path.stat().st_size

                path.unlink()

                saved_bytes += file_size
                removed_files += 1

                logger.info(
                    "Preview deleted: %s",
                    path.name,
                )

            except OSError as error:

                logger.warning(
                    "Could not delete preview %s: %s",
                    path.name,
                    type(error).__name__,
                )

    logger.info(
        "Deleted preview files: %s",
        removed_files,
    )

    logger.info(
        "Released storage: %.2f MB",
        saved_bytes / 1024**2,
    )


def select_all_media(
    storyboard,
    rankings,
    project_folder,
    logger,
    audio_timing=None,
):

    logger.info("Starting final media selection.")

    duration_by_scene = {}

    if audio_timing is not None:

        duration_by_scene = {
            scene["scene_id"]: scene["audio_duration"]
            for scene in audio_timing["scenes"]
        }

    selections = []
    used_media = set()
    rankings_by_scene = {
        item["scene_id"]: item["candidates"]
        for item in rankings
    }

    for scene in storyboard["scenes"]:

        scene_id = scene["id"]

        logger.info("=" * 50)

        logger.info(
            "Selecting media for scene %s",
            scene_id,
        )

        candidates = rankings_by_scene.get(
            scene_id,
            [],
        )

        audio_duration = duration_by_scene.get(
            scene_id,
            scene["duration"],
        )

        clip_duration = min(
            MAX_VIDEO_DURATION,
            max(1, math.ceil(audio_duration)),
        )

        logger.info(
            "Required scene duration: %.2f seconds",
            audio_duration,
        )

        logger.info(
            "Video download duration: %s seconds",
            clip_duration,
        )

        selected = select_scene_media(
            scene_id,
            candidates,
            project_folder,
            logger,
            clip_duration=clip_duration,
            used_media=used_media,
        )

        selections.append({
            "scene_id": scene_id,
            "selected": selected,
            "candidates": candidates,
        })

    output_path = (
        project_folder / "media_selection.json"
    )

    output_path.write_text(
        json.dumps(
            selections,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    logger.info(
        "Media selection saved: %s",
        output_path,
    )

    missing_scenes = [
        scene["scene_id"]
        for scene in selections
        if scene["selected"] is None
    ]

    if missing_scenes:

        logger.error(
            "Missing media for scenes: %s",
            missing_scenes,
        )

        raise RuntimeError(
            "Media selection incomplete. "
            "Preview files have been retained."
        )

    # Delete previews only after successful selection
    # of all scenes and saving the metadata.
    cleanup_previews(
        selections,
        project_folder,
        logger,
    )

    total_size = sum(
        scene["selected"]["file_size_mb"]
        for scene in selections
    )

    logger.info("=" * 50)
    logger.info("FINAL MEDIA SELECTION COMPLETED")

    logger.info(
        "Selected media: %s",
        len(selections),
    )

    logger.info(
        "Total selected media size: %.2f MB",
        total_size,
    )

    return selections


if __name__ == "__main__":

    projects = [
        folder
        for folder in (BASE_DIR / "output").iterdir()
        if folder.is_dir()
        and (folder / "storyboard.json").exists()
        and (folder / "clip_rankings.json").exists()
    ]

    if not projects:
        raise RuntimeError(
            "No completed CLIP rankings found."
        )

    project_folder = max(
        projects,
        key=lambda p: p.name,
    )

    logger = setup_logger(project_folder).getChild(
        "media_selector"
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

    rankings = json.loads(
        (project_folder / "clip_rankings.json").read_text(
            encoding="utf-8"
        )
    )

    select_all_media(
        storyboard,
        rankings,
        project_folder,
        logger,
    )