from __future__ import annotations

import asyncio
import base64
import html
import json
import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

try:
    import yt_dlp
except ImportError:  # pragma: no cover - deployment installs backend/requirements.txt
    yt_dlp = None


class SocialContentUnavailableError(RuntimeError):
    pass


class VideoAnalysisUnavailableError(RuntimeError):
    pass


def platform_for_url(url: str) -> str | None:
    host = (urlparse(url).hostname or "").casefold().removeprefix("www.")
    if host in {"youtube.com", "m.youtube.com", "youtu.be"}:
        return "YouTube"
    if host in {"tiktok.com", "m.tiktok.com", "vm.tiktok.com"} or host.endswith(".tiktok.com"):
        return "TikTok"
    if host in {"x.com", "twitter.com", "mobile.twitter.com"}:
        return "X"
    if host in {"instagram.com", "m.instagram.com"}:
        return "Instagram"
    if host in {"facebook.com", "m.facebook.com", "fb.watch"}:
        return "Facebook"
    if (
        host in {"reddit.com", "old.reddit.com", "redd.it"}
        or host.endswith(".reddit.com")
        or host.endswith(".redd.it")
    ):
        return "Reddit"
    return None


def _plain(value: str | None, limit: int = 5_000) -> str:
    if not value:
        return ""
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", value, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()[:limit]


def _youtube_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").casefold().removeprefix("www.")
    if host == "youtu.be":
        return parsed.path.strip("/").split("/")[0] or None
    if host.endswith("youtube.com"):
        if parsed.path == "/watch":
            return (parse_qs(parsed.query).get("v") or [None])[0]
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
            return parts[1]
    return None


def _x_post_id(url: str) -> str | None:
    match = re.search(r"/(?:status|statuses)/(\d{1,19})(?:[/?#]|$)", url)
    return match.group(1) if match else None


def _facebook_object_id(url: str) -> str | None:
    parsed = urlparse(url)
    query_id = (parse_qs(parsed.query).get("v") or [None])[0]
    if query_id and str(query_id).isdigit():
        return str(query_id)
    patterns = (
        r"/(?:posts|reel|reels|videos)/(?:[^/?#]+/)?(\d+)(?:[/?#]|$)",
        r"/permalink\.php.*?[?&]story_fbid=(\d+)",
        r"/story\.php.*?[?&]story_fbid=(\d+)",
    )
    for pattern in patterns:
        match = re.search(pattern, url, flags=re.I)
        if match:
            return match.group(1)
    return None


def _normalized_permalink(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").casefold().removeprefix("www.")
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    return f"{host}{path}".casefold()


def _result(
    platform: str,
    url: str,
    title: str,
    author: str | None,
    description: str | None,
    published_at: str | None,
    resolver: str,
    thumbnail_url: str | None = None,
) -> dict[str, Any]:
    return {
        "platform": platform,
        "source_url": url,
        "title": _plain(title, 500),
        "author": _plain(author, 200) or None,
        "description": _plain(description, 5_000) or None,
        "published_at": published_at,
        "resolver": resolver,
        "thumbnail_url": thumbnail_url,
        "retrieved_at": datetime.now(UTC).isoformat(),
        "official_api_access_used": False,
        "official_api_provider": None,
        "official_api_note": None,
        "audiovisual_content_analyzed": False,
        "visual_content_analyzed": False,
        "content_media_kind": None,
        "content_analysis_provider": None,
        "content_summary": None,
        "extracted_claims": [],
        "visible_text": [],
        "content_analysis_notes": None,
        "content_analysis_error": None,
    }


YOUTUBE_ANALYSIS_PROMPT = """Analyze the actual audio and visible frames of this news-related video.
Return JSON with exactly these fields:
- summary: a short factual summary of what the video says or shows
- claims: up to 5 specific, externally verifiable factual claims stated or visibly presented in the video, ordered with the video's main claim first
- visible_text: up to 8 important pieces of on-screen text relevant to those claims
- context_notes: any language, audio, visibility, clipping, satire, or context details readers should remember
Do not decide whether a claim is true or false. Do not treat the uploader or speaker as evidence. Exclude opinions, greetings, promotions, and vague rhetoric. Preserve names, places, dates, quantities, and the language of important claims where practical."""

REDDIT_IMAGE_ANALYSIS_PROMPT = """Analyze this image attached to a public Reddit post.
Return JSON with exactly these fields:
- summary: a short factual description of what the image shows or states
- claims: up to 5 specific, externally verifiable factual claims visibly presented in the image, with the main claim first
- visible_text: up to 8 important pieces of readable on-image text
- context_notes: cropping, satire, meme formatting, edits, low quality, or ambiguity readers should remember
Do not decide whether a claim is true or false. Do not use the Reddit uploader as evidence. Do not infer an event, person, date, or location that is not clearly visible. Exclude opinions and jokes unless they contain a checkable factual assertion."""


def _analysis_list_text(
    item: Any,
    object_keys: tuple[str, ...],
    limit: int,
) -> str:
    """Normalize Gemini list items when a model returns objects, not strings."""
    if isinstance(item, dict):
        item = next(
            (item.get(key) for key in object_keys if item.get(key)),
            "",
        )
    if item is None:
        return ""
    return _plain(str(item), limit)


def _parsed_video_analysis(
    raw: str,
    model: str,
    provider_suffix: str = "",
    provider_label: str = "Google Gemini video understanding",
    media_kind: str = "video",
) -> dict[str, Any]:
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
    parsed = json.loads(raw)
    claims = [
        text
        for item in parsed.get("claims", [])
        if (text := _analysis_list_text(item, ("claim", "text", "statement"), 600))
    ][:5]
    visible = [
        text
        for item in parsed.get("visible_text", [])
        if (text := _analysis_list_text(item, ("text", "content", "visible_text"), 300))
    ][:8]
    summary = _plain(str(parsed.get("summary") or ""), 2_000)
    caveats = _plain(
        str(parsed.get("context_notes") or parsed.get("caveats") or ""), 1_000
    )
    if not summary and not claims:
        raise VideoAnalysisUnavailableError(
            "Gemini processed the video but did not return a usable spoken or visible factual claim."
        )
    suffix = f" · {provider_suffix}" if provider_suffix else ""
    return {
        "audiovisual_content_analyzed": media_kind == "video",
        "visual_content_analyzed": True,
        "content_media_kind": media_kind,
        "content_analysis_provider": f"{provider_label} ({model}){suffix}",
        "content_summary": summary or None,
        "extracted_claims": claims,
        "visible_text": visible,
        "content_analysis_notes": caveats or None,
        "content_analysis_error": None,
    }


def _interaction_output_text(payload: dict[str, Any]) -> str:
    if payload.get("output_text"):
        return str(payload["output_text"])
    texts: list[str] = []
    for step in payload.get("steps") or []:
        if step.get("type") not in {"model_output", "output", "message"}:
            continue
        content = step.get("content") or []
        if isinstance(content, dict):
            content = [content]
        for item in content:
            if isinstance(item, dict) and item.get("text"):
                texts.append(str(item["text"]))
    return "\n".join(texts)


async def _gemini_video_analysis_background(
    file_uri: str,
    api_key: str,
    model: str,
    mime_type: str = "video/mp4",
) -> dict[str, Any]:
    """Run long video work as a Gemini background interaction and poll it."""
    endpoint = "https://generativelanguage.googleapis.com/v1beta/interactions"
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }
    payload = {
        "model": model,
        "input": [
            {"type": "video", "uri": file_uri, "mime_type": mime_type},
            {"type": "text", "text": YOUTUBE_ANALYSIS_PROMPT},
        ],
        "background": True,
        "generation_config": {"thinking_level": "low"},
    }
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30, connect=15), follow_redirects=True
    ) as client:
        response = await client.post(endpoint, headers=headers, json=payload)
        response.raise_for_status()
        interaction = response.json()
        interaction_id = interaction.get("id")
        if not interaction_id:
            raise VideoAnalysisUnavailableError(
                "Gemini did not return a background-analysis job ID."
            )
        deadline = time.monotonic() + 600
        while interaction.get("status") in {None, "queued", "in_progress"}:
            if time.monotonic() >= deadline:
                raise VideoAnalysisUnavailableError(
                    "Gemini background video analysis did not finish within 10 minutes. Try a shorter public clip or paste the transcript."
                )
            await asyncio.sleep(5)
            response = await client.get(
                f"{endpoint}/{interaction_id}", headers=headers
            )
            response.raise_for_status()
            interaction = response.json()
    if interaction.get("status") != "completed":
        raise VideoAnalysisUnavailableError(
            "Gemini background video analysis ended without completing. The video may be restricted or unsupported."
        )
    raw = _interaction_output_text(interaction)
    if not raw:
        raise VideoAnalysisUnavailableError(
            "Gemini completed background processing but returned no readable analysis."
        )
    return _parsed_video_analysis(raw, model, "background processing")


async def _gemini_image_analysis_background(
    file_uri: str,
    mime_type: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    endpoint = "https://generativelanguage.googleapis.com/v1beta/interactions"
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }
    payload = {
        "model": model,
        "input": [
            {"type": "image", "uri": file_uri, "mime_type": mime_type},
            {"type": "text", "text": REDDIT_IMAGE_ANALYSIS_PROMPT},
        ],
        "background": True,
        "generation_config": {"thinking_level": "low"},
    }
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30, connect=15), follow_redirects=True
    ) as client:
        response = await client.post(endpoint, headers=headers, json=payload)
        response.raise_for_status()
        interaction = response.json()
        interaction_id = interaction.get("id")
        if not interaction_id:
            raise VideoAnalysisUnavailableError(
                "Gemini did not return a background image-analysis job ID."
            )
        deadline = time.monotonic() + 300
        while interaction.get("status") in {None, "queued", "in_progress"}:
            if time.monotonic() >= deadline:
                raise VideoAnalysisUnavailableError(
                    "Gemini background image analysis did not finish within five minutes."
                )
            await asyncio.sleep(3)
            response = await client.get(
                f"{endpoint}/{interaction_id}", headers=headers
            )
            response.raise_for_status()
            interaction = response.json()
    if interaction.get("status") != "completed":
        raise VideoAnalysisUnavailableError(
            "Gemini background image analysis ended without completing."
        )
    raw = _interaction_output_text(interaction)
    if not raw:
        raise VideoAnalysisUnavailableError(
            "Gemini completed image processing but returned no readable analysis."
        )
    return _parsed_video_analysis(
        raw,
        model,
        "background image processing",
        provider_label="Google Gemini image understanding",
        media_kind="image",
    )


async def _gemini_video_analysis(
    file_uri: str,
    api_key: str,
    model: str,
    mime_type: str = "video/*",
) -> dict[str, Any]:
    """Extract claims from actual audio/frames, escalating long work safely."""
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {"file_data": {"file_uri": file_uri, "mime_type": mime_type}},
                {"text": YOUTUBE_ANALYSIS_PROMPT},
            ],
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.1,
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(45, connect=15), follow_redirects=True
        ) as client:
            response = await client.post(
                endpoint,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
    except httpx.TimeoutException:
        # Google's guidance recommends background execution for long videos.
        return await _gemini_video_analysis_background(
            file_uri, api_key, model, mime_type
        )
    candidates = response.json().get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    raw = next((str(part.get("text")) for part in parts if part.get("text")), "")
    if not raw:
        raise VideoAnalysisUnavailableError(
            "Gemini returned no readable audio/frame analysis for this video."
        )
    return _parsed_video_analysis(raw, model, "direct processing")


PUBLIC_VIDEO_MAX_BYTES = 50 * 1024 * 1024
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class _QuietYtDlpLogger:
    """Keep expected public-extraction failures out of application logs."""

    def debug(self, _message: str) -> None:
        return

    def info(self, _message: str) -> None:
        return

    def warning(self, _message: str) -> None:
        return

    def error(self, _message: str) -> None:
        return


async def _download_public_video(
    direct_url: str,
    timeout: int,
    request_headers: dict[str, str] | None = None,
    max_bytes: int = PUBLIC_VIDEO_MAX_BYTES,
) -> tuple[bytes, str]:
    """Download a short-lived public CDN video without exceeding memory limits."""
    headers = {
        **(request_headers or {}),
        "User-Agent": (request_headers or {}).get("User-Agent", BROWSER_USER_AGENT),
        "Accept": "video/mp4,video/*;q=0.9,*/*;q=0.5",
    }
    request_timeout = httpx.Timeout(max(60, timeout), connect=min(20, timeout))
    async with httpx.AsyncClient(
        timeout=request_timeout, follow_redirects=True, headers=headers
    ) as client:
        async with client.stream("GET", direct_url) as response:
            response.raise_for_status()
            content_length = response.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > max_bytes:
                        raise VideoAnalysisUnavailableError(
                            "The public video is larger than the 50 MB analysis limit. Use a shorter clip or paste its transcript."
                        )
                except ValueError:
                    pass
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > max_bytes:
                    raise VideoAnalysisUnavailableError(
                        "The public video exceeded the 50 MB analysis limit while downloading. Use a shorter clip or paste its transcript."
                    )
    if not content:
        raise VideoAnalysisUnavailableError(
            "The public video stream returned no downloadable media bytes."
        )
    content_type = response.headers.get("content-type", "video/mp4").split(";", 1)[0]
    if not content_type.startswith("video/"):
        content_type = "video/mp4"
    return bytes(content), content_type


def _trusted_reddit_image_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").casefold()
    return parsed.scheme == "https" and (
        host == "i.redd.it"
        or host == "preview.redd.it"
        or host == "external-preview.redd.it"
        or host.endswith(".redditmedia.com")
    )


async def _download_public_image(
    image_url: str,
    timeout: int,
    max_bytes: int = 10 * 1024 * 1024,
) -> tuple[bytes, str]:
    if not _trusted_reddit_image_url(image_url):
        raise VideoAnalysisUnavailableError(
            "The Reddit image URL was not hosted on an approved Reddit media domain."
        )
    headers = {
        "User-Agent": "TRUTHSCAN/1.0 public Reddit image verifier",
        "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.5",
        "Referer": "https://www.reddit.com/",
    }
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(max(30, timeout), connect=min(15, timeout)),
        follow_redirects=True,
        headers=headers,
    ) as client:
        async with client.stream("GET", image_url) as response:
            response.raise_for_status()
            if not _trusted_reddit_image_url(str(response.url)):
                raise VideoAnalysisUnavailableError(
                    "The Reddit image redirected outside approved Reddit media domains."
                )
            content = bytearray()
            async for chunk in response.aiter_bytes():
                content.extend(chunk)
                if len(content) > max_bytes:
                    raise VideoAnalysisUnavailableError(
                        "The Reddit image is larger than the 10 MB analysis limit."
                    )
            content_type = response.headers.get("content-type", "image/jpeg").split(";", 1)[0]
    if not content:
        raise VideoAnalysisUnavailableError("The Reddit image returned no readable bytes.")
    if not content_type.startswith("image/"):
        content_type = "image/jpeg"
    return bytes(content), content_type


async def _gemini_image_claim_analysis(
    image_bytes: bytes,
    mime_type: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{
            "role": "user",
            "parts": [
                {
                    "inline_data": {
                        "mime_type": mime_type,
                        "data": base64.b64encode(image_bytes).decode("ascii"),
                    }
                },
                {"text": REDDIT_IMAGE_ANALYSIS_PROMPT},
            ],
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.1,
            "thinkingConfig": {"thinkingLevel": "low"},
        },
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30, connect=15), follow_redirects=True
        ) as client:
            response: httpx.Response | None = None
            for attempt in range(2):
                response = await client.post(
                    endpoint,
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=payload,
                )
                if response.status_code < 500 or attempt:
                    response.raise_for_status()
                    break
                await asyncio.sleep(2)
        if response is None:
            raise VideoAnalysisUnavailableError("Gemini image analysis returned no response.")
    except httpx.TimeoutException:
        return await _gemini_image_analysis_via_files(
            image_bytes, mime_type, api_key, model
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code >= 500:
            return await _gemini_image_analysis_via_files(
                image_bytes, mime_type, api_key, model
            )
        raise
    candidates = response.json().get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    raw = next((str(part.get("text")) for part in parts if part.get("text")), "")
    if not raw:
        raise VideoAnalysisUnavailableError(
            "Gemini returned no readable analysis for the Reddit image."
        )
    return _parsed_video_analysis(
        raw,
        model,
        "direct image processing",
        provider_label="Google Gemini image understanding",
        media_kind="image",
    )


def _gemini_file_state(file_info: dict[str, Any]) -> str:
    state = file_info.get("state")
    if isinstance(state, dict):
        state = state.get("name")
    return str(state or "").upper()


async def _upload_gemini_video(
    video_bytes: bytes,
    api_key: str,
    mime_type: str,
    display_name: str = "truthscan-public-social-video.mp4",
) -> dict[str, Any]:
    """Upload video bytes with Gemini's resumable Files API and wait for ACTIVE."""
    start_endpoint = "https://generativelanguage.googleapis.com/upload/v1beta/files"
    api_headers = {"x-goog-api-key": api_key}
    start_headers = {
        **api_headers,
        "Content-Type": "application/json",
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(len(video_bytes)),
        "X-Goog-Upload-Header-Content-Type": mime_type,
    }
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(90, connect=20), follow_redirects=True
    ) as client:
        response = await client.post(
            start_endpoint,
            headers=start_headers,
            json={"file": {"display_name": display_name[:200]}},
        )
        response.raise_for_status()
        upload_url = response.headers.get("x-goog-upload-url")
        if not upload_url:
            raise VideoAnalysisUnavailableError(
                "Gemini Files API did not return a resumable upload URL."
            )
        response = await client.post(
            upload_url,
            headers={
                **api_headers,
                "Content-Type": mime_type,
                "X-Goog-Upload-Offset": "0",
                "X-Goog-Upload-Command": "upload, finalize",
            },
            content=video_bytes,
        )
        response.raise_for_status()
        payload = response.json()
        file_info = payload.get("file") or payload
        name = str(file_info.get("name") or "")
        uri = str(file_info.get("uri") or "")
        if not name:
            raise VideoAnalysisUnavailableError(
                "Gemini Files API uploaded the video but returned no file name."
            )
        metadata_endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/{name.lstrip('/')}"
        )
        try:
            deadline = time.monotonic() + 300
            state = _gemini_file_state(file_info)
            while state != "ACTIVE":
                if state in {"FAILED", "ERROR", "CANCELLED"}:
                    raise VideoAnalysisUnavailableError(
                        f"Gemini could not process the uploaded video file (state: {state})."
                    )
                if time.monotonic() >= deadline:
                    raise VideoAnalysisUnavailableError(
                        "Gemini did not activate the uploaded video within five minutes. Use a shorter clip or paste its transcript."
                    )
                await asyncio.sleep(3)
                response = await client.get(metadata_endpoint, headers=api_headers)
                response.raise_for_status()
                payload = response.json()
                file_info = payload.get("file") or payload
                uri = str(file_info.get("uri") or uri)
                state = _gemini_file_state(file_info)
            if not uri:
                raise VideoAnalysisUnavailableError(
                    "Gemini activated the uploaded video but returned no file URI."
                )
            return {"name": name, "uri": uri, "mime_type": mime_type}
        except Exception:
            # A file that was created but never became usable should not be
            # left behind in the caller's Gemini project.
            try:
                await client.delete(metadata_endpoint, headers=api_headers)
            except httpx.HTTPError:
                pass
            raise


async def _delete_gemini_file(file_name: str, api_key: str) -> None:
    if not file_name:
        return
    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/"
        f"{file_name.lstrip('/')}"
    )
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            response = await client.delete(
                endpoint, headers={"x-goog-api-key": api_key}
            )
            if response.status_code not in {200, 204, 404}:
                response.raise_for_status()
    except httpx.HTTPError:
        # Cleanup failure must not erase otherwise valid claim extraction.
        return


async def analyze_uploaded_video(
    video_bytes: bytes,
    filename: str,
    mime_type: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    """Analyze an uploaded video and always remove its temporary Gemini file."""
    if not video_bytes:
        raise VideoAnalysisUnavailableError("The uploaded video is empty.")
    if len(video_bytes) > PUBLIC_VIDEO_MAX_BYTES:
        raise VideoAnalysisUnavailableError(
            "The uploaded video is larger than the 50 MB analysis limit. Use a shorter or compressed clip."
        )
    if not api_key:
        raise VideoAnalysisUnavailableError(
            "Video-file analysis is unavailable because Gemini video understanding is not configured."
        )
    supported_types = {
        "video/mp4",
        "video/webm",
        "video/quicktime",
        "video/x-matroska",
        "video/mpeg",
    }
    suffix_types = {
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".mpeg": "video/mpeg",
        ".mpg": "video/mpeg",
    }
    suffix_match = re.search(r"(\.[A-Za-z0-9]{2,5})$", filename or "")
    suffix = suffix_match.group(1).casefold() if suffix_match else ""
    resolved_type = str(mime_type or "").split(";", 1)[0].casefold()
    if resolved_type not in supported_types:
        resolved_type = suffix_types.get(suffix, "")
    if not resolved_type:
        raise VideoAnalysisUnavailableError(
            "Unsupported video type. Upload MP4, WebM, MOV, MKV, MPEG, or MPG."
        )

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", filename or "uploaded-video").strip("-.")
    uploaded_file: dict[str, Any] | None = None
    try:
        uploaded_file = await _upload_gemini_video(
            video_bytes,
            api_key,
            resolved_type,
            f"truthscan-{safe_name or 'uploaded-video'}",
        )
        return await _gemini_video_analysis(
            str(uploaded_file["uri"]),
            api_key,
            model,
            str(uploaded_file.get("mime_type") or resolved_type),
        )
    finally:
        if uploaded_file:
            await _delete_gemini_file(
                str(uploaded_file.get("name") or ""), api_key
            )


async def _gemini_image_analysis_via_files(
    image_bytes: bytes,
    mime_type: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    uploaded_file: dict[str, Any] | None = None
    try:
        uploaded_file = await _upload_gemini_video(
            image_bytes,
            api_key,
            mime_type,
            "truthscan-reddit-image",
        )
        return await _gemini_image_analysis_background(
            str(uploaded_file["uri"]),
            mime_type,
            api_key,
            model,
        )
    finally:
        if uploaded_file:
            await _delete_gemini_file(
                str(uploaded_file.get("name") or ""), api_key
            )


async def _youtube(client: httpx.AsyncClient, url: str, api_key: str) -> dict[str, Any]:
    video_id = _youtube_id(url)
    if not video_id:
        raise SocialContentUnavailableError("The YouTube video ID could not be read from this link.")
    if api_key:
        response = await client.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "snippet,contentDetails", "id": video_id, "key": api_key},
        )
        response.raise_for_status()
        items = response.json().get("items", [])
        if items:
            snippet = items[0].get("snippet", {})
            thumbs = snippet.get("thumbnails") or {}
            thumb = (thumbs.get("high") or thumbs.get("medium") or {}).get("url")
            return _result(
                "YouTube", url, snippet.get("title", ""), snippet.get("channelTitle"),
                snippet.get("description"), snippet.get("publishedAt"),
                "YouTube Data API (live metadata)", thumb,
            )
    response = await client.get(
        "https://www.youtube.com/oembed", params={"url": url, "format": "json"}
    )
    response.raise_for_status()
    data = response.json()
    return _result(
        "YouTube", url, data.get("title", ""), data.get("author_name"), None, None,
        "YouTube oEmbed (live public metadata)", data.get("thumbnail_url"),
    )


async def _tiktok(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    response = await client.get("https://www.tiktok.com/oembed", params={"url": url})
    response.raise_for_status()
    data = response.json()
    return _result(
        "TikTok", url, data.get("title", ""), data.get("author_name"),
        None, None, "TikTok oEmbed (live public metadata)", data.get("thumbnail_url"),
    )


async def _x_oembed(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    response = await client.get(
        "https://publish.twitter.com/oembed",
        params={"url": url, "omit_script": "true", "dnt": "true"},
    )
    response.raise_for_status()
    data = response.json()
    post_text = _plain(data.get("html"), 1_000)
    # X operates this public endpoint. It is a successful official retrieval,
    # not a credential failure, and public post text does not require a bearer
    # token when oEmbed exposes it.
    result = _result(
        "X", url, post_text, data.get("author_name"), None, None,
        "X oEmbed (official live public post)", None,
    )
    result.update({
        "official_api_access_used": True,
        "official_api_provider": "X oEmbed",
        "official_api_note": (
            "X supplied this public post through its official oEmbed service. "
            "No developer bearer token was required for the public text."
        ),
    })
    return result


async def _x_api(
    client: httpx.AsyncClient,
    url: str,
    bearer_token: str,
) -> dict[str, Any]:
    post_id = _x_post_id(url)
    if not post_id:
        raise SocialContentUnavailableError("The X post ID could not be read from this link.")
    response = await client.get(
        f"https://api.x.com/2/tweets/{post_id}",
        headers={"Authorization": f"Bearer {bearer_token}"},
        params={
            "post.fields": "attachments,author_id,created_at,entities,lang,article,article_title,media_metadata",
            "expansions": "author_id,attachments.media_keys",
            "user.fields": "name,username",
            "media.fields": "type,url,preview_image_url,alt_text,variants",
        },
    )
    response.raise_for_status()
    payload = response.json()
    post = payload.get("data") or {}
    text = _plain(post.get("text"), 2_000)
    if not text:
        raise ValueError("X API returned no readable post text.")
    users = (payload.get("includes") or {}).get("users") or []
    author_data = next(
        (item for item in users if str(item.get("id")) == str(post.get("author_id"))),
        users[0] if users else {},
    )
    username = _plain(author_data.get("username"), 100)
    author_name = _plain(author_data.get("name"), 150)
    author = author_name + (f" (@{username})" if username else "")
    media = (payload.get("includes") or {}).get("media") or []
    thumbnail = next(
        (
            item.get("preview_image_url") or item.get("url")
            for item in media
            if item.get("preview_image_url") or item.get("url")
        ),
        None,
    )
    description_parts = [
        _plain(post.get("article_title"), 500),
        *[_plain(item.get("alt_text"), 500) for item in media if item.get("alt_text")],
    ]
    result = _result(
        "X", url, text, author or None,
        " · ".join(item for item in description_parts if item) or None,
        post.get("created_at"), "X API v2 Post lookup (live public post)", thumbnail,
    )
    result.update({
        "official_api_access_used": True,
        "official_api_provider": "X API v2",
        "official_api_note": "Post text and available author/media metadata were retrieved through the configured X developer access.",
    })
    mp4_variants = [
        variant
        for item in media
        for variant in item.get("variants") or []
        if isinstance(variant, dict)
        and str(variant.get("content_type") or "").casefold() == "video/mp4"
        and variant.get("url")
    ]
    if mp4_variants:
        selected_variant = max(
            mp4_variants,
            key=lambda item: int(item.get("bit_rate") or 0),
        )
        result["_direct_video_url"] = str(selected_variant["url"])
    return result


async def _x_public(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    """Resolve public X text officially and enrich public video when exposed."""
    result = await _x_oembed(client, url)
    if not re.search(
        r"(?:pic\.twitter\.com|video\.twitter\.com|video\.twimg\.com)",
        str(result.get("title") or ""),
        flags=re.I,
    ):
        return result
    try:
        media = await _meta_public_fallback(url, "X")
    except SocialContentUnavailableError:
        # Official oEmbed text remains a valid successful result when X does
        # not expose downloadable media to yt-dlp.
        return result

    direct_url = media.get("_direct_video_url")
    if direct_url:
        result["_direct_video_url"] = direct_url
        if media.get("_direct_video_headers"):
            result["_direct_video_headers"] = media["_direct_video_headers"]
        result["resolver"] = (
            "X oEmbed (official public text) + yt-dlp public media extraction"
        )
        result["official_api_note"] = (
            "X supplied the public post text through its official oEmbed service; "
            "TRUTHSCAN also found publicly exposed video media for audiovisual analysis."
        )
    if not result.get("thumbnail_url") and media.get("thumbnail_url"):
        result["thumbnail_url"] = media["thumbnail_url"]
    if not result.get("description") and media.get("description"):
        result["description"] = media["description"]
    if not result.get("published_at") and media.get("published_at"):
        result["published_at"] = media["published_at"]
    return result


async def _x(
    client: httpx.AsyncClient,
    url: str,
    bearer_token: str,
) -> dict[str, Any]:
    if bearer_token:
        try:
            return await _x_api(client, url, bearer_token)
        except (httpx.HTTPError, ValueError, KeyError):
            result = await _x_public(client, url)
            result["official_api_note"] = (
                "X API v2 did not return this post, so X's official public oEmbed "
                "service was used successfully instead."
            )
            return result
    return await _x_public(client, url)


async def _facebook_graph(
    client: httpx.AsyncClient,
    url: str,
    access_token: str,
    graph_version: str,
) -> dict[str, Any]:
    object_id = _facebook_object_id(url)
    if not object_id:
        raise SocialContentUnavailableError(
            "The Facebook post or video ID could not be read from this URL. Use the full post, video, or Reel URL instead of a short share link."
        )
    endpoint = f"https://graph.facebook.com/{graph_version}/{object_id}"
    field_sets = (
        "message,created_time,permalink_url,full_picture,from",
        "description,title,created_time,permalink_url,picture,source,from",
    )
    last_error: Exception | None = None
    data: dict[str, Any] | None = None
    for fields in field_sets:
        try:
            response = await client.get(
                endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
                params={"fields": fields},
            )
            response.raise_for_status()
            data = response.json()
            break
        except (httpx.HTTPError, ValueError) as exc:
            last_error = exc
    if not data:
        raise SocialContentUnavailableError(
            "Meta Graph API could not read this Facebook item with the configured token. Confirm live-mode App Review, business verification, and Page Public Content Access or Page permissions."
        ) from last_error
    title = _plain(
        data.get("message") or data.get("description") or data.get("title"),
        2_000,
    )
    if not title:
        raise SocialContentUnavailableError(
            "Meta Graph API returned the Facebook item but did not expose analyzable post text."
        )
    author_data = data.get("from") or {}
    result = _result(
        "Facebook", url, title, author_data.get("name"),
        data.get("description") if data.get("message") else None,
        data.get("created_time"),
        f"Meta Graph API {graph_version} (approved Page access)",
        data.get("full_picture") or data.get("picture"),
    )
    result.update({
        "official_api_access_used": True,
        "official_api_provider": f"Meta Graph API {graph_version}",
        "official_api_note": "Facebook content was retrieved through the configured Meta token and its approved Page permissions.",
    })
    if data.get("source"):
        result["_direct_video_url"] = str(data["source"])
    return result


async def _instagram_graph(
    client: httpx.AsyncClient,
    url: str,
    access_token: str,
    graph_version: str,
    instagram_account_id: str,
) -> dict[str, Any]:
    if not instagram_account_id:
        raise SocialContentUnavailableError(
            "META_INSTAGRAM_ACCOUNT_ID is not configured. Official Instagram media lookup requires an authorized professional-account ID and an approved Meta token."
        )
    endpoint = f"https://graph.facebook.com/{graph_version}/{instagram_account_id}/media"
    target = _normalized_permalink(url)
    after: str | None = None
    for _page in range(5):
        params = {
            "fields": "id,caption,media_type,media_product_type,media_url,permalink,thumbnail_url,timestamp,username",
            "limit": "100",
        }
        if after:
            params["after"] = after
        try:
            response = await client.get(
                endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
                params=params,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SocialContentUnavailableError(
                "Meta Graph API could not list Instagram media with the configured account and token. Confirm Instagram permissions, App Review, and token validity."
            ) from exc
        for item in payload.get("data") or []:
            if _normalized_permalink(str(item.get("permalink") or "")) != target:
                continue
            caption = _plain(item.get("caption"), 5_000)
            if not caption:
                raise SocialContentUnavailableError(
                    "The Instagram item was found through Meta Graph API but did not expose an analyzable caption. Upload a screenshot to check visible text."
                )
            result = _result(
                "Instagram", url, caption, item.get("username"),
                item.get("media_product_type") or item.get("media_type"),
                item.get("timestamp"),
                f"Instagram Graph API {graph_version} (authorized professional account)",
                item.get("thumbnail_url"),
            )
            result.update({
                "official_api_access_used": True,
                "official_api_provider": f"Instagram Graph API {graph_version}",
                "official_api_note": "The submitted URL matched media exposed by the configured authorized Instagram professional account.",
            })
            if item.get("media_url") and str(item.get("media_type") or "").upper() == "VIDEO":
                result["_direct_video_url"] = str(item["media_url"])
            return result
        cursors = ((payload.get("paging") or {}).get("cursors") or {})
        after = cursors.get("after")
        if not after or not (payload.get("paging") or {}).get("next"):
            break
    raise SocialContentUnavailableError(
        "This Instagram URL was not found in the authorized professional account's accessible media."
    )


def _formatted_upload_date(value: Any) -> str | None:
    raw = str(value or "").strip()
    if re.fullmatch(r"\d{8}", raw):
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    return None


def _yt_dlp_has_video(info: dict[str, Any]) -> bool:
    vcodec = str(info.get("vcodec") or "").casefold()
    video_ext = str(info.get("video_ext") or "").casefold()
    ext = str(info.get("ext") or "").casefold()
    return bool(
        info.get("url")
        and (
            vcodec not in {"", "none", "null"}
            or video_ext not in {"", "none"}
            or ext in {"mp4", "webm", "mov"}
        )
    )


def _yt_dlp_video_stream(info: dict[str, Any]) -> dict[str, Any] | None:
    """Return one downloadable video stream from a yt-dlp result.

    Meta extractors sometimes leave ``vcodec`` unset on the selected format
    even though ``video_ext=mp4`` and the URL is a usable combined MP4. Prefer
    an exposed SD/low-bitrate MP4 so short-lived CDN media stays within the
    analysis limit, then use the already-selected top-level MP4 as fallback.
    """
    formats = [
        item
        for item in info.get("formats") or []
        if isinstance(item, dict)
        and str(item.get("ext") or item.get("video_ext") or "").casefold() == "mp4"
        and _yt_dlp_has_video(item)
    ]
    if formats:
        def rank(item: dict[str, Any]) -> tuple[int, float]:
            format_id = str(item.get("format_id") or "").casefold()
            acodec = str(item.get("acodec") or "").casefold()
            combined = acodec not in {"", "none", "null"}
            try:
                bitrate = float(item.get("tbr") or 9_999_999)
            except (TypeError, ValueError):
                bitrate = 9_999_999
            if format_id == "sd":
                # Facebook's extractor may omit both codec fields for its
                # progressive SD stream even though it contains audio/video.
                return (0, bitrate)
            if combined:
                return (1, bitrate)
            if acodec in {"", "null"}:
                return (2, bitrate)
            return (3, bitrate)

        return min(formats, key=rank)

    direct_mp4 = (
        str(info.get("video_ext") or "").casefold() == "mp4"
        or str(info.get("ext") or "").casefold() == "mp4"
    )
    if direct_mp4 and _yt_dlp_has_video(info):
        return info
    return info if _yt_dlp_has_video(info) else None


async def _meta_public_fallback(url: str, platform: str) -> dict[str, Any]:
    """Read metadata and video exposed by a public social-media URL."""
    if yt_dlp is None:
        raise SocialContentUnavailableError(
            "Public Meta extraction requires yt-dlp. Install backend/requirements.txt and retry."
        )

    def extract() -> dict[str, Any]:
        options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "format": "best[ext=mp4]/best",
            "logger": _QuietYtDlpLogger(),
        }
        with yt_dlp.YoutubeDL(options) as downloader:
            extracted = downloader.extract_info(url, download=False)
        if not isinstance(extracted, dict):
            raise ValueError("yt-dlp returned no metadata")
        return extracted

    try:
        info = await asyncio.to_thread(extract)
    except Exception as exc:
        raise SocialContentUnavailableError(
            f"The public {platform} post could not be extracted. It may be private, deleted, age-restricted, login-gated, or blocked in this region."
        ) from exc

    selected = info
    entries = info.get("entries") or []
    if entries:
        selected = next(
            (
                entry
                for entry in entries
                if isinstance(entry, dict)
                and _yt_dlp_video_stream(entry) is not None
            ),
            next((entry for entry in entries if isinstance(entry, dict)), info),
        )

    def first_value(key: str) -> Any:
        return selected.get(key) or info.get(key)

    description = _plain(str(first_value("description") or ""), 5_000)
    extracted_title = _plain(str(first_value("title") or ""), 1_000)
    caption = description or extracted_title
    author = first_value("uploader") or first_value("channel")
    published_at = _formatted_upload_date(first_value("upload_date"))
    thumbnail = first_value("thumbnail")
    result = _result(
        platform,
        url,
        caption,
        str(author) if author else None,
        extracted_title if description and extracted_title != description else None,
        published_at,
        f"yt-dlp public {platform} extraction (live public metadata)",
        str(thumbnail) if thumbnail else None,
    )
    result["official_api_note"] = (
        f"TRUTHSCAN used yt-dlp to read metadata exposed by this public {platform} page. Public availability can change."
    )
    stream = _yt_dlp_video_stream(selected)
    if stream:
        result["_direct_video_url"] = str(stream["url"])
        if isinstance(stream.get("http_headers"), dict) and stream["http_headers"]:
            result["_direct_video_headers"] = {
                str(key): str(value)
                for key, value in stream["http_headers"].items()
                if key and value
            }
        else:
            inherited_headers = selected.get("http_headers") or info.get("http_headers")
            if isinstance(inherited_headers, dict):
                result["_direct_video_headers"] = {
                    str(key): str(value)
                    for key, value in inherited_headers.items()
                    if key and value
                }
    return result


async def _reddit_oembed(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    response = await client.get(
        "https://www.reddit.com/oembed", params={"url": url},
        headers={"User-Agent": "TRUTHSCAN/1.0 social link verifier"},
    )
    response.raise_for_status()
    data = response.json()
    result = _result(
        "Reddit", url, data.get("title", ""), data.get("author_name"),
        _plain(data.get("html")), None, "Reddit oEmbed (official live public post)",
        data.get("thumbnail_url"),
    )
    result.update({
        "official_api_access_used": True,
        "official_api_provider": "Reddit oEmbed",
        "official_api_note": (
            "Reddit supplied the public post through its official oEmbed service."
        ),
    })
    return result


def _reddit_image_url(post: dict[str, Any]) -> str | None:
    gallery = post.get("gallery_data") or {}
    metadata = post.get("media_metadata") or {}
    for item in gallery.get("items") or []:
        media_id = str(item.get("media_id") or "")
        source = (metadata.get(media_id) or {}).get("s") or {}
        candidate = html.unescape(str(source.get("u") or source.get("gif") or ""))
        if _trusted_reddit_image_url(candidate):
            return candidate

    destination = html.unescape(
        str(post.get("url_overridden_by_dest") or post.get("url") or "")
    )
    if _trusted_reddit_image_url(destination):
        return destination
    preview_images = ((post.get("preview") or {}).get("images") or [])
    for image in preview_images:
        source = image.get("source") or {}
        candidate = html.unescape(str(source.get("url") or ""))
        if _trusted_reddit_image_url(candidate):
            return candidate
    return None


def _reddit_video_url(post: dict[str, Any]) -> str | None:
    candidates = [post, *(post.get("crosspost_parent_list") or [])]
    for item in candidates:
        if not isinstance(item, dict):
            continue
        secure = item.get("secure_media") or {}
        media = item.get("media") or {}
        reddit_video = secure.get("reddit_video") or media.get("reddit_video") or {}
        fallback = html.unescape(str(reddit_video.get("fallback_url") or ""))
        if fallback.startswith("https://"):
            return fallback
    return None


async def _reddit_json(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    target = url
    parsed = urlparse(target)
    if (parsed.hostname or "").casefold().endswith("redd.it"):
        response = await client.get(target)
        response.raise_for_status()
        target = str(response.url)
        parsed = urlparse(target)
    path = parsed.path.rstrip("/")
    if not path.endswith(".json"):
        path += ".json"
    endpoint = f"https://www.reddit.com{path}"
    response = await client.get(
        endpoint,
        params={"raw_json": "1"},
        headers={
            "User-Agent": "TRUTHSCAN/1.0 public Reddit post verifier",
            "Accept": "application/json",
        },
    )
    response.raise_for_status()
    payload = response.json()
    listing = payload[0] if isinstance(payload, list) and payload else payload
    children = ((listing or {}).get("data") or {}).get("children") or []
    post = (children[0] or {}).get("data") if children else None
    if not isinstance(post, dict):
        raise ValueError("Reddit JSON returned no public post")
    title = _plain(str(post.get("title") or ""), 1_000)
    if len(title) < 5:
        raise ValueError("Reddit JSON returned no readable post title")
    selftext = _plain(str(post.get("selftext") or ""), 5_000)
    author = _plain(str(post.get("author") or ""), 200)
    subreddit = _plain(str(post.get("subreddit_name_prefixed") or ""), 100)
    if author and not author.startswith("u/"):
        author = f"u/{author}"
    if subreddit:
        author = f"{author} · {subreddit}" if author else subreddit
    created = post.get("created_utc")
    published_at = None
    try:
        published_at = datetime.fromtimestamp(float(created), tz=UTC).isoformat()
    except (TypeError, ValueError, OSError):
        pass
    thumbnail = html.unescape(str(post.get("thumbnail") or ""))
    if not thumbnail.startswith("http"):
        thumbnail = ""
    result = _result(
        "Reddit",
        url,
        title,
        author or None,
        selftext or None,
        published_at,
        "Reddit public JSON (official live post content)",
        thumbnail or None,
    )
    result.update({
        "official_api_access_used": True,
        "official_api_provider": "Reddit public JSON",
        "official_api_note": (
            "TRUTHSCAN retrieved the public post title, body, author, community, "
            "timestamp, and exposed Reddit-hosted media through Reddit's public JSON endpoint."
        ),
    })
    video_url = _reddit_video_url(post)
    image_url = _reddit_image_url(post)
    if video_url:
        result["_direct_video_url"] = video_url
        result["_direct_video_headers"] = {
            "User-Agent": BROWSER_USER_AGENT,
            "Referer": "https://www.reddit.com/",
        }
        result["content_media_kind"] = "video"
    elif image_url:
        result["_direct_image_url"] = image_url
        result["content_media_kind"] = "image"
    return result


async def _reddit(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    if _trusted_reddit_image_url(url):
        result = _result(
            "Reddit",
            url,
            "Image hosted on Reddit",
            None,
            None,
            None,
            "Direct Reddit-hosted public image",
            url,
        )
        result.update({
            "official_api_access_used": True,
            "official_api_provider": "Reddit media CDN",
            "official_api_note": (
                "TRUTHSCAN received a direct public Reddit-hosted image and analyzed "
                "its visible content before searching external evidence."
            ),
            "_direct_image_url": url,
            "content_media_kind": "image",
        })
        return result

    try:
        result = await _reddit_json(client, url)
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        result = await _reddit_oembed(client, url)
        result["official_api_note"] = (
            "Reddit's public JSON endpoint did not expose this post, so its official "
            "public oEmbed response was used instead."
        )

    # Reddit may block anonymous JSON by network while still exposing hosted
    # video publicly. yt-dlp provides a no-token media fallback in that case.
    if not result.get("_direct_video_url"):
        try:
            media = await _meta_public_fallback(url, "Reddit")
        except SocialContentUnavailableError:
            media = None
        if media and media.get("_direct_video_url"):
            result["_direct_video_url"] = media["_direct_video_url"]
            if media.get("_direct_video_headers"):
                result["_direct_video_headers"] = media["_direct_video_headers"]
            result["content_media_kind"] = "video"
            result["resolver"] += " + yt-dlp public Reddit media extraction"
            result["official_api_note"] += (
                " TRUTHSCAN also found publicly exposed Reddit video media for "
                "audio/frame analysis."
            )
        if (
            media
            and not result.get("thumbnail_url")
            and media.get("thumbnail_url")
        ):
            result["thumbnail_url"] = media["thumbnail_url"]
    return result


async def resolve_social_url(
    url: str,
    youtube_api_key: str,
    gemini_api_key: str,
    gemini_model: str,
    x_bearer_token: str,
    meta_access_token: str,
    meta_graph_version: str,
    meta_instagram_account_id: str,
    timeout: int,
) -> dict[str, Any] | None:
    platform = platform_for_url(url)
    if not platform:
        return None

    headers = {"User-Agent": "TRUTHSCAN/1.0 social link verifier"}
    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=True, headers=headers
    ) as client:
        try:
            if platform == "YouTube":
                result = await _youtube(client, url, youtube_api_key)
            elif platform == "TikTok":
                result = await _tiktok(client, url)
            elif platform == "X":
                result = await _x(client, url, x_bearer_token)
            elif platform == "Facebook":
                if meta_access_token:
                    try:
                        result = await _facebook_graph(
                            client, url, meta_access_token, meta_graph_version
                        )
                    except SocialContentUnavailableError:
                        result = await _meta_public_fallback(url, platform)
                        result["official_api_note"] = (
                            "The configured Meta Graph access could not read this Facebook URL. "
                            "TRUTHSCAN used yt-dlp to inspect the publicly exposed post instead."
                        )
                else:
                    result = await _meta_public_fallback(url, platform)
            elif platform == "Instagram":
                if meta_access_token:
                    try:
                        result = await _instagram_graph(
                            client,
                            url,
                            meta_access_token,
                            meta_graph_version,
                            meta_instagram_account_id,
                        )
                    except SocialContentUnavailableError:
                        result = await _meta_public_fallback(url, platform)
                        result["official_api_note"] = (
                            "The configured Instagram Graph access did not include this URL. "
                            "TRUTHSCAN used yt-dlp to inspect the publicly exposed post instead."
                        )
                else:
                    result = await _meta_public_fallback(url, platform)
            elif platform == "Reddit":
                result = await _reddit(client, url)
            else:
                return None
        except SocialContentUnavailableError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise SocialContentUnavailableError(
                f"The public {platform} post could not be read. It may be private, deleted, age-restricted, embedding-disabled, or blocked in this region."
            ) from exc

    direct_video_url = str(result.get("_direct_video_url") or "")
    direct_image_url = str(result.get("_direct_image_url") or "")
    direct_video_headers = result.get("_direct_video_headers")
    if not isinstance(direct_video_headers, dict):
        direct_video_headers = {}
    video_platform = platform == "YouTube" or bool(direct_video_url)
    uploaded_file: dict[str, Any] | None = None
    if video_platform and gemini_api_key:
        try:
            if platform == "YouTube":
                file_uri = url
                mime_type = "video/*"
            else:
                video_bytes, mime_type = await _download_public_video(
                    direct_video_url, timeout, direct_video_headers
                )
                uploaded_file = await _upload_gemini_video(
                    video_bytes, gemini_api_key, mime_type
                )
                file_uri = str(uploaded_file["uri"])
            result.update(
                await _gemini_video_analysis(
                    file_uri, gemini_api_key, gemini_model, mime_type
                )
            )
        except VideoAnalysisUnavailableError as exc:
            result["content_analysis_error"] = str(exc)
        except httpx.TimeoutException:
            result["content_analysis_error"] = (
                "Gemini video processing timed out. Retry with a shorter public clip or paste its transcript."
            )
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                detail = (
                    "Gemini rejected the configured credential or it lacks access "
                    "to video understanding or the Files API."
                )
            elif status == 413:
                detail = "Gemini rejected the uploaded video because it was too large."
            elif status == 429:
                detail = (
                    "Gemini video-analysis quota or rate limit was reached. "
                    "Retry later or review the Google project quota."
                )
            elif status == 400:
                detail = (
                    "Gemini rejected this video or upload. It may be restricted, "
                    "expired, or in an unsupported form."
                )
            elif status >= 500:
                detail = (
                    "Gemini's video service returned a temporary server error. "
                    "Retry this request later."
                )
            else:
                detail = f"Gemini video analysis failed with HTTP {status}."
            result["content_analysis_error"] = detail
        except (httpx.HTTPError, ValueError, KeyError, IndexError, json.JSONDecodeError):
            # Metadata still remains usable, but never imply audiovisual checks
            # completed when download, upload, or model output was unusable.
            result["content_analysis_error"] = (
                "Gemini returned an unusable video-analysis response. "
                "Retry or use a shorter public clip."
            )
        finally:
            if uploaded_file:
                await _delete_gemini_file(
                    str(uploaded_file.get("name") or ""), gemini_api_key
                )
    elif video_platform and not gemini_api_key:
        result["content_analysis_error"] = (
            "Video understanding is not configured, so the video's spoken audio "
            "and frames were not analyzed."
        )

    reddit_image_bytes: bytes | None = None
    reddit_image_mime = "image/jpeg"
    if direct_image_url and not video_platform and gemini_api_key:
        try:
            reddit_image_bytes, reddit_image_mime = await _download_public_image(
                direct_image_url, timeout
            )
            result.update(
                await _gemini_image_claim_analysis(
                    reddit_image_bytes,
                    reddit_image_mime,
                    gemini_api_key,
                    gemini_model
                )
            )
        except VideoAnalysisUnavailableError as exc:
            result["content_analysis_error"] = str(exc)
        except httpx.TimeoutException:
            result["content_analysis_error"] = (
                "Reddit image analysis timed out. Upload the image as a screenshot or retry."
            )
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            result["content_analysis_error"] = (
                "Gemini image-analysis access was rejected."
                if status in {401, 403}
                else "Gemini image-analysis quota was reached. Retry later."
                if status == 429
                else "The Reddit image could not be analyzed. Upload it as a screenshot instead."
            )
        except (httpx.HTTPError, ValueError, KeyError, IndexError, json.JSONDecodeError):
            result["content_analysis_error"] = (
                "The Reddit image returned an unusable analysis. Upload it as a screenshot instead."
            )
    elif direct_image_url and not video_platform and not gemini_api_key:
        try:
            reddit_image_bytes, reddit_image_mime = await _download_public_image(
                direct_image_url, timeout
            )
        except (VideoAnalysisUnavailableError, httpx.HTTPError) as exc:
            result["content_analysis_error"] = str(exc)
        else:
            result["content_analysis_error"] = (
                "Cloud image understanding is not configured; TRUTHSCAN attempted local OCR instead."
            )

    if (
        direct_image_url
        and not video_platform
        and reddit_image_bytes
        and not result.get("visual_content_analyzed")
    ):
        try:
            # Lazy import avoids a module cycle: verification imports social at
            # startup, while this local OCR fallback runs only after startup.
            from .verification import claim_candidates, image_ocr

            ocr_text, ocr_method = await image_ocr(
                reddit_image_bytes,
                "reddit-image",
                gemini_api_key="",
                gemini_model=gemini_model,
            )
            ocr_claims = claim_candidates(ocr_text)
            if ocr_claims:
                visible_lines = [
                    re.sub(r"\s+", " ", line).strip()
                    for line in ocr_text.splitlines()
                    if re.sub(r"\s+", " ", line).strip()
                ][:8]
                result.update({
                    "audiovisual_content_analyzed": False,
                    "visual_content_analyzed": True,
                    "content_media_kind": "image",
                    "content_analysis_provider": ocr_method,
                    "content_summary": "Readable text was extracted directly from the Reddit-hosted image for claim verification.",
                    "extracted_claims": ocr_claims[:5],
                    "visible_text": visible_lines,
                    "content_analysis_notes": (
                        "Semantic image interpretation was unavailable, so this result is limited to locally extracted visible text."
                    ),
                    "content_analysis_error": None,
                })
        except Exception:
            # Keep the earlier actionable image-analysis message when local OCR
            # cannot read enough text from a photo or graphic.
            pass

    # Direct CDN URLs are short-lived implementation details and must never be
    # exposed in the API response or persisted in verification history.
    result.pop("_direct_video_url", None)
    result.pop("_direct_video_headers", None)
    result.pop("_direct_image_url", None)

    if (
        len(result.get("title") or "") < 5
        and not result.get("audiovisual_content_analyzed")
        and not result.get("visual_content_analyzed")
    ):
        analysis_detail = _plain(str(result.get("content_analysis_error") or ""), 500)
        if analysis_detail:
            raise SocialContentUnavailableError(
                f"The {platform} link resolved, but it did not expose enough caption or title text to verify. Video analysis also could not complete: {analysis_detail} Upload a screenshot or paste the claim."
            )
        raise SocialContentUnavailableError(
            f"The {platform} link resolved, but it did not expose enough caption or title text to verify. Upload a screenshot or paste the claim."
        )
    return result
