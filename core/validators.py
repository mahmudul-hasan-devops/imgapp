import os
import magic
import hashlib
from PIL import Image
from django.core.exceptions import ValidationError
from django.conf import settings
import logging

logger = logging.getLogger('security')

class FileValidator:
    """Comprehensive file validation"""

    @staticmethod
    def validate_image_file(file):
        """Validate uploaded image file"""
        # Check file size
        if file.size > getattr(settings, 'MAX_UPLOAD_SIZE', 20 * 1024 * 1024):
            raise ValidationError(f"File too large. Maximum size is {settings.MAX_UPLOAD_SIZE // (1024*1024)}MB")

        # Check file extension
        allowed_extensions = getattr(settings, 'ALLOWED_UPLOAD_EXTENSIONS', ['.jpg', '.jpeg', '.png', '.gif', '.webp'])
        file_extension = os.path.splitext(file.name)[1].lower()
        if file_extension not in allowed_extensions:
            raise ValidationError(f"Invalid file extension. Allowed: {', '.join(allowed_extensions)}")

        # Check filename length
        max_filename_length = getattr(settings, 'MAX_FILENAME_LENGTH', 255)
        if len(file.name) > max_filename_length:
            raise ValidationError(f"Filename too long. Maximum {max_filename_length} characters")

        # Validate filename characters
        if not FileValidator.is_safe_filename(file.name):
            raise ValidationError("Invalid characters in filename")

        # Check MIME type using python-magic
        try:
            file.seek(0)
            file_content = file.read(1024)  # Read first 1KB
            file.seek(0)

            mime_type = magic.from_buffer(file_content, mime=True)
            allowed_mime_types = [
                'image/jpeg', 'image/png', 'image/gif',
                'image/webp', 'image/bmp', 'image/tiff'
            ]

            if mime_type not in allowed_mime_types:
                logger.warning(f"Invalid MIME type detected: {mime_type}")
                raise ValidationError(f"Invalid file type. Expected image, got {mime_type}")
        except Exception as e:
            logger.error(f"MIME type validation failed: {e}")
            raise ValidationError("Unable to validate file type")

        # Validate image using PIL
        try:
            file.seek(0)
            with Image.open(file) as img:
                img.verify()  # Verify it's a valid image

                # Check image dimensions
                file.seek(0)
                with Image.open(file) as img:
                    width, height = img.size
                    max_pixels = getattr(settings, 'MAX_IMAGE_PIXELS', 100 * 1024 * 1024)

                    if width * height > max_pixels:
                        raise ValidationError(f"Image too large. Maximum {max_pixels // (1024*1024)} megapixels")

                    if width < 10 or height < 10:
                        raise ValidationError("Image too small. Minimum size is 10x10 pixels")

                    if width > 20000 or height > 20000:
                        raise ValidationError("Image dimensions too large. Maximum 20000x20000 pixels")

                    # Check for potential malicious EXIF data
                    if hasattr(img, '_getexif') and img._getexif():
                        exif_data = img._getexif()
                        if exif_data and len(str(exif_data)) > 10000:  # Suspiciously large EXIF
                            logger.warning("Suspicious EXIF data detected")

        except Exception as e:
            logger.error(f"Image validation failed: {e}")
            raise ValidationError("Invalid or corrupted image file")

        file.seek(0)  # Reset file pointer
        return True

    @staticmethod
    def is_safe_filename(filename):
        """Check if filename contains safe characters"""
        import re
        # Allow alphanumeric, dots, dashes, underscores, and spaces
        safe_pattern = re.compile(r'^[a-zA-Z0-9.\-_ ]+$')
        return bool(safe_pattern.match(filename))

    @staticmethod
    def calculate_file_hash(file):
        """Calculate SHA-256 hash of file"""
        file.seek(0)
        hash_sha256 = hashlib.sha256()
        for chunk in iter(lambda: file.read(4096), b""):
            hash_sha256.update(chunk)
        file.seek(0)
        return hash_sha256.hexdigest()

class InputValidator:
    """Validate user inputs"""

    @staticmethod
    def validate_text_input(text, max_length=None):
        """Validate text input for XSS and injection attempts"""
        if not text:
            return text

        max_length = max_length or getattr(settings, 'MAX_TEXT_LENGTH', 1000)

        if len(text) > max_length:
            raise ValidationError(f"Text too long. Maximum {max_length} characters")

        # Check for suspicious patterns
        suspicious_patterns = [
            r'<script.*?>.*?</script>',
            r'javascript:',
            r'vbscript:',
            r'onload\s*=',
            r'onerror\s*=',
            r'onclick\s*=',
            r'<iframe.*?>.*?</iframe>',
            r'<object.*?>.*?</object>',
            r'<embed.*?>.*?</embed>',
        ]

        import re
        for pattern in suspicious_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                logger.warning(f"Suspicious pattern detected in text input: {pattern}")
                raise ValidationError("Invalid characters detected in text")

        # Basic HTML entity encoding for safety
        text = text.replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')

        return text

    @staticmethod
    def validate_color_input(color_value):
        """Validate color input (hex or rgb)"""
        import re

        if not color_value:
            return None

        # Remove whitespace
        color_value = color_value.strip()

        # Validate hex color
        if color_value.startswith('#'):
            hex_pattern = re.compile(r'^#([A-Fa-f0-9]{6}|[A-Fa-f0-9]{3})$')
            if not hex_pattern.match(color_value):
                raise ValidationError("Invalid hex color format")
            return color_value

        # Validate RGB values
        rgb_pattern = re.compile(r'^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$')
        match = rgb_pattern.match(color_value)
        if match:
            r, g, b = map(int, match.groups())
            if all(0 <= val <= 255 for val in [r, g, b]):
                return f"rgb({r},{g},{b})"

        raise ValidationError("Invalid color format")

    @staticmethod
    def validate_numeric_input(value, min_val=None, max_val=None):
        """Validate numeric input"""
        try:
            num_value = float(value)

            if min_val is not None and num_value < min_val:
                raise ValidationError(f"Value must be at least {min_val}")

            if max_val is not None and num_value > max_val:
                raise ValidationError(f"Value must be at most {max_val}")

            return num_value
        except (ValueError, TypeError):
            raise ValidationError("Invalid numeric value")