import json
import time
from pathlib import Path

import torch
import torch.nn.functional as F

from PIL import Image
from transformers import CLIPModel, AutoProcessor

from logger import setup_logger


BASE_DIR = Path(__file__).resolve().parent

CLIP_MODEL = "openai/clip-vit-base-patch32"


def load_clip(logger):

    device = "cuda" if torch.cuda.is_available() else "cpu"

    logger.info("Loading CLIP model: %s", CLIP_MODEL)
    logger.info("Device: %s", device)

    start_time = time.time()

    processor = AutoProcessor.from_pretrained(CLIP_MODEL)

    model = CLIPModel.from_pretrained(
        CLIP_MODEL,
        use_safetensors=True,
    ).to(device)

    model.eval()

    logger.info(
        "CLIP loaded in %.2f seconds.",
        time.time() - start_time,
    )

    return model, processor, device


def rank_scene_candidates(
    scene,
    candidates,
    project_folder,
    model,
    processor,
    device,
    logger,
):

    scene_id = scene["id"]

    logger.info("=" * 50)
    logger.info("Analyzing scene %s", scene_id)

    results = []

    for media_type in ["image", "video"]:

        media_candidates = [
            candidate
            for candidate in candidates
            if candidate["media_type"] == media_type
        ]

        if not media_candidates:
            continue

        prompt = scene["image_prompt"]

        logger.info("Media type: %s", media_type)
        logger.info("CLIP prompt: %s", prompt)

        images = []
        valid_candidates = []

        for candidate in media_candidates:

            image_path = (
                project_folder
                / candidate["local_path"]
            )

            try:

                with Image.open(image_path) as image:
                    images.append(image.convert("RGB"))

                valid_candidates.append(candidate)

            except (OSError, ValueError) as error:

                logger.warning(
                    "Could not open image: %s",
                    image_path.name,
                )

        if not images:
            continue

        inputs = processor(
            text=[prompt],
            images=images,
            return_tensors="pt",
            padding=True,
            truncation=True,
        ).to(device)

        with torch.inference_mode():

            outputs = model(**inputs)

            image_embeddings = F.normalize(
                outputs.image_embeds,
                dim=-1,
            )

            text_embeddings = F.normalize(
                outputs.text_embeds,
                dim=-1,
            )

            scores = (
                image_embeddings @ text_embeddings.T
            ).squeeze(-1)

        for candidate, score in zip(valid_candidates, scores):

            result = {
                **candidate,
                "clip_prompt": prompt,
                "clip_score": float(score.item()),
            }

            results.append(result)

    results.sort(
        key=lambda item: item["clip_score"],
        reverse=True,
    )

    for rank, candidate in enumerate(results, start=1):

        candidate["clip_rank"] = rank

        logger.info(
            "CLIP rank %s | Pixabay rank %s | "
            "Media ID %s | Score %.4f",
            rank,
            candidate["pixabay_rank"],
            candidate["media_id"],
            candidate["clip_score"],
        )

    if results:

        best = results[0]

        logger.info(
            "Best candidate: %s | Score %.4f",
            best["media_id"],
            best["clip_score"],
        )

    return results


def rank_all_media(
    storyboard,
    media_candidates,
    project_folder,
    logger,
):

    model, processor, device = load_clip(logger)

    start_time = time.time()

    candidates_by_scene = {
        item["scene_id"]: item["candidates"]
        for item in media_candidates
    }

    rankings = []

    for scene in storyboard["scenes"]:

        scene_id = scene["id"]

        candidates = candidates_by_scene.get(
            scene_id,
            [],
        )

        ranked_candidates = rank_scene_candidates(
            scene,
            candidates,
            project_folder,
            model,
            processor,
            device,
            logger,
        )

        rankings.append({
            "scene_id": scene_id,
            "candidates": ranked_candidates,
        })

    output_path = project_folder / "clip_rankings.json"

    output_path.write_text(
        json.dumps(
            rankings,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    logger.info(
        "CLIP analysis completed in %.2f seconds.",
        time.time() - start_time,
    )

    logger.info(
        "CLIP rankings saved: %s",
        output_path,
    )

    return rankings


if __name__ == "__main__":

    projects = [
        folder
        for folder in (BASE_DIR / "output").iterdir()
        if folder.is_dir()
        and (folder / "storyboard.json").exists()
        and (folder / "media_candidates.json").exists()
    ]

    if not projects:
        raise RuntimeError(
            "No collected media found."
        )

    project_folder = max(
        projects,
        key=lambda p: p.name,
    )

    logger = setup_logger(project_folder).getChild(
        "clip_selector"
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

    media_candidates = json.loads(
        (project_folder / "media_candidates.json").read_text(
            encoding="utf-8"
        )
    )

    rank_all_media(
        storyboard,
        media_candidates,
        project_folder,
        logger,
    )
    