
import json
from pathlib import Path
from datetime import datetime

from dotenv import dotenv_values
from google import genai

from gemini_client import generate_content_with_retry
from logger import setup_logger


BASE_DIR = Path(__file__).resolve().parent
MODEL = "gemini-3.5-flash-lite"


def create_search_plan(topic, logger):

    topic = topic.strip()

    if not topic:
        raise ValueError("No research topic entered.")

    logger.info("Analyzing topic: %s", topic)

    config = dotenv_values(BASE_DIR / ".env")
    api_key = config.get("GEMINI_API_KEY")

    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing.")

    client = genai.Client(api_key=api_key)

    prompt = """
You are a search query planner for an educational
short-video generator.

Your task is NOT to answer the user's question.
Your task is to understand the research topic
and create simple, effective search queries.

PROCESS:

1. Detect the input language.
2. Translate the topic into English if necessary.
3. Identify the general academic or technical category.
4. Identify the main research subject.
5. Extract 3 to 6 relevant English keywords or key phrases.
6. Create simple search queries for the initial research.

RULES:

- Support any topic and input language.
- All search queries must be in English.
- Remove unnecessary words.
- Preserve important technical terms and names.
- Use short, natural search phrases.
- Write queries like a human using a search engine.
- Do not use advanced search operators like site:.
- Do not invent facts, sources or URLs.
- Decide whether IEEE is relevant to the topic.
- Return valid JSON only.

OUTPUT FORMAT:

{
    "english_topic": "",
    "input_language": "",
    "category": "",
    "subcategory": "",
    "main_topic": "",
    "keywords": [],
    "ieee_relevant": true,
    "search_queries": {
        "wikipedia": "",
        "ieee": "",
        "crossref": "",
        "general": ["", ""]
    }
}
"""

    prompt += "\nUSER TOPIC:\n" + json.dumps(
        topic,
        ensure_ascii=False
    )

    response = generate_content_with_retry(
        model=MODEL,
        contents=prompt,
        config={
            "response_mime_type": "application/json"
        },
        client=client
    )

    raw_response = (response.text or "").strip()

    try:
        plan = json.loads(raw_response)

    except json.JSONDecodeError:
        logger.error("Gemini returned invalid JSON.")
        raise ValueError("Invalid search plan.")

    required_fields = [
        "english_topic",
        "input_language",
        "category",
        "subcategory",
        "main_topic",
        "keywords",
        "ieee_relevant",
        "search_queries"
    ]

    if not isinstance(plan, dict):
        raise ValueError("Search plan must be a JSON object.")

    for field in required_fields:

        if field not in plan:
            raise ValueError(
                f"Missing field: {field}"
            )

    for field in required_fields[:5]:
        if not isinstance(plan[field], str) or not plan[field].strip():
            raise ValueError(f"Invalid field: {field}")

    if not isinstance(plan["keywords"], list) or not all(
        isinstance(word, str) and word.strip()
        for word in plan["keywords"]
    ):
        raise ValueError("Invalid keywords.")

    if not 3 <= len(plan["keywords"]) <= 6:
        raise ValueError("Expected 3 to 6 keywords.")

    if not isinstance(plan["ieee_relevant"], bool):
        raise ValueError("Invalid IEEE relevance flag.")

    queries = plan["search_queries"]

    if not isinstance(queries, dict):
        raise ValueError("Invalid search queries.")

    for name in ["wikipedia", "ieee", "crossref"]:
        if not isinstance(queries.get(name), str):
            raise ValueError(f"Invalid query: {name}")

    if not queries["wikipedia"].strip() or not queries["crossref"].strip():
        raise ValueError("Missing required search query.")

    if plan["ieee_relevant"] and not queries["ieee"].strip():
        raise ValueError("Missing relevant IEEE query.")

    general = queries.get("general")

    if not isinstance(general, list) or len(general) != 2:
        raise ValueError("Expected two general queries.")

    if not all(isinstance(q, str) and q.strip() for q in general):
        raise ValueError("Invalid general queries.")

    plan["original_topic"] = topic

    logger.info(
        "Detected language: %s",
        plan["input_language"]
    )

    logger.info(
        "English topic: %s",
        plan["english_topic"]
    )

    logger.info(
        "Category: %s",
        plan["category"]
    )

    logger.info(
        "Main topic: %s",
        plan["main_topic"]
    )

    logger.info(
        "Keywords: %s",
        ", ".join(plan["keywords"])
    )

    for source, query in plan["search_queries"].items():

        logger.info(
            "Search query - %s: %s",
            source,
            query
        )

    logger.info("Search plan created successfully.")

    return plan


# Independent test
if __name__ == "__main__":

    topic = input("Enter your topic: ").strip()

    timestamp = datetime.now().strftime(
        "%Y-%m-%d_%H-%M-%S"
    )

    project_folder = (
        BASE_DIR
        / "output"
        / f"{timestamp}_search_plan"
    )

    logger = setup_logger(
        project_folder
    ).getChild("search_planner")

    plan = create_search_plan(topic, logger)

    output_path = project_folder / "search_plan.json"

    output_path.write_text(
        json.dumps(
            plan,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    logger.info("Search plan saved.")

    print("\nFINAL SEARCH PLAN:\n")

    print(
        json.dumps(
            plan,
            ensure_ascii=False,
            indent=2
        )
    )
