"""Image processing utilities for MCP PostgreSQL Server.

Provides functions for downloading images from URLs, decoding base64 data,
validating image types via magic bytes, and saving to Django media folders.

These utilities are used by the pg_upload_image MCP tool to handle image
acquisition before database INSERT operations.
"""

import base64
import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Optional, Tuple

import filetype
import httpx

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Django integration (lazy initialization)
# ---------------------------------------------------------------------------

_django_initialized = False


def init_django() -> None:
    """Initialize Django for VersatileImageField warming.

    Lazy initialization - only called when warming is needed.
    Safe to call multiple times.
    """
    global _django_initialized
    if _django_initialized:
        return

    # Add the Django project to path
    # images.py location: explore-nepali-api/mcp-postgres/mcp_postgres/images.py
    # Need to go up 3 levels to reach explore-nepali-api (Django root)
    django_project_path = os.environ.get(
        'DJANGO_PROJECT_PATH',
        str(Path(__file__).parent.parent.parent)  # mcp_postgres -> mcp-postgres -> explore-nepali-api
    )
    if django_project_path not in sys.path:
        sys.path.insert(0, django_project_path)

    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

    import django
    django.setup()
    _django_initialized = True
    logger.info("Django initialized for VersatileImageField warming (one-time ~1-2s delay)")


def get_media_root() -> Path:
    """Get Django MEDIA_ROOT path.

    Uses DJANGO_MEDIA_ROOT env var if set, otherwise initializes Django
    and reads from settings.
    """
    media_root = os.environ.get('DJANGO_MEDIA_ROOT')
    if media_root:
        return Path(media_root)

    init_django()
    from django.conf import settings
    return Path(settings.MEDIA_ROOT)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
"""Supported image MIME types, validated via magic bytes (not extension)."""

EXTENSION_MAP = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
"""Maps MIME types to canonical file extensions."""

# Valid upload_to paths from ExploreNepal Django models.
# Each corresponds to a VersatileImageField or ImageField upload_to value.
VALID_UPLOAD_PATHS = {
    "destinations/",
    "cover_image/",
    "events/",
    "event_images/",
    "event_days/",
    "event_day_images/",
    "activities/",
    "activity_images/",
    "blogs/",
    "accommodations/",
    "products/",
    "front_image/",
    "place_category/",
    "packages/",
    "package_types/",
}
"""Whitelist of upload subfolder paths matching Django model upload_to values."""

MAX_IMAGE_SIZE_MB = 10
"""Default maximum image size in megabytes."""


# ---------------------------------------------------------------------------
# Function 1: download_image
# ---------------------------------------------------------------------------

async def download_image(
    url: str,
    dest_path: Path,
    max_size_mb: int = MAX_IMAGE_SIZE_MB,
) -> None:
    """Download an image from a URL with streaming and size limit enforcement.

    Uses httpx.AsyncClient for non-blocking HTTP requests.  The response is
    streamed in 8 KiB chunks so that large payloads never need to be held
    entirely in memory.  If the server advertises a Content-Length that
    exceeds *max_size_mb*, the download is rejected immediately; otherwise
    the cumulative size is tracked during streaming.

    Args:
        url: HTTP or HTTPS URL of the image to download.
        dest_path: Local filesystem path to write the downloaded bytes to.
        max_size_mb: Maximum allowed size in megabytes (default 10).

    Raises:
        ValueError: If the image exceeds the size limit.
        httpx.HTTPStatusError: If the server returns a 4xx/5xx status.
        httpx.RequestError: On network-level failures (timeout, DNS, etc.).
    """
    max_bytes = max_size_mb * 1024 * 1024

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            follow_redirects=True,
            headers={"User-Agent": "mcp-postgres/0.1.0"},
        ) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()

                # Early reject if Content-Length exceeds limit
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > max_bytes:
                    raise ValueError(
                        f"Image at URL exceeds {max_size_mb} MB limit "
                        f"(Content-Length: {int(content_length)} bytes). "
                        f"Provide a smaller image or increase the size limit."
                    )

                # Stream to file with running size check
                total_size = 0
                with open(dest_path, "wb") as f:
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        total_size += len(chunk)
                        if total_size > max_bytes:
                            # Clean up partial file
                            f.close()
                            dest_path.unlink(missing_ok=True)
                            raise ValueError(
                                f"Image download exceeded {max_size_mb} MB limit "
                                f"after receiving {total_size} bytes. "
                                f"Provide a smaller image."
                            )
                        f.write(chunk)

        logger.info("Downloaded %d bytes from %s to %s", total_size, url, dest_path)
    except httpx.RequestError as e:
        # Network unreachable, DNS failure, or sandbox blocking outbound HTTP
        dest_path.unlink(missing_ok=True)
        raise ValueError(
            "Could not reach the image URL (network error or restricted). "
            "This often happens when the MCP server runs inside Claude Desktop, which may block outbound HTTP. "
            "Workarounds: (1) Pass the image as base64 (data:image/...;base64,...) instead of a URL, or "
            "(2) Run the MCP server in HTTP mode in a process that has network access, then connect to it."
        ) from e


# ---------------------------------------------------------------------------
# Function 2: decode_base64_image
# ---------------------------------------------------------------------------

def decode_base64_image(data: str) -> Tuple[bytes, str]:
    """Decode base64-encoded image data and validate the image type.

    Accepts both data-URI scheme (``data:image/png;base64,...``) and raw
    base64 strings.  The actual file type is determined from magic bytes
    using the *filetype* library -- the MIME type embedded in a data URI
    header is **not** trusted.

    Args:
        data: Base64-encoded image data, optionally with a data URI prefix.

    Returns:
        A ``(image_bytes, file_extension)`` tuple.  *file_extension*
        includes the leading dot (e.g. ``".png"``).

    Raises:
        ValueError: If the base64 data is invalid, the file type cannot be
            determined, or the detected MIME type is not in ALLOWED_TYPES.
    """
    # Strip data-URI prefix if present
    if data.startswith("data:"):
        try:
            _header, encoded = data.split(",", 1)
        except ValueError:
            raise ValueError(
                "Invalid data URI format. Expected 'data:<mime>;base64,<data>'. "
                "Provide a valid data URI or raw base64 string."
            )
    else:
        encoded = data

    # Decode
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ValueError(
            f"Invalid base64 encoding: {exc}. "
            "Ensure the data is valid base64-encoded image content."
        ) from exc

    if len(image_bytes) == 0:
        raise ValueError("Base64 data decoded to zero bytes. Provide non-empty image data.")

    # Detect type from magic bytes
    kind = filetype.guess(image_bytes)
    if kind is None:
        raise ValueError(
            "Could not determine image type from decoded content. "
            "Ensure the data is a valid image (JPEG, PNG, GIF, or WebP)."
        )

    if kind.mime not in ALLOWED_TYPES:
        raise ValueError(
            f"Unsupported image type: {kind.mime}. "
            f"Allowed types: {', '.join(sorted(ALLOWED_TYPES))}."
        )

    return image_bytes, EXTENSION_MAP[kind.mime]


# ---------------------------------------------------------------------------
# Function 3: validate_image_file
# ---------------------------------------------------------------------------

def validate_image_file(file_path: Path) -> Tuple[str, str]:
    """Validate that a file on disk contains a supported image type.

    Reads the first 261 bytes (sufficient for magic byte detection) and
    checks against ALLOWED_TYPES.

    Args:
        file_path: Path to the file to validate.

    Returns:
        A ``(mime_type, extension)`` tuple.

    Raises:
        ValueError: If the file does not exist, cannot be read, or is not
            a supported image type.
    """
    if not file_path.exists():
        raise ValueError(f"File not found: {file_path}")

    header = file_path.read_bytes()[:261]
    kind = filetype.guess(header)

    if kind is None:
        raise ValueError(
            f"Could not determine file type of {file_path.name}. "
            "File may be corrupted or not a supported image format."
        )

    if kind.mime not in ALLOWED_TYPES:
        raise ValueError(
            f"Unsupported image type: {kind.mime} (file: {file_path.name}). "
            f"Allowed types: {', '.join(sorted(ALLOWED_TYPES))}."
        )

    return kind.mime, EXTENSION_MAP[kind.mime]


# ---------------------------------------------------------------------------
# Function 4: generate_safe_filename
# ---------------------------------------------------------------------------

def generate_safe_filename(
    original_filename: Optional[str],
    extension: str,
) -> str:
    """Generate a safe filename for storing an image.

    If *original_filename* is provided it is sanitized to contain only
    alphanumeric characters, dashes, and underscores.  If not provided
    (or empty after sanitization), a 12-character UUID fragment is used.

    Args:
        original_filename: Optional user-provided filename (extension ignored).
        extension: File extension including leading dot (e.g. ``".jpg"``).

    Returns:
        A sanitized filename with the given extension.
    """
    if original_filename:
        # Remove any existing extension and directory components
        stem = Path(original_filename).stem
        # Keep only safe characters
        safe = "".join(c for c in stem if c.isalnum() or c in "-_")
        if safe:
            return f"{safe}{extension}"

    # Fallback: UUID-based name
    return f"{uuid.uuid4().hex[:12]}{extension}"


# ---------------------------------------------------------------------------
# Function 5: warm_image - Generate VersatileImageField variants
# ---------------------------------------------------------------------------

# Rendition sizes matching ExploreNepal serializers
RENDITION_SIZES = [
    ('small', 'thumbnail__100x100'),
    ('medium', 'thumbnail__300x300'),
    ('large', 'thumbnail__800x800'),
]


def warm_image(relative_path: str) -> dict:
    """Generate VersatileImageField responsive variants.

    Initializes Django if not already done, then creates thumbnail variants
    for the given image using VersatileImageFieldWarmer.

    Args:
        relative_path: Path relative to MEDIA_ROOT (e.g. ``"destinations/abc.jpg"``).

    Returns:
        A dict with warming results: ``warmed``, ``variants_created``, and
        any ``failed`` entries.  On error, returns ``warmed=False`` with an
        ``error`` message -- warming failure is non-fatal since the original
        image is still usable.
    """
    init_django()

    try:
        from versatileimagefield.image_warmer import VersatileImageFieldWarmer
        from versatileimagefield.fields import VersatileImageField
        from django.core.files.storage import default_storage

        # Create a minimal holder with the image
        class ImageHolder:
            def __init__(self, path: str):
                self.image = VersatileImageField()
                self.image.storage = default_storage
                self.image.name = path

        holder = ImageHolder(relative_path)

        warmer = VersatileImageFieldWarmer(
            instance_or_queryset=holder,
            rendition_key_set=RENDITION_SIZES,
            image_attr='image'
        )
        num_created, failed = warmer.warm()
        return {
            'warmed': True,
            'variants_created': num_created,
            'failed': failed,
        }
    except Exception as e:
        # Warming failure is non-fatal - image still usable, just no pre-warmed variants
        logger.warning("Image warming failed for %s: %s", relative_path, e)
        return {
            'warmed': False,
            'error': str(e),
            'note': 'Image saved but variants will be generated on-demand'
        }


# ---------------------------------------------------------------------------
# Function 6: save_image - Main orchestration
# ---------------------------------------------------------------------------

async def save_image(
    source: str,
    upload_to: str,
    filename: Optional[str] = None,
    warm: bool = True,
) -> dict:
    """Download/decode an image and save it to the Django media folder.

    This is the main orchestration function.  It determines whether
    *source* is a URL or base64 data, acquires the image bytes, validates
    the content type, writes the file to ``MEDIA_ROOT / upload_to``, and
    optionally warms VersatileImageField variants.

    Args:
        source: Image URL (``http://`` or ``https://``) **or**
            base64-encoded data (optionally with data-URI prefix).
        upload_to: Subfolder within MEDIA_ROOT.  Must be one of
            VALID_UPLOAD_PATHS (e.g. ``"destinations/"``).
        filename: Optional desired filename (without extension).  If not
            provided a UUID-based name is generated.
        warm: If True (default), generate responsive image variants via
            VersatileImageFieldWarmer after saving.

    Returns:
        A dict with ``"path"`` (relative path for database column) and
        ``"warming"`` (warming results dict).

    Raises:
        ValueError: On invalid *upload_to*, unsupported image type, size
            limit exceeded, or any other recoverable error.
    """
    # Validate upload_to against whitelist
    if upload_to not in VALID_UPLOAD_PATHS:
        raise ValueError(
            f"Invalid upload_to path: '{upload_to}'. "
            f"Valid options: {', '.join(sorted(VALID_UPLOAD_PATHS))}."
        )

    # Resolve media root
    media_root = get_media_root()

    # Ensure upload directory exists
    upload_dir = media_root / upload_to
    upload_dir.mkdir(parents=True, exist_ok=True)

    # Acquire image based on source type
    temp_name = f"tmp_{uuid.uuid4().hex}"
    temp_path = upload_dir / temp_name

    try:
        if source.startswith(("http://", "https://")):
            # --- URL download path ---
            await download_image(source, temp_path)
            mime_type, extension = validate_image_file(temp_path)
        else:
            # --- Base64 decode path ---
            image_bytes, extension = decode_base64_image(source)
            temp_path.write_bytes(image_bytes)
            mime_type = {v: k for k, v in EXTENSION_MAP.items()}[extension]

        # Generate final filename
        safe_name = generate_safe_filename(filename, extension)
        final_path = upload_dir / safe_name

        # Handle filename collisions with counter suffix
        counter = 1
        while final_path.exists():
            stem = Path(safe_name).stem
            safe_name = f"{stem}_{counter}{extension}"
            final_path = upload_dir / safe_name
            counter += 1

        # Move temp to final location
        temp_path.rename(final_path)

        relative_path = f"{upload_to}{safe_name}"
        logger.info("Saved image: %s (%s)", relative_path, mime_type)

        # Optionally warm image variants
        warming_result: dict = {}
        if warm:
            warming_result = warm_image(relative_path)

        return {
            'path': relative_path,
            'warming': warming_result,
        }

    except Exception:
        # Clean up temp file on any error
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise
