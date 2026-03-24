"""Integration tests for pg_upload_image tool."""
import asyncio
import base64
import os
import sys
from pathlib import Path

import pytest

# Add project path
sys.path.insert(0, str(Path(__file__).parent.parent))


class TestImageUpload:
    """Test pg_upload_image tool functionality."""

    @pytest.fixture
    def temp_media_root(self, tmp_path):
        """Create temporary media root."""
        media_root = tmp_path / "media"
        media_root.mkdir()
        os.environ['DJANGO_MEDIA_ROOT'] = str(media_root)
        yield media_root
        del os.environ['DJANGO_MEDIA_ROOT']

    def test_base64_png_upload(self, temp_media_root):
        """Test uploading base64 PNG image."""
        from mcp_postgres.images import save_image

        # 1x1 red PNG
        png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="

        result = asyncio.run(save_image(
            source=png_b64,
            upload_to="destinations/",
            filename="test-image",
            warm=False  # Skip warming in test
        ))

        assert result['path'].startswith('destinations/')
        assert result['path'].endswith('.png')
        assert (temp_media_root / result['path']).exists()

    def test_base64_with_data_uri(self, temp_media_root):
        """Test uploading base64 with data URI scheme."""
        from mcp_postgres.images import save_image

        # 1x1 red PNG with data URI prefix
        png_b64 = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="

        result = asyncio.run(save_image(
            source=png_b64,
            upload_to="events/",
            warm=False
        ))

        assert result['path'].startswith('events/')
        assert (temp_media_root / result['path']).exists()

    def test_invalid_upload_to_rejected(self, temp_media_root):
        """Test that invalid upload_to paths are rejected."""
        from mcp_postgres.images import save_image

        png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="

        with pytest.raises(ValueError) as exc_info:
            asyncio.run(save_image(
                source=png_b64,
                upload_to="../../../etc/",  # Directory traversal attempt
                warm=False
            ))

        assert "Invalid upload_to path" in str(exc_info.value)

    def test_invalid_base64_rejected(self, temp_media_root):
        """Test that invalid base64 is rejected."""
        from mcp_postgres.images import save_image

        with pytest.raises(ValueError) as exc_info:
            asyncio.run(save_image(
                source="not-valid-base64!!!",
                upload_to="destinations/",
                warm=False
            ))

        assert "Invalid base64" in str(exc_info.value) or "base64" in str(exc_info.value).lower()

    def test_non_image_rejected(self, temp_media_root):
        """Test that non-image data is rejected."""
        from mcp_postgres.images import save_image

        # Base64 encode some text (not an image)
        text_b64 = base64.b64encode(b"Hello, this is not an image!").decode()

        with pytest.raises(ValueError) as exc_info:
            asyncio.run(save_image(
                source=text_b64,
                upload_to="destinations/",
                warm=False
            ))

        assert "image" in str(exc_info.value).lower() or "type" in str(exc_info.value).lower()

    def test_save_image_returns_dict(self, temp_media_root):
        """Test that save_image returns dict with path and warming keys."""
        from mcp_postgres.images import save_image

        png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="

        result = asyncio.run(save_image(
            source=png_b64,
            upload_to="destinations/",
            warm=False
        ))

        assert isinstance(result, dict)
        assert 'path' in result
        assert 'warming' in result
        assert isinstance(result['path'], str)
        assert isinstance(result['warming'], dict)

    @pytest.mark.skipif(
        os.environ.get('SKIP_NETWORK_TESTS') == '1',
        reason="Network tests disabled"
    )
    def test_url_download(self, temp_media_root):
        """Test downloading image from URL."""
        from mcp_postgres.images import save_image

        # Use httpbin for stable test URLs
        url = "https://httpbin.org/image/png"

        result = asyncio.run(save_image(
            source=url,
            upload_to="destinations/",
            warm=False
        ))

        assert result['path'].startswith('destinations/')
        saved_file = temp_media_root / result['path']
        assert saved_file.exists()
        assert saved_file.stat().st_size > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
