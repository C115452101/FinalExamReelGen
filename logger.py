import logging
import sys
from pathlib import Path


def setup_logger(project_folder):

    project_folder = Path(project_folder)
    project_folder.mkdir(parents=True, exist_ok=True)

    log_file = project_folder / "pipeline.log"

    logger = logging.getLogger("FinalExamReelGen")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    # Remove old handlers, but preserve the Gradio live terminal
    for handler in logger.handlers[:]:

        if getattr(handler, "reel_ui_handler", False):
            continue

        handler.close()
        logger.removeHandler(handler)

    # Logging format
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Terminal output
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    # Log file output
    file_handler = logging.FileHandler(
        log_file,
        mode="a",
        encoding="utf-8"
    )

    file_handler.setFormatter(formatter)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

    return logger


# Test logging system
if __name__ == "__main__":

    logger = setup_logger("output/logger_test")

    logger.info("FinalExamReelGen started.")
    logger.info("Gemini API connection successful.")
    logger.warning("Example warning.")
    logger.info("Logging test completed.")