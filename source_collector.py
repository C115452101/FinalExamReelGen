
import json
import re
import requests

from ddgs import DDGS
from trafilatura import fetch_url, extract
from urllib.parse import urlparse
from html import unescape
from pathlib import Path
from datetime import datetime

from logger import setup_logger
from search_planner import create_search_plan


BASE_DIR = Path(__file__).resolve().parent

HEADERS = {
    "User-Agent": "FinalExamReelGen/1.0 (Student research project)"
}

MAX_CHARS = 6000


def get_wikipedia_source(query, logger):

    logger.info("Searching Wikipedia: %s", query)

    url = "https://en.wikipedia.org/w/api.php"

    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 0,
        "gsrlimit": 3,
        "prop": "extracts|info",
        "exintro": 1,
        "explaintext": 1,
        "exlimit": "max",
        "inprop": "url",
        "format": "json",
        "formatversion": 2
    }

    try:

        response = requests.get(
            url,
            params=params,
            headers=HEADERS,
            timeout=30
        )

        response.raise_for_status()

        pages = response.json().get(
            "query", {}
        ).get("pages", [])

        pages.sort(
            key=lambda page: page.get("index", 999)
        )

        for page in pages:

            text = page.get("extract", "")
            source_url = page.get("fullurl", "")

            if len(text) < 300 or not source_url:
                continue

            source = {
                "source_type": "Wikipedia",
                "title": page.get("title", ""),
                "url": source_url,
                "text": text[:MAX_CHARS]
            }

            logger.info(
                "Wikipedia article found: %s",
                source["title"]
            )

            return source

    except (requests.RequestException, ValueError) as error:

        logger.warning(
            "Wikipedia request failed: %s",
            type(error).__name__
        )

    logger.warning("No readable Wikipedia article found.")

    return None


def get_crossref_source(query, logger):

    logger.info("Searching Crossref: %s", query)

    url = "https://api.crossref.org/works"

    params = {
        "query.bibliographic": query,
        "filter": "has-abstract:true",
        "rows": 10
    }

    try:

        response = requests.get(
            url,
            params=params,
            headers=HEADERS,
            timeout=30
        )

        response.raise_for_status()

        papers = response.json()["message"]["items"]

        for paper in papers:

            abstract = paper.get("abstract", "")

            # Remove XML and HTML formatting
            abstract = re.sub(r"<[^>]+>", " ", abstract)
            abstract = unescape(abstract)
            abstract = " ".join(abstract.split())

            doi = paper.get("DOI", "")

            if len(abstract) < 200 or not doi:
                continue

            source = {
                "source_type": "Crossref - Abstract",
                "title": " ".join(paper.get("title", [])),
                "url": paper.get("URL", f"https://doi.org/{doi}"),
                "doi": doi,
                "publisher": paper.get("publisher", ""),
                "text": abstract[:MAX_CHARS]
            }

            logger.info(
                "Scientific abstract found: %s",
                source["title"]
            )

            return source

    except (
        requests.RequestException,
        ValueError,
        KeyError
    ) as error:

        logger.warning(
            "Crossref request failed: %s",
            type(error).__name__
        )

    logger.warning("No suitable scientific abstract found.")

    return None


def get_web_source(
    query,
    logger,
    used_domains,
    ieee_only=False
):

    logger.info("Searching web: %s", query)

    candidates = []
    seen_urls = set()

    # Normal search first, fallback if necessary
    for backend in ["auto", "duckduckgo"]:

        try:

            with DDGS(timeout=15) as search:

                results = search.text(
                    query,
                    max_results=10,
                    backend=backend
                )

            for result in results:

                url = result.get("href", "")
                parsed = urlparse(url)

                if parsed.scheme != "https":
                    continue

                if not parsed.hostname:
                    continue

                if url in seen_urls:
                    continue

                domain = parsed.hostname.removeprefix("www.")

                if domain in used_domains:
                    continue

                is_ieee = (
                    domain == "ieee.org"
                    or domain.endswith(".ieee.org")
                )

                if ieee_only and not is_ieee:
                    continue

                if not ieee_only:

                    if is_ieee:
                        continue

                    if domain.endswith(".wikipedia.org"):
                        continue

                    if domain in {
                        "grokipedia.com",
                        "youtube.com",
                        "facebook.com",
                        "reddit.com"
                    }:
                        continue

                seen_urls.add(url)
                candidates.append(result)

            if len(candidates) >= 3:
                break

        except Exception as error:

            logger.warning(
                "Search backend %s failed: %s",
                backend,
                type(error).__name__
            )

    logger.info(
        "%d usable web candidates found.",
        len(candidates)
    )

    # Try the first suitable readable candidates
    for candidate in candidates[:8]:

        url = candidate["href"]

        domain = urlparse(
            url
        ).hostname.removeprefix("www.")

        title = candidate.get("title", "")

        logger.info("Reading website: %s", title)

        try:

            html = fetch_url(url)

            if not html:
                continue

            text = extract(html)

            if not text or len(text) < 500:
                continue

            source = {
                "source_type": (
                    "IEEE - Web Article"
                    if ieee_only
                    else "Additional Web Source"
                ),
                "title": title,
                "url": url,
                "domain": domain,
                "text": text[:MAX_CHARS]
            }

            used_domains.add(domain)

            logger.info("Web source collected: %s", title)

            return source

        except Exception as error:

            logger.warning(
                "Website skipped: %s",
                type(error).__name__
            )

    logger.warning(
        "No readable web source found for: %s",
        query
    )

    return None


def collect_background_sources(plan, logger):

    sources = []

    # 1. Wikipedia background knowledge

    wiki_query = plan["keywords"][0]

    wiki_source = get_wikipedia_source(
        wiki_query,
        logger
    )

    if wiki_source is None:

        wiki_source = get_wikipedia_source(
            plan["main_topic"],
            logger
        )

    if wiki_source is not None:

        wiki_source["id"] = 1
        sources.append(wiki_source)

    # 2. Scientific background knowledge

    academic_source = get_crossref_source(
        plan["search_queries"]["crossref"],
        logger
    )

    if academic_source is None:

        academic_source = get_crossref_source(
            plan["main_topic"],
            logger
        )

    if academic_source is not None:

        academic_source["id"] = len(sources) + 1
        sources.append(academic_source)

    logger.info(
        "Background research completed: %d/2 sources.",
        len(sources)
    )

    return sources


def collect_all_sources(plan, logger):

    # Wikipedia and Crossref
    sources = collect_background_sources(plan, logger)

    used_domains = set()

    for source in sources:

        host = urlparse(source["url"]).hostname

        if host:
            used_domains.add(
                host.removeprefix("www.")
            )

    queries = plan["search_queries"]

    # IEEE source
    if plan["ieee_relevant"]:

        logger.info("Collecting IEEE source.")

        ieee_source = get_web_source(
            queries["ieee"] + " IEEE",
            logger,
            used_domains,
            ieee_only=True
        )

        if ieee_source is None:

            logger.info(
                "Trying a shorter IEEE search query."
            )

            ieee_source = get_web_source(
                plan["main_topic"] + " IEEE",
                logger,
                used_domains,
                ieee_only=True
            )

        if ieee_source is not None:
            sources.append(ieee_source)

        else:
            logger.warning(
                "IEEE unavailable. "
                "Searching an alternative source."
            )

    else:

        logger.info(
            "IEEE is not relevant to this topic."
        )

    # Additional websites
    general_queries = queries["general"] + [
        plan["main_topic"] + " research",
        plan["main_topic"] + " history facts"
    ]

    for query in general_queries:

        if len(sources) >= 5:
            break

        source = get_web_source(
            query,
            logger,
            used_domains
        )

        if source is not None:
            sources.append(source)

    # Assign consistent source IDs
    for index, source in enumerate(sources, start=1):
        source["id"] = index

    logger.info(
        "Total sources collected: %d/5",
        len(sources)
    )

    if len(sources) < 5:
        logger.warning(
            "Research contains fewer than 5 sources."
        )

    if len(sources) < 3:
        logger.error(
            "Not enough readable sources for research."
        )

    return sources



if __name__ == "__main__":

    topic = input("Enter your topic: ").strip()

    if not topic:
        raise ValueError("No topic entered.")

    timestamp = datetime.now().strftime(
        "%Y-%m-%d_%H-%M-%S"
    )

    project_folder = (
        BASE_DIR
        / "output"
        / f"{timestamp}_research"
    )

    logger = setup_logger(
        project_folder
    ).getChild("source_collector")

    # 1. Create search plan
    plan = create_search_plan(topic, logger)

    (project_folder / "search_plan.json").write_text(
        json.dumps(
            plan,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    # 2. Collect all research sources
    sources = collect_all_sources(plan, logger)

    # Save extracted source texts for Gemini
    (project_folder / "source_texts.json").write_text(
        json.dumps(
            sources,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    # Save source references separately
    source_metadata = [
        {
            key: value
            for key, value in source.items()
            if key != "text"
        }
        for source in sources
    ]

    (project_folder / "sources.json").write_text(
        json.dumps(
            source_metadata,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    print("\nFOUND SOURCES:\n")

    for source in sources:

        print(source["id"], source["source_type"])
        print(source["title"])
        print(source["url"])
        print()

    if len(sources) < 3:
        raise RuntimeError(
            "At least 3 readable sources are required."
        )

    logger.info("Source collection completed successfully.")
