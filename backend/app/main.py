from __future__ import annotations

import asyncio
import secrets
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import urlencode
from uuid import uuid4

import httpx
from fastapi import Cookie, FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, RedirectResponse

from .article_context import fetch_source_context
from .auth import (
    clean_name,
    hash_password,
    new_session_token,
    normalize_email,
    session_token_hash,
    verify_password,
)
from .config import PROJECT_DIR, settings
from .database import NewsRepository
from .mailer import email_delivery_configured, send_plain_email
from .models import (
    Article,
    ArticleContextResponse,
    AuthResponse,
    EmailRequest,
    HealthResponse,
    LoginRequest,
    NewsMeta,
    NewsResponse,
    RefreshResponse,
    RedditFeedResponse,
    ResetPasswordRequest,
    RumourOriginsResponse,
    SignupRequest,
    SourcesResponse,
    SourceStatus,
    UserPublic,
    VerificationRequest,
    VerifyEmailRequest,
    VerificationResponse,
)
from .provenance import FEED_DEBUNKED, feed_verdict
from .recency import LATEST_RUMOUR_DAYS, is_recent_rumour
from .reddit_feed import fetch_reddit_posts
from .rumour_origins import fetch_rumour_origins
from .service import NewsService
from .social import (
    PUBLIC_VIDEO_MAX_BYTES,
    SocialContentUnavailableError,
    VideoAnalysisUnavailableError,
    analyze_uploaded_video,
)
from .verification import (
    MAX_IMAGE_BYTES,
    OCRUnavailableError,
    VerificationInputError,
    VerificationService,
    image_ocr,
    paddle_ocr_available,
    tesseract_languages,
)

VERSION = "1.27.1"
repository = NewsRepository(settings.database_path)
news_service = NewsService(repository, settings)
verification_service = VerificationService(news_service)
verification_jobs: dict[str, dict[str, Any]] = {}
verification_job_tasks: set[asyncio.Task[Any]] = set()
rumour_origin_cache: dict[str, tuple[float, dict[str, Any]]] = {}
reddit_feed_cache: tuple[float, dict[str, Any]] | None = None
RUMOUR_ORIGIN_CACHE_SECONDS = 6 * 60 * 60
REDDIT_FEED_CACHE_SECONDS = 5 * 60
SESSION_COOKIE = "truthscan_session"
SESSION_DAYS = 30

app = FastAPI(
    title="TRUTHSCAN API",
    description="Live news aggregation and verification backend for TRUTHSCAN.",
    version=VERSION,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Admin-Key"],
)
app.add_middleware(GZipMiddleware, minimum_size=1_000, compresslevel=5)


def _article(row: dict) -> Article:
    enriched = dict(row)
    verdict, reason = feed_verdict(enriched)
    enriched["feed_verdict"] = verdict
    enriched["feed_verdict_reason"] = reason
    if verdict == FEED_DEBUNKED:
        enriched["fact_check_attribution"] = {
            "publisher": str(enriched.get("source") or "Named fact-checker"),
            "finding": "False, misleading, manipulated, or out-of-context wording identified in the attributed external review.",
            "review_date": enriched.get("published_at"),
            "url": str(enriched.get("url") or ""),
        }
    return Article.model_validate(enriched)


@app.get("/api/v1/ready", tags=["system"])
def readiness() -> dict[str, Any]:
    """Lightweight deployment probe with no subprocess or network work."""
    try:
        repository.count()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is not ready") from exc
    return {
        "status": "ready",
        "service": "truthscan-api",
        "version": VERSION,
        "timestamp": datetime.now(UTC).isoformat(),
    }


@app.get("/api/v1/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    try:
        count = repository.count()
        db_status = "connected"
        status = "ok"
    except Exception:
        count = 0
        db_status = "error"
        status = "degraded"
    tesseract_ocr_languages = tesseract_languages()
    paddle_available = paddle_ocr_available()
    ocr_languages = list(tesseract_ocr_languages)
    enabled_providers = news_service.enabled_providers()
    enabled_providers.append(
        "Reddit OAuth API"
        if settings.reddit_client_id and settings.reddit_client_secret
        else "Google News Reddit discovery fallback"
    )
    if email_delivery_configured(settings):
        enabled_providers.append("SMTP email verification and recovery")
    if paddle_available:
        enabled_providers.append("PaddleOCR (multilingual local OCR)")
        ocr_languages.extend(["multilingual", "latin", "devanagari"])
    elif "eng" in tesseract_ocr_languages:
        language_label = (
            "English + Hindi" if "hin" in tesseract_ocr_languages else "English"
        )
        enabled_providers.append(f"Tesseract OCR ({language_label})")
    if settings.gemini_api_key:
        enabled_providers.append("Gemini Vision OCR (weak-local-result fallback)")
        ocr_languages.append("gemini-auto")
    ocr_languages = sorted(set(ocr_languages))
    return HealthResponse(
        status=status,
        service="truthscan-api",
        version=VERSION,
        database=db_status,
        cached_articles=count,
        enabled_providers=enabled_providers,
        ocr_available=bool(
            paddle_available
            or "eng" in tesseract_ocr_languages
            or settings.gemini_api_key
        ),
        ocr_languages=ocr_languages,
        timestamp=datetime.now(UTC),
    )


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_DAYS * 86_400,
        httponly=True,
        secure=settings.environment.casefold() == "production",
        samesite="lax",
        path="/",
    )


def _public_user(user: dict[str, Any]) -> UserPublic:
    return UserPublic.model_validate(
        {key: user[key] for key in ("id", "name", "email", "email_verified", "created_at")}
    )


def _issue_session(response: Response, user_id: str) -> None:
    now = datetime.now(UTC)
    token, token_hash = new_session_token()
    repository.create_session(
        token_hash,
        user_id,
        now.isoformat(),
        (now + timedelta(days=SESSION_DAYS)).isoformat(),
    )
    _set_session_cookie(response, token)


def _rate_limit(
    request: Request,
    bucket: str,
    identity: str,
    limit: int,
    window_seconds: int,
    block_seconds: int,
) -> str:
    host = request.client.host if request.client else "unknown"
    key_hash = session_token_hash(f"{host}|{identity.casefold()}")
    allowed, retry_after = repository.consume_rate_limit(
        bucket, key_hash, int(time.time()), limit, window_seconds, block_seconds
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many authentication attempts. Try again later.",
            headers={"Retry-After": str(max(1, retry_after))},
        )
    return key_hash


def _base_url(request: Request) -> str:
    configured = settings.app_base_url.rstrip("/")
    if settings.environment.casefold() == "production" or "localhost" not in configured:
        return configured
    return str(request.base_url).rstrip("/")


def _create_action_token(user_id: str, purpose: str, minutes: int) -> str:
    token, token_hash = new_session_token()
    now = datetime.now(UTC)
    repository.create_auth_token(
        token_hash,
        user_id,
        purpose,
        now.isoformat(),
        (now + timedelta(minutes=minutes)).isoformat(),
    )
    return token


def _send_verification(user: dict[str, Any], request: Request) -> tuple[bool, str | None]:
    token = _create_action_token(user["id"], "email_verification", 24 * 60)
    url = f"{_base_url(request)}/?verify_email={token}"
    sent = False
    try:
        sent = send_plain_email(
            settings,
            user["email"],
            "Verify your TRUTHSCAN email",
            f"Hello {user['name']},\n\nVerify your email by opening this one-time link:\n{url}\n\nThe link expires in 24 hours.",
        )
    except Exception:
        sent = False
    development_url = url if settings.environment.casefold() == "development" else None
    return sent, development_url


@app.get("/api/v1/auth/providers", tags=["accounts"])
def auth_providers() -> dict[str, Any]:
    development = settings.environment.casefold() == "development"
    email_ready = email_delivery_configured(settings)
    return {
        "password_login": {"enabled": True},
        "google": {"enabled": bool(settings.google_oauth_client_id and settings.google_oauth_client_secret)},
        "meta": {"enabled": bool(settings.meta_oauth_app_id and settings.meta_oauth_app_secret)},
        "email_delivery": {"enabled": email_ready},
        "email_verification": {
            "enabled": True,
            "delivery_ready": email_ready,
        },
        "development_links": development,
        "production_ready": bool(email_ready or development),
    }


@app.post("/api/v1/auth/signup", response_model=AuthResponse, tags=["accounts"])
def signup(
    payload: SignupRequest,
    response: Response,
    http_request: Request,
) -> AuthResponse:
    try:
        name = clean_name(payload.name)
        email = normalize_email(payload.email)
        password_hash = hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _rate_limit(http_request, "signup", email, 5, 3_600, 3_600)
    created_at = datetime.now(UTC)
    user_id = uuid4().hex
    try:
        user = repository.create_user(
            user_id, name, email, password_hash, created_at.isoformat(), False
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists. Sign in instead.",
        ) from exc
    _issue_session(response, user_id)
    sent, action_url = _send_verification(user, http_request)
    if sent:
        message = "Account created. Check your email to verify the address."
    elif action_url:
        message = "Account created. Email delivery is unavailable; use the development verification link."
    else:
        message = "Account created. Verification email could not be delivered; use Resend after email delivery is configured."
    return AuthResponse(
        user=_public_user(user),
        message=message,
        action_url=action_url,
        requires_email_verification=True,
    )


@app.post("/api/v1/auth/login", response_model=AuthResponse, tags=["accounts"])
def login(
    payload: LoginRequest,
    response: Response,
    http_request: Request,
) -> AuthResponse:
    try:
        email = normalize_email(payload.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rate_key = _rate_limit(http_request, "login", email, 10, 900, 900)
    user = repository.user_by_email(email)
    if not user or not verify_password(payload.password, user.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Incorrect email or password.")
    repository.clear_rate_limit("login", rate_key)
    _issue_session(response, user["id"])
    return AuthResponse(
        user=_public_user(user),
        message="Signed in successfully.",
        requires_email_verification=not bool(user.get("email_verified")),
    )


@app.get("/api/v1/auth/me", response_model=UserPublic, tags=["accounts"])
def current_user(
    truthscan_session: str | None = Cookie(default=None),
) -> UserPublic:
    if not truthscan_session:
        raise HTTPException(status_code=401, detail="Not signed in")
    user = repository.user_by_session(
        session_token_hash(truthscan_session), datetime.now(UTC).isoformat()
    )
    if not user:
        raise HTTPException(status_code=401, detail="Session expired or invalid")
    return _public_user(user)


@app.post("/api/v1/auth/verify-email", response_model=AuthResponse, tags=["accounts"])
def verify_email(payload: VerifyEmailRequest, response: Response) -> AuthResponse:
    now = datetime.now(UTC).isoformat()
    user = repository.consume_auth_token(
        session_token_hash(payload.token), "email_verification", now
    )
    if not user:
        raise HTTPException(status_code=400, detail="Verification link is invalid or expired.")
    repository.mark_email_verified(user["id"])
    user["email_verified"] = 1
    _issue_session(response, user["id"])
    return AuthResponse(
        user=_public_user(user),
        message="Email verified successfully.",
        requires_email_verification=False,
    )


@app.post("/api/v1/auth/resend-verification", tags=["accounts"])
def resend_verification(
    payload: EmailRequest,
    http_request: Request,
) -> dict[str, Any]:
    try:
        email = normalize_email(payload.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _rate_limit(http_request, "resend_verification", email, 4, 3_600, 3_600)
    user = repository.user_by_email(email)
    action_url = None
    if user and not user.get("email_verified"):
        _, action_url = _send_verification(user, http_request)
    return {
        "message": "If the account exists and is unverified, a new verification link has been prepared.",
        "action_url": action_url,
    }


@app.post("/api/v1/auth/forgot-password", tags=["accounts"])
def forgot_password(
    payload: EmailRequest,
    http_request: Request,
) -> dict[str, Any]:
    try:
        email = normalize_email(payload.email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _rate_limit(http_request, "forgot_password", email, 5, 3_600, 3_600)
    user = repository.user_by_email(email)
    action_url = None
    if user:
        token = _create_action_token(user["id"], "password_reset", 30)
        url = f"{_base_url(http_request)}/?reset_password={token}"
        try:
            send_plain_email(
                settings,
                user["email"],
                "Reset your TRUTHSCAN password",
                f"Hello {user['name']},\n\nReset your password using this one-time link:\n{url}\n\nThe link expires in 30 minutes. If you did not request this, ignore the email.",
            )
        except Exception:
            pass
        if settings.environment.casefold() == "development":
            action_url = url
    return {
        "message": "If an account exists for that email, a password-reset link has been prepared.",
        "action_url": action_url,
    }


@app.post("/api/v1/auth/reset-password", tags=["accounts"])
def reset_password(
    payload: ResetPasswordRequest,
    http_request: Request,
) -> dict[str, str]:
    _rate_limit(http_request, "reset_password", payload.token, 8, 900, 900)
    user = repository.consume_auth_token(
        session_token_hash(payload.token),
        "password_reset",
        datetime.now(UTC).isoformat(),
    )
    if not user:
        raise HTTPException(status_code=400, detail="Password-reset link is invalid or expired.")
    try:
        password_hash = hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    repository.update_password(user["id"], password_hash)
    return {"message": "Password reset successfully. Sign in with the new password."}


@app.post("/api/v1/auth/logout", tags=["accounts"])
def logout(
    response: Response,
    truthscan_session: str | None = Cookie(default=None),
) -> dict[str, str]:
    if truthscan_session:
        repository.delete_session(session_token_hash(truthscan_session))
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="lax")
    return {"message": "Signed out"}


def _oauth_redirect_uri(request: Request, provider: str) -> str:
    return f"{_base_url(request)}/api/v1/auth/oauth/{provider}/callback"


def _oauth_start_response(request: Request, provider: str) -> RedirectResponse:
    if provider == "google":
        if not (settings.google_oauth_client_id and settings.google_oauth_client_secret):
            raise HTTPException(status_code=503, detail="Google sign-in is not configured.")
        query = urlencode({
            "client_id": settings.google_oauth_client_id,
            "redirect_uri": _oauth_redirect_uri(request, provider),
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "online",
            "prompt": "select_account",
        })
        authorize_url = f"https://accounts.google.com/o/oauth2/v2/auth?{query}"
    elif provider == "meta":
        if not (settings.meta_oauth_app_id and settings.meta_oauth_app_secret):
            raise HTTPException(status_code=503, detail="Meta sign-in is not configured.")
        query = urlencode({
            "client_id": settings.meta_oauth_app_id,
            "redirect_uri": _oauth_redirect_uri(request, provider),
            "response_type": "code",
            "scope": "email,public_profile",
        })
        authorize_url = f"https://www.facebook.com/{settings.meta_graph_version}/dialog/oauth?{query}"
    else:
        raise HTTPException(status_code=404, detail="Unknown OAuth provider")
    state, state_hash = new_session_token()
    repository.create_oauth_state(
        state_hash,
        provider,
        (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
    )
    separator = "&" if "?" in authorize_url else "?"
    response = RedirectResponse(f"{authorize_url}{separator}state={state}", status_code=302)
    response.set_cookie(
        "truthscan_oauth_state",
        state,
        max_age=600,
        httponly=True,
        secure=settings.environment.casefold() == "production",
        samesite="lax",
        path="/api/v1/auth/oauth",
    )
    return response


@app.get("/api/v1/auth/oauth/{provider}/start", tags=["accounts"])
def oauth_start(provider: Literal["google", "meta"], request: Request) -> RedirectResponse:
    _rate_limit(request, f"oauth_{provider}", provider, 20, 900, 900)
    return _oauth_start_response(request, provider)


def _oauth_user(provider: str, subject: str, name: str, email: str) -> dict[str, Any]:
    existing = repository.user_by_oauth(provider, subject)
    if existing:
        return existing
    normalized = normalize_email(email)
    existing = repository.user_by_email(normalized)
    now = datetime.now(UTC).isoformat()
    if existing:
        repository.mark_email_verified(existing["id"])
        repository.link_oauth_account(provider, subject, existing["id"], now)
        existing["email_verified"] = 1
        return existing
    display_name = name.strip() or normalized.split("@", 1)[0]
    if len(display_name) < 2:
        display_name = "TRUTHSCAN user"
    user = repository.create_user(
        uuid4().hex,
        clean_name(display_name),
        normalized,
        "!oauth-only",
        now,
        True,
    )
    repository.link_oauth_account(provider, subject, user["id"], now)
    return user


async def _oauth_callback_impl(
    provider: str,
    request: Request,
    code: str,
    state: str,
    state_cookie: str | None,
) -> RedirectResponse:
    if not state_cookie or not secrets.compare_digest(state, state_cookie):
        return RedirectResponse("/?auth_error=oauth_state", status_code=302)
    if not repository.consume_oauth_state(
        session_token_hash(state), provider, datetime.now(UTC).isoformat()
    ):
        return RedirectResponse("/?auth_error=oauth_expired", status_code=302)
    redirect_uri = _oauth_redirect_uri(request, provider)
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            if provider == "google":
                token_response = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "code": code,
                        "client_id": settings.google_oauth_client_id,
                        "client_secret": settings.google_oauth_client_secret,
                        "redirect_uri": redirect_uri,
                        "grant_type": "authorization_code",
                    },
                )
                token_response.raise_for_status()
                access_token = token_response.json().get("access_token")
                profile_response = await client.get(
                    "https://openidconnect.googleapis.com/v1/userinfo",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            else:
                token_response = await client.get(
                    f"https://graph.facebook.com/{settings.meta_graph_version}/oauth/access_token",
                    params={
                        "client_id": settings.meta_oauth_app_id,
                        "client_secret": settings.meta_oauth_app_secret,
                        "redirect_uri": redirect_uri,
                        "code": code,
                    },
                )
                token_response.raise_for_status()
                access_token = token_response.json().get("access_token")
                profile_response = await client.get(
                    f"https://graph.facebook.com/{settings.meta_graph_version}/me",
                    params={"fields": "id,name,email"},
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            profile_response.raise_for_status()
            profile = profile_response.json()
        subject = str(profile.get("sub") or profile.get("id") or "")
        email = str(profile.get("email") or "")
        name = str(profile.get("name") or "")
        if provider == "google" and profile.get("email_verified") is not True:
            raise ValueError("Google did not return a verified email")
        if not subject or not email:
            raise ValueError("OAuth provider did not return a usable email identity")
        user = _oauth_user(provider, subject, name, email)
    except Exception:
        return RedirectResponse("/?auth_error=oauth_failed", status_code=302)
    response = RedirectResponse("/?auth=success", status_code=302)
    _issue_session(response, user["id"])
    response.delete_cookie("truthscan_oauth_state", path="/api/v1/auth/oauth")
    return response


@app.get("/api/v1/auth/oauth/google/callback", tags=["accounts"])
async def google_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    truthscan_oauth_state: str | None = Cookie(default=None),
) -> RedirectResponse:
    if error or not code or not state:
        return RedirectResponse("/?auth_error=oauth_failed", status_code=302)
    return await _oauth_callback_impl("google", request, code, state, truthscan_oauth_state)


@app.get("/api/v1/auth/oauth/meta/callback", tags=["accounts"])
async def meta_oauth_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    truthscan_oauth_state: str | None = Cookie(default=None),
) -> RedirectResponse:
    if error or not code or not state:
        return RedirectResponse("/?auth_error=oauth_failed", status_code=302)
    return await _oauth_callback_impl("meta", request, code, state, truthscan_oauth_state)


@app.get("/api/v1/sources", response_model=SourcesResponse, tags=["news"])
def sources() -> SourcesResponse:
    items = [SourceStatus.model_validate(item) for item in news_service.source_status()]
    return SourcesResponse(sources=items, count=len(items))


def _parse_reddit_groups(raw: str | None) -> set[str]:
    if not raw:
        return set()
    aliases = {"verification": "Verification", "india": "India", "world": "World"}
    values: set[str] = set()
    for part in raw.split(","):
        value = aliases.get(part.strip().casefold())
        if not value:
            raise HTTPException(
                status_code=422,
                detail="Reddit groups must be Verification, India, or World.",
            )
        values.add(value)
    return values


@app.get("/api/v1/reddit/posts", response_model=RedditFeedResponse, tags=["reddit"])
async def reddit_posts(
    group: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=45, ge=1, le=100),
    refresh: bool = Query(default=False),
) -> RedditFeedResponse:
    """Return current Reddit posts without automatically verifying their claims.

    OAuth app credentials enable direct subreddit listings. Otherwise the route
    honestly falls back to current Reddit pages discovered in Google News.
    """
    global reddit_feed_cache
    selected_groups = _parse_reddit_groups(group)
    cached = reddit_feed_cache
    if refresh or not cached or time.time() - cached[0] >= REDDIT_FEED_CACHE_SECONDS:
        payload = await fetch_reddit_posts(
            client_id=settings.reddit_client_id,
            client_secret=settings.reddit_client_secret,
            user_agent=settings.reddit_user_agent,
            limit=100,
            timeout=settings.request_timeout_seconds,
        )
        reddit_feed_cache = (time.time(), payload)
    else:
        payload = cached[1]

    posts = payload.get("posts", [])
    if selected_groups:
        posts = [item for item in posts if item.get("group") in selected_groups]
    response_payload = {
        **payload,
        "posts": posts[:limit],
    }
    return RedditFeedResponse.model_validate(response_payload)


@app.get("/api/v1/news", response_model=NewsResponse, tags=["news"])
async def list_news(
    q: str | None = Query(default=None, max_length=1000),
    category: str | None = Query(default=None, max_length=40),
    sort: Literal["newest", "trending", "relevant"] = "newest",
    limit: int = Query(default=40, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
) -> NewsResponse:
    rows, refresh = await news_service.list_articles(
        query=q, category=category, sort=sort, limit=limit, offset=offset
    )
    refreshed_at = refresh.get("refreshed_at")
    return NewsResponse(
        articles=[_article(row) for row in rows],
        meta=NewsMeta(
            count=len(rows),
            query=q,
            category=category,
            sort=sort,
            live=True,
            cached=bool(refresh.get("cached")),
            refreshed_at=refreshed_at,
            warnings=refresh.get("warnings", [])[:5],
            best_count=sum(1 for row in rows if row.get("match_type") == "best"),
            related_count=sum(1 for row in rows if row.get("match_type") == "related"),
        ),
    )


@app.get("/api/v1/news/trending", response_model=NewsResponse, tags=["news"])
async def trending_news(
    category: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=20, ge=1, le=100),
) -> NewsResponse:
    rows, refresh = await news_service.list_articles(
        query=None, category=category, sort="trending", limit=limit, offset=0
    )
    return NewsResponse(
        articles=[_article(row) for row in rows],
        meta=NewsMeta(
            count=len(rows), category=category, sort="trending", live=True,
            cached=bool(refresh.get("cached")),
            refreshed_at=refresh.get("refreshed_at"),
            warnings=refresh.get("warnings", [])[:5],
        ),
    )


@app.get("/api/v1/rumours", response_model=NewsResponse, tags=["fact-checks"])
async def recent_rumours(
    limit: int = Query(default=60, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
) -> NewsResponse:
    # Fetch a larger newest-first window, then apply the strict publication
    # cutoff before pagination. Fetched-at time is deliberately not used as a
    # substitute because rediscovering an old URL does not make its rumour new.
    candidates, refresh = await news_service.list_articles(
        query=None,
        category="Fact Check",
        sort="newest",
        limit=min(1_000, max(300, offset + limit)),
        offset=0,
    )
    recent = [
        row for row in candidates if is_recent_rumour(row.get("published_at"))
    ]
    rows = recent[offset : offset + limit]
    return NewsResponse(
        articles=[_article(row) for row in rows],
        meta=NewsMeta(
            count=len(rows),
            category="Fact Check",
            sort="newest",
            live=True,
            cached=bool(refresh.get("cached")),
            refreshed_at=refresh.get("refreshed_at"),
            warnings=refresh.get("warnings", [])[:10],
            recency_days=LATEST_RUMOUR_DAYS,
        ),
    )


@app.get(
    "/api/v1/rumours/{article_id}/origins",
    response_model=RumourOriginsResponse,
    tags=["fact-checks"],
)
async def rumour_origins(article_id: str) -> RumourOriginsResponse:
    """Trace public circulation links cited by the selected fact-check page.

    A cited post is not automatically the true first upload or the creator of a
    rumour. The earliest label is used only when a public timestamp can be
    verified among the links exposed by that review.
    """
    row = repository.get(article_id)
    if not row or str(row.get("category") or "").casefold() != "fact check":
        raise HTTPException(status_code=404, detail="Fact-check review not found")

    cached = rumour_origin_cache.get(article_id)
    if cached and time.time() - cached[0] < RUMOUR_ORIGIN_CACHE_SECONDS:
        return RumourOriginsResponse.model_validate(cached[1])

    try:
        traced = await fetch_rumour_origins(
            str(row.get("url") or ""),
            str(row.get("headline") or "Reviewed circulating claim"),
            settings.request_timeout_seconds,
        )
    except Exception:
        traced = {
            "claim_text": str(row.get("headline") or "Reviewed circulating claim"),
            "claim_basis": "review_headline",
            "cited_sources": [],
            "earliest_public_copy": None,
            "resolved_review_url": str(row.get("url") or ""),
        }

    cited_sources = traced.get("cited_sources") or []
    earliest = traced.get("earliest_public_copy")
    if cited_sources:
        status = "sources_found"
        note = (
            "These are public sources linked by the fact-check article. The earliest item is the earliest timestamped copy found among those cited links; it is not proof of the first uploader or creator."
            if earliest
            else "Public circulation sources were linked by the fact-check article, but none exposed a reliable public timestamp. They are cited copies, not proven first uploads."
        )
    else:
        status = "not_publicly_traceable"
        note = (
            "No safe public origin link was exposed by this fact-check page. The reviewed claim is retained, but TRUTHSCAN does not guess the uploader or convert an unsupported attribution into an origin."
        )

    payload = {
        "article_id": article_id,
        "review_publisher": str(row.get("source") or "Fact-check publisher"),
        "review_url": str(traced.get("resolved_review_url") or row.get("url") or ""),
        "claim_text": str(traced.get("claim_text") or row.get("headline") or "Reviewed circulating claim"),
        "claim_basis": traced.get("claim_basis") or "review_headline",
        "status": status,
        "cited_sources": cited_sources,
        "earliest_public_copy": earliest,
        "note": note,
    }
    rumour_origin_cache[article_id] = (time.time(), payload)
    return RumourOriginsResponse.model_validate(payload)


@app.post("/api/v1/rumours/refresh", response_model=RefreshResponse, tags=["fact-checks"])
async def refresh_rumours() -> RefreshResponse:
    result = await news_service.refresh(category="Fact Check", force=True)
    return RefreshResponse(
        fetched=result["fetched"],
        stored=result["stored"],
        new_items=result.get("new_items", 0),
        updated_items=result.get("updated_items", 0),
        warnings=result["warnings"],
        refreshed_at=result["refreshed_at"],
    )


@app.get(
    "/api/v1/news/{article_id}/context",
    response_model=ArticleContextResponse,
    tags=["news"],
)
async def article_source_context(article_id: str) -> ArticleContextResponse:
    row = repository.get(article_id)
    if not row:
        raise HTTPException(status_code=404, detail="Article not found")

    page: dict[str, Any] = {}
    try:
        page = await fetch_source_context(str(row.get("url") or ""))
    except Exception:
        # Publisher blocking, paywalls, or temporary network errors should not
        # remove the feed-supplied information already stored for this source.
        page = {}

    page_paragraphs = [
        str(paragraph).strip()
        for paragraph in page.get("paragraphs", [])
        if str(paragraph).strip()
    ]
    feed_summary = str(row.get("description") or "").strip()
    headline = str(page.get("headline") or row["headline"]).strip()
    source = str(row["source"])
    author = str(page.get("author") or row.get("author") or "").strip()
    published = str(page.get("published_at") or row.get("published_at") or "").strip()
    section = str(page.get("section") or row.get("category") or "News").strip()
    provider_labels = {
        "publisher_rss": "the publisher's RSS feed",
        "google_news_rss": "Google News RSS discovery",
        "gnews_api": "the GNews API adapter",
        "newsapi": "the NewsAPI adapter",
    }
    provider = provider_labels.get(str(row.get("provider") or ""), "the connected news feed")
    metadata_summary = (
        f"{source} published this {section} item"
        + (f" under the byline of {author}" if author else "")
        + (f" at {published}" if published else "")
        + f" with the headline “{headline}.” TRUTHSCAN received the source record through {provider}. "
        + "This paragraph summarizes the available publication metadata from the same source."
    )

    retrieval = "publisher_page" if page_paragraphs else "feed_summary"
    paragraphs = list(page_paragraphs[:4])
    if not paragraphs:
        paragraphs.append(
            feed_summary
            or f"{source} published a report titled “{headline}.” The source feed did not provide a longer event summary."
        )
    elif feed_summary and len(paragraphs) < 4:
        normalized_summary = " ".join(feed_summary.casefold().split())
        if not any(normalized_summary in " ".join(item.casefold().split()) for item in paragraphs):
            paragraphs.append(feed_summary)
    if len(paragraphs) < 2:
        paragraphs.append(metadata_summary)

    note = (
        f"These paragraphs were retrieved only from {source}'s article page and feed metadata; no other publisher was used."
        if retrieval == "publisher_page"
        else f"{source}'s page did not expose additional readable context, so TRUTHSCAN prepared at least one readable summary paragraph from that publisher's feed and publication metadata only."
    )
    return ArticleContextResponse(
        article_id=article_id,
        source=source,
        headline=headline,
        paragraphs=paragraphs,
        author=author or None,
        published_at=published or None,
        modified_at=page.get("modified_at") or None,
        section=section or None,
        keywords=[str(item) for item in page.get("keywords", []) if str(item).strip()],
        retrieval=retrieval,
        note=note,
    )


@app.get("/api/v1/news/{article_id}", response_model=Article, tags=["news"])
def article_detail(article_id: str) -> Article:
    row = repository.get(article_id)
    if not row:
        raise HTTPException(status_code=404, detail="Article not found")
    return _article(row)


async def _verify_text_request(
    request: VerificationRequest,
    progress: Callable[[str], None] | None = None,
) -> VerificationResponse:
    try:
        result = await verification_service.verify(
            text=request.source_url or request.text,
            input_type="text",
            extracted_text=request.text if request.source_url else None,
            extraction_method="Submitted text" if not request.source_url else "Public page title",
            progress=progress,
        )
        return VerificationResponse.model_validate(result)
    except VerificationInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SocialContentUnavailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (httpx.HTTPError, OSError) as exc:
        raise HTTPException(
            status_code=422,
            detail="The supplied URL could not be read. Paste its headline or claim instead.",
        ) from exc


@app.post("/api/v1/verify/text", response_model=VerificationResponse, tags=["verification"])
async def verify_text(request: VerificationRequest) -> VerificationResponse:
    return await _verify_text_request(request)


async def _run_verification_job(job_id: str, request: VerificationRequest) -> None:
    job = verification_jobs[job_id]
    job["status"] = "running"
    is_link = request.text.strip().casefold().startswith(("http://", "https://"))
    job["stage"] = (
        "Connecting to the public link and retrieving available content"
        if is_link
        else "Extracting the main claim and preparing evidence searches"
    )

    def update_progress(stage: str) -> None:
        job["stage"] = stage
        job["updated_at"] = datetime.now(UTC).isoformat()

    try:
        response = await _verify_text_request(request, progress=update_progress)
        job["status"] = "completed"
        job["stage"] = "Completed"
        job["result"] = response.model_dump(mode="json")
    except HTTPException as exc:
        job["status"] = "failed"
        job["stage"] = "Failed"
        job["error"] = str(exc.detail)
        job["http_status"] = exc.status_code
    except Exception:
        job["status"] = "failed"
        job["stage"] = "Failed"
        job["error"] = "Verification failed unexpectedly. Retry the request."
        job["http_status"] = 500
    finally:
        job["updated_at"] = datetime.now(UTC).isoformat()


def _prune_verification_jobs() -> None:
    cutoff = time.time() - 3_600
    stale = [
        job_id for job_id, job in verification_jobs.items()
        if job.get("created_epoch", 0) < cutoff and job.get("status") in {"completed", "failed"}
    ]
    for job_id in stale:
        verification_jobs.pop(job_id, None)


@app.post("/api/v1/verify/jobs", tags=["verification"])
async def create_verification_job(request: VerificationRequest) -> dict[str, Any]:
    _prune_verification_jobs()
    job_id = uuid4().hex
    verification_jobs[job_id] = {
        "id": job_id,
        "status": "queued",
        "stage": "Queued",
        "result": None,
        "error": None,
        "http_status": None,
        "created_epoch": time.time(),
        "created_at": datetime.now(UTC).isoformat(),
        "updated_at": datetime.now(UTC).isoformat(),
    }
    task = asyncio.create_task(_run_verification_job(job_id, request))
    verification_job_tasks.add(task)
    task.add_done_callback(verification_job_tasks.discard)
    return {"id": job_id, "status": "queued", "stage": "Queued"}


@app.get("/api/v1/verify/jobs/{job_id}", tags=["verification"])
async def get_verification_job(job_id: str) -> dict[str, Any]:
    job = verification_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Verification job not found or expired")
    return {key: value for key, value in job.items() if key != "created_epoch"}


@app.post(
    "/api/v1/verify/article/{article_id}",
    response_model=VerificationResponse,
    tags=["verification"],
)
async def verify_article(article_id: str) -> VerificationResponse:
    row = repository.get(article_id)
    if not row:
        raise HTTPException(status_code=404, detail="Article not found")
    # Use the headline as the search claim; a longer feed description can
    # otherwise overpower it during claim selection. Preserve the original
    # article as guaranteed provenance in the report.
    result = await verification_service.verify(
        text=row["headline"],
        input_type="article",
        seed_article=row,
    )
    return VerificationResponse.model_validate(result)


@app.post("/api/v1/verify/image", response_model=VerificationResponse, tags=["verification"])
async def verify_image(
    image: UploadFile = File(...),
    claim: str = Form(default="", max_length=2_000),
) -> VerificationResponse:
    if image.content_type and not image.content_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="Upload a PNG, JPEG, WebP, TIFF, or BMP image.")
    content = await image.read(MAX_IMAGE_BYTES + 1)
    try:
        extracted, method = await image_ocr(
            content,
            image.filename,
            gemini_api_key=settings.gemini_api_key,
            gemini_model=settings.gemini_model,
        )
    except OCRUnavailableError as exc:
        if not claim.strip():
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        extracted, method = "", "Manual headline fallback"
    except VerificationInputError as exc:
        if not claim.strip():
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        extracted, method = "", "Manual headline fallback"
    text = claim.strip() or extracted
    try:
        result = await verification_service.verify(
            text=text,
            input_type="image",
            extracted_text=extracted or claim.strip(),
            extraction_method=method,
        )
        return VerificationResponse.model_validate(result)
    except VerificationInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/verify/video", response_model=VerificationResponse, tags=["verification"])
async def verify_video(
    video: UploadFile = File(...),
    claim: str = Form(default="", max_length=2_000),
) -> VerificationResponse:
    filename = Path(video.filename or "uploaded-video").name[:200]
    content_type = str(video.content_type or "application/octet-stream")
    if content_type and not (
        content_type.startswith("video/")
        or content_type == "application/octet-stream"
    ):
        raise HTTPException(
            status_code=415,
            detail="Upload an MP4, WebM, MOV, MKV, MPEG, or MPG video.",
        )
    content = await video.read(PUBLIC_VIDEO_MAX_BYTES + 1)
    try:
        analysis = await analyze_uploaded_video(
            content,
            filename,
            content_type,
            settings.gemini_api_key,
            settings.gemini_model,
        )
    except VideoAnalysisUnavailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=504,
            detail="Video analysis timed out. Upload a shorter clip or paste its main claim.",
        ) from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        detail = (
            "Gemini rejected the video-analysis credential or Files API access."
            if status in {401, 403}
            else "Gemini video-analysis quota was reached. Retry later."
            if status == 429
            else "Gemini rejected this video. Compress it or try MP4/WebM."
            if status in {400, 413}
            else "Gemini video analysis is temporarily unavailable. Retry later."
        )
        raise HTTPException(status_code=422, detail=detail) from exc
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        raise HTTPException(
            status_code=422,
            detail="The uploaded video could not be analyzed. Try a shorter MP4/WebM clip.",
        ) from exc

    video_claims = [
        str(item).strip()
        for item in analysis.get("extracted_claims") or []
        if str(item).strip()
    ][:5]
    summary = str(analysis.get("content_summary") or "").strip()
    submitted_claim = claim.strip()
    candidate_claims = [submitted_claim, *video_claims] if submitted_claim else video_claims
    central_text = submitted_claim or (video_claims[0] if video_claims else summary)
    if len(central_text) < 5:
        raise HTTPException(
            status_code=422,
            detail="The video was processed but no checkable spoken or visible claim was found. Try a clearer clip or type the claim.",
        )
    extracted_parts = [*video_claims]
    if summary:
        extracted_parts.append(f"Summary: {summary}")
    visible_text = [
        str(item).strip()
        for item in analysis.get("visible_text") or []
        if str(item).strip()
    ][:8]
    if visible_text:
        extracted_parts.append("Visible text: " + " | ".join(visible_text))
    media_context = {
        "kind": "uploaded_video",
        "filename": filename,
        "mime_type": content_type,
        "audiovisual_content_analyzed": True,
        "content_analysis_provider": analysis.get("content_analysis_provider") or "Google Gemini video understanding",
        "content_summary": summary or None,
        "extracted_claims": video_claims,
        "visible_text": visible_text,
        "content_analysis_notes": analysis.get("content_analysis_notes"),
    }
    result = await verification_service.verify(
        text=central_text,
        input_type="video",
        extracted_text="\n".join(extracted_parts) or central_text,
        extraction_method=str(media_context["content_analysis_provider"]),
        candidate_claims=candidate_claims,
        media_context=media_context,
    )
    return VerificationResponse.model_validate(result)


@app.post("/api/v1/news/refresh", response_model=RefreshResponse, tags=["news"])
async def refresh_news(
    x_admin_key: str | None = Header(default=None),
) -> RefreshResponse:
    if settings.admin_key and x_admin_key != settings.admin_key:
        raise HTTPException(status_code=401, detail="Invalid admin key")
    result = await news_service.refresh(force=True)
    return RefreshResponse(
        fetched=result["fetched"],
        stored=result["stored"],
        new_items=result.get("new_items", 0),
        updated_items=result.get("updated_items", 0),
        warnings=result["warnings"],
        refreshed_at=result["refreshed_at"],
    )


# Serve the existing frontend and API from one origin. This keeps API keys on
# the server and avoids browser CORS/proxy problems in local and hosted use.
ASSETS = {"index.html", "styles.css", "data.js", "app.js"}
FRONTEND_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
FRONTEND_NO_CACHE_HEADERS = {
    **FRONTEND_SECURITY_HEADERS,
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}
FRONTEND_ASSET_HEADERS = {
    **FRONTEND_SECURITY_HEADERS,
    "Cache-Control": "public, max-age=31536000, immutable",
}


@app.get("/", include_in_schema=False)
def frontend_index() -> FileResponse:
    return FileResponse(PROJECT_DIR / "index.html", headers=FRONTEND_NO_CACHE_HEADERS)


@app.get("/{asset_path:path}", include_in_schema=False)
def frontend_assets(asset_path: str, request: Request) -> FileResponse:
    if asset_path in ASSETS:
        path = PROJECT_DIR / asset_path
        if path.is_file():
            versioned_asset = request.query_params.get("v") == VERSION
            headers = (
                FRONTEND_ASSET_HEADERS
                if asset_path != "index.html" and versioned_asset
                else FRONTEND_NO_CACHE_HEADERS
            )
            return FileResponse(path, headers=headers)
    # The UI is a client-side SPA; unknown non-API paths return the shell.
    if not asset_path.startswith("api/"):
        return FileResponse(PROJECT_DIR / "index.html", headers=FRONTEND_NO_CACHE_HEADERS)
    raise HTTPException(status_code=404, detail="Not found")
