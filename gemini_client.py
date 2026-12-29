"""Gemeinsame Gemini-Anfragen für german_tech.

- Wiederholt ausschließlich vorübergehende API-/Verbindungsfehler.
- Ein Ersatzmodell ist optional über GEMINI_FALLBACK_MODEL in .env wählbar.
- Die Funktion verändert weder Prompts noch Antworten.
"""

from __future__ import annotations

import os
import random
import time
import re
from dotenv import load_dotenv
from google import genai
from google.genai import errors

load_dotenv()

TRANSIENT_CODES = {429, 500, 502, 503, 504}


def create_client():
    """Erstellt den API-Client mit dem bestehenden GEMINI_API_KEY."""
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY fehlt in .env oder Umgebung.")
    return genai.Client(api_key=key)


def _is_temporary(error: Exception) -> bool:
    """Keine Authentifizierungs-, Modellnamen- oder JSON-Fehler wiederholen."""
    code = getattr(error, "code", None)
    if code is None:
        code = getattr(error, "status_code", None)
    try:
        if int(code) in TRANSIENT_CODES:
            return True
    except (TypeError, ValueError):
        pass
    # Transportfehler werden nur erkannt, wenn httpx installiert ist.
    try:
        import httpx
        return isinstance(error, (httpx.TimeoutException, httpx.RemoteProtocolError,
                                  httpx.ConnectError, httpx.ReadError))
    except ImportError:
        return False


def generate_content_with_retry(
    *, model: str, contents, config=None, client=None,
    max_attempts: int = 3, fallback_model: str | None = None,
):
    """Gleiche Rückgabe wie client.models.generate_content(...).

    Ein Ersatzmodell wird erst nach ausgeschöpften Versuchen auf dem
    Hauptmodell ausprobiert. Ohne GEMINI_FALLBACK_MODEL kein automatischer
    Modellwechsel. Nicht-temporäre Fehler werden sofort weitergegeben.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts muss mindestens 1 sein.")
    if client is None:
        client = create_client()

    secondary = (fallback_model if fallback_model is not None
                 else os.getenv("GEMINI_FALLBACK_MODEL", "")).strip()
    models = [model]
    if secondary and secondary != model:
        models.append(secondary)

    for index, current_model in enumerate(models):
        for attempt in range(1, max_attempts + 1):
            try:
                args = {"model": current_model, "contents": contents}
                if config is not None:
                    args["config"] = config
                return client.models.generate_content(**args)
            except Exception as error:
                if not _is_temporary(error):
                    raise
                if attempt == max_attempts:
                    if index + 1 < len(models):
                        print(f"Gemini-Modell {current_model} nicht erreichbar; "
                              f"versuche Ersatzmodell {models[index + 1]} ...", flush=True)
                        break
                    raise

                # Normale Wartezeit bei vorübergehenden Fehlern
                delay = min(2 ** attempt, 12) + random.uniform(0, 0.5)

                # Bei Fehler 429 Googles empfohlene Wartezeit beachten
                if getattr(error, "code", None) == 429:
                    message = str(error)

                    match = re.search(
                        r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s",
                        message,
                        re.IGNORECASE,
                    )

                    if not match:
                        match = re.search(
                            r"retry in\s+(\d+(?:\.\d+)?)s",
                            message,
                            re.IGNORECASE,
                        )

                    if match:
                        delay = max(delay, float(match.group(1)) + 1)
                    else:
                        delay = max(delay, 60)

                print(f"Gemini vorübergehend nicht verfügbar "
                      f"({getattr(error, 'code', type(error).__name__)}). "
                      f"Modell {current_model}: Versuch {attempt + 1}/{max_attempts} "
                      f"in ca. {delay:.1f} s ...", flush=True)
                time.sleep(delay)

    raise RuntimeError("Keine Gemini-Antwort erhalten.")
