# utils.py
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from django.conf import settings
from django.core.cache import cache
from .models import SecurityLog, ProcessingTask
import magic
import logging
from functools import wraps

logger = logging.getLogger('security')

def check_usage_limit(request, limit_type):
    """
    Enhanced usage limit checking with security monitoring.
    Returns (True, None) if limit not reached, (False, limit) if reached.
    """
    # Get client IP for tracking
    client_ip = getattr(request, 'client_ip', get_client_ip(request))

    # Check if IP is blocked
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'limit_type': limit_type})
        return False, 0

    # Enhanced limits with stricter controls
    LIMITS = {
        'compression': {'guest': 50, 'user': 25},
        'resize': {'guest': 50, 'user': 40},
        'crop': {'guest': 50, 'user': 25},
        'conversion': {'guest': 50, 'user': 25},
        'bg_removal': {'guest': 50, 'user': 15},
        'watermark': {'guest': 50, 'user': 25},
        'color_pick': {'guest': 50, 'user': 50},
        'metadata_removal': {'guest': 50, 'user': 25},
        'svg_conversion': {'guest': 50, 'user': 10},
        'gif_creation': {'guest': 50, 'user': 8},
        'meme_creation': {'guest': 50, 'user': 25},
        'sticker_creation': {'guest': 50, 'user': 15},
        'passport_photo': {'guest': 50, 'user': 15},
    }

    if not isinstance(request.user, AnonymousUser) and request.user.is_authenticated:
        # Logged-in user
        try:
            profile = request.user.userprofile

            # Check if user is blocked
            if hasattr(profile, 'is_user_blocked') and profile.is_user_blocked():
                log_security_event(request, 'BLOCKED_USER', {'limit_type': limit_type, 'user_id': request.user.id})
                return False, 0

            if hasattr(profile, 'reset_if_new_day'):
                profile.reset_if_new_day()

            current_count = getattr(profile, f"{limit_type}_count", 0)
            limit = LIMITS[limit_type]['user']

            if current_count >= limit:
                # Log excessive usage
                if hasattr(profile, 'failed_attempts'):
                    profile.failed_attempts += 1
                    if profile.failed_attempts >= 5 and hasattr(profile, 'block_user'):
                        profile.block_user(24)  # Block for 24 hours
                        log_security_event(request, 'BRUTE_FORCE', {
                            'limit_type': limit_type,
                            'user_id': request.user.id,
                            'attempts': profile.failed_attempts
                        })
                profile.save()
                return False, limit

            # Increment the counter
            setattr(profile, f"{limit_type}_count", current_count + 1)
            profile.save()
            return True, limit

        except Exception as e:
            logger.error(f"Error checking user limits: {e}")
            return False, LIMITS[limit_type]['user']
    else:
        # Guest user - track via session and IP
        today = timezone.now().date().isoformat()
        session_key = f"{limit_type}_count_{today}"
        ip_key = f"ip_{limit_type}_{client_ip}_{today}"

        # Check both session and IP-based limits
        session_count = request.session.get(session_key, 0)
        ip_count = cache.get(ip_key, 0)

        # Use the higher count for security
        count = max(session_count, ip_count)
        limit = LIMITS[limit_type]['guest']

        if count >= limit:
            # Track suspicious activity
            track_suspicious_activity(client_ip, limit_type)
            return False, limit

        # Increment both counters
        request.session[session_key] = session_count + 1
        cache.set(ip_key, ip_count + 1, 86400)  # 24 hours
        return True, limit


def validate_image_file(uploaded_file, request=None):
    """
    Comprehensive image file validation with security checks
    """
    try:
        # Basic size check
        max_size = getattr(settings, 'MAX_UPLOAD_SIZE', 20 * 1024 * 1024)
        if uploaded_file.size > max_size:
            return {'valid': False, 'error': f'File size exceeds {max_size // (1024*1024)}MB limit'}

        # Check filename for suspicious patterns
        if not is_safe_filename(uploaded_file.name):
            if request:
                log_security_event(request, 'MALICIOUS_FILE', {'filename': uploaded_file.name})
            return {'valid': False, 'error': 'Invalid filename detected'}

        # Content type validation
        allowed_types = getattr(settings, 'ALLOWED_IMAGE_TYPES', [
            'image/jpeg', 'image/png', 'image/webp', 'image/gif'
        ])
        if uploaded_file.content_type not in allowed_types:
            return {'valid': False, 'error': f'File type {uploaded_file.content_type} not allowed'}

        # File signature validation using python-magic
        if getattr(settings, 'FILE_SIGNATURE_CHECK', True):
            uploaded_file.seek(0)
            file_header = uploaded_file.read(1024)
            uploaded_file.seek(0)

            try:
                detected_type = magic.from_buffer(file_header, mime=True)
                if detected_type not in allowed_types:
                    if request:
                        log_security_event(request, 'MALICIOUS_FILE', {
                            'filename': uploaded_file.name,
                            'declared_type': uploaded_file.content_type,
                            'detected_type': detected_type
                        })
                    return {'valid': False, 'error': 'File content does not match declared type'}
            except Exception as e:
                logger.warning(f"Magic type detection failed: {e}")

        # Validate image dimensions
        try:
            from PIL import Image
            uploaded_file.seek(0)
            img = Image.open(uploaded_file)
            max_dimension = getattr(settings, 'MAX_IMAGE_DIMENSION', 8000)

            if img.width > max_dimension or img.height > max_dimension:
                return {'valid': False, 'error': f'Image dimensions exceed {max_dimension}px limit'}

            if img.width < 10 or img.height < 10:
                return {'valid': False, 'error': 'Image dimensions too small'}

            uploaded_file.seek(0)
        except Exception as e:
            return {'valid': False, 'error': 'Invalid image file'}

        return {'valid': True}

    except Exception as e:
        logger.error(f"File validation error: {e}")
        return {'valid': False, 'error': 'File validation failed'}


def is_safe_filename(filename):
    """Check if filename is safe"""
    import re

    # Block dangerous patterns
    dangerous_patterns = [
        r'\.\.', r'[<>:"|?*]', r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)',
        r'\.exe$', r'\.bat$', r'\.cmd$', r'\.scr$', r'\.pif$', r'\.com$',
        r'\.php$', r'\.jsp$', r'\.asp$', r'\.js$', r'\.html$', r'\.htm$'
    ]

    filename_lower = filename.lower()
    for pattern in dangerous_patterns:
        if re.search(pattern, filename_lower, re.IGNORECASE):
            return False

    # Check length
    if len(filename) > 255:
        return False

    # Must have valid extension
    valid_extensions = ['.jpg', '.jpeg', '.png', '.webp', '.gif']
    has_valid_ext = any(filename_lower.endswith(ext) for ext in valid_extensions)

    return has_valid_ext


def get_client_ip(request):
    """Safely get client IP address"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0].strip()
    else:
        ip = request.META.get('REMOTE_ADDR', '127.0.0.1')

    # Validate IP format
    import ipaddress
    try:
        ipaddress.ip_address(ip)
        return ip
    except ValueError:
        return '127.0.0.1'


def is_ip_blocked(ip):
    """Check if IP is blocked"""
    cache_key = f"blocked_ip_{ip}"
    return cache.get(cache_key, False)


def block_ip(ip, duration=3600, reason="Security violation"):
    """Block IP address"""
    cache_key = f"blocked_ip_{ip}"
    cache.set(cache_key, True, duration)
    logger.warning(f"IP {ip} blocked for {duration}s: {reason}")


def track_suspicious_activity(ip, activity_type):
    """Track and potentially block suspicious IPs"""
    cache_key = f"suspicious_{ip}"
    count = cache.get(cache_key, 0) + 1
    cache.set(cache_key, count, 3600)  # 1 hour window

    # Block after 10 suspicious activities
    if count >= 10:
        block_ip(ip, 3600, f"Excessive {activity_type} attempts")


def log_security_event(request, event_type, details=None):
    """Log security events"""
    try:
        client_ip = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:500]

        SecurityLog.objects.create(
            event_type=event_type,
            ip_address=client_ip,
            user_agent=user_agent,
            path=request.get_full_path()[:500],
            method=request.method,
            details=details or {}
        )
    except Exception as e:
        logger.error(f"Failed to log security event: {e}")


def create_processing_task(request, task_type, file_count=1, total_size=0):
    """Create processing task for monitoring"""
    try:
        client_ip = get_client_ip(request)

        task = ProcessingTask.objects.create(
            task_type=task_type,
            ip_address=client_ip,
            file_count=file_count,
            total_file_size=total_size
        )
        return task
    except Exception as e:
        logger.error(f"Failed to create processing task: {e}")
        return None


def sanitize_filename(filename):
    """Sanitize filename for safe storage"""
    import re
    import uuid

    # Remove path components
    filename = filename.split('/')[-1].split('\\')[-1]

    # Remove dangerous characters
    filename = re.sub(r'[<>:"|?*]', '_', filename)

    # Limit length and add UUID for uniqueness
    name, ext = filename.rsplit('.', 1) if '.' in filename else (filename, '')
    name = name[:50]  # Limit name length

    safe_filename = f"{name}_{uuid.uuid4().hex[:8]}"
    if ext:
        safe_filename += f".{ext}"

    return safe_filename


def timeout_handler(timeout_duration=60):
    """Decorator to handle processing timeouts"""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            import signal
            import platform

            def timeout_signal_handler(signum, frame):
                raise TimeoutError(f"Processing timeout after {timeout_duration} seconds")

            # Only use signal on Unix-like systems
            if platform.system() != 'Windows':
                signal.signal(signal.SIGALRM, timeout_signal_handler)
                signal.alarm(timeout_duration)

            try:
                result = func(*args, **kwargs)
                return result
            finally:
                if platform.system() != 'Windows':
                    signal.alarm(0)  # Disable alarm

        return wrapper
    return decorator


# core/utils.py
import requests

def ping_google_sitemap():
    """Ping Google when sitemap updates"""
    try:
        url = "https://www.google.com/ping"
        params = {'sitemap': 'https://convertshub.com/sitemap.xml'}
        response = requests.get(url, params=params)
        return response.status_code == 200
    except:
        return False