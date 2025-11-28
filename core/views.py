from django.http import JsonResponse
import logging
from django.http import HttpResponse

from django.views.decorators.http import require_GET

security_logger = logging.getLogger('security')
from django.views.decorators.csrf import requires_csrf_token
from .utils import log_security_event

@requires_csrf_token
def csrf_failure(request, reason=""):
    """Handle CSRF failures with security logging"""
    log_security_event(request, 'CSRF_FAILURE', {'reason': reason})

    if request.content_type == 'application/json':
        from django.http import JsonResponse
        return JsonResponse({'error': 'CSRF token invalid or missing'}, status=403)

    return render(request, 'errors/csrf_failure.html', {
        'reason': reason,
    }, status=403)

def custom_404_view(request, exception):
    """Custom 404 handler with security logging"""

    # Log suspicious 404s (potential scanning)
    suspicious_paths = [
        'admin', 'wp-admin', 'wp-login', 'phpmyadmin',
        'phpMyAdmin', 'administrator', 'login', 'api'
    ]

    path = request.path.lower()
    if any(suspicious in path for suspicious in suspicious_paths):
        log_security_event('SUSPICIOUS_404', f'Path: {request.path}', request)

    if request.headers.get('Accept', '').startswith('application/json'):
        return JsonResponse({
            'error': 'Not found',
            'error_code': 'NOT_FOUND'
        }, status=404)

    return render(request, 'errors/404.html', status=404)

def custom_500_view(request):
    """Custom 500 handler"""

    if request.headers.get('Accept', '').startswith('application/json'):
        return JsonResponse({
            'error': 'Internal server error',
            'error_code': 'INTERNAL_ERROR'
        }, status=500)

    return render(request, 'errors/500.html', status=500)

def custom_403_view(request, exception):
    """Custom 403 handler with security logging"""

    log_security_event('ACCESS_DENIED', f'Path: {request.path}', request)

    if request.headers.get('Accept', '').startswith('application/json'):
        return JsonResponse({
            'error': 'Access denied',
            'error_code': 'ACCESS_DENIED'
        }, status=403)

    return render(request, 'errors/403.html', status=403)


from django.shortcuts import render

# Create your views here.

def about(request):
    return render(request, 'others/about.html')

def privacy(request):
    return render(request, 'others/privacy.html')

def terms(request):
    return render(request, 'others/terms.html')

def contact(request):
    return render(request, 'others/contact.html')

def faq(request):
    return render(request, 'others/faq.html')

def blog(request):
    return render(request, 'others/blog.html')

def tutorials(request):
    return render(request, 'others/tutorials.html')


# def debug_static_files(request):
#     """Debug view to check static files"""
#     info = []
#     info.append(f"DEBUG: {settings.DEBUG}")
#     info.append(f"STATIC_URL: {settings.STATIC_URL}")
#     info.append(f"STATIC_ROOT: {settings.STATIC_ROOT}")
#     info.append(f"STATICFILES_DIRS: {settings.STATICFILES_DIRS}")
#
#     # Check if directories exist
#     info.append(f"\nStatic root exists: {os.path.exists(settings.STATIC_ROOT)}")
#     if os.path.exists(settings.STATIC_ROOT):
#         files = os.listdir(settings.STATIC_ROOT)
#         info.append(f"Files in static root: {files}")
#
#     for static_dir in settings.STATICFILES_DIRS:
#         info.append(f"Static dir {static_dir} exists: {os.path.exists(static_dir)}")
#         if os.path.exists(static_dir):
#             try:
#                 files = os.listdir(static_dir)
#                 info.append(f"Files in {static_dir}: {files}")
#             except:
#                 info.append(f"Cannot read {static_dir}")
#
#     return HttpResponse("<pre>" + "\n".join(info) + "</pre>")


@require_GET
def robots_txt(request):
    """SEO-optimized robots.txt with all new features"""
    content = """# Robots.txt for ImageToolsPro
# Advanced Image Processing & Social Media Tools

User-agent: *

# Allow all main pages and tools
Allow: /
Allow: /tools/

# Core Image Tools
Allow: /compress/
Allow: /resize/
Allow: /crop/
Allow: /convert/
Allow: /remove-background/
Allow: /watermark/
Allow: /color-picker/
Allow: /remove-metadata/
Allow: /to-svg/
Allow: /to-gif/
Allow: /to-meme/
Allow: /to-sticker/
Allow: /passport-photo/

# Universal Social Media Resizer
Allow: /universal-resizer/

# Instagram Creator
Allow: /instagram/
Allow: /instagram/story-creator/
Allow: /instagram/post-creator/
Allow: /instagram/carousel-maker/

# Facebook Creator
Allow: /facebook/
Allow: /facebook/cover-photo-maker/
Allow: /facebook/profile-picture/
Allow: /facebook/event-covers/

# Twitter/X Creator
Allow: /twitter/
Allow: /twitter/header-maker/
Allow: /twitter/thread-creator/
Allow: /twitter/tweet-formatter/

# LinkedIn Creator
Allow: /linkedin/
Allow: /linkedin/banner-maker/
Allow: /linkedin/profile-optimizer/
Allow: /linkedin/post-converter/
Allow: /linkedin/infographic-creator/

# Carousel Creator
Allow: /carousel/
Allow: /carousel/creator/

# Informational Pages
Allow: /about/
Allow: /contact
Allow: /blog/
Allow: /tutorials/
Allow: /faq/

# Legal Pages
Allow: /privacy/
Allow: /terms/

# Block admin and API endpoints
Disallow: /admin/
Disallow: /api/
Disallow: /static/admin/

# Block media uploads (user data)
Disallow: /media/

# Block batch processing endpoints (backend only)
Disallow: /batch-compress/
Disallow: /compression-stats/
Disallow: /upload/
Disallow: /preview/

# Block template endpoints (AJAX only)
Disallow: /templates/
Disallow: /filters/
Disallow: /analytics-preview/
Disallow: /mobile-preview/

# Crawl delay (be nice to servers)
Crawl-delay: 1

# Sitemap location
Sitemap: https://your-domain.com/sitemap.xml

# Specific bot rules
User-agent: Googlebot
Allow: /

User-agent: Bingbot
Allow: /

User-agent: Slurp
Allow: /

# Block bad bots
User-agent: AhrefsBot
Crawl-delay: 5

User-agent: SemrushBot
Crawl-delay: 5

User-agent: MJ12bot
Disallow: /

User-agent: DotBot
Disallow: /"""

    return HttpResponse(content, content_type="text/plain")

