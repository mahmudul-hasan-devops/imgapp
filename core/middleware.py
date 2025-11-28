import logging
import re
import ipaddress
from django.core.cache import cache
from django.http import HttpResponseForbidden, JsonResponse, HttpResponse
from django.conf import settings
from django.utils.deprecation import MiddlewareMixin

logger = logging.getLogger('security')

class SecurityMiddleware(MiddlewareMixin):
    """Enhanced security middleware for protection against various attacks"""

    def __init__(self, get_response):
        self.get_response = get_response
        self.blocked_ips = set()
        self.suspicious_patterns = [
            r'<script[^>]*>',
            r'javascript:',
            r'vbscript:',
            r'onload\s*=',
            r'onerror\s*=',
            r'eval\s*\(',
            r'expression\s*\(',
            r'url\s*\(',
            r'@import',
            r'behaviour\s*:',
            r'binding\s*:',
            r'-moz-binding',
            r'\.\./',
            r'%2e%2e%2f',
            r'%252e%252e%252f',
            r'union\s+select',
            r'insert\s+into',
            r'drop\s+table',
            r'exec\s*\(',
            r'system\s*\(',
        ]
        super().__init__(get_response)

    def process_request(self, request):
        """Process incoming request for security threats"""

        # Allow access to static and media files
        if request.path.startswith('/static/') or request.path.startswith('/media/'):
            logger.debug(f"Allowing access to static/media file: {request.path}")
            return None  # Let the request through

        # Get client IP
        client_ip = self.get_client_ip(request)
        logger.debug(f"Client IP: {client_ip}")

        # Check if IP is blocked
        if self.is_ip_blocked(client_ip):
            logger.warning(f"Blocked IP {client_ip} attempted access")
            return HttpResponseForbidden("Access Denied")

        # Check for suspicious content in URL and parameters
        if self.contains_suspicious_content(request):
            self.block_ip(client_ip)
            logger.warning(f"Suspicious content detected from {client_ip}: {request.get_full_path()}")
            return HttpResponseForbidden("Malicious content detected")

        # Add client IP to request for later use
        request.client_ip = client_ip

        return None

    def process_response(self, request, response):
        if request.path.startswith(settings.STATIC_URL) or request.path.startswith(settings.MEDIA_URL):
            return response

        if not settings.DEBUG:
            csp = (
                f"default-src 'self'; "
                f"script-src 'self' 'unsafe-inline' http: https:; "  # Allow JS from all HTTP/HTTPS sources
                f"style-src 'self' 'unsafe-inline' http: https:; "   # Allow CSS from all HTTP/HTTPS
                f"img-src 'self' data: blob: http: https:; "         # Allow images
                f"font-src 'self' http: https:; "                   # Allow fonts
                f"connect-src 'self'; "
                f"frame-ancestors 'none';"
            )
            response['Content-Security-Policy'] = csp

        return response

    def get_client_ip(self, request):
        """Get real client IP address"""
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0].strip()
        else:
            ip = request.META.get('REMOTE_ADDR', '127.0.0.1')

        # Validate IP format
        try:
            ipaddress.ip_address(ip)
            return ip
        except ValueError:
            return '127.0.0.1'  # Fallback to localhost

    def is_ip_blocked(self, ip):
        """Check if IP is in blocked list"""
        if ip in self.blocked_ips:
            return True

        # Check cache for blocked IPs
        cache_key = f"blocked_ip_{ip}"
        return cache.get(cache_key, False)

    def block_ip(self, ip, duration=3600):
        """Block IP address for specified duration"""
        self.blocked_ips.add(ip)
        cache_key = f"blocked_ip_{ip}"
        cache.set(cache_key, True, duration)
        logger.warning(f"IP {ip} has been blocked for {duration} seconds")

    def contains_suspicious_content(self, request):
        """Check for suspicious patterns in request"""

        # Check URL path
        path = request.get_full_path().lower()
        for pattern in self.suspicious_patterns:
            if re.search(pattern, path, re.IGNORECASE):
                logger.debug(f"Suspicious pattern found in URL: {path}")
                return True

        # Check POST data
        if request.method == 'POST':
            for key, value in request.POST.items():
                if isinstance(value, str):
                    for pattern in self.suspicious_patterns:
                        if re.search(pattern, value, re.IGNORECASE):
                            logger.debug(f"Suspicious pattern found in POST data: {value}")
                            return True

        # Check headers for injection attempts
        suspicious_headers = ['user-agent', 'referer', 'x-forwarded-for']
        for header in suspicious_headers:
            header_value = request.META.get(f'HTTP_{header.upper().replace("-", "_")}', '')
            if isinstance(header_value, str):
                for pattern in self.suspicious_patterns:
                    if re.search(pattern, header_value, re.IGNORECASE):
                        logger.debug(f"Suspicious pattern found in header {header}: {header_value}")
                        return True

        return False

    def validate_file_uploads(self, request):
        """Validate uploaded files for security"""

        files = request.FILES.getlist('image') + request.FILES.getlist('images') + request.FILES.getlist('logo')

        if not files:
            return {'valid': True}

        # Check number of files
        if len(files) > getattr(settings, 'MAX_FILES_PER_REQUEST', 20):
            return {'valid': False, 'reason': 'Too many files uploaded'}

        for uploaded_file in files:
            # Check file size
            if uploaded_file.size > getattr(settings, 'MAX_UPLOAD_SIZE', 10 * 1024 * 1024):
                return {'valid': False, 'reason': f'File {uploaded_file.name} is too large'}

            # Check content type
            allowed_types = getattr(settings, 'ALLOWED_IMAGE_TYPES', ['image/jpeg', 'image/png', 'image/webp', 'image/gif'])
            if uploaded_file.content_type not in allowed_types:
                return {'valid': False, 'reason': f'File type {uploaded_file.content_type} is not allowed'}

            # Check file extension
            allowed_extensions = ['.jpg', '.jpeg', '.png', '.webp', '.gif']
            file_ext = uploaded_file.name.lower().split('.')[-1] if '.' in uploaded_file.name else ''
            if f'.{file_ext}' not in allowed_extensions:
                return {'valid': False, 'reason': f'File extension .{file_ext} is not allowed'}

            # Check file signature (magic bytes)
            if getattr(settings, 'FILE_SIGNATURE_CHECK', True):
                uploaded_file.seek(0)
                header = uploaded_file.read(20)
                uploaded_file.seek(0)

                # Define magic bytes for image types
                signatures = {
                    b'\xff\xd8\xff': ['image/jpeg'],  # JPEG
                    b'\x89\x50\x4e\x47\x0d\x0a\x1a\x0a': ['image/png'],  # PNG
                    b'GIF87a': ['image/gif'],  # GIF
                    b'GIF89a': ['image/gif'],  # GIF
                    b'RIFF': ['image/webp'],  # WebP
                }

                for signature, content_types in signatures.items():
                    if header.startswith(signature):
                        if uploaded_file.content_type in content_types:
                            break
                else:
                    return {'valid': False, 'reason': f'File {uploaded_file.name} has invalid signature'}

        return {'valid': True}

class RateLimitMiddleware(MiddlewareMixin):
    """Rate limiting middleware to prevent abuse"""

    def __init__(self, get_response):
        self.get_response = get_response
        super().__init__(get_response)

    def process_request(self, request):
        """Check rate limits for the request"""

        if not getattr(settings, 'RATE_LIMIT_ENABLED', True):
            return None

        client_ip = getattr(request, 'client_ip', self.get_client_ip(request))

        # Different rate limits for different endpoints
        if request.path.startswith('/api/'):
            limit_type = 'api'
        elif request.method == 'POST' and request.FILES:
            limit_type = 'upload'
        else:
            limit_type = 'global'

        # Check rate limit
        if self.is_rate_limited(client_ip, limit_type):
            logger.warning(f"Rate limit exceeded for {client_ip} on {limit_type}")
            return HttpResponse("Rate limit exceeded. Please try again later.")

        # Increment counter
        self.increment_rate_limit(client_ip, limit_type)

        return None

    def get_client_ip(self, request):
        """Get client IP address"""
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0].strip()
        else:
            ip = request.META.get('REMOTE_ADDR', '127.0.0.1')
        return ip

    def is_rate_limited(self, client_ip, limit_type):
        """Check if client has exceeded rate limit"""
        rate_limits = getattr(settings, 'RATE_LIMITS', {})
        if limit_type not in rate_limits:
            return False

        limit_config = rate_limits[limit_type]
        max_requests = limit_config['requests']
        window = limit_config['window']

        cache_key = f"rate_limit_{limit_type}_{client_ip}"
        current_requests = cache.get(cache_key, 0)

        return current_requests >= max_requests

    def increment_rate_limit(self, client_ip, limit_type):
        """Increment rate limit counter"""
        rate_limits = getattr(settings, 'RATE_LIMITS', {})
        if limit_type not in rate_limits:
            return

        window = rate_limits[limit_type]['window']
        cache_key = f"rate_limit_{limit_type}_{client_ip}"

        try:
            current_requests = cache.get(cache_key, 0)
            cache.set(cache_key, current_requests + 1, window)
        except Exception as e:
            logger.error(f"Failed to update rate limit for {client_ip}: {e}")