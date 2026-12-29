import hashlib
import json
import time
from pathlib import Path

import requests
from dotenv import dotenv_values

from logger import setup_logger


BASE_DIR = Path(__file__).resolve().parent

CACHE_DIR = BASE_DIR / ".pixabay_cache"
IMAGE_COUNT = 5
VIDEO_COUNT = 5
SEARCH_RESULT_COUNT = 30

TARGET_ASPECT_RATIO = 9 / 16
ASPECT_TOLERANCE = 0.02
MAX_DOWNLOAD_MB = 10

IMAGE_API = "https://pixabay.com/api/"
VIDEO_API = "https://pixabay.com/api/videos/"


def get_api_key():

    env = dotenv_values(BASE_DIR / ".env")

    key = (
        env.get("PIXABAY_API_KEY")
        or env.get("PIXABAY_KEY")
    )

    if not key:
        raise RuntimeError("Pixabay API key is missing.")

    return key
def filter_portrait_hits(hits, media_type, count, logger):

    exact_portrait = []
    other_portrait = []
    other_formats = []

    for rank, hit in enumerate(hits, start=1):

        if media_type == "image":

            width = hit.get("imageWidth", 0)
            height = hit.get("imageHeight", 0)

        else:

            versions = hit.get("videos", {})

            version = next(
                (
                    versions[name]
                    for name in ["medium", "small", "tiny"]
                    if versions.get(name, {}).get("url")
                ),
                {},
            )

            width = version.get("width", 0)
            height = version.get("height", 0)

        if width <= 0 or height <= 0:
            continue

        aspect_ratio = width / height

        relative_difference = abs(
            aspect_ratio - TARGET_ASPECT_RATIO
        ) / TARGET_ASPECT_RATIO

        candidate = {
            **hit,
            "_pixabay_rank": rank,
            "_width": width,
            "_height": height,
        }

        if relative_difference <= ASPECT_TOLERANCE:

            candidate["_format_priority"] = 1
            exact_portrait.append(candidate)

        elif height > width:

            candidate["_format_priority"] = 2
            other_portrait.append(candidate)

        else:

            candidate["_format_priority"] = 3
            other_formats.append(candidate)

    logger.info(
        "9:16 candidates: %s",
        len(exact_portrait),
    )

    logger.info(
        "Other portrait candidates: %s",
        len(other_portrait),
    )

    logger.info(
        "Other format candidates: %s",
        len(other_formats),
    )

    if exact_portrait:

        logger.info("Format priority 1: Using 9:16 media.")

        return exact_portrait[:count]

    if other_portrait:

        logger.info(
            "Format priority 2: Using other portrait media."
        )

        return other_portrait[:count]

    logger.warning(
        "Format priority 3: Using alternative formats."
    )

    return other_formats[:count]

def search_pixabay(query, media_type, count, logger):

    CACHE_DIR.mkdir(exist_ok=True)

    url = IMAGE_API if media_type == "image" else VIDEO_API

    params = {
        "q": query[:100],
        "lang": "en",
        "per_page": SEARCH_RESULT_COUNT,
        "safesearch": "true",
        "order": "popular",
    }

    if media_type == "image":
        params["image_type"] = "photo"
    cache_key = hashlib.sha256(
        json.dumps(
            [url, params],
            sort_keys=True,
        ).encode()
    ).hexdigest()

    cache_file = CACHE_DIR / f"{cache_key}.json"

    if cache_file.exists():

        age = time.time() - cache_file.stat().st_mtime

        if age < 86400:
            logger.info("Using cached results: %s", query)

            hits = json.loads(
                cache_file.read_text(encoding="utf-8")
            )["hits"]

            return filter_portrait_hits(
                hits,
                media_type,
                count,
                logger,
            )
    logger.info(
        "Searching Pixabay %s: %s",
        media_type,
        query,
    )

    try:
        response = requests.get(
            url,
            params={
                **params,
                "key": get_api_key(),
            },
            timeout=20,
        )

    except requests.RequestException as error:
        logger.warning(
            "Pixabay connection failed: %s",
            type(error).__name__,
        )
        return []

    if response.status_code != 200:
        logger.warning(
            "Pixabay HTTP error: %s",
            response.status_code,
        )
        return []

    data = response.json()

    cache_file.write_text(
        json.dumps(data, ensure_ascii=False),
        encoding="utf-8",
    )

    hits = data.get("hits", [])

    logger.info("Results found: %s", len(hits))

    return filter_portrait_hits(
        hits,
        media_type,
        count,
        logger,
    )


def download_media(
    url,
    destination,
    logger,
    max_download_mb=MAX_DOWNLOAD_MB,
):

    if not url:
        return False

    if destination.exists() and destination.stat().st_size > 0:
        logger.info("Using existing file: %s", destination.name)
        return True

    temporary_file = destination.with_suffix(".part")
    max_bytes = max_download_mb * 1024 * 1024

    try:
        with requests.get(
            url,
            stream=True,
            timeout=30,
        ) as response:

            response.raise_for_status()

            size = int(
                response.headers.get("Content-Length", 0)
            )

            if size > max_bytes:
                raise ValueError("File exceeds download limit.")

            downloaded_bytes = 0

            with temporary_file.open("wb") as file:

                for chunk in response.iter_content(65536):

                    if not chunk:
                        continue

                    downloaded_bytes += len(chunk)

                    if downloaded_bytes > max_bytes:
                        raise ValueError(
                            "File exceeds download limit."
                        )

                    file.write(chunk)

            if downloaded_bytes == 0:
                raise ValueError("Empty media file.")

        temporary_file.replace(destination)

        logger.info(
            "Downloaded: %s | %.2f MB",
            destination.name,
            destination.stat().st_size / 1024**2,
        )

        return True

    except (requests.RequestException, ValueError) as error:

        temporary_file.unlink(missing_ok=True)

        logger.warning(
            "Download failed: %s | %s",
            destination.name,
            type(error).__name__,
        )

        return False


def collect_scene_media(
    scene,
    project_folder,
    logger,
    media_type_only=None,
):

    scene_id = scene["id"]

    preview_folder = (
        project_folder
        / "media"
        / "previews"
    )

    preview_folder.mkdir(parents=True, exist_ok=True)

    logger.info("=" * 50)
    logger.info(
        "Collecting previews for scene %s",
        scene_id,
    )

    candidates = []

    preferred_type = scene["preferred_media_type"]

    fallback_type = (
        "image" if preferred_type == "video" else "video"
    )

    logger.info(
        "Preferred media type: %s",
        preferred_type,
    )

    media_types = (
        [media_type_only]
        if media_type_only
        else [preferred_type, fallback_type]
    )

    for media_type in media_types:

        count = (
            IMAGE_COUNT
            if media_type == "image"
            else VIDEO_COUNT
        )

        query = scene[f"{media_type}_query"]

        hits = search_pixabay(
            query,
            media_type,
            count,
            logger,
        )

        # Simplified fallback search
        if not hits and len(query.split()) > 1:

            query = " ".join(query.split()[:-1])

            logger.info(
                "Trying simplified query: %s",
                query,
            )

            hits = search_pixabay(
                query,
                media_type,
                count,
                logger,
            )

        for hit in hits[:count]:

            rank = hit["_pixabay_rank"]

            media_id = hit["id"]
            video_preview_url = None

            if media_type == "image":

                thumbnail_url = hit.get("webformatURL")

                full_url = (
                    hit.get("largeImageURL")
                    or thumbnail_url
                )

            else:

                versions = hit.get("videos", {})

                tiny = versions.get("tiny", {})
                small = versions.get("small", {})
                medium = versions.get("medium", {})

                thumbnail_url = (
                    tiny.get("thumbnail")
                    or small.get("thumbnail")
                    or medium.get("thumbnail")
                )

                video_preview_url = (
                    tiny.get("url")
                    or small.get("url")
                )

                full_url = (
                    medium.get("url")
                    or small.get("url")
                    or tiny.get("url")
                )

            if not thumbnail_url or not full_url:

                logger.warning(
                    "Missing media URLs: %s",
                    media_id,
                )

                continue

            # Unique filename based on Pixabay ID.
            # Prevents duplicate downloads.
            destination = (
                preview_folder
                / f"{media_type}_{media_id}.jpg"
            )

            success = download_media(
                thumbnail_url,
                destination,
                logger,
            )

            if not success:
                continue

            candidates.append({
                "scene_id": scene_id,
                "media_id": media_id,
                "media_type": media_type,
                "pixabay_rank": rank,
                "query": query,
                "tags": hit.get("tags", ""),
                "creator": hit.get("user", ""),
                "source_url": hit.get("pageURL", ""),
                "thumbnail_url": thumbnail_url,
                "video_preview_url": video_preview_url,
                "full_url": full_url,
                "duration": hit.get("duration"),
                "local_path": destination.relative_to(
                    project_folder
                ).as_posix(),
            })

            logger.info(
                "Candidate registered: %s | Pixabay rank %s",
                media_id,
                rank,
            )

    logger.info(
        "Scene %s: %s preview candidates collected.",
        scene_id,
        len(candidates),
    )

    return candidates


def collect_all_media(storyboard, project_folder, logger):

    # Fail early if the API key is missing.
    get_api_key()

    logger.info("Starting Pixabay media collection.")

    results = []

    for scene in storyboard["scenes"]:

        candidates = collect_scene_media(
            scene,
            project_folder,
            logger,
        )

        results.append({
            "scene_id": scene["id"],
            "candidates": candidates,
        })

    output_path = project_folder / "media_candidates.json"

    output_path.write_text(
        json.dumps(
            results,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    total = sum(
        len(scene["candidates"])
        for scene in results
    )

    logger.info("Total media candidates: %s", total)
    logger.info("Media metadata saved: %s", output_path)

    missing = [
        scene["scene_id"]
        for scene in results
        if not scene["candidates"]
    ]

    if missing:
        logger.warning(
            "Scenes without media candidates: %s",
            missing,
        )

    if total == 0:
        raise RuntimeError("No media could be downloaded.")

    return results


if __name__ == "__main__":

    projects = [
        folder
        for folder in (BASE_DIR / "output").iterdir()
        if folder.is_dir()
        and (folder / "storyboard.json").exists()
    ]

    if not projects:
        raise RuntimeError("No storyboard found.")

    project_folder = max(
        projects,
        key=lambda p: p.name,
    )

    logger = setup_logger(project_folder).getChild(
        "pixabay_collector"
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

    collect_all_media(
        storyboard,
        project_folder,
        logger,
    )