from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from PIL import Image, ImageDraw, ImageFont
import io
import json
import time
import zipfile
import numpy as np
import cv2

from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

# Twitter/X specifications
TWITTER_SPECS = {
    'profile': {
        'width': 400,
        'height': 400,
        'display_size': 200,
        'name': 'Profile Picture',
        'aspect': '1:1',
        'file_size_limit': 2 * 1024 * 1024  # 2MB
    },
    'header': {
        'width': 1500,
        'height': 500,
        'mobile_width': 600,
        'mobile_height': 200,
        'name': 'Header/Banner',
        'aspect': '3:1',
        'file_size_limit': 5 * 1024 * 1024,  # 5MB
        'safe_zone_left': 100,
        'safe_zone_right': 100
    },
    'post_image': {
        'width': 1200,
        'height': 675,
        'name': 'Post Image',
        'aspect': '16:9',
        'file_size_limit': 5 * 1024 * 1024
    },
    'card': {
        'width': 800,
        'height': 418,
        'name': 'Twitter Card',
        'aspect': '1.91:1',
        'file_size_limit': 5 * 1024 * 1024
    }
}

# Thread templates
THREAD_TEMPLATES = {
    'educational': {
        'name': 'Educational Thread',
        'style': 'clean',
        'numbering': True,
        'colors': {
            'bg': '#FFFFFF',
            'text': '#000000',
            'accent': '#1DA1F2'
        }
    },
    'story': {
        'name': 'Story Thread',
        'style': 'narrative',
        'numbering': True,
        'colors': {
            'bg': '#F7F9FA',
            'text': '#14171A',
            'accent': '#657786'
        }
    },
    'tips': {
        'name': 'Tips & Tricks',
        'style': 'bullet',
        'numbering': False,
        'colors': {
            'bg': '#FFFFFF',
            'text': '#14171A',
            'accent': '#1DA1F2'
        }
    },
    'announcement': {
        'name': 'Announcement',
        'style': 'bold',
        'numbering': False,
        'colors': {
            'bg': '#1DA1F2',
            'text': '#FFFFFF',
            'accent': '#FFFFFF'
        }
    },
    'quote': {
        'name': 'Quote Thread',
        'style': 'elegant',
        'numbering': False,
        'colors': {
            'bg': '#15202B',
            'text': '#FFFFFF',
            'accent': '#1DA1F2'
        }
    },
    'minimal': {
        'name': 'Minimal',
        'style': 'simple',
        'numbering': True,
        'colors': {
            'bg': '#FFFFFF',
            'text': '#000000',
            'accent': '#888888'
        }
    },
    'professional': {
        'name': 'Professional',
        'style': 'corporate',
        'numbering': True,
        'colors': {
            'bg': '#F5F8FA',
            'text': '#14171A',
            'accent': '#1DA1F2'
        }
    },
    'creative': {
        'name': 'Creative',
        'style': 'colorful',
        'numbering': True,
        'colors': {
            'bg': '#FFE5E5',
            'text': '#2C3E50',
            'accent': '#E74C3C'
        }
    }
}

# Brand consistency color palettes
BRAND_PALETTES = {
    'twitter_blue': ['#1DA1F2', '#14171A', '#657786', '#AAB8C2', '#E1E8ED', '#F5F8FA'],
    'tech': ['#3B5998', '#8B9DC3', '#DFE3EE', '#F7F7F7', '#FFFFFF'],
    'creative': ['#E1306C', '#F56040', '#FCAF45', '#833AB4', '#5851DB'],
    'professional': ['#0077B5', '#00A0DC', '#86888A', '#FFFFFF', '#F3F6F8'],
    'nature': ['#4CAF50', '#8BC34A', '#CDDC39', '#FFC107', '#FF9800'],
    'modern': ['#6C63FF', '#4E54C8', '#8F94FB', '#C5CAE9', '#E8EAF6'],
    'warm': ['#FF6B6B', '#FFA07A', '#FFD93D', '#6BCF7F', '#4ECDC4'],
    'cool': ['#00B4DB', '#0083B0', '#6DD5FA', '#2980B9', '#00C9FF'],
    'monochrome': ['#000000', '#333333', '#666666', '#999999', '#CCCCCC', '#FFFFFF']
}


@require_http_methods(["GET", "POST"])
@csrf_exempt
def twitter_creator_home(request):
    """Twitter creator main page"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'twitter_creator'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        context = {
            'specs': TWITTER_SPECS,
            'thread_templates': THREAD_TEMPLATES,
            'brand_palettes': BRAND_PALETTES,
        }
        return render(request, 'image_tools/twitter/home.html', context)


@require_http_methods(["POST"])
@csrf_exempt
def create_header(request):
    """Create Twitter/X header with optimization"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({'error': 'Daily limit reached'}, status=429)

        # Get uploaded image
        img_file = request.FILES.get('image')
        if not img_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        validation_result = validate_image_file(img_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Get parameters
        add_text = request.POST.get('add_text', 'false').lower() == 'true'
        text_content = request.POST.get('text_content', '')
        text_position = request.POST.get('text_position', 'center')
        brand_color = request.POST.get('brand_color', '#1DA1F2')
        show_safe_zones = request.POST.get('show_safe_zones', 'false').lower() == 'true'
        optimize_file_size = request.POST.get('optimize_file_size', 'true').lower() == 'true'

        # Create processing task
        processing_task = create_processing_task(
            request, 'resize', 1, img_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process header
        result = process_twitter_header(
            img_file, add_text, text_content, text_position,
            brand_color, show_safe_zones, optimize_file_size
        )

        if not result['success']:
            if processing_task:
                processing_task.mark_failed(result['error'])
            return JsonResponse({'error': result['error']}, status=500)

        processing_time = time.time() - start_time
        if processing_task:
            processing_task.mark_completed(processing_time)

        # Return image
        response = HttpResponse(result['data'], content_type='image/jpeg')
        safe_filename = sanitize_filename('twitter_header.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        response['X-Content-Type-Options'] = 'nosniff'

        return response

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': 'Processing failed'}, status=500)


@timeout_handler(60)
def process_twitter_header(img_file, add_text, text_content, text_position,
                           brand_color, show_safe_zones, optimize_file_size):
    """Process Twitter header"""
    try:
        # Open image
        img_file.seek(0)
        img = Image.open(img_file)
        img.load()

        # Convert to RGB
        if img.mode != 'RGB':
            if img.mode in ('RGBA', 'LA'):
                background = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'RGBA':
                    background.paste(img, mask=img.split()[3])
                else:
                    background.paste(img)
                img = background
            else:
                img = img.convert('RGB')

        # Get specs
        specs = TWITTER_SPECS['header']
        target_width = specs['width']
        target_height = specs['height']

        # Resize and crop
        img = resize_and_crop_twitter_header(img, target_width, target_height)

        # Add safe zone guides if requested
        if show_safe_zones:
            img = add_header_safe_zones(img)

        # Add text if requested
        if add_text and text_content:
            img = add_text_to_header(img, text_content, text_position, brand_color)

        # Save with optimization
        output = io.BytesIO()

        if optimize_file_size:
            # Optimize to stay under 5MB limit
            quality = 95
            while quality > 60:
                output.seek(0)
                output.truncate(0)
                img.save(output, format='JPEG', quality=quality, optimize=True)

                if output.tell() <= specs['file_size_limit']:
                    break
                quality -= 5
        else:
            img.save(output, format='JPEG', quality=95, optimize=True)

        output.seek(0)
        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Header creation failed: {str(e)}'}


def resize_and_crop_twitter_header(img, target_width, target_height):
    """Resize and crop for Twitter header"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    # Fit to fill the header dimensions
    if img_ratio > target_ratio:
        # Image is wider
        new_height = img_height
        new_width = int(new_height * target_ratio)
    else:
        # Image is taller
        new_width = img_width
        new_height = int(new_width / target_ratio)

    # Try to detect main subject for smart cropping
    try:
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)

        # Edge detection for content-aware cropping
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)

        # Find center of mass of edges
        moments = cv2.moments(edges)
        if moments['m00'] != 0:
            center_x = int(moments['m10'] / moments['m00'])
            center_y = int(moments['m01'] / moments['m00'])
        else:
            center_x = img_width // 2
            center_y = img_height // 2

        # Calculate crop centered on content
        left = max(0, min(center_x - new_width // 2, img_width - new_width))
        top = max(0, min(center_y - new_height // 2, img_height - new_height))
    except:
        # Fallback to center crop
        left = (img_width - new_width) // 2
        top = (img_height - new_height) // 2

    right = left + new_width
    bottom = top + new_height

    cropped = img.crop((left, top, right, bottom))
    resized = cropped.resize((target_width, target_height), Image.LANCZOS)

    return resized


def add_header_safe_zones(img):
    """Add safe zone guides for Twitter header"""
    try:
        specs = TWITTER_SPECS['header']

        # Create overlay
        overlay = img.copy()
        draw = ImageDraw.Draw(overlay, 'RGBA')

        width, height = img.size
        safe_left = specs.get('safe_zone_left', 100)
        safe_right = specs.get('safe_zone_right', 100)

        # Draw safe zones (areas that might be covered by profile picture)
        draw.rectangle(
            [(0, 0), (safe_left, height)],
            fill=(255, 0, 0, 60),
            outline=(255, 0, 0, 150),
            width=2
        )

        draw.rectangle(
            [(width - safe_right, 0), (width, height)],
            fill=(255, 0, 0, 60),
            outline=(255, 0, 0, 150),
            width=2
        )

        # Draw safe content area
        draw.rectangle(
            [(safe_left, 0), (width - safe_right, height)],
            outline=(0, 255, 0, 200),
            width=3
        )

        # Add labels
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
        except:
            font = ImageFont.load_default()

        draw.text((10, 10), "May be covered by profile", fill=(255, 255, 255, 255), font=font)
        draw.text((safe_left + 10, 10), "Safe Zone", fill=(255, 255, 255, 255), font=font)

        return overlay
    except:
        return img


def add_text_to_header(img, text, position, brand_color):
    """Add text overlay to Twitter header"""
    try:
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        txt_layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(txt_layer)

        # Load font
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 72)
        except:
            font = ImageFont.load_default()

        # Parse brand color
        try:
            if brand_color.startswith('#'):
                brand_color = brand_color.lstrip('#')
                r = int(brand_color[0:2], 16)
                g = int(brand_color[2:4], 16)
                b = int(brand_color[4:6], 16)
                text_color = (r, g, b, 255)
            else:
                text_color = (29, 161, 242, 255)  # Twitter blue
        except:
            text_color = (29, 161, 242, 255)

        # Get safe zone boundaries
        specs = TWITTER_SPECS['header']
        safe_left = specs.get('safe_zone_left', 100)
        safe_right = specs.get('safe_zone_right', 100)
        max_width = img.width - safe_left - safe_right - 40

        # Word wrap
        wrapped_text = wrap_text_twitter(text, font, max_width, draw)

        # Get text size
        bbox = draw.multiline_textbbox((0, 0), wrapped_text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]

        # Calculate position
        if position == 'left':
            x = safe_left + 20
        elif position == 'right':
            x = img.width - safe_right - text_width - 20
        else:  # center
            x = (img.width - text_width) // 2

        y = (img.height - text_height) // 2

        # Add shadow
        shadow_offset = 4
        draw.multiline_text(
            (x + shadow_offset, y + shadow_offset),
            wrapped_text,
            font=font,
            fill=(0, 0, 0, 180),
            align='center'
        )

        # Add main text
        draw.multiline_text(
            (x, y),
            wrapped_text,
            font=font,
            fill=text_color,
            align='center'
        )

        # Composite
        img = Image.alpha_composite(img, txt_layer)
        img = img.convert('RGB')

        return img
    except:
        return img.convert('RGB') if img.mode == 'RGBA' else img


def wrap_text_twitter(text, font, max_width, draw):
    """Wrap text for Twitter header"""
    try:
        words = text.split()
        lines = []
        current_line = []

        for word in words:
            test_line = ' '.join(current_line + [word])
            bbox = draw.textbbox((0, 0), test_line, font=font)

            if bbox[2] - bbox[0] <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(' '.join(current_line))
                current_line = [word]

        if current_line:
            lines.append(' '.join(current_line))

        return '\n'.join(lines)
    except:
        return text


@require_http_methods(["POST"])
@csrf_exempt
def create_thread_images(request):
    """Create consistent branded images for Twitter thread"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({'error': 'Daily limit reached'}, status=429)

        # Get thread content
        thread_data = request.POST.get('thread_data', '[]')
        try:
            thread_tweets = json.loads(thread_data)
        except:
            return JsonResponse({'error': 'Invalid thread data'}, status=400)

        if not thread_tweets or len(thread_tweets) < 2:
            return JsonResponse({'error': 'Thread must have at least 2 tweets'}, status=400)

        if len(thread_tweets) > 25:
            return JsonResponse({'error': 'Maximum 25 tweets per thread'}, status=400)

        # Get template and branding
        template = request.POST.get('template', 'educational')
        brand_palette = request.POST.get('brand_palette', 'twitter_blue')
        custom_colors = request.POST.get('custom_colors', '')

        # Validate template
        if template not in THREAD_TEMPLATES:
            template = 'educational'

        # Get brand colors
        if custom_colors:
            try:
                colors = json.loads(custom_colors)
            except:
                colors = THREAD_TEMPLATES[template]['colors']
        else:
            if brand_palette in BRAND_PALETTES:
                colors = {
                    'bg': BRAND_PALETTES[brand_palette][0],
                    'text': BRAND_PALETTES[brand_palette][1],
                    'accent': BRAND_PALETTES[brand_palette][2]
                }
            else:
                colors = THREAD_TEMPLATES[template]['colors']

        # Process thread
        result = process_twitter_thread(thread_tweets, template, colors)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        # Return ZIP
        response = HttpResponse(result['data'], content_type='application/zip')
        safe_filename = sanitize_filename('twitter_thread.zip')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(180)
def process_twitter_thread(thread_tweets, template, colors):
    """Process Twitter thread images"""
    try:
        template_config = THREAD_TEMPLATES[template]

        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for i, tweet in enumerate(thread_tweets):
                # Create thread image
                img = create_thread_tweet_image(
                    tweet, i + 1, len(thread_tweets),
                    template_config, colors
                )

                # Save to buffer
                img_buffer = io.BytesIO()
                img.save(img_buffer, format='PNG', optimize=True)
                img_buffer.seek(0)

                # Add to ZIP
                filename = f'thread_{i+1:02d}_of_{len(thread_tweets)}.png'
                zip_file.writestr(filename, img_buffer.read())

        zip_buffer.seek(0)
        return {'success': True, 'data': zip_buffer.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


def create_thread_tweet_image(text, number, total, template_config, colors):
    """Create single thread tweet image"""
    try:
        # Image dimensions
        width = 1200
        height = 675

        # Create base image
        img = Image.new('RGB', (width, height), parse_hex_color(colors['bg']))
        draw = ImageDraw.Draw(img)

        # Add decorative elements based on style
        if template_config['style'] == 'clean':
            # Add subtle border
            border_color = parse_hex_color(colors['accent'])
            draw.rectangle([(0, 0), (width-1, height-1)], outline=border_color, width=5)

        elif template_config['style'] == 'bold':
            # Add accent bar at top
            accent_height = 20
            draw.rectangle(
                [(0, 0), (width, accent_height)],
                fill=parse_hex_color(colors['accent'])
            )

        elif template_config['style'] == 'elegant':
            # Add corner decorations
            corner_size = 50
            accent_color = parse_hex_color(colors['accent'])
            draw.line([(0, 0), (corner_size, 0)], fill=accent_color, width=3)
            draw.line([(0, 0), (0, corner_size)], fill=accent_color, width=3)
            draw.line([(width-corner_size, 0), (width, 0)], fill=accent_color, width=3)
            draw.line([(width-1, 0), (width-1, corner_size)], fill=accent_color, width=3)

        # Load fonts
        try:
            title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 48)
            text_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
            number_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 32)
        except:
            title_font = ImageFont.load_default()
            text_font = ImageFont.load_default()
            number_font = ImageFont.load_default()

        # Add numbering if enabled
        y_offset = 80
        if template_config['numbering']:
            number_text = f"{number}/{total}"
            number_color = parse_hex_color(colors['accent'])
            draw.text((50, 30), number_text, font=number_font, fill=number_color)
            y_offset = 100

        # Add tweet text
        text_color = parse_hex_color(colors['text'])
        max_width = width - 100

        # Word wrap
        wrapped_text = wrap_text_for_thread(text, text_font, max_width, draw)

        # Draw text
        draw.multiline_text(
            (50, y_offset),
            wrapped_text,
            font=text_font,
            fill=text_color,
            spacing=10
        )

        # Add footer with branding
        footer_y = height - 50
        footer_text = f"Thread {number} of {total}"
        draw.text((50, footer_y), footer_text, font=number_font, fill=parse_hex_color(colors['accent']))

        return img

    except Exception as e:
        # Return blank image on error
        return Image.new('RGB', (1200, 675), (255, 255, 255))


def wrap_text_for_thread(text, font, max_width, draw):
    """Wrap text for thread images"""
    try:
        words = text.split()
        lines = []
        current_line = []

        for word in words:
            test_line = ' '.join(current_line + [word])
            bbox = draw.textbbox((0, 0), test_line, font=font)

            if bbox[2] - bbox[0] <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(' '.join(current_line))
                current_line = [word]

        if current_line:
            lines.append(' '.join(current_line))

        return '\n'.join(lines)
    except:
        return text


def parse_hex_color(color_string):
    """Parse hex color to RGB tuple"""
    try:
        if color_string.startswith('#'):
            color_string = color_string.lstrip('#')
        r = int(color_string[0:2], 16)
        g = int(color_string[2:4], 16)
        b = int(color_string[4:6], 16)
        return (r, g, b)
    except:
        return (255, 255, 255)


@require_http_methods(["POST"])
@csrf_exempt
def format_tweet_screenshot(request):
    """Format screenshot for optimal Twitter posting"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({'error': 'Daily limit reached'}, status=429)

        img_file = request.FILES.get('image')
        if not img_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        validation_result = validate_image_file(img_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        result = optimize_tweet_screenshot(img_file)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='image/png')
        safe_filename = sanitize_filename('tweet_screenshot.png')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(30)
def optimize_tweet_screenshot(img_file):
    """Optimize screenshot for Twitter posting"""
    try:
        img_file.seek(0)
        img = Image.open(img_file)
        img.load()

        # Ensure RGB mode
        if img.mode not in ('RGB', 'RGBA'):
            img = img.convert('RGB')

        # Optimal dimensions for Twitter
        max_width = 1200
        max_height = 675

        # Maintain aspect ratio
        img.thumbnail((max_width, max_height), Image.LANCZOS)

        # Add subtle border
        border_width = 2
        bordered = Image.new('RGB',
                             (img.width + border_width*2, img.height + border_width*2),
                             (220, 220, 220))
        bordered.paste(img, (border_width, border_width))

        # Optimize file size
        output = io.BytesIO()
        bordered.save(output, format='PNG', optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


@require_http_methods(["GET"])
def get_brand_palette(request, palette_name):
    """Get brand palette colors"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    if palette_name not in BRAND_PALETTES:
        return JsonResponse({'error': 'Palette not found'}, status=404)

    return JsonResponse({
        'palette': palette_name,
        'colors': BRAND_PALETTES[palette_name]
    })


@require_http_methods(["GET"])
def get_thread_templates(request):
    """Get available thread templates"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    templates_list = [
        {
            'id': key,
            'name': value['name'],
            'style': value['style'],
            'numbering': value['numbering']
        }
        for key, value in THREAD_TEMPLATES.items()
    ]

    return JsonResponse({'templates': templates_list})


@require_http_methods(["POST"])
@csrf_exempt
def analyze_engagement(request):
    """Analyze image for potential engagement (preview analytics)"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        img_file = request.FILES.get('image')
        if not img_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Simple engagement analysis based on image properties
        img_file.seek(0)
        img = Image.open(img_file)

        analysis = {
            'dimensions': f"{img.width}x{img.height}",
            'aspect_ratio': round(img.width / img.height, 2),
            'file_size': img_file.size,
            'format': img.format,
            'recommendations': []
        }

        # Check dimensions
        if img.width < 600 or img.height < 335:
            analysis['recommendations'].append('Image is smaller than recommended size (600x335)')

        # Check aspect ratio
        optimal_ratio = 16/9
        if abs(analysis['aspect_ratio'] - optimal_ratio) > 0.5:
            analysis['recommendations'].append(f'Consider using 16:9 aspect ratio for better display')

        # Check file size
        if img_file.size > 5 * 1024 * 1024:
            analysis['recommendations'].append('File size exceeds 5MB, consider optimizing')

        # Analyze colors
        try:
            colors = img.getcolors(maxcolors=100000)
            if colors:
                num_colors = len(colors)
                if num_colors < 100:
                    analysis['recommendations'].append('Image has limited color palette, may appear dull')
                elif num_colors > 50000:
                    analysis['recommendations'].append('Image has many colors, may compress poorly')
        except:
            pass

        # Check brightness
        try:
            grayscale = img.convert('L')
            histogram = grayscale.histogram()
            avg_brightness = sum(i * histogram[i] for i in range(256)) / sum(histogram)

            if avg_brightness < 85:
                analysis['recommendations'].append('Image is quite dark, may not display well')
            elif avg_brightness > 200:
                analysis['recommendations'].append('Image is quite bright, consider adding contrast')
        except:
            pass

        if not analysis['recommendations']:
            analysis['recommendations'].append('Image looks good for Twitter!')

        # Engagement prediction (simplified)
        score = 70
        if 1000 <= img.width <= 1500 and 500 <= img.height <= 800:
            score += 10
        if img_file.size < 1024 * 1024:  # Under 1MB
            score += 10
        if 100 <= avg_brightness <= 180:
            score += 10

        analysis['engagement_score'] = min(score, 100)

        return JsonResponse(analysis)

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)