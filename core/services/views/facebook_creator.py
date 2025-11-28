from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
import io
import time
import numpy as np
import cv2

from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

# Facebook specifications
FACEBOOK_SPECS = {
    'profile': {
        'width': 180,
        'height': 180,
        'display_width': 170,
        'display_height': 170,
        'name': 'Profile Picture',
        'aspect': '1:1',
        'safe_zone': 10  # pixels from edge
    },
    'cover': {
        'width': 820,
        'height': 312,
        'mobile_width': 640,
        'mobile_height': 360,
        'name': 'Cover Photo',
        'aspect': '2.63:1',
        'safe_zone_top': 75,  # pixels from top (for mobile crop)
        'safe_zone_bottom': 75  # pixels from bottom
    },
    'event_cover': {
        'width': 1920,
        'height': 1080,
        'mobile_width': 560,
        'mobile_height': 315,
        'name': 'Event Cover',
        'aspect': '16:9'
    },
    'group_cover': {
        'width': 1640,
        'height': 856,
        'name': 'Group Cover',
        'aspect': '1.91:1'
    },
    'business_page_cover': {
        'width': 820,
        'height': 312,
        'name': 'Business Page Cover',
        'aspect': '2.63:1'
    }
}

# Template themes
FACEBOOK_TEMPLATES = {
    'cover': {
        'professional': ['corporate', 'minimal', 'modern', 'elegant'],
        'creative': ['colorful', 'artistic', 'vibrant', 'gradient'],
        'personal': ['casual', 'lifestyle', 'family', 'travel'],
        'business': ['tech', 'finance', 'retail', 'services']
    },
    'event': {
        'celebration': ['birthday', 'anniversary', 'party', 'graduation'],
        'professional': ['conference', 'seminar', 'workshop', 'meetup'],
        'fundraiser': ['charity', 'campaign', 'awareness'],
        'social': ['gathering', 'reunion', 'networking']
    }
}


@require_http_methods(["GET", "POST"])
@csrf_exempt
def facebook_creator_home(request):
    """Facebook creator main page"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'facebook_creator'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        context = {
            'specs': FACEBOOK_SPECS,
            'templates': FACEBOOK_TEMPLATES,
        }
        return render(request, 'image_tools/facebook/home.html', context)


@require_http_methods(["POST"])
@csrf_exempt
def create_cover_photo(request):
    """Create Facebook cover photo with safe zone guides"""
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
        cover_type = request.POST.get('cover_type', 'cover')  # cover, event_cover, group_cover
        show_safe_zones = request.POST.get('show_safe_zones', 'false').lower() == 'true'
        add_text = request.POST.get('add_text', 'false').lower() == 'true'
        text_content = request.POST.get('text_content', '')
        text_position = request.POST.get('text_position', 'center')
        optimize_mobile = request.POST.get('optimize_mobile', 'true').lower() == 'true'

        # Validate cover type
        if cover_type not in FACEBOOK_SPECS:
            cover_type = 'cover'

        # Create processing task
        processing_task = create_processing_task(
            request, 'resize', 1, img_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process cover
        result = process_facebook_cover(
            img_file, cover_type, show_safe_zones, add_text,
            text_content, text_position, optimize_mobile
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
        safe_filename = sanitize_filename(f'facebook_{cover_type}.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        response['X-Content-Type-Options'] = 'nosniff'

        return response

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': 'Processing failed'}, status=500)


@timeout_handler(60)
def process_facebook_cover(img_file, cover_type, show_safe_zones, add_text,
                           text_content, text_position, optimize_mobile):
    """Process Facebook cover photo"""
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
        specs = FACEBOOK_SPECS[cover_type]
        target_width = specs['width']
        target_height = specs['height']

        # Resize and crop
        img = resize_and_crop_cover(img, target_width, target_height, optimize_mobile)

        # Add safe zone guides if requested
        if show_safe_zones:
            img = add_safe_zone_guides(img, cover_type)

        # Add text if requested
        if add_text and text_content:
            img = add_text_to_cover(img, text_content, text_position, cover_type)

        # Save
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Cover creation failed: {str(e)}'}


def resize_and_crop_cover(img, target_width, target_height, optimize_mobile=True):
    """Resize and crop for Facebook cover with mobile optimization"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    if optimize_mobile:
        # Optimize for both desktop and mobile views
        # Leave more space at top and bottom for mobile crop
        if img_ratio > target_ratio:
            new_height = int(img_height * 1.2)  # Add 20% vertical padding
            new_width = int(new_height * target_ratio)
        else:
            new_width = int(img_width * 1.2)
            new_height = int(new_width / target_ratio)
    else:
        # Standard fit
        if img_ratio > target_ratio:
            new_height = img_height
            new_width = int(new_height * target_ratio)
        else:
            new_width = img_width
            new_height = int(new_width / target_ratio)

    # Detect faces for smart positioning
    try:
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, 1.1, 4)

        if len(faces) > 0:
            # Get center of faces
            face_centers_y = [y + h//2 for (x, y, w, h) in faces]
            avg_face_y = sum(face_centers_y) // len(face_centers_y)

            # Center crop around faces
            top = max(0, min(avg_face_y - new_height // 2, img_height - new_height))
        else:
            top = (img_height - new_height) // 2
    except:
        top = (img_height - new_height) // 2

    # Center crop horizontally
    left = (img_width - new_width) // 2
    right = left + new_width
    bottom = top + new_height

    cropped = img.crop((left, top, right, bottom))
    resized = cropped.resize((target_width, target_height), Image.LANCZOS)

    return resized


def add_safe_zone_guides(img, cover_type):
    """Add safe zone guide overlays"""
    try:
        specs = FACEBOOK_SPECS[cover_type]

        # Create overlay
        overlay = img.copy()
        draw = ImageDraw.Draw(overlay, 'RGBA')

        width, height = img.size

        if cover_type == 'cover':
            # Desktop cover safe zones
            safe_top = specs.get('safe_zone_top', 0)
            safe_bottom = specs.get('safe_zone_bottom', 0)

            # Draw safe zone rectangles (semi-transparent red)
            if safe_top > 0:
                draw.rectangle([(0, 0), (width, safe_top)],
                               fill=(255, 0, 0, 80), outline=(255, 0, 0, 150), width=2)

            if safe_bottom > 0:
                draw.rectangle([(0, height - safe_bottom), (width, height)],
                               fill=(255, 0, 0, 80), outline=(255, 0, 0, 150), width=2)

            # Draw center safe zone (green - this will always be visible)
            safe_center_top = safe_top
            safe_center_bottom = height - safe_bottom
            draw.rectangle([(0, safe_center_top), (width, safe_center_bottom)],
                           outline=(0, 255, 0, 200), width=3)

            # Add text labels
            try:
                font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
            except:
                font = ImageFont.load_default()

            draw.text((10, 10), "May be cropped on mobile", fill=(255, 255, 255, 255), font=font)
            draw.text((10, safe_center_top + 10), "Safe Zone (Always Visible)",
                      fill=(255, 255, 255, 255), font=font)

        elif cover_type == 'profile':
            # Profile picture safe zone (circular)
            safe_zone = specs.get('safe_zone', 10)
            center_x, center_y = width // 2, height // 2
            radius = min(width, height) // 2 - safe_zone

            # Draw circle guide
            draw.ellipse(
                [(center_x - radius, center_y - radius),
                 (center_x + radius, center_y + radius)],
                outline=(0, 255, 0, 200), width=3
            )

        return overlay

    except Exception as e:
        return img


def add_text_to_cover(img, text, position, cover_type):
    """Add text overlay to cover photo"""
    try:
        # Convert to RGBA
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        txt_layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(txt_layer)

        # Load font
        try:
            font_size = 60 if cover_type in ['cover', 'business_page_cover'] else 80
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", font_size)
        except:
            font = ImageFont.load_default()

        # Word wrap
        max_width = img.width - 100
        wrapped_text = wrap_text_simple(text, font, max_width, draw)

        # Get text size
        bbox = draw.multiline_textbbox((0, 0), wrapped_text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]

        # Calculate position
        x = (img.width - text_width) // 2

        specs = FACEBOOK_SPECS[cover_type]
        safe_top = specs.get('safe_zone_top', 50)
        safe_bottom = specs.get('safe_zone_bottom', 50)

        if position == 'top':
            y = safe_top + 20
        elif position == 'center':
            y = (img.height - text_height) // 2
        else:  # bottom
            y = img.height - text_height - safe_bottom - 20

        # Add text shadow
        shadow_offset = 3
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
            fill=(255, 255, 255, 255),
            align='center'
        )

        # Composite
        img = Image.alpha_composite(img, txt_layer)
        img = img.convert('RGB')

        return img

    except Exception as e:
        return img.convert('RGB') if img.mode == 'RGBA' else img


def wrap_text_simple(text, font, max_width, draw):
    """Simple text wrapping"""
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
def create_profile_picture(request):
    """Create Facebook profile picture with face detection"""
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

        result = process_profile_picture(img_file)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='image/jpeg')
        safe_filename = sanitize_filename('facebook_profile.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(30)
def process_profile_picture(img_file):
    """Process profile picture with smart face cropping"""
    try:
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

        # Detect face
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, 1.1, 4)

        target_size = 180

        if len(faces) > 0:
            # Get largest face
            largest_face = max(faces, key=lambda f: f[2] * f[3])
            x, y, w, h = largest_face

            # Calculate crop area centered on face
            face_center_x = x + w // 2
            face_center_y = y + h // 2

            # Make crop square and larger than face
            crop_size = int(max(w, h) * 1.8)

            left = max(0, face_center_x - crop_size // 2)
            top = max(0, face_center_y - crop_size // 2)
            right = min(img.width, left + crop_size)
            bottom = min(img.height, top + crop_size)

            # Adjust if crop goes out of bounds
            if right - left < crop_size:
                left = max(0, right - crop_size)
            if bottom - top < crop_size:
                top = max(0, bottom - crop_size)

            cropped = img.crop((left, top, right, bottom))
        else:
            # No face - center crop
            size = min(img.width, img.height)
            left = (img.width - size) // 2
            top = (img.height - size) // 2
            cropped = img.crop((left, top, left + size, top + size))

        # Resize to target
        resized = cropped.resize((target_size, target_size), Image.LANCZOS)

        # Enhance quality
        resized = ImageEnhance.Sharpness(resized).enhance(1.2)
        resized = ImageEnhance.Contrast(resized).enhance(1.05)

        # Save
        output = io.BytesIO()
        resized.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


@require_http_methods(["POST"])
@csrf_exempt
def create_event_cover(request):
    """Create Facebook event cover"""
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

        # Get event details
        event_title = request.POST.get('event_title', '')
        event_date = request.POST.get('event_date', '')
        event_location = request.POST.get('event_location', '')

        result = process_event_cover(img_file, event_title, event_date, event_location)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='image/jpeg')
        safe_filename = sanitize_filename('facebook_event_cover.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(60)
def process_event_cover(img_file, event_title, event_date, event_location):
    """Process event cover with event details"""
    try:
        img_file.seek(0)
        img = Image.open(img_file)
        img.load()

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

        # Resize to event cover dimensions
        specs = FACEBOOK_SPECS['event_cover']
        img = resize_and_crop_cover(img, specs['width'], specs['height'], False)

        # Add event information overlay if provided
        if event_title or event_date or event_location:
            img = add_event_details_overlay(img, event_title, event_date, event_location)

        output = io.BytesIO()
        img.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


def add_event_details_overlay(img, title, date, location):
    """Add event details overlay"""
    try:
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Create semi-transparent overlay at bottom
        overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # Add dark gradient at bottom
        overlay_height = 300
        for y in range(img.height - overlay_height, img.height):
            alpha = int(180 * ((y - (img.height - overlay_height)) / overlay_height))
            draw.rectangle([(0, y), (img.width, y + 1)], fill=(0, 0, 0, alpha))

        # Add text
        try:
            title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 72)
            detail_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
        except:
            title_font = ImageFont.load_default()
            detail_font = ImageFont.load_default()

        y_pos = img.height - 250

        if title:
            draw.text((50, y_pos), title, font=title_font, fill=(255, 255, 255, 255))
            y_pos += 90

        if date:
            draw.text((50, y_pos), f"📅 {date}", font=detail_font, fill=(255, 255, 255, 255))
            y_pos += 50

        if location:
            draw.text((50, y_pos), f"📍 {location}", font=detail_font, fill=(255, 255, 255, 255))

        # Composite
        img = Image.alpha_composite(img, overlay)
        img = img.convert('RGB')

        return img
    except:
        return img.convert('RGB') if img.mode == 'RGBA' else img


@require_http_methods(["POST"])
@csrf_exempt
def preview_mobile(request):
    """Preview how cover will look on mobile"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        img_file = request.FILES.get('image')
        if not img_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        validation_result = validate_image_file(img_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        result = create_mobile_preview(img_file)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='image/jpeg')
        response['Content-Disposition'] = 'inline; filename="mobile_preview.jpg"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


def create_mobile_preview(img_file):
    """Create mobile preview of cover photo"""
    try:
        img_file.seek(0)
        img = Image.open(img_file)
        img.load()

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

        # Desktop cover size
        desktop = resize_and_crop_cover(img, 820, 312, False)

        # Mobile crop (center 640x360 from desktop)
        mobile_width = 640
        mobile_height = 360

        # Calculate mobile crop from desktop cover
        left = (desktop.width - mobile_width) // 2
        top = (desktop.height - mobile_height) // 2
        mobile = desktop.crop((left, top, left + mobile_width, top + mobile_height))

        # Create side-by-side comparison
        preview_width = desktop.width + 50 + mobile_width
        preview_height = max(desktop.height, mobile_height) + 100

        preview = Image.new('RGB', (preview_width, preview_height), (240, 240, 240))

        # Paste desktop version
        preview.paste(desktop, (25, 50))

        # Paste mobile version
        mobile_x = desktop.width + 50 + 25
        preview.paste(mobile, (mobile_x, 50))

        # Add labels
        draw = ImageDraw.Draw(preview)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 20)
        except:
            font = ImageFont.load_default()

        draw.text((25, 20), "Desktop View (820×312)", font=font, fill=(0, 0, 0))
        draw.text((mobile_x, 20), "Mobile View (640×360)", font=font, fill=(0, 0, 0))

        output = io.BytesIO()
        preview.save(output, format='JPEG', quality=90)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


@require_http_methods(["GET"])
def get_facebook_templates(request, category):
    """Get Facebook templates"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    if category not in FACEBOOK_TEMPLATES:
        return JsonResponse({'error': 'Invalid category'}, status=404)

    return JsonResponse({
        'category': category,
        'templates': FACEBOOK_TEMPLATES[category]
    })