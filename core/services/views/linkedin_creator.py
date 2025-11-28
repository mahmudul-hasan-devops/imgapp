from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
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

# LinkedIn specifications
LINKEDIN_SPECS = {
    'profile': {
        'width': 400,
        'height': 400,
        'display_size': 300,
        'name': 'Profile Picture',
        'aspect': '1:1',
        'file_size_limit': 8 * 1024 * 1024  # 8MB
    },
    'banner': {
        'width': 1584,
        'height': 396,
        'mobile_width': 1128,
        'mobile_height': 376,
        'name': 'Personal Banner',
        'aspect': '4:1',
        'file_size_limit': 8 * 1024 * 1024
    },
    'post_image': {
        'width': 1200,
        'height': 627,
        'name': 'Post Image',
        'aspect': '1.91:1',
        'file_size_limit': 5 * 1024 * 1024
    },
    'company_logo': {
        'width': 300,
        'height': 300,
        'display_size': 300,
        'name': 'Company Logo',
        'aspect': '1:1',
        'file_size_limit': 4 * 1024 * 1024
    },
    'company_cover': {
        'width': 1128,
        'height': 191,
        'name': 'Company Cover Image',
        'aspect': '5.9:1',
        'file_size_limit': 4 * 1024 * 1024
    },
    'article_image': {
        'width': 1200,
        'height': 627,
        'name': 'Article Image',
        'aspect': '1.91:1',
        'file_size_limit': 5 * 1024 * 1024
    },
    'background_photo': {
        'width': 1584,
        'height': 396,
        'name': 'Background Photo',
        'aspect': '4:1',
        'file_size_limit': 8 * 1024 * 1024
    }
}

# Professional templates by industry
PROFESSIONAL_TEMPLATES = {
    'technology': {
        'name': 'Technology',
        'colors': {
            'primary': '#0077B5',
            'secondary': '#00A0DC',
            'accent': '#86888A',
            'text': '#2C3E50',
            'background': '#F3F6F8'
        },
        'style': 'modern',
        'font_weight': 'bold'
    },
    'finance': {
        'name': 'Finance',
        'colors': {
            'primary': '#1C3D5A',
            'secondary': '#2E5F85',
            'accent': '#B8860B',
            'text': '#1A1A1A',
            'background': '#F5F5F5'
        },
        'style': 'corporate',
        'font_weight': 'bold'
    },
    'healthcare': {
        'name': 'Healthcare',
        'colors': {
            'primary': '#00A0B0',
            'secondary': '#6699CC',
            'accent': '#EDC951',
            'text': '#333333',
            'background': '#FFFFFF'
        },
        'style': 'clean',
        'font_weight': 'regular'
    },
    'education': {
        'name': 'Education',
        'colors': {
            'primary': '#4A90E2',
            'secondary': '#7CB342',
            'accent': '#FFA726',
            'text': '#37474F',
            'background': '#FAFAFA'
        },
        'style': 'friendly',
        'font_weight': 'regular'
    },
    'consulting': {
        'name': 'Consulting',
        'colors': {
            'primary': '#2C3E50',
            'secondary': '#34495E',
            'accent': '#3498DB',
            'text': '#1A1A1A',
            'background': '#ECF0F1'
        },
        'style': 'professional',
        'font_weight': 'bold'
    },
    'creative': {
        'name': 'Creative',
        'colors': {
            'primary': '#E74C3C',
            'secondary': '#9B59B6',
            'accent': '#F39C12',
            'text': '#2C3E50',
            'background': '#FFFFFF'
        },
        'style': 'vibrant',
        'font_weight': 'bold'
    },
    'legal': {
        'name': 'Legal',
        'colors': {
            'primary': '#1A1A1A',
            'secondary': '#424242',
            'accent': '#8B7355',
            'text': '#000000',
            'background': '#F8F8F8'
        },
        'style': 'formal',
        'font_weight': 'bold'
    },
    'marketing': {
        'name': 'Marketing',
        'colors': {
            'primary': '#FF6B6B',
            'secondary': '#4ECDC4',
            'accent': '#FFE66D',
            'text': '#2C3E50',
            'background': '#FFFFFF'
        },
        'style': 'dynamic',
        'font_weight': 'bold'
    },
    'real_estate': {
        'name': 'Real Estate',
        'colors': {
            'primary': '#2C5F2D',
            'secondary': '#97BC62',
            'accent': '#D4AF37',
            'text': '#1A1A1A',
            'background': '#FAFAFA'
        },
        'style': 'elegant',
        'font_weight': 'regular'
    },
    'retail': {
        'name': 'Retail',
        'colors': {
            'primary': '#E63946',
            'secondary': '#F1FAEE',
            'accent': '#A8DADC',
            'text': '#1D3557',
            'background': '#FFFFFF'
        },
        'style': 'friendly',
        'font_weight': 'regular'
    }
}

# Corporate templates
CORPORATE_TEMPLATES = {
    'executive': {
        'name': 'Executive',
        'layout': 'minimal',
        'text_position': 'bottom-left',
        'show_title': True,
        'show_tagline': True
    },
    'team': {
        'name': 'Team',
        'layout': 'centered',
        'text_position': 'center',
        'show_title': True,
        'show_tagline': True
    },
    'brand': {
        'name': 'Brand',
        'layout': 'full',
        'text_position': 'custom',
        'show_title': True,
        'show_tagline': True
    },
    'minimal': {
        'name': 'Minimal',
        'layout': 'simple',
        'text_position': 'bottom',
        'show_title': True,
        'show_tagline': False
    }
}

# Infographic templates
INFOGRAPHIC_TYPES = {
    'statistics': {
        'name': 'Statistics',
        'elements': ['numbers', 'charts', 'icons'],
        'layout': 'grid'
    },
    'process': {
        'name': 'Process Flow',
        'elements': ['arrows', 'steps', 'timeline'],
        'layout': 'horizontal'
    },
    'comparison': {
        'name': 'Comparison',
        'elements': ['vs', 'columns', 'highlights'],
        'layout': 'split'
    },
    'timeline': {
        'name': 'Timeline',
        'elements': ['dates', 'milestones', 'dots'],
        'layout': 'vertical'
    },
    'hierarchy': {
        'name': 'Hierarchy',
        'elements': ['levels', 'boxes', 'connectors'],
        'layout': 'pyramid'
    }
}


@require_http_methods(["GET", "POST"])
@csrf_exempt
def linkedin_creator_home(request):
    """LinkedIn creator main page"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'linkedin_creator'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        context = {
            'specs': LINKEDIN_SPECS,
            'professional_templates': PROFESSIONAL_TEMPLATES,
            'corporate_templates': CORPORATE_TEMPLATES,
            'infographic_types': INFOGRAPHIC_TYPES,
        }
        return render(request, 'image_tools/linkedin/home.html', context)


@require_http_methods(["POST"])
@csrf_exempt
def create_banner(request):
    """Create LinkedIn banner/background photo"""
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
        banner_type = request.POST.get('banner_type', 'banner')  # banner or background_photo
        industry = request.POST.get('industry', 'technology')
        add_text = request.POST.get('add_text', 'false').lower() == 'true'
        title_text = request.POST.get('title_text', '')
        tagline_text = request.POST.get('tagline_text', '')
        text_position = request.POST.get('text_position', 'bottom-left')
        template = request.POST.get('template', 'executive')

        # Validate parameters
        if banner_type not in ['banner', 'background_photo']:
            banner_type = 'banner'

        if industry not in PROFESSIONAL_TEMPLATES:
            industry = 'technology'

        if template not in CORPORATE_TEMPLATES:
            template = 'executive'

        # Create processing task
        processing_task = create_processing_task(
            request, 'resize', 1, img_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process banner
        result = process_linkedin_banner(
            img_file, banner_type, industry, add_text,
            title_text, tagline_text, text_position, template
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
        safe_filename = sanitize_filename(f'linkedin_{banner_type}.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        response['X-Content-Type-Options'] = 'nosniff'

        return response

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': 'Processing failed'}, status=500)


@timeout_handler(60)
def process_linkedin_banner(img_file, banner_type, industry, add_text,
                            title_text, tagline_text, text_position, template):
    """Process LinkedIn banner"""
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
        specs = LINKEDIN_SPECS[banner_type]
        target_width = specs['width']
        target_height = specs['height']

        # Resize and crop
        img = resize_and_crop_linkedin_banner(img, target_width, target_height)

        # Apply professional enhancement
        img = apply_professional_enhancement(img, industry)

        # Add text overlay if requested
        if add_text and (title_text or tagline_text):
            img = add_text_to_banner(
                img, title_text, tagline_text, text_position,
                industry, template
            )

        # Optimize file size
        output = io.BytesIO()
        quality = 95

        while quality > 60:
            output.seek(0)
            output.truncate(0)
            img.save(output, format='JPEG', quality=quality, optimize=True)

            if output.tell() <= specs['file_size_limit']:
                break
            quality -= 5

        output.seek(0)
        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Banner creation failed: {str(e)}'}


def resize_and_crop_linkedin_banner(img, target_width, target_height):
    """Resize and crop for LinkedIn banner"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    # Smart cropping with face detection
    try:
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, 1.1, 4)

        if len(faces) > 0:
            # Get center of faces
            face_centers_x = [x + w//2 for (x, y, w, h) in faces]
            avg_face_x = sum(face_centers_x) // len(face_centers_x)

            # Calculate crop dimensions
            if img_ratio > target_ratio:
                new_height = img_height
                new_width = int(new_height * target_ratio)
            else:
                new_width = img_width
                new_height = int(new_width / target_ratio)

            # Center crop around faces horizontally
            left = max(0, min(avg_face_x - new_width // 2, img_width - new_width))
            top = (img_height - new_height) // 2
        else:
            # No faces - use content-aware cropping
            gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray, 50, 150)

            moments = cv2.moments(edges)
            if moments['m00'] != 0:
                center_x = int(moments['m10'] / moments['m00'])
                center_y = int(moments['m01'] / moments['m00'])
            else:
                center_x = img_width // 2
                center_y = img_height // 2

            if img_ratio > target_ratio:
                new_height = img_height
                new_width = int(new_height * target_ratio)
            else:
                new_width = img_width
                new_height = int(new_width / target_ratio)

            left = max(0, min(center_x - new_width // 2, img_width - new_width))
            top = max(0, min(center_y - new_height // 2, img_height - new_height))

    except:
        # Fallback to center crop
        if img_ratio > target_ratio:
            new_height = img_height
            new_width = int(new_height * target_ratio)
        else:
            new_width = img_width
            new_height = int(new_width / target_ratio)

        left = (img_width - new_width) // 2
        top = (img_height - new_height) // 2

    right = left + new_width
    bottom = top + new_height

    cropped = img.crop((left, top, right, bottom))
    resized = cropped.resize((target_width, target_height), Image.LANCZOS)

    return resized


def apply_professional_enhancement(img, industry):
    """Apply professional enhancements based on industry"""
    try:
        template = PROFESSIONAL_TEMPLATES[industry]

        # Enhance sharpness
        img = ImageEnhance.Sharpness(img).enhance(1.1)

        # Adjust contrast based on style
        if template['style'] in ['corporate', 'formal', 'professional']:
            img = ImageEnhance.Contrast(img).enhance(1.15)
        elif template['style'] in ['modern', 'dynamic']:
            img = ImageEnhance.Contrast(img).enhance(1.2)
        else:
            img = ImageEnhance.Contrast(img).enhance(1.05)

        # Subtle color adjustment
        if template['style'] == 'vibrant':
            img = ImageEnhance.Color(img).enhance(1.15)
        elif template['style'] in ['corporate', 'formal']:
            img = ImageEnhance.Color(img).enhance(0.95)
        else:
            img = ImageEnhance.Color(img).enhance(1.05)

        return img
    except:
        return img


def add_text_to_banner(img, title, tagline, position, industry, template):
    """Add professional text overlay to banner"""
    try:
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        txt_layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(txt_layer)

        # Get industry colors
        colors = PROFESSIONAL_TEMPLATES[industry]['colors']
        template_config = CORPORATE_TEMPLATES[template]

        # Load fonts
        try:
            title_size = 64 if img.width > 1000 else 48
            tagline_size = 32 if img.width > 1000 else 24

            if PROFESSIONAL_TEMPLATES[industry]['font_weight'] == 'bold':
                title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", title_size)
                tagline_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", tagline_size)
            else:
                title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", title_size)
                tagline_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", tagline_size)
        except:
            title_font = ImageFont.load_default()
            tagline_font = ImageFont.load_default()

        # Parse colors
        text_color = parse_hex_color(colors['text'])
        accent_color = parse_hex_color(colors['accent'])

        # Add semi-transparent overlay for better text readability
        overlay_height = 150
        if position == 'bottom-left' or position == 'bottom':
            for y in range(img.height - overlay_height, img.height):
                alpha = int(180 * ((y - (img.height - overlay_height)) / overlay_height))
                draw.rectangle(
                    [(0, y), (img.width, y + 1)],
                    fill=(0, 0, 0, alpha)
                )
        elif position == 'top':
            for y in range(0, overlay_height):
                alpha = int(180 * (1 - y / overlay_height))
                draw.rectangle(
                    [(0, y), (img.width, y + 1)],
                    fill=(0, 0, 0, alpha)
                )

        # Calculate text positions
        margin = 50

        if position == 'bottom-left':
            title_x = margin
            title_y = img.height - overlay_height + 30
            tagline_x = margin
            tagline_y = title_y + 70

        elif position == 'bottom':
            if title:
                title_bbox = draw.textbbox((0, 0), title, font=title_font)
                title_width = title_bbox[2] - title_bbox[0]
                title_x = (img.width - title_width) // 2
            else:
                title_x = img.width // 2

            title_y = img.height - overlay_height + 30

            if tagline:
                tagline_bbox = draw.textbbox((0, 0), tagline, font=tagline_font)
                tagline_width = tagline_bbox[2] - tagline_bbox[0]
                tagline_x = (img.width - tagline_width) // 2
            else:
                tagline_x = img.width // 2

            tagline_y = title_y + 70

        elif position == 'center':
            if title:
                title_bbox = draw.textbbox((0, 0), title, font=title_font)
                title_width = title_bbox[2] - title_bbox[0]
                title_x = (img.width - title_width) // 2
            else:
                title_x = img.width // 2

            title_y = (img.height - 100) // 2

            if tagline:
                tagline_bbox = draw.textbbox((0, 0), tagline, font=tagline_font)
                tagline_width = tagline_bbox[2] - tagline_bbox[0]
                tagline_x = (img.width - tagline_width) // 2
            else:
                tagline_x = img.width // 2

            tagline_y = title_y + 70

        else:  # top
            title_x = margin
            title_y = 40
            tagline_x = margin
            tagline_y = title_y + 70

        # Add accent line above title
        if template_config['show_title'] and title:
            draw.rectangle(
                [(title_x, title_y - 10), (title_x + 100, title_y - 5)],
                fill=accent_color
            )

        # Draw title
        if template_config['show_title'] and title:
            # Shadow
            draw.text((title_x + 2, title_y + 2), title, font=title_font, fill=(0, 0, 0, 200))
            # Main text
            draw.text((title_x, title_y), title, font=title_font, fill=(255, 255, 255, 255))

        # Draw tagline
        if template_config['show_tagline'] and tagline:
            draw.text((tagline_x, tagline_y), tagline, font=tagline_font, fill=(255, 255, 255, 230))

        # Composite
        img = Image.alpha_composite(img, txt_layer)
        img = img.convert('RGB')

        return img

    except Exception as e:
        return img.convert('RGB') if img.mode == 'RGBA' else img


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
        return (0, 119, 181)  # LinkedIn blue


@require_http_methods(["POST"])
@csrf_exempt
def create_profile_picture(request):
    """Create LinkedIn profile picture with professional framing"""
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

        # Get parameters
        add_border = request.POST.get('add_border', 'false').lower() == 'true'
        border_color = request.POST.get('border_color', '#0077B5')
        enhance_photo = request.POST.get('enhance_photo', 'true').lower() == 'true'

        result = process_linkedin_profile(img_file, add_border, border_color, enhance_photo)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='image/jpeg')
        safe_filename = sanitize_filename('linkedin_profile.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(30)
def process_linkedin_profile(img_file, add_border, border_color, enhance_photo):
    """Process LinkedIn profile picture"""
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

        # Detect face for smart cropping
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, 1.1, 4)

        target_size = 400

        if len(faces) > 0:
            # Get largest face
            largest_face = max(faces, key=lambda f: f[2] * f[3])
            x, y, w, h = largest_face

            # Calculate crop area centered on face with professional framing
            face_center_x = x + w // 2
            face_center_y = y + h // 2

            # Professional headshot should include shoulders
            crop_size = int(max(w, h) * 2.2)

            left = max(0, face_center_x - crop_size // 2)
            top = max(0, face_center_y - int(crop_size * 0.4))  # Face in upper portion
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

        # Professional enhancement
        if enhance_photo:
            # Sharpen
            resized = ImageEnhance.Sharpness(resized).enhance(1.3)
            # Contrast
            resized = ImageEnhance.Contrast(resized).enhance(1.1)
            # Brightness (slight)
            resized = ImageEnhance.Brightness(resized).enhance(1.05)
            # Color (reduce slightly for professional look)
            resized = ImageEnhance.Color(resized).enhance(0.98)

        # Add professional border if requested
        if add_border:
            border_width = 8
            color_rgb = parse_hex_color(border_color)

            bordered = Image.new('RGB',
                                 (target_size + border_width * 2, target_size + border_width * 2),
                                 color_rgb)
            bordered.paste(resized, (border_width, border_width))
            resized = bordered.resize((target_size, target_size), Image.LANCZOS)

        # Save
        output = io.BytesIO()
        resized.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


@require_http_methods(["POST"])
@csrf_exempt
def create_post_image(request):
    """Create LinkedIn post image"""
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

        # Get parameters
        industry = request.POST.get('industry', 'technology')
        add_branding = request.POST.get('add_branding', 'false').lower() == 'true'
        logo_file = request.FILES.get('logo') if add_branding else None

        result = process_linkedin_post(img_file, industry, add_branding, logo_file)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='image/jpeg')
        safe_filename = sanitize_filename('linkedin_post.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(60)
def process_linkedin_post(img_file, industry, add_branding, logo_file):
    """Process LinkedIn post image"""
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

        # Resize to post dimensions
        specs = LINKEDIN_SPECS['post_image']
        img = resize_for_linkedin_post(img, specs['width'], specs['height'])

        # Apply professional enhancement
        img = apply_professional_enhancement(img, industry)

        # Add branding if logo provided
        if add_branding and logo_file:
            img = add_logo_watermark(img, logo_file, industry)

        # Save
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


def resize_for_linkedin_post(img, target_width, target_height):
    """Resize image for LinkedIn post"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    if img_ratio > target_ratio:
        # Image is wider
        new_height = img_height
        new_width = int(new_height * target_ratio)
    else:
        # Image is taller
        new_width = img_width
        new_height = int(new_width / target_ratio)

    # Center crop
    left = (img_width - new_width) // 2
    top = (img_height - new_height) // 2
    right = left + new_width
    bottom = top + new_height

    cropped = img.crop((left, top, right, bottom))
    resized = cropped.resize((target_width, target_height), Image.LANCZOS)

    return resized


def add_logo_watermark(img, logo_file, industry):
    """Add professional logo watermark"""
    try:
        logo_file.seek(0)
        logo = Image.open(logo_file)
        logo.load()

        # Ensure logo has transparency
        if logo.mode != 'RGBA':
            logo = logo.convert('RGBA')

        # Resize logo to appropriate size (max 15% of image width)
        max_logo_width = int(img.width * 0.15)
        logo_ratio = logo.width / logo.height

        if logo.width > max_logo_width:
            new_width = max_logo_width
            new_height = int(new_width / logo_ratio)
            logo = logo.resize((new_width, new_height), Image.LANCZOS)

        # Get brand colors
        colors = PROFESSIONAL_TEMPLATES[industry]['colors']

        # Convert main image to RGBA for compositing
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Add semi-transparent background for logo
        bg_padding = 15
        bg_width = logo.width + bg_padding * 2
        bg_height = logo.height + bg_padding * 2

        logo_bg = Image.new('RGBA', (bg_width, bg_height),
                            parse_hex_color(colors['background']) + (230,))

        # Paste logo on background
        logo_bg.paste(logo, (bg_padding, bg_padding), logo)

        # Position in bottom right corner
        x = img.width - bg_width - 30
        y = img.height - bg_height - 30

        # Composite onto main image
        img.paste(logo_bg, (x, y), logo_bg)

        # Convert back to RGB
        img = img.convert('RGB')

        return img

    except Exception as e:
        return img.convert('RGB') if img.mode == 'RGBA' else img


@require_http_methods(["POST"])
@csrf_exempt
def create_infographic(request):
    """Create simple infographic for LinkedIn"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({'error': 'Daily limit reached'}, status=429)

        # Get parameters
        infographic_type = request.POST.get('type', 'statistics')
        title = request.POST.get('title', 'Infographic')
        data_points = request.POST.get('data_points', '[]')
        industry = request.POST.get('industry', 'technology')

        # Parse data points
        try:
            data = json.loads(data_points)
        except:
            return JsonResponse({'error': 'Invalid data format'}, status=400)

        if not data or len(data) < 1:
            return JsonResponse({'error': 'At least 1 data point required'}, status=400)

        if len(data) > 6:
            return JsonResponse({'error': 'Maximum 6 data points'}, status=400)

        # Validate type
        if infographic_type not in INFOGRAPHIC_TYPES:
            infographic_type = 'statistics'

        if industry not in PROFESSIONAL_TEMPLATES:
            industry = 'technology'

        result = generate_infographic(infographic_type, title, data, industry)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='image/png')
        safe_filename = sanitize_filename('linkedin_infographic.png')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(60)
def generate_infographic(infographic_type, title, data, industry):
    """Generate infographic image"""
    try:
        # Image dimensions
        width = 1200
        height = 627

        # Get industry colors
        colors = PROFESSIONAL_TEMPLATES[industry]['colors']
        bg_color = parse_hex_color(colors['background'])
        primary_color = parse_hex_color(colors['primary'])
        secondary_color = parse_hex_color(colors['secondary'])
        accent_color = parse_hex_color(colors['accent'])
        text_color = parse_hex_color(colors['text'])

        # Create base image
        img = Image.new('RGB', (width, height), bg_color)
        draw = ImageDraw.Draw(img)

        # Load fonts
        try:
            title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 56)
            label_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 36)
            value_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 48)
            desc_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 24)
        except:
            title_font = ImageFont.load_default()
            label_font = ImageFont.load_default()
            value_font = ImageFont.load_default()
            desc_font = ImageFont.load_default()

        # Draw title
        title_bbox = draw.textbbox((0, 0), title, font=title_font)
        title_width = title_bbox[2] - title_bbox[0]
        title_x = (width - title_width) // 2

        # Add title background bar
        draw.rectangle([(0, 30), (width, 110)], fill=primary_color)
        draw.text((title_x, 45), title, font=title_font, fill=(255, 255, 255))

        # Draw data points based on type
        data_area_top = 140
        data_area_height = height - data_area_top - 30

        if infographic_type == 'statistics':
            draw_statistics_layout(draw, data, width, data_area_top, data_area_height,
                                   primary_color, accent_color, text_color,
                                   label_font, value_font)

        elif infographic_type == 'process':
            draw_process_layout(draw, data, width, data_area_top, data_area_height,
                                primary_color, secondary_color, text_color,
                                label_font, desc_font)

        elif infographic_type == 'comparison':
            draw_comparison_layout(draw, data, width, data_area_top, data_area_height,
                                   primary_color, accent_color, text_color,
                                   label_font, value_font)

        elif infographic_type == 'timeline':
            draw_timeline_layout(draw, data, width, data_area_top, data_area_height,
                                 primary_color, accent_color, text_color,
                                 label_font, desc_font)

        else:  # hierarchy
            draw_hierarchy_layout(draw, data, width, data_area_top, data_area_height,
                                  primary_color, secondary_color, text_color,
                                  label_font, desc_font)

        # Save
        output = io.BytesIO()
        img.save(output, format='PNG', optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


def draw_statistics_layout(draw, data, width, top, height, primary_color, accent_color, text_color, label_font, value_font):
    """Draw statistics layout"""
    try:
        num_items = len(data)
        item_width = (width - 100) // num_items

        for i, item in enumerate(data):
            x = 50 + i * item_width + item_width // 2
            y = top + height // 2

            # Draw value
            value_text = str(item.get('value', '0'))
            value_bbox = draw.textbbox((0, 0), value_text, font=value_font)
            value_width = value_bbox[2] - value_bbox[0]

            draw.text((x - value_width // 2, y - 60), value_text, font=value_font, fill=primary_color)

            # Draw label
            label_text = str(item.get('label', 'Item'))
            label_bbox = draw.textbbox((0, 0), label_text, font=label_font)
            label_width = label_bbox[2] - label_bbox[0]

            draw.text((x - label_width // 2, y + 20), label_text, font=label_font, fill=text_color)

            # Draw accent line under value
            draw.rectangle([(x - 40, y - 10), (x + 40, y - 5)], fill=accent_color)

    except:
        pass


def draw_process_layout(draw, data, width, top, height, primary_color, secondary_color, text_color, label_font, desc_font):
    """Draw process flow layout"""
    try:
        num_steps = len(data)
        step_width = (width - 100) // num_steps

        for i, step in enumerate(data):
            x = 50 + i * step_width
            y = top + height // 2

            # Draw step number circle
            circle_radius = 30
            draw.ellipse(
                [(x + step_width // 2 - circle_radius, y - circle_radius),
                 (x + step_width // 2 + circle_radius, y + circle_radius)],
                fill=primary_color
            )

            # Draw step number
            step_num = str(i + 1)
            num_bbox = draw.textbbox((0, 0), step_num, font=label_font)
            num_width = num_bbox[2] - num_bbox[0]
            num_height = num_bbox[3] - num_bbox[1]

            draw.text(
                (x + step_width // 2 - num_width // 2, y - num_height // 2),
                step_num,
                font=label_font,
                fill=(255, 255, 255)
            )

            # Draw arrow to next step
            if i < num_steps - 1:
                arrow_y = y
                arrow_start_x = x + step_width // 2 + circle_radius + 10
                arrow_end_x = x + step_width + step_width // 2 - circle_radius - 10

                draw.line([(arrow_start_x, arrow_y), (arrow_end_x, arrow_y)],
                          fill=secondary_color, width=3)
                # Arrow head
                draw.polygon(
                    [(arrow_end_x, arrow_y),
                     (arrow_end_x - 15, arrow_y - 8),
                     (arrow_end_x - 15, arrow_y + 8)],
                    fill=secondary_color
                )

            # Draw step label
            label_text = str(step.get('label', f'Step {i+1}'))
            label_bbox = draw.textbbox((0, 0), label_text, font=desc_font)
            label_width = label_bbox[2] - label_bbox[0]

            draw.text(
                (x + step_width // 2 - label_width // 2, y + circle_radius + 20),
                label_text,
                font=desc_font,
                fill=text_color
            )

    except:
        pass


def draw_comparison_layout(draw, data, width, top, height, primary_color, accent_color, text_color, label_font, value_font):
    """Draw comparison layout"""
    try:
        # Split data into two columns
        mid_x = width // 2

        # Draw vertical divider
        draw.line([(mid_x, top), (mid_x, top + height)], fill=accent_color, width=3)

        # Draw "VS" in center
        vs_text = "VS"
        vs_bbox = draw.textbbox((0, 0), vs_text, font=label_font)
        vs_width = vs_bbox[2] - vs_bbox[0]
        vs_height = vs_bbox[3] - vs_bbox[1]

        vs_y = top + height // 2 - vs_height // 2

        # VS background circle
        circle_radius = 45
        draw.ellipse(
            [(mid_x - circle_radius, vs_y - 15),
             (mid_x + circle_radius, vs_y + vs_height + 15)],
            fill=accent_color
        )

        draw.text((mid_x - vs_width // 2, vs_y), vs_text, font=label_font, fill=(255, 255, 255))

        # Draw left column
        for i, item in enumerate(data[:len(data)//2 + len(data)%2]):
            y = top + 50 + i * 100

            label = str(item.get('label', 'Item'))
            value = str(item.get('value', ''))

            draw.text((100, y), label, font=label_font, fill=text_color)
            draw.text((100, y + 40), value, font=value_font, fill=primary_color)

        # Draw right column
        for i, item in enumerate(data[len(data)//2 + len(data)%2:]):
            y = top + 50 + i * 100

            label = str(item.get('label', 'Item'))
            value = str(item.get('value', ''))

            draw.text((mid_x + 100, y), label, font=label_font, fill=text_color)
            draw.text((mid_x + 100, y + 40), value, font=value_font, fill=primary_color)

    except:
        pass


def draw_timeline_layout(draw, data, width, top, height, primary_color, accent_color, text_color, label_font, desc_font):
    """Draw timeline layout"""
    try:
        num_events = len(data)
        event_height = height // (num_events + 1)

        # Draw vertical timeline line
        line_x = 150
        draw.line([(line_x, top + 30), (line_x, top + height - 30)],
                  fill=accent_color, width=4)

        for i, event in enumerate(data):
            y = top + 50 + i * event_height

            # Draw event dot
            dot_radius = 15
            draw.ellipse(
                [(line_x - dot_radius, y - dot_radius),
                 (line_x + dot_radius, y + dot_radius)],
                fill=primary_color
            )

            # Draw date/label
            date_text = str(event.get('date', event.get('label', f'Event {i+1}')))
            draw.text((line_x + 40, y - 25), date_text, font=label_font, fill=text_color)

            # Draw description
            desc_text = str(event.get('description', event.get('value', '')))
            draw.text((line_x + 40, y + 10), desc_text, font=desc_font, fill=text_color)

    except:
        pass


def draw_hierarchy_layout(draw, data, width, top, height, primary_color, secondary_color, text_color, label_font, desc_font):
    """Draw hierarchy/pyramid layout"""
    try:
        num_levels = len(data)
        level_height = (height - 100) // num_levels

        for i, level in enumerate(data):
            # Calculate box width (decreasing pyramid)
            box_width = int(width * 0.8 * (1 - i * 0.15))
            box_height = level_height - 20

            x = (width - box_width) // 2
            y = top + 30 + i * level_height

            # Alternate colors
            if i % 2 == 0:
                box_color = primary_color
            else:
                box_color = secondary_color

            # Draw box
            draw.rectangle([(x, y), (x + box_width, y + box_height)],
                           fill=box_color, outline=text_color, width=2)

            # Draw label
            label_text = str(level.get('label', f'Level {i+1}'))
            label_bbox = draw.textbbox((0, 0), label_text, font=label_font)
            label_width = label_bbox[2] - label_bbox[0]

            text_x = x + (box_width - label_width) // 2
            text_y = y + (box_height - 30) // 2

            draw.text((text_x, text_y), label_text, font=label_font, fill=(255, 255, 255))

    except:
        pass


@require_http_methods(["POST"])
@csrf_exempt
def convert_document(request):
    """Convert document pages to LinkedIn post images"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({'error': 'Daily limit reached'}, status=429)

        # Get uploaded images (document pages as images)
        image_files = request.FILES.getlist('images')
        if not image_files:
            return JsonResponse({'error': 'No files uploaded'}, status=400)

        if len(image_files) > 10:
            return JsonResponse({'error': 'Maximum 10 pages'}, status=400)

        # Validate all images
        for img_file in image_files:
            validation_result = validate_image_file(img_file, request)
            if not validation_result['valid']:
                return JsonResponse({'error': validation_result['error']}, status=400)

        industry = request.POST.get('industry', 'technology')

        result = convert_document_pages(image_files, industry)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        response = HttpResponse(result['data'], content_type='application/zip')
        safe_filename = sanitize_filename('linkedin_document_pages.zip')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(120)
def convert_document_pages(image_files, industry):
    """Convert document pages to LinkedIn post format"""
    try:
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for i, img_file in enumerate(image_files):
                # Process each page
                result = process_linkedin_post(img_file, industry, False, None)

                if result['success']:
                    filename = f'page_{i+1:02d}.jpg'
                    zip_file.writestr(filename, result['data'])

        zip_buffer.seek(0)
        return {'success': True, 'data': zip_buffer.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


@require_http_methods(["GET"])
def get_industry_templates(request, industry):
    """Get templates for specific industry"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    if industry not in PROFESSIONAL_TEMPLATES:
        return JsonResponse({'error': 'Industry not found'}, status=404)

    return JsonResponse({
        'industry': industry,
        'template': PROFESSIONAL_TEMPLATES[industry]
    })


@require_http_methods(["GET"])
def get_all_industries(request):
    """Get list of all industries"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    industries = [
        {'id': key, 'name': value['name'], 'style': value['style']}
        for key, value in PROFESSIONAL_TEMPLATES.items()
    ]

    return JsonResponse({'industries': industries})


@require_http_methods(["POST"])
@csrf_exempt
def analyze_profile_photo(request):
    """Analyze profile photo for professionalism"""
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

        # Analyze image
        img_file.seek(0)
        img = Image.open(img_file)

        analysis = {
            'dimensions': f"{img.width}x{img.height}",
            'file_size': img_file.size,
            'format': img.format,
            'recommendations': [],
            'score': 70
        }

        # Check dimensions
        if img.width < 400 or img.height < 400:
            analysis['recommendations'].append('Image should be at least 400x400 pixels')
            analysis['score'] -= 10
        else:
            analysis['score'] += 10

        # Check if square
        if abs(img.width - img.height) > 50:
            analysis['recommendations'].append('Image should be square (1:1 aspect ratio)')
            analysis['score'] -= 5

        # Check file size
        if img_file.size > 8 * 1024 * 1024:
            analysis['recommendations'].append('File size exceeds 8MB limit')
            analysis['score'] -= 10

        # Detect face
        try:
            img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
            gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
            faces = face_cascade.detectMultiScale(gray, 1.1, 4)

            if len(faces) == 0:
                analysis['recommendations'].append('No face detected - ensure face is clearly visible')
                analysis['score'] -= 20
            elif len(faces) > 1:
                analysis['recommendations'].append('Multiple faces detected - use photo with single person')
                analysis['score'] -= 15
            else:
                analysis['score'] += 15
                x, y, w, h = faces[0]
                face_area = w * h
                image_area = img.width * img.height
                face_ratio = face_area / image_area

                if face_ratio < 0.1:
                    analysis['recommendations'].append('Face is too small - should fill more of the frame')
                    analysis['score'] -= 10
                elif face_ratio > 0.6:
                    analysis['recommendations'].append('Face is too large - leave some headroom')
                    analysis['score'] -= 5
        except:
            pass

        # Check brightness
        try:
            grayscale = img.convert('L')
            histogram = grayscale.histogram()
            avg_brightness = sum(i * histogram[i] for i in range(256)) / sum(histogram)

            if avg_brightness < 85:
                analysis['recommendations'].append('Image is too dark - use better lighting')
                analysis['score'] -= 15
            elif avg_brightness > 200:
                analysis['recommendations'].append('Image is overexposed - reduce brightness')
                analysis['score'] -= 10
            else:
                analysis['score'] += 5
        except:
            pass

        # Check sharpness
        try:
            img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
            laplacian_var = cv2.Laplacian(gray, cv2.CV_64F).var()

            if laplacian_var < 100:
                analysis['recommendations'].append('Image appears blurry - use sharper photo')
                analysis['score'] -= 15
            else:
                analysis['score'] += 5
        except:
            pass

        analysis['score'] = max(0, min(100, analysis['score']))

        if not analysis['recommendations']:
            analysis['recommendations'].append('Profile photo looks professional!')

        return JsonResponse(analysis)

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)