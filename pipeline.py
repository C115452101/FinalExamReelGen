import asyncio
import json
import time

from pathlib import Path
from datetime import datetime

from logger import setup_logger

from search_planner import create_search_plan
from source_collector import collect_all_sources
from research import analyze_research

from script_generator import (
    generate_script,
    save_script,
)

from pixabay_collector import collect_all_media

from media_selector import select_all_media

from tts_generator import (
    generate_all_audio,
    VOICES,
    VOICE_OPTIONS,
)


from video_renderer import render_reel


BASE_DIR = Path(__file__).resolve().parent
USE_RESEARCH = False

def save_json(data, path):

    path.write_text(
        json.dumps(
            data,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def run_pipeline(
    topic,
    language="en",
    duration=30,
    voice=None,
    use_research=None,
):

    if use_research is None:
        use_research = USE_RESEARCH

    if not topic.strip():
        raise ValueError("Topic must not be empty.")

    if language not in VOICES:
        raise ValueError("Unsupported language.")

    if duration != 30:
        raise ValueError(
            "Video duration must be 30 seconds."
        )

    voice = voice or VOICES[language]

    if voice not in VOICE_OPTIONS[language]:
        raise ValueError("Invalid speaker voice.")

    start_time = time.time()

    timestamp = datetime.now().strftime(
        "%Y-%m-%d_%H-%M-%S_%f"
    )

    project_folder = (
        BASE_DIR
        / "output"
        / f"{timestamp}_reel"
    )

    project_folder.mkdir(
        parents=True,
        exist_ok=False,
    )

    root_logger = setup_logger(project_folder)
    logger = root_logger.getChild("pipeline")

    logger.info("=" * 60)
    logger.info("FINAL EXAM REEL GENERATOR")
    logger.info("=" * 60)

    logger.info("Topic: %s", topic)
    logger.info("Language: %s", language)
    logger.info("Target duration: %s seconds", duration)
    logger.info("Voice: %s", voice)
    logger.info("Project folder: %s", project_folder)

    stage = "Initialization"
    try:

        if use_research:

            # STEP 1: Search planning

            stage = "Search planning"

            logger.info("=" * 60)
            logger.info("STEP 1/10: %s", stage)

            plan = create_search_plan(
                topic,
                root_logger.getChild("search_planner"),
            )

            save_json(
                plan,
                project_folder / "search_plan.json",
            )

            # STEP 2: Source collection

            stage = "Source collection"

            logger.info("=" * 60)
            logger.info("STEP 2/10: %s", stage)

            sources = collect_all_sources(
                plan,
                root_logger.getChild("source_collector"),
            )

            save_json(
                sources,
                project_folder / "source_texts.json",
            )

            source_metadata = [
                {
                    key: value
                    for key, value in source.items()
                    if key != "text"
                }
                for source in sources
            ]

            save_json(
                source_metadata,
                project_folder / "sources.json",
            )

            if len(sources) < 3:
                raise RuntimeError(
                    "At least 3 readable sources are required."
                )

            # STEP 3: Research analysis

            stage = "Research analysis"

            logger.info("=" * 60)
            logger.info("STEP 3/10: %s", stage)

            research = analyze_research(
                plan,
                sources,
                root_logger.getChild("research"),
            )

            save_json(
                research,
                project_folder / "research.json",
            )

        else:

            # Direct generation without external research

            stage = "Direct generation"

            logger.info("=" * 60)
            logger.info("Research disabled.")
            logger.info("Skipping steps 1-3.")
            logger.info("Using Gemini knowledge.")

            plan = {
                "original_topic": topic,
            }

            sources = []
            research = {}

            save_json(
                plan,
                project_folder / "search_plan.json",
            )

            save_json(
                sources,
                project_folder / "sources.json",
            )

            save_json(
                sources,
                project_folder / "source_texts.json",
            )

            save_json(
                research,
                project_folder / "research.json",
            )

        # STEP 4: Storyboard generation

        stage = "Storyboard generation"

        logger.info("=" * 60)
        logger.info("STEP 4/10: %s", stage)

        storyboard = generate_script(
            plan,
            research,
            language,
            duration,
            root_logger.getChild("script_generator"),
        )

        save_script(
            storyboard,
            project_folder,
            root_logger.getChild("script_generator"),
        )

        # STEP 5: Text-to-speech

        stage = "Text-to-speech"

        logger.info("=" * 60)
        logger.info("STEP 5/10: %s", stage)

        audio_timing = asyncio.run(
            generate_all_audio(
                storyboard,
                project_folder,
                root_logger.getChild("tts_generator"),
                voice=voice,
            )
        )

        # STEP 6: Whisper subtitle generation

        stage = "Whisper subtitle generation"

        logger.info("=" * 60)
        logger.info("STEP 6/10: %s", stage)

        from subtitle_generator import generate_subtitles

        generate_subtitles(
            audio_timing,
            project_folder,
            root_logger.getChild("subtitle_generator"),
        )

        # STEP 7: Pixabay media collection

        stage = "Pixabay media collection"

        logger.info("=" * 60)
        logger.info("STEP 7/10: %s", stage)

        candidates = collect_all_media(
            storyboard,
            project_folder,
            root_logger.getChild("pixabay_collector"),
        )

        # STEP 8: CLIP media analysis

        stage = "CLIP media analysis"

        logger.info("=" * 60)
        logger.info("STEP 8/10: %s", stage)

        from clip_selector import rank_all_media

        rankings = rank_all_media(
            storyboard,
            candidates,
            project_folder,
            root_logger.getChild("clip_selector"),
        )

        # STEP 9: Final media selection

        stage = "Final media selection"

        logger.info("=" * 60)
        logger.info("STEP 9/10: %s", stage)

        select_all_media(
            storyboard,
            rankings,
            project_folder,
            root_logger.getChild("media_selector"),
            audio_timing=audio_timing,
        )

        # STEP 10: Final video rendering

        stage = "Video rendering"

        logger.info("=" * 60)
        logger.info("STEP 10/10: %s", stage)

        video_path = render_reel(
            project_folder,
            root_logger.getChild("video_renderer"),
        )

        if not video_path.is_file():
            raise RuntimeError(
                "Final video file was not created."
            )

        # Final summary

        elapsed_time = time.time() - start_time

        summary = {
            "status": "success",
            "topic": topic,
            "language": language,
            "voice": voice,
            "target_duration": duration,
            "actual_duration": audio_timing["actual_duration"],
            "number_of_sources": len(sources),
            "number_of_scenes": len(storyboard["scenes"]),
            "processing_time_seconds": round(
                elapsed_time, 2
            ),
            "video_size_mb": round(
                video_path.stat().st_size / 1024**2,
                2,
            ),
            "video_file": video_path.name,
        }

        save_json(
            summary,
            project_folder / "pipeline_summary.json",
        )

        logger.info("=" * 60)
        logger.info("PIPELINE COMPLETED SUCCESSFULLY")
        logger.info("=" * 60)

        logger.info(
            "Total processing time: %.2f seconds",
            elapsed_time,
        )

        logger.info("Final video: %s", video_path)

        logger.info(
            "Pipeline log: %s",
            project_folder / "pipeline.log",
        )

        return project_folder, video_path

    except Exception as error:

        logger.error(
            "Pipeline failed during: %s",
            stage,
        )

        logger.error(
            "Error type: %s",
            type(error).__name__,
        )

        logger.error(
            "Error code: %s",
            getattr(error, "code", "Unknown"),
        )

        logger.error(
            "Error status: %s",
            getattr(error, "status", "Unknown"),
        )
        save_json(
            {
                "status": "failed",
                "failed_stage": stage,
                "error_type": type(error).__name__,
            },
            project_folder / "pipeline_summary.json",
        )

        raise


if __name__ == "__main__":

    print("=" * 60)
    print("FinalExamReelGen")
    print("=" * 60)

    topic = input(
        "Enter your topic: "
    ).strip()

    print("\nAvailable languages:")
    print("de    - German")
    print("en    - English")
    print("zh-TW - Traditional Chinese")

    language = input(
        "Select language [en]: "
    ).strip() or "en"

    if language not in VOICE_OPTIONS:
        raise ValueError("Unsupported language.")

    duration = 30

    print("Video duration: 30 seconds")

    voice = VOICES[language]

    print(f"Selected voice: {voice}")

    project_folder, video_path = run_pipeline(
        topic,
        language,
        duration,
        voice,
    )

    print("\nVIDEO GENERATED SUCCESSFULLY!")
    print(video_path)