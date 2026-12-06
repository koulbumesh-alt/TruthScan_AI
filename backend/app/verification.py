from __future__ import annotations

import asyncio
import base64
import html
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from .factchecks import FACT_CHECKER_NAMES, rating_kind, search_fact_checks
from .provenance import (
    FEED_DEBUNKED,
    publisher_key as _publisher_key,
    recognized_publisher as _recognized_publisher,
)
from .service import NewsService
from .social import SocialContentUnavailableError, resolve_social_url

PROJECT_DIR = Path(__file__).resolve().parents[2]
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 30_000_000
MIN_NAMED_FACT_CHECKERS_FOR_FALSE_VERDICT = 5
SUSPICIOUS_PHRASES = (
    "share immediately",
    "forward this",
    "they don't want you to know",
    "media won't show",
    "100% true",
    "shocking truth",
    "urgent warning",
    "before it is deleted",
    "you won't believe",
)
UI_LINES = {
    "like", "comment", "share", "follow", "following", "subscribe",
    "home", "reels", "notifications", "send message", "sponsored",
}
PADDLE_OCR_MIN_CONFIDENCE = 0.82
PADDLE_OCR_MIN_ALNUM = 16
_PADDLE_READERS: dict[str, Any] = {}
_PADDLE_OCR_LOCK = threading.RLock()
IMAGE_OCR_PROMPT = """Transcribe all readable text visible in this image.
Preserve the original language, spelling, names, numbers, punctuation, and useful line breaks. Do not translate, summarize, fact-check, or add text that is not visible. Include headlines, captions, labels, watermarks, and important on-screen text, but omit generic phone controls when they are not part of the content.
Return JSON with exactly these fields:
- transcription: the complete visible text in natural reading order
- languages: a list of detected languages or scripts
- notes: short notes only for genuinely unreadable, cropped, rotated, or ambiguous text
"""


class VerificationInputError(ValueError):
    pass


class OCRUnavailableError(RuntimeError):
    pass


def tesseract_command() -> list[str]:
    """Locate system Tesseract or TRUTHSCAN's rootless local runtime."""
    configured = os.getenv("TESSERACT_CMD", "").strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            path = PROJECT_DIR / path
        if path.is_file():
            return [str(path)]
    system_binary = shutil.which("tesseract")
    if system_binary:
        return [system_binary]
    wrapper = PROJECT_DIR / "scripts" / "tesseract-local.sh"
    local_binary = PROJECT_DIR / ".runtime" / "tesseract" / "usr" / "bin" / "tesseract"
    if wrapper.is_file() and local_binary.is_file():
        return ["bash", str(wrapper)]
    return []


def tesseract_languages() -> list[str]:
    command = tesseract_command()
    if not command:
        return []
    try:
        probe = subprocess.run(
            [*command, "--list-langs"], capture_output=True, text=True, timeout=8
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if probe.returncode != 0:
        return []
    return sorted(
        line.strip()
        for line in probe.stdout.splitlines()
        if line.strip() and not line.startswith("List of available languages")
    )


def paddle_ocr_available() -> bool:
    """Return whether the local PaddleOCR runtime was installed."""
    return bool(
        importlib.util.find_spec("paddleocr")
        and importlib.util.find_spec("paddle")
    )


def distinct_reviews_by_publisher(
    reviews: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return one review per named organization, preserving first-seen order."""
    by_publisher: dict[str, dict[str, Any]] = {}
    for review in reviews:
        key = _publisher_key(review.get("publisher"))
        if key and key not in by_publisher:
            by_publisher[key] = review
    return list(by_publisher.values())


def _public_host(hostname: str) -> bool:
    try:
        addresses = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    for item in addresses:
        address = ipaddress.ip_address(item[4][0])
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_reserved
            or address.is_multicast
            or address.is_unspecified
        ):
            return False
    return bool(addresses)


def _safe_http_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and _public_host(parsed.hostname)
    except (ValueError, UnicodeError):
        return False


async def title_from_url(url: str, timeout: int = 10) -> str | None:
    """Read only public HTML metadata with redirect-by-redirect SSRF checks."""
    current = url
    headers = {"User-Agent": "TRUTHSCAN/1.0 (verification metadata fetch)"}
    async with httpx.AsyncClient(timeout=timeout, headers=headers, follow_redirects=False) as client:
        for _ in range(4):
            if not _safe_http_url(current):
                raise VerificationInputError("Only public http/https news links are accepted.")
            async with client.stream("GET", current) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        return None
                    current = urljoin(current, location)
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                if "html" not in content_type:
                    return None
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > 600_000:
                        break
                    chunks.append(chunk)
                markup = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
                patterns = (
                    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
                    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']',
                    r"<title[^>]*>(.*?)</title>",
                )
                for pattern in patterns:
                    match = re.search(pattern, markup, flags=re.I | re.S)
                    if match:
                        title = re.sub(r"\s+", " ", html.unescape(match.group(1))).strip()
                        if len(title) >= 5:
                            return title[:400]
                return None
    return None


def _clean_text(value: str) -> str:
    value = value.replace("\x00", " ")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()[:8_000]


def select_claim(text: str) -> str:
    """Select a searchable headline/claim from pasted text or OCR output."""
    cleaned = _clean_text(text)
    if not cleaned:
        raise VerificationInputError("No readable news text was supplied.")
    if re.fullmatch(r"https?://\S+", cleaned, flags=re.I):
        return cleaned

    lines = [re.sub(r"\s+", " ", line).strip(" -|•") for line in cleaned.splitlines()]
    candidates: list[tuple[float, str]] = []
    for line in lines:
        lower = line.casefold()
        words = re.findall(r"[^\W_]+", line, flags=re.UNICODE)
        letters = sum(char.isalpha() for char in line)
        if len(line) < 12 or len(words) < 3 or lower in UI_LINES:
            continue
        if letters / max(1, len(line)) < 0.45:
            continue
        length_score = min(len(line), 160) / 4
        word_score = min(len(words), 22) * 2
        punctuation_penalty = max(0, len(line) - 220) / 5
        candidates.append((length_score + word_score - punctuation_penalty, line))
    if candidates:
        candidates.sort(reverse=True)
        return candidates[0][1][:300]

    sentence = re.split(r"(?<=[.!?])\s+", cleaned)[0]
    return sentence[:300]


def claim_candidates(text: str, limit: int = 5) -> list[str]:
    """Return the central claim plus distinct checkable lines for follow-up."""
    cleaned = _clean_text(text)
    if not cleaned:
        return []
    candidates: list[str] = []
    try:
        candidates.append(select_claim(cleaned))
    except VerificationInputError:
        return []

    fragments: list[str] = []
    for line in cleaned.splitlines():
        fragments.extend(re.split(r"(?<=[.!?।])\s+", line))
    for fragment in fragments:
        value = re.sub(r"\s+", " ", fragment).strip(" -|•")
        words = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
        letters = sum(char.isalpha() for char in value)
        if (
            len(value) < 12
            or len(value) > 600
            or len(words) < 3
            or value.casefold() in UI_LINES
            or letters / max(1, len(value)) < 0.45
        ):
            continue
        normalized = re.sub(r"\W+", " ", value.casefold()).strip()
        if any(
            re.sub(r"\W+", " ", existing.casefold()).strip() == normalized
            for existing in candidates
        ):
            continue
        candidates.append(value[:600])
        if len(candidates) >= limit:
            break
    return candidates[:limit]


def _prepared_ocr_image(content: bytes) -> Image.Image:
    if not content:
        raise VerificationInputError("The uploaded image is empty.")
    if len(content) > MAX_IMAGE_BYTES:
        raise VerificationInputError("Image is larger than the 10 MB limit.")
    try:
        with Image.open(BytesIO(content)) as source:
            source.load()
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise VerificationInputError("Image dimensions are too large.")
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise VerificationInputError("Unsupported or invalid image file.") from exc

    if max(image.size) > 4_000:
        ratio = 4_000 / max(image.size)
        image = image.resize(
            (max(1, int(image.width * ratio)), max(1, int(image.height * ratio)))
        )
    elif image.width < 1_400:
        ratio = min(2.0, 1_400 / max(1, image.width))
        image = image.resize(
            (int(image.width * ratio), int(image.height * ratio))
        )
    return image


def _tesseract_ocr_candidate(image: Image.Image, folder: Path) -> dict[str, Any] | None:
    command = tesseract_command()
    installed_languages = set(tesseract_languages())
    if not command or "eng" not in installed_languages:
        return None
    selected_languages = [
        code for code in ("eng", "hin", "pan") if code in installed_languages
    ]
    ocr_languages = "+".join(selected_languages)
    path = folder / "tesseract-input.png"
    image.save(path)

    def run_ocr(input_path: Path, page_mode: str) -> tuple[int, str]:
        try:
            process = subprocess.run(
                [
                    *command,
                    str(input_path),
                    "stdout",
                    "-l",
                    ocr_languages,
                    "--psm",
                    page_mode,
                ],
                capture_output=True,
                text=True,
                timeout=25,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return 124, ""
        return process.returncode, _clean_text(process.stdout)

    primary_code, primary_text = run_ocr(path, "6")
    candidates = [(primary_code, primary_text, "standard layout")]
    if primary_code != 0 or len(primary_text) < 160:
        enhanced_path = folder / "tesseract-enhanced.png"
        ImageOps.autocontrast(ImageOps.grayscale(image)).save(enhanced_path)
        sparse_code, sparse_text = run_ocr(enhanced_path, "11")
        candidates.append((sparse_code, sparse_text, "adaptive sparse-text layout"))
    successful = [item for item in candidates if item[0] == 0 and len(item[1]) >= 8]
    if not successful:
        return None
    _, text, layout = max(
        successful,
        key=lambda item: (
            sum(char.isalnum() for char in item[1]),
            len(item[1].splitlines()),
        ),
    )
    labels = {"eng": "English", "hin": "Hindi", "pan": "Punjabi"}
    language_label = " + ".join(labels[code] for code in selected_languages)
    return {
        "text": text,
        "method": f"Local Tesseract OCR ({language_label}; {layout})",
        "confidence": None,
        "weak": True,
        "engine": "tesseract",
    }


def _paddle_reader(language: str) -> Any:
    if not paddle_ocr_available():
        raise OCRUnavailableError("PaddleOCR is not installed.")
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    from paddleocr import PaddleOCR

    with _PADDLE_OCR_LOCK:
        reader = _PADDLE_READERS.get(language)
        if reader is not None:
            return reader
        options: dict[str, Any] = {
            "lang": language,
            "ocr_version": "PP-OCRv5",
            "text_detection_model_name": "PP-OCRv5_mobile_det",
            "text_recognition_model_name": (
                "devanagari_PP-OCRv5_mobile_rec"
                if language == "hi"
                else "en_PP-OCRv5_mobile_rec"
            ),
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
            # Mobile models stay comfortably inside small-server memory limits.
            # oneDNN is disabled because some Paddle 3.x CPU builds reject PIR
            # attributes in that execution path.
            "enable_mkldnn": False,
            "device": "cpu",
        }
        reader = PaddleOCR(**options)
        _PADDLE_READERS[language] = reader
        return reader


def _contains_devanagari(value: str) -> bool:
    letters = [char for char in value if char.isalpha()]
    if not letters:
        return False
    devanagari = sum("\u0900" <= char <= "\u097f" for char in letters)
    return devanagari / len(letters) >= 0.12


def _paddle_ocr_candidate(image_path: Path, language: str) -> dict[str, Any] | None:
    reader = _paddle_reader(language)
    with _PADDLE_OCR_LOCK:
        pages = reader.predict(str(image_path), text_rec_score_thresh=0.35)
    lines: list[str] = []
    scores: list[float] = []
    for page in pages or []:
        texts = list(page.get("rec_texts") or [])
        page_scores = list(page.get("rec_scores") or [])
        for index, raw_text in enumerate(texts):
            text = re.sub(r"\s+", " ", str(raw_text or "")).strip()
            score = float(page_scores[index]) if index < len(page_scores) else 0.0
            if text and score >= 0.35:
                lines.append(text)
                scores.append(score)
    text = _clean_text("\n".join(lines))
    if len(text) < 8:
        return None
    confidence = sum(scores) / max(1, len(scores))
    alnum = sum(char.isalnum() for char in text)
    weak = confidence < PADDLE_OCR_MIN_CONFIDENCE or alnum < PADDLE_OCR_MIN_ALNUM
    model_label = (
        "PP-OCRv5 Devanagari mobile"
        if language == "hi"
        else "PP-OCRv5 multilingual mobile"
    )
    return {
        "text": text,
        "method": (
            f"Local PaddleOCR {model_label} "
            f"({round(confidence * 100)}% mean line confidence)"
        ),
        "confidence": confidence,
        "weak": weak,
        "engine": "paddle",
    }


def _local_multilingual_ocr(image: Image.Image) -> dict[str, Any] | None:
    with tempfile.TemporaryDirectory(prefix="truthscan-ocr-") as folder_name:
        folder = Path(folder_name)
        tesseract = _tesseract_ocr_candidate(image, folder)
        language = "hi" if tesseract and _contains_devanagari(tesseract["text"]) else "en"
        paddle_path = folder / "paddle-input.png"
        image.save(paddle_path)
        paddle: dict[str, Any] | None = None
        if paddle_ocr_available():
            try:
                paddle = _paddle_ocr_candidate(paddle_path, language)
            except Exception:
                paddle = None
        if paddle:
            return paddle
        return tesseract


def _gemini_image_bytes(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, format="JPEG", quality=90, optimize=True)
    return output.getvalue()


async def _gemini_image_ocr(
    image: Image.Image,
    api_key: str,
    model: str,
) -> tuple[str, str]:
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent"
    )
    encoded = base64.b64encode(await asyncio.to_thread(_gemini_image_bytes, image)).decode(
        "ascii"
    )
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"inline_data": {"mime_type": "image/jpeg", "data": encoded}},
                {"text": IMAGE_OCR_PROMPT},
            ],
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0,
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(75, connect=20), follow_redirects=True
    ) as client:
        response = await client.post(
            endpoint,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json=payload,
        )
        response.raise_for_status()
    candidates = response.json().get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    raw = next((str(part.get("text")) for part in parts if part.get("text")), "")
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
    parsed = json.loads(raw)
    text = _clean_text(str(parsed.get("transcription") or ""))
    if len(text) < 8:
        raise VerificationInputError(
            "Gemini Vision did not detect enough readable text in the image."
        )
    languages = [
        re.sub(r"\s+", " ", str(item)).strip()
        for item in parsed.get("languages") or []
        if str(item).strip()
    ][:8]
    language_label = ", ".join(languages) if languages else "automatic language detection"
    return text, f"Google Gemini Vision multilingual OCR ({model}; {language_label})"


async def image_ocr(
    content: bytes,
    filename: str | None = None,
    gemini_api_key: str = "",
    gemini_model: str = "gemini-3.8-flash",
) -> tuple[str, str]:
    """Read image text with PaddleOCR first and Gemini Vision on weak output."""
    del filename  # Image validation uses actual bytes rather than a claimed extension.
    image = _prepared_ocr_image(content)
    local = await asyncio.to_thread(_local_multilingual_ocr, image)
    needs_cloud = not local or bool(local.get("weak"))
    cloud_error = ""
    if needs_cloud and gemini_api_key:
        try:
            text, method = await _gemini_image_ocr(image, gemini_api_key, gemini_model)
            local_note = (
                f"; local fallback was {local['method']}"
                if local
                else "; local OCR did not return readable text"
            )
            return text, f"{method}{local_note}"
        except (httpx.HTTPError, ValueError, KeyError, IndexError, VerificationInputError) as exc:
            cloud_error = str(exc)

    if local and len(local.get("text") or "") >= 8:
        method = str(local["method"])
        if needs_cloud and gemini_api_key and cloud_error:
            method += "; Gemini Vision fallback was unavailable"
        return str(local["text"]), method

    if not paddle_ocr_available() and not tesseract_command() and not gemini_api_key:
        raise OCRUnavailableError(
            "Server OCR is unavailable. Install PaddleOCR or configure GEMINI_API_KEY."
        )
    raise VerificationInputError(
        "No readable news text was detected. Try a clearer crop or type the headline manually."
    )


class VerificationService:
    def __init__(self, news_service: NewsService):
        self.news_service = news_service

    async def verify(
        self,
        text: str,
        input_type: str,
        extracted_text: str | None = None,
        extraction_method: str | None = None,
        seed_article: dict[str, Any] | None = None,
        candidate_claims: list[str] | None = None,
        media_context: dict[str, Any] | None = None,
        progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        def report(stage: str) -> None:
            if progress:
                progress(stage)

        raw = _clean_text(text)
        social_context: dict[str, Any] | None = None
        query_override: str | None = None
        report_claims = [
            _clean_text(str(item))[:600]
            for item in (candidate_claims or [])
            if _clean_text(str(item))
        ][:5]
        if report_claims:
            query_override = report_claims[0]
        if re.fullmatch(r"https?://\S+", raw, flags=re.I):
            report("Retrieving the public page or post and inspecting available content")
            social_context = await resolve_social_url(
                raw,
                youtube_api_key=self.news_service.settings.youtube_api_key,
                gemini_api_key=self.news_service.settings.gemini_api_key,
                gemini_model=self.news_service.settings.gemini_model,
                x_bearer_token=self.news_service.settings.x_bearer_token,
                meta_access_token=self.news_service.settings.meta_access_token,
                meta_graph_version=self.news_service.settings.meta_graph_version,
                meta_instagram_account_id=self.news_service.settings.meta_instagram_account_id,
                timeout=self.news_service.settings.request_timeout_seconds,
            )
            if social_context:
                input_type = "social"
                extracted_claims = social_context.get("extracted_claims") or []
                report_claims = [
                    _clean_text(str(item))[:600]
                    for item in extracted_claims
                    if _clean_text(str(item))
                ][:5]
                query_override = report_claims[0] if report_claims else social_context["title"]
                raw = "\n".join(
                    value for value in (
                        *report_claims,
                        social_context.get("content_summary"),
                        social_context.get("title"),
                        social_context.get("description"),
                    ) if value
                )
                extraction_method = social_context.get("resolver")
                if (
                    social_context.get("audiovisual_content_analyzed")
                    or social_context.get("visual_content_analyzed")
                ):
                    extraction_method = (
                        f"{extraction_method}; {social_context.get('content_analysis_provider')}"
                    )
                extracted_text = raw
            else:
                title = await title_from_url(raw, self.news_service.settings.request_timeout_seconds)
                if title:
                    raw = title
        report("Extracting the central claim from the available wording")
        if input_type in {"image", "video", "social"} and not report_claims:
            report_claims = claim_candidates(extracted_text or raw)
        query = select_claim(query_override or raw)
        ordered_claims = [query, *report_claims]
        report_claims = []
        seen_claims: set[str] = set()
        for item in ordered_claims:
            clean_item = _clean_text(str(item))[:600]
            key = re.sub(r"\W+", " ", clean_item.casefold()).strip()
            if not clean_item or not key or key in seen_claims:
                continue
            seen_claims.add(key)
            report_claims.append(clean_item)
            if len(report_claims) >= 5:
                break
        report("Searching current publisher reports and recent attributed fact checks")
        (news_result, fact_result) = await asyncio.gather(
            self.news_service.list_articles(
                query=query,
                category=None,
                sort="relevant",
                limit=30,
                offset=0,
            ),
            search_fact_checks(
                query=query,
                api_key=self.news_service.settings.google_fact_check_api_key,
                timeout=self.news_service.settings.request_timeout_seconds,
            ),
        )
        report("Comparing claim alignment, dates, publishers, and source attribution")
        rows, _ = news_result
        if seed_article:
            original = dict(seed_article)
            original["relevance_score"] = 100.0
            original["match_type"] = "best"
            rows = [original, *[row for row in rows if row.get("id") != original.get("id")]]
        discovered_checks, _fact_warnings = fact_result
        seed_is_fact_check = bool(
            seed_article
            and str(seed_article.get("category") or "").casefold() == "fact check"
        )
        if seed_is_fact_check:
            seed_url = str(seed_article.get("url") or "")
            if seed_url and all(str(review.get("url") or "") != seed_url for review in discovered_checks):
                # The selected rumour item is itself an attributed review even
                # when its feed does not expose a machine-readable rating. Do
                # not turn that missing rating into a negative finding.
                discovered_checks = [{
                    "publisher": str(seed_article.get("source") or "Named fact-checker"),
                    "site": None,
                    "rating": "Review available — finding not explicit in feed",
                    "title": str(seed_article.get("headline") or "Fact-check review"),
                    "url": seed_url,
                    "review_date": seed_article.get("published_at"),
                    "claim_text": str(seed_article.get("headline") or "Reviewed claim"),
                    "claimant": None,
                    "language_code": None,
                    "structured": False,
                }, *discovered_checks]
        fact_checks: list[dict[str, Any]] = []
        for review in discovered_checks:
            match_score = self.news_service._score_article(
                query,
                {
                    "headline": review.get("claim_text") or review.get("title") or "",
                    "description": "",
                    "source": review.get("publisher") or "",
                    "is_trending": False,
                },
            )
            review["_match_score"] = match_score
            if review.get("structured") or match_score >= 18:
                fact_checks.append(review)
        # Search and verification views display the closest matching reviews
        # first. Structured ClaimReview records win ties, but no item is treated
        # as a debunk unless its attributed rating is explicitly negative.
        fact_checks.sort(
            key=lambda review: (
                float(review.get("_match_score") or 0),
                bool(review.get("structured")),
            ),
            reverse=True,
        )
        fact_urls = {review["url"].split("#", 1)[0].rstrip("/") for review in fact_checks}
        reported_by = [
            row for row in rows
            if float(row.get("relevance_score") or 0) >= 18
            and str(row.get("url") or "").split("#", 1)[0].rstrip("/") not in fact_urls
            and not any(name in str(row.get("source") or "").casefold() for name in FACT_CHECKER_NAMES)
            and "fact check" not in str(row.get("headline") or "").casefold()
        ]
        # One row per publisher makes the provenance section easier to audit.
        # Mark allowlisted publishers explicitly so a one-source supported
        # outcome is based on a visible, reviewable policy rather than a guess.
        unique_publishers: dict[str, dict[str, Any]] = {}
        for row in reported_by:
            row["recognized_publisher"] = _recognized_publisher(row.get("source"))
            key = str(row.get("source") or "Unknown publisher").strip().casefold()
            if key not in unique_publishers:
                unique_publishers[key] = row
        reported_by = list(unique_publishers.values())
        sources = {key for key in unique_publishers if key and key != "unknown publisher"}
        strong = [row for row in reported_by if float(row.get("relevance_score") or 0) >= 48]
        recognized_strong = [row for row in strong if row.get("recognized_publisher")]
        source_count = len(sources)

        lower = raw.casefold()
        phrase_hits = [phrase for phrase in SUSPICIOUS_PHRASES if phrase in lower]
        letters = [char for char in raw if char.isalpha()]
        caps_ratio = sum(char.isupper() for char in letters) / max(1, len(letters))
        excessive_punctuation = bool(re.search(r"[!?]{3,}", raw))
        language_flags = len(phrase_hits) + int(caps_ratio > 0.7 and len(letters) > 20) + int(excessive_punctuation)

        negative_reviews = [
            review for review in fact_checks
            if rating_kind(review["rating"]) == "negative"
            and (review.get("structured") or float(review.get("_match_score") or 0) >= 32)
        ]
        positive_reviews = [
            review for review in fact_checks
            if rating_kind(review["rating"]) == "positive"
            and (review.get("structured") or float(review.get("_match_score") or 0) >= 32)
        ]
        # Count organizations, not articles: five links from the same publisher
        # are still one named fact-check source under this policy.
        distinct_negative_reviews = distinct_reviews_by_publisher(negative_reviews)
        named_negative_fact_checkers = [
            str(review.get("publisher") or "").strip()
            for review in distinct_negative_reviews
            if str(review.get("publisher") or "").strip()
        ]
        negative_source_count = len(named_negative_fact_checkers)
        negative_threshold_met = (
            negative_source_count >= MIN_NAMED_FACT_CHECKERS_FOR_FALSE_VERDICT
        )
        # A current event with named publisher coverage and no matching
        # fact-check review is a news-reporting result, not a rumour/debunk
        # assessment. This keeps the five-negative-review policy out of
        # ordinary news reports while retaining it for actual claim reviews.
        evidence_mode = (
            "news_reporting"
            if source_count > 0 and not fact_checks and not seed_is_fact_check
            else "claim_review"
        )

        if negative_reviews and positive_reviews:
            verdict = "DISPUTED OR MIXED"
            summary = "Named external fact-checking organizations returned conflicting ratings. The reviews are shown below so their evidence and definitions can be compared directly."
            real_context = "The available external fact-checkers do not agree. Open each review and compare the exact version of the claim that was assessed. TRUTHSCAN did not conduct field reporting."
        elif negative_threshold_met:
            verdict = FEED_DEBUNKED
            names = ", ".join(named_negative_fact_checkers[:5])
            summary = f"At least five distinct named external fact-checking organizations—{names}{' and others' if negative_source_count > 5 else ''}—published closely matching negative findings. Their ratings, dates, and original links are shown below. TRUTHSCAN did not conduct independent field reporting."
            real_context = "This attributed outcome is based on agreement among at least five distinct named external fact-check sources. It is not a TRUTHSCAN ground report; inspect the linked reviews for each organization's evidence and methods."
        elif negative_reviews:
            verdict = "MORE VERIFICATION NEEDED"
            names = ", ".join(named_negative_fact_checkers) or "the named external reviewer"
            summary = f"Closely matching negative findings were found from {negative_source_count} distinct named external fact-check source{'s' if negative_source_count != 1 else ''}: {names}. TRUTHSCAN requires at least {MIN_NAMED_FACT_CHECKERS_FOR_FALSE_VERDICT}, so it does not yet display the attributed false-or-misleading verdict."
            real_context = "The available external reviews are shown for transparency, but the five-source policy has not been met. TRUTHSCAN did not conduct independent field reporting."
        elif source_count >= 4 and len(strong) >= 2:
            verdict = "SUPPORTED BY MULTIPLE SOURCES"
            names = ", ".join(row.get("source", "Unknown") for row in reported_by[:5])
            summary = f"Closely matching reports were published independently by {names}{' and others' if source_count > 5 else ''}. Each report is linked below."
            real_context = "The central event is reported by multiple publishers. Individual details, quotations, dates, and numbers should still be checked in the linked reports or a primary source."
        elif positive_reviews and source_count >= 2:
            verdict = "SUPPORTED BY MULTIPLE SOURCES"
            summary = "A structured fact-check supports the claim and matching reports were also found from multiple publishers."
            real_context = f"The supporting fact-check is “{positive_reviews[0]['title']}” by {positive_reviews[0]['publisher']}."
        elif positive_reviews:
            verdict = "SUPPORTED BY A VERIFIED NEWS SOURCE"
            summary = f"{positive_reviews[0]['publisher']} published a supporting fact-check rating for the matching claim. No attributable debunk was found."
            real_context = f"Provisional support comes from the linked review, “{positive_reviews[0]['title']}”. A later correction or contrary fact-check should supersede this outcome."
        elif recognized_strong:
            verdict = "SUPPORTED BY A VERIFIED NEWS SOURCE"
            publisher = recognized_strong[0].get("source", "Recognized publisher")
            summary = f"A closely matching report was published by {publisher}, a publisher in TRUTHSCAN's reviewed source registry. No attributable debunk was found."
            real_context = "Under the one-source policy, this news is provisionally supported by the recognized publisher shown below. This establishes attributable reporting, while a later correction or fact-check can change the outcome."
        elif source_count >= 1 and evidence_mode == "news_reporting":
            verdict = "NEWS REPORTED BY NAMED PUBLISHERS"
            names = ", ".join(row.get("source", "Unknown") for row in reported_by[:4])
            summary = f"Matching news coverage was found from {names}. The named publisher reports are shown without applying a rumour or false-claim threshold."
            real_context = "The report is attributable to the publishers listed below. This establishes who reported the news, while individual details should still be checked in the linked publisher coverage."
        elif source_count >= 1:
            verdict = "MORE VERIFICATION NEEDED"
            names = ", ".join(row.get("source", "Unknown") for row in reported_by[:4])
            summary = f"A relevant fact-check review and related reporting from {names} were found, but no explicit positive or negative finding matched strongly enough for a firmer claim-review outcome."
            real_context = "The attributed reviews and publisher reports are shown separately. No negative-finding count is inferred when the reviews do not publish a clear negative rating."
        else:
            verdict = "NO VERDICT — INSUFFICIENT EVIDENCE"
            if input_type == "social" and social_context:
                platform_name = str(social_context.get("platform") or "social")
                if (
                    social_context.get("audiovisual_content_analyzed")
                    or social_context.get("visual_content_analyzed")
                ):
                    claim_count = len(social_context.get("extracted_claims") or [])
                    extracted_detail = (
                        f"extracted {claim_count} verifiable claim{'s' if claim_count != 1 else ''}"
                        if claim_count
                        else "extracted a usable media summary"
                    )
                    media_kind = str(social_context.get("content_media_kind") or "video")
                    analysis_description = (
                        "image and its visible text"
                        if media_kind == "image"
                        else "video's audio and frames"
                    )
                    summary = (
                        f"TRUTHSCAN analyzed the public {platform_name} {analysis_description}, "
                        f"{extracted_detail}, and searched the main claim shown below. No qualifying fact-check or "
                        "independently attributable matching report was found, so the result remains inconclusive."
                    )
                    real_context = (
                        "The media was successfully read; the limitation is the available external evidence, "
                        "not a missing verdict calculation. Missing coverage is not proof that the extracted claim is false."
                    )
                else:
                    analysis_error = _clean_text(
                        str(social_context.get("content_analysis_error") or "")
                    )
                    summary = (
                        f"TRUTHSCAN retrieved the public {platform_name} caption/title and searched the claim shown below, "
                        "but found no qualifying fact-check or independently attributable matching report."
                    )
                    if analysis_error:
                        summary += f" Audiovisual analysis was unavailable: {analysis_error}"
                    summary += " The result is inconclusive, not a true/false judgement."
                    real_context = (
                        "Review the extracted social text below. If it omits the post's main spoken or visible claim, "
                        "upload a screenshot or paste the exact wording for a more targeted evidence search."
                    )
            elif input_type == "video":
                claim_count = len(report_claims)
                summary = (
                    f"TRUTHSCAN analyzed the uploaded video's audio and frames, extracted {claim_count} "
                    f"checkable claim{'s' if claim_count != 1 else ''}, and searched the main claim shown below. "
                    "No qualifying fact-check or independently attributable matching report was found, so the "
                    "result remains inconclusive."
                )
                real_context = (
                    "The uploaded media was successfully analyzed; the limitation is the available external evidence. "
                    "Use the follow-up buttons to check any additional extracted claim separately."
                )
            elif input_type == "image":
                summary = (
                    "TRUTHSCAN read the screenshot and searched the extracted claim shown below, but found no "
                    "qualifying fact-check or independently attributable matching report. The result is inconclusive, "
                    "not a claim that the screenshot is true or false."
                )
                real_context = (
                    "OCR completed successfully. Check the extracted wording for names, dates, or cropped text; "
                    "correcting those details can produce a more targeted search."
                )
            else:
                summary = "No explicit debunk and no independently attributable matching report were found. TRUTHSCAN does not convert missing evidence into a fake/real judgement."
                real_context = None

        if negative_reviews:
            fact_status = "warning"
            fact_detail = (
                f"{negative_source_count} of {MIN_NAMED_FACT_CHECKERS_FOR_FALSE_VERDICT} required distinct named fact-check sources supplied closely matching negative findings."
                if not negative_threshold_met
                else f"The {MIN_NAMED_FACT_CHECKERS_FOR_FALSE_VERDICT}-source requirement was met by {negative_source_count} distinct named external fact-checkers."
            )
        elif positive_reviews:
            fact_status = "support"
            fact_detail = f"{len(positive_reviews)} supporting fact-check rating{'s' if len(positive_reviews) != 1 else ''} found."
        elif fact_checks:
            fact_status = "neutral"
            fact_detail = f"{len(fact_checks)} relevant fact-check article{'s' if len(fact_checks) != 1 else ''} found without a machine-readable rating; inspect them below."
        else:
            fact_status = "neutral"
            fact_detail = "No matching review was found in the connected fact-check sources."

        signals: list[dict[str, str]] = []
        if evidence_mode == "claim_review":
            signals.append(
                {
                    "status": fact_status,
                    "title": "Published fact checks",
                    "detail": fact_detail,
                }
            )
        signals.extend([
            {
                "status": "support" if (source_count >= 4 or recognized_strong) else ("neutral" if source_count else "warning"),
                "title": "Who reported the news" if evidence_mode == "news_reporting" else "Who reported the claim",
                "detail": (
                    f"{source_count} distinct publisher{'s' if source_count != 1 else ''} were identified; {len(recognized_strong)} strongly matching publisher{'s' if len(recognized_strong) != 1 else ''} belong to TRUTHSCAN's reviewed source registry."
                ),
            },
            {
                "status": "support" if strong else ("neutral" if reported_by else "warning"),
                "title": "Report alignment" if evidence_mode == "news_reporting" else "Claim alignment",
                "detail": f"{len(strong)} publisher report{'s' if len(strong) != 1 else ''} closely match the submitted wording.",
            },
        ])
        if evidence_mode == "claim_review":
            signals.append(
                {
                    "status": "warning" if language_flags else "neutral",
                    "title": "Wording indicators — not a verdict",
                    "detail": (
                        f"The submission contains {language_flags} virality or manipulation indicator{'s' if language_flags != 1 else ''}. This did not determine the verdict."
                        if language_flags else "No obvious share-bait, extreme capitalization, or repeated punctuation was detected."
                    ),
                }
            )
        checks = [
            "Structured fact-check claim search" if self.news_service.settings.google_fact_check_api_key else "Recognized fact-checker article discovery",
            "Live multi-publisher headline search",
            "Publisher attribution, reviewed-source registry check, and deduplication",
            "Exact claim and headline alignment",
            "Publication-date comparison",
        ]
        if input_type == "image":
            checks.insert(0, "Screenshot validation and OCR text extraction")
        if input_type == "video":
            checks.insert(0, "Uploaded-video validation and actual audio/frame claim extraction")
        if input_type == "social":
            if social_context and social_context.get("official_api_access_used"):
                checks.insert(
                    0,
                    f"Official {social_context.get('official_api_provider')} live content retrieval",
                )
            else:
                checks.insert(0, f"Live {social_context.get('platform') if social_context else 'social'} post metadata retrieval")
            if social_context and social_context.get("audiovisual_content_analyzed"):
                checks.insert(1, "Actual video audio and sampled-frame claim extraction")
            elif social_context and social_context.get("visual_content_analyzed"):
                checks.insert(1, "Actual attached-image and visible-text claim extraction")
        if evidence_mode == "news_reporting":
            important_information = [
                "This is a source-based news report that identifies attributable publisher coverage and keeps publisher information separate from rumour review.",
                "One strongly matching report from a publisher in TRUTHSCAN's reviewed registry provides provisional support. A later publisher correction can supersede it.",
                "Several publishers repeating a statement does not establish every detail; open the linked reports and relevant primary documents.",
                "Connected services may omit paywalled, local, corrected, or not-yet-indexed reporting.",
            ]
        else:
            important_information = [
                "Any fact-check finding shown is attributed to the named external organization. TRUTHSCAN did not conduct independent field or ground reporting.",
                "One strongly matching report from a publisher in TRUTHSCAN's reviewed registry can provide provisional support, while a later correction or debunk can supersede it.",
                "No verdict means insufficient evidence, not falsehood.",
                "Connected services may omit private, deleted, paywalled, local, or not-yet-indexed material.",
            ]
            if negative_reviews:
                important_information.insert(
                    1,
                    f"The attributed false-or-misleading verdict requires closely matching explicit negative findings from at least {MIN_NAMED_FACT_CHECKERS_FOR_FALSE_VERDICT} distinct named external fact-check organizations. Multiple reviews from one organization count once.",
                )
        if evidence_mode == "claim_review" and not self.news_service.settings.google_fact_check_api_key:
            important_information.append(
                "Structured Google Fact Check API access is not configured. TRUTHSCAN still searches recognized fact-checker articles through its live fallback and links each matched review."
            )
        if input_type == "image":
            important_information.append(
                "Screenshot processing corrects EXIF orientation and runs multilingual local PaddleOCR first. If local recognition is weak and Gemini is configured, the image is sent temporarily to Gemini Vision for transcription. Reverse-image provenance and deepfake analysis are separate forensic tasks."
            )
        if input_type == "video":
            important_information.append(
                "The uploaded video was sent temporarily to Gemini Files for audio/frame claim extraction and deleted after analysis. This report searches the main extracted claim; use the listed follow-up actions to check other claims separately."
            )
        if input_type == "social":
            if social_context and social_context.get("audiovisual_content_analyzed"):
                platform_name = str(social_context.get("platform") or "social-video")
                important_information.append(
                    f"For this {platform_name} link, audio and sampled frames were analyzed to extract claims. This report searches the first/main extracted claim; additional listed claims can be submitted separately. Review the extracted wording and linked evidence before relying on it."
                )
            elif social_context and social_context.get("visual_content_analyzed"):
                platform_name = str(social_context.get("platform") or "social-image")
                important_information.append(
                    f"For this {platform_name} link, the attached image and visible text were analyzed to extract claims. This report searches the first/main extracted claim; use the follow-up actions for additional claims."
                )
            else:
                important_information.append(
                    "For this social link, the live public caption/title and available description were checked. The social-content card states whether spoken audio or video frames were available for analysis."
                )
        report("Applying the evidence policy and preparing the final report")
        return {
            "input_type": input_type,
            "query": query,
            "extracted_text": extracted_text,
            "extraction_method": extraction_method,
            "extracted_claims": report_claims,
            "social_context": social_context,
            "media_context": media_context,
            "verdict": verdict,
            "summary": summary,
            "evidence_mode": evidence_mode,
            "assessment_basis": (
                "SOURCE-BASED NEWS REPORTING"
                if evidence_mode == "news_reporting"
                else "ATTRIBUTED FACT-CHECK EVIDENCE"
            ),
            "independent_field_reporting": False,
            "method_disclosure": (
                "TRUTHSCAN identified and compared reporting from the named publishers shown in this report. This is a news-provenance result, not a rumour or false-claim assessment."
                if evidence_mode == "news_reporting"
                else "TRUTHSCAN searched and attributed published fact-check evidence. A named fact-checker's rating is that organization's conclusion; TRUTHSCAN did not conduct independent field or ground reporting."
            ),
            "minimum_named_fact_checkers": (
                MIN_NAMED_FACT_CHECKERS_FOR_FALSE_VERDICT
                if evidence_mode == "claim_review"
                else None
            ),
            "matching_negative_fact_checker_count": (
                negative_source_count if evidence_mode == "claim_review" else None
            ),
            "named_negative_fact_checkers": (
                named_negative_fact_checkers if evidence_mode == "claim_review" else []
            ),
            "source_count": source_count,
            "reported_by": reported_by[:15],
            "fact_checks": fact_checks[:12],
            "real_context": real_context,
            "signals": signals,
            "checks_performed": checks,
            "important_information": important_information,
            "analyzed_at": datetime.now(UTC),
        }
