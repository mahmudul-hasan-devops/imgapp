from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageOps
import io
import json
import time
import zipfile
import numpy as np
import cv2
import os
from django.conf import settings

from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

# Carousel specifications for different platforms
CAROUSEL_SPECS = {
    'instagram': {
        'width': 1080,
        'height': 1080,
        'aspect': '1:1',
        'max_slides': 10,
        'name': 'Instagram Carousel'
    },
    'linkedin': {
        'width': 1200,
        'height': 627,
        'aspect': '1.91:1',
        'max_slides': 10,
        'name': 'LinkedIn Carousel'
    },
    'facebook': {
        'width': 1200,
        'height': 630,
        'aspect': '1.91:1',
        'max_slides': 10,
        'name': 'Facebook Carousel'
    },
    'twitter': {
        'width': 1200,
        'height': 675,
        'aspect': '16:9',
        'max_slides': 4,
        'name': 'Twitter Carousel'
    }
}

# Carousel templates
CAROUSEL_TEMPLATES = {
    'story_sequence': {
        'name': 'Story Sequence',
        'style': 'narrative',
        'show_numbers': True,
        'show_progress': True,
        'transition_style': 'fade',
        'layouts': ['intro', 'content', 'content', 'conclusion']
    },
    'product_showcase': {
        'name': 'Product Showcase',
        'style': 'commercial',
        'show_numbers': True,
        'show_progress': True,
        'transition_style': 'slide',
        'layouts': ['hero', 'features', 'benefits', 'cta']
    },
    'educational': {
        'name': 'Educational',
        'style': 'tutorial',
        'show_numbers': True,
        'show_progress': True,
        'transition_style': 'none',
        'layouts': ['title', 'steps', 'steps', 'summary']
    },
    'portfolio': {
        'name': 'Portfolio',
        'style': 'showcase',
        'show_numbers': False,
        'show_progress': True,
        'transition_style': 'fade',
        'layouts': ['cover', 'work', 'work', 'contact']
    },
    'before_after': {
        'name': 'Before & After',
        'style': 'comparison',
        'show_numbers': True,
        'show_progress': True,
        'transition_style': 'wipe',
        'layouts': ['intro', 'before', 'after', 'results']
    },
    'tutorial_steps': {
        'name': 'Tutorial Steps',
        'style': 'instructional',
        'show_numbers': True,
        'show_progress': True,
        'transition_style': 'none',
        'layouts': ['intro', 'step', 'step', 'step', 'conclusion']
    },
    'testimonials': {
        'name': 'Testimonials',
        'style': 'social_proof',
        'show_numbers': False,
        'show_progress': True,
        'transition_style': 'fade',
        'layouts': ['intro', 'quote', 'quote', 'quote', 'cta']
    },
    'statistics': {
        'name': 'Statistics',
        'style': 'data',
        'show_numbers': True,
        'show_progress': True,
        'transition_style': 'none',
        'layouts': ['intro', 'stat', 'stat', 'stat', 'conclusion']
    }
}

# Theme generators with color schemes
THEME_PALETTES = {
    'vibrant': {
        'name': 'Vibrant',
        'colors': ['#FF6B6B', '#4ECDC4', '#FFE66D', '#A8E6CF', '#FF8B94'],
        'text_color': '#2C3E50',
        'accent_color': '#FF6B6B'
    },
    'professional': {
        'name': 'Professional',
        'colors': ['#2C3E50', '#3498DB', '#95A5A6', '#ECF0F1', '#34495E'],
        'text_color': '#2C3E50',
        'accent_color': '#3498DB'
    },
    'pastel': {
        'name': 'Pastel',
        'colors': ['#FFD3E1', '#C9E4DE', '#F6EAC2', '#D4C5E2', '#FFEAA7'],
        'text_color': '#4A4A4A',
        'accent_color': '#FFD3E1'
    },
    'monochrome': {
        'name': 'Monochrome',
        'colors': ['#000000', '#333333', '#666666', '#999999', '#CCCCCC', '#FFFFFF'],
        'text_color': '#000000',
        'accent_color': '#666666'
    },
    'sunset': {
        'name': 'Sunset',
        'colors': ['#FF6F61', '#FFB347', '#FFCC5C', '#96CEB4', '#FFEAA7'],
        'text_color': '#3D3D3D',
        'accent_color': '#FF6F61'
    },
    'ocean': {
        'name': 'Ocean',
        'colors': ['#006994', '#0097D3', '#5BC0EB', '#9BC4E2', '#E6F2FF'],
        'text_color': '#003D5C',
        'accent_color': '#0097D3'
    },
    'earth': {
        'name': 'Earth',
        'colors': ['#6B4423', '#8B7355', '#A0826D', '#C9B79C', '#E8DCC4'],
        'text_color': '#3D2817',
        'accent_color': '#8B7355'
    },
    'neon': {
        'name': 'Neon',
        'colors': ['#FF006E', '#8338EC', '#3A86FF', '#FFBE0B', '#FB5607'],
        'text_color': '#000000',
        'accent_color': '#FF006E'
    },
    'minimal': {
        'name': 'Minimal',
        'colors': ['#FFFFFF', '#F5F5F5', '#E0E0E0', '#BDBDBD', '#9E9E9E'],
        'text_color': '#212121',
        'accent_color': '#757575'
    },
    'bold': {
        'name': 'Bold',
        'colors': ['#D90429', '#EF233C', '#2B2D42', '#8D99AE', '#EDF2F4'],
        'text_color': '#2B2D42',
        'accent_color': '#D90429'
    }
}

# Transition effects
TRANSITION_EFFECTS = {
    'fade': 'Gradual fade between slides',
    'slide': 'Slide animation from right to left',
    'wipe': 'Wipe transition effect',
    'zoom': 'Zoom in/out effect',
    'none': 'No transition effect'
}

# Layout components
LAYOUT_TYPES = {
    'intro': 'Introduction slide with title and subtitle',
    'content': 'General content slide',
    'title': 'Title-only slide',
    'steps': 'Step-by-step instruction slide',
    'summary': 'Summary/conclusion slide',
    'hero': 'Hero image with overlay text',
    'features': 'Feature highlights',
    'benefits': 'Benefits list',
    'cta': 'Call-to-action slide',
    'cover': 'Cover/portfolio intro',
    'work': 'Work/project showcase',
    'contact': 'Contact information',
    'before': 'Before comparison',
    'after': 'After comparison',
    'results': 'Results showcase',
    'step': 'Individual step',
    'conclusion': 'Conclusion slide',
    'quote': 'Testimonial/quote slide',
    'stat': 'Statistics display'
}


@require_http_methods(["GET", "POST"])
@csrf_exempt
def carousel_creator_home(request):
    """Carousel creator main page"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'carousel_creator'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        context = {
            'carousel_specs': CAROUSEL_SPECS,
            'templates': CAROUSEL_TEMPLATES,
            'theme_palettes': THEME_PALETTES,
            'transition_effects': TRANSITION_EFFECTS,
            'layout_types': LAYOUT_TYPES,
        }
        return render(request, 'image_tools/carousel/home.html', context)


@require_http_methods(["POST"])
@csrf_exempt
def create_carousel(request):
    """Create carousel with multiple slides"""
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

        # Get parameters
        platform = request.POST.get('platform', 'instagram')
        template = request.POST.get('template', 'story_sequence')
        theme = request.POST.get('theme', 'vibrant')

        # Get slide data
        slides_data = request.POST.get('slides_data', '[]')
        try:
            slides = json.loads(slides_data)
        except:
            return JsonResponse({'error': 'Invalid slides data'}, status=400)

        if not slides or len(slides) < 2:
            return JsonResponse({'error': 'At least 2 slides required'}, status=400)

        # Check max slides for platform
        max_slides = CAROUSEL_SPECS.get(platform, {}).get('max_slides', 10)
        if len(slides) > max_slides:
            return JsonResponse({'error': f'Maximum {max_slides} slides for {platform}'}, status=400)

        # Get uploaded images (optional)
        image_files = request.FILES.getlist('images')

        # Validate images if provided
        if image_files:
            for img_file in image_files:
                validation_result = validate_image_file(img_file, request)
                if not validation_result['valid']:
                    return JsonResponse({'error': validation_result['error']}, status=400)

        # Validate parameters
        if platform not in CAROUSEL_SPECS:
            platform = 'instagram'

        if template not in CAROUSEL_TEMPLATES:
            template = 'story_sequence'

        if theme not in THEME_PALETTES:
            theme = 'vibrant'

        # Create processing task
        total_size = sum(img.size for img in image_files) if image_files else 0
        processing_task = create_processing_task(
            request, 'resize', len(slides), total_size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process carousel
        result = process_carousel_creation(
            platform, template, theme, slides, image_files
        )

        if not result['success']:
            if processing_task:
                processing_task.mark_failed(result['error'])
            return JsonResponse({'error': result['error']}, status=500)

        processing_time = time.time() - start_time
        if processing_task:
            processing_task.mark_completed(processing_time)

        # Return ZIP
        response = HttpResponse(result['data'], content_type='application/zip')
        safe_filename = sanitize_filename(f'{platform}_carousel.zip')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        response['X-Content-Type-Options'] = 'nosniff'

        return response

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': 'Processing failed'}, status=500)


@timeout_handler(180)
def process_carousel_creation(platform, template, theme, slides, image_files):
    """Process carousel creation"""
    try:
        specs = CAROUSEL_SPECS[platform]
        template_config = CAROUSEL_TEMPLATES[template]
        theme_colors = THEME_PALETTES[theme]

        # Map images to slides if provided
        image_map = {}
        if image_files:
            for i, img_file in enumerate(image_files):
                if i < len(slides):
                    image_map[i] = img_file

        # Generate carousel slides
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for i, slide in enumerate(slides):
                # Get background image if available
                bg_image = image_map.get(i)

                # Create slide
                slide_img = create_carousel_slide(
                    slide, i + 1, len(slides),
                    specs, template_config, theme_colors,
                    bg_image
                )

                # Save slide
                slide_buffer = io.BytesIO()
                slide_img.save(slide_buffer, format='PNG', optimize=True)
                slide_buffer.seek(0)

                # Add to ZIP
                filename = f'slide_{i+1:02d}_of_{len(slides)}.png'
                zip_file.writestr(filename, slide_buffer.read())

        zip_buffer.seek(0)
        return {'success': True, 'data': zip_buffer.read()}

    except Exception as e:
        return {'success': False, 'error': f'Carousel creation failed: {str(e)}'}


def create_carousel_slide(slide_data, slide_num, total_slides, specs, template_config, theme_colors, bg_image=None):
    """Create individual carousel slide"""
    try:
        width = specs['width']
        height = specs['height']

        # Get slide properties
        layout_type = slide_data.get('layout', 'content')
        title = slide_data.get('title', '')
        content = slide_data.get('content', '')
        subtitle = slide_data.get('subtitle', '')

        # Create base image
        if bg_image:
            # Use provided background image
            bg_image.seek(0)
            img = Image.open(bg_image)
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

            # Resize to target dimensions
            img = resize_and_crop_for_carousel(img, width, height)

            # Add overlay for text readability
            img = add_overlay_for_text(img, theme_colors)
        else:
            # Create solid color background
            bg_color = parse_hex_color(theme_colors['colors'][slide_num % len(theme_colors['colors'])])
            img = Image.new('RGB', (width, height), bg_color)

        # Convert to RGBA for drawing
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Create drawing layer
        draw_layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(draw_layer)

        # Load fonts
        try:
            title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 72)
            subtitle_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 42)
            content_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
            number_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 48)
        except:
            title_font = ImageFont.load_default()
            subtitle_font = ImageFont.load_default()
            content_font = ImageFont.load_default()
            number_font = ImageFont.load_default()

        # Get colors
        text_color = parse_hex_color(theme_colors['text_color'])
        accent_color = parse_hex_color(theme_colors['accent_color'])

        # Draw based on layout type
        if layout_type == 'intro':
            draw_intro_layout(draw, title, subtitle, width, height, text_color, accent_color, title_font, subtitle_font)

        elif layout_type == 'content':
            draw_content_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font)

        elif layout_type == 'title':
            draw_title_layout(draw, title, width, height, text_color, accent_color, title_font)

        elif layout_type == 'steps':
            draw_steps_layout(draw, title, content, slide_num, width, height, text_color, accent_color, title_font, content_font, number_font)

        elif layout_type == 'summary':
            draw_summary_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font)

        elif layout_type == 'hero':
            draw_hero_layout(draw, title, subtitle, width, height, text_color, accent_color, title_font, subtitle_font)

        elif layout_type == 'features':
            draw_features_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font)

        elif layout_type == 'cta':
            draw_cta_layout(draw, title, subtitle, width, height, text_color, accent_color, title_font, subtitle_font)

        elif layout_type == 'quote':
            draw_quote_layout(draw, content, subtitle, width, height, text_color, accent_color, content_font, subtitle_font)

        elif layout_type == 'stat':
            draw_stat_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font)

        else:
            # Default content layout
            draw_content_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font)

        # Add slide number if enabled
        if template_config['show_numbers']:
            number_text = f"{slide_num}/{total_slides}"
            draw.text((width - 120, height - 80), number_text, font=number_font, fill=text_color + (200,))

        # Add progress indicator if enabled
        if template_config['show_progress']:
            draw_progress_indicator(draw, slide_num, total_slides, width, height, accent_color)

        # Composite layers
        img = Image.alpha_composite(img, draw_layer)

        # Convert back to RGB
        img = img.convert('RGB')

        return img

    except Exception as e:
        # Return blank slide on error
        return Image.new('RGB', (specs['width'], specs['height']), (255, 255, 255))


def resize_and_crop_for_carousel(img, target_width, target_height):
    """Resize and crop image for carousel"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    if img_ratio > target_ratio:
        new_height = img_height
        new_width = int(new_height * target_ratio)
    else:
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


def add_overlay_for_text(img, theme_colors):
    """Add semi-transparent overlay for better text readability"""
    try:
        overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # Add gradient overlay
        height = img.size[1]
        for y in range(height):
            alpha = int(150 * (y / height))
            draw.rectangle([(0, y), (img.size[0], y + 1)], fill=(0, 0, 0, alpha))

        # Convert to RGBA and composite
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        img = Image.alpha_composite(img, overlay)

        return img
    except:
        return img


def draw_intro_layout(draw, title, subtitle, width, height, text_color, accent_color, title_font, subtitle_font):
    """Draw intro layout"""
    try:
        # Draw accent line at top
        draw.rectangle([(0, 0), (width, 20)], fill=accent_color + (255,))

        # Draw title
        if title:
            title_bbox = draw.textbbox((0, 0), title, font=title_font)
            title_width = title_bbox[2] - title_bbox[0]
            title_height = title_bbox[3] - title_bbox[1]

            title_x = (width - title_width) // 2
            title_y = (height - title_height - 100) // 2

            # Shadow
            draw.text((title_x + 3, title_y + 3), title, font=title_font, fill=(0, 0, 0, 150))
            # Main text
            draw.text((title_x, title_y), title, font=title_font, fill=(255, 255, 255, 255))

        # Draw subtitle
        if subtitle:
            subtitle_bbox = draw.textbbox((0, 0), subtitle, font=subtitle_font)
            subtitle_width = subtitle_bbox[2] - subtitle_bbox[0]

            subtitle_x = (width - subtitle_width) // 2
            subtitle_y = title_y + title_height + 40

            draw.text((subtitle_x, subtitle_y), subtitle, font=subtitle_font, fill=(255, 255, 255, 230))

    except:
        pass


def draw_content_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font):
    """Draw content layout"""
    try:
        margin = 80

        # Draw title
        if title:
            wrapped_title = wrap_text_for_carousel(title, title_font, width - margin * 2, draw)
            draw.multiline_text((margin, 100), wrapped_title, font=title_font, fill=(255, 255, 255, 255), spacing=15)

            # Underline
            title_bbox = draw.multiline_textbbox((margin, 100), wrapped_title, font=title_font, spacing=15)
            title_bottom = title_bbox[3]
            draw.rectangle([(margin, title_bottom + 20), (margin + 150, title_bottom + 25)], fill=accent_color + (255,))

            content_y = title_bottom + 60
        else:
            content_y = 150

        # Draw content
        if content:
            wrapped_content = wrap_text_for_carousel(content, content_font, width - margin * 2, draw)
            draw.multiline_text((margin, content_y), wrapped_content, font=content_font, fill=(255, 255, 255, 230), spacing=12)

    except:
        pass


def draw_title_layout(draw, title, width, height, text_color, accent_color, title_font):
    """Draw title-only layout"""
    try:
        if title:
            wrapped_title = wrap_text_for_carousel(title, title_font, width - 160, draw)
            title_bbox = draw.multiline_textbbox((0, 0), wrapped_title, font=title_font, spacing=20)
            title_width = title_bbox[2] - title_bbox[0]
            title_height = title_bbox[3] - title_bbox[1]

            title_x = (width - title_width) // 2
            title_y = (height - title_height) // 2

            # Draw decorative box
            padding = 50
            draw.rectangle(
                [(title_x - padding, title_y - padding),
                 (title_x + title_width + padding, title_y + title_height + padding)],
                outline=accent_color + (200,),
                width=5
            )

            # Shadow
            draw.multiline_text((title_x + 3, title_y + 3), wrapped_title, font=title_font,
                                fill=(0, 0, 0, 150), spacing=20, align='center')
            # Main text
            draw.multiline_text((title_x, title_y), wrapped_title, font=title_font,
                                fill=(255, 255, 255, 255), spacing=20, align='center')

    except:
        pass


def draw_steps_layout(draw, title, content, step_num, width, height, text_color, accent_color, title_font, content_font, number_font):
    """Draw steps layout"""
    try:
        margin = 80

        # Draw step number circle
        circle_radius = 60
        circle_x = margin + circle_radius
        circle_y = 150

        draw.ellipse(
            [(circle_x - circle_radius, circle_y - circle_radius),
             (circle_x + circle_radius, circle_y + circle_radius)],
            fill=accent_color + (255,)
        )

        # Draw step number
        step_text = str(step_num)
        step_bbox = draw.textbbox((0, 0), step_text, font=number_font)
        step_width = step_bbox[2] - step_bbox[0]
        step_height = step_bbox[3] - step_bbox[1]

        draw.text(
            (circle_x - step_width // 2, circle_y - step_height // 2),
            step_text,
            font=number_font,
            fill=(255, 255, 255, 255)
        )

        # Draw title
        title_x = circle_x + circle_radius + 40
        if title:
            draw.text((title_x, circle_y - 30), title, font=title_font, fill=(255, 255, 255, 255))

        # Draw content
        if content:
            content_y = circle_y + circle_radius + 60
            wrapped_content = wrap_text_for_carousel(content, content_font, width - margin * 2, draw)
            draw.multiline_text((margin, content_y), wrapped_content, font=content_font,
                                fill=(255, 255, 255, 230), spacing=12)

    except:
        pass


def draw_summary_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font):
    """Draw summary layout"""
    try:
        margin = 80

        # Draw decorative top border
        draw.rectangle([(margin, 80), (width - margin, 85)], fill=accent_color + (255,))

        # Draw title
        if title:
            title_bbox = draw.textbbox((0, 0), title, font=title_font)
            title_width = title_bbox[2] - title_bbox[0]

            title_x = (width - title_width) // 2
            draw.text((title_x, 120), title, font=title_font, fill=(255, 255, 255, 255))

        # Draw content
        if content:
            wrapped_content = wrap_text_for_carousel(content, content_font, width - margin * 2, draw)
            draw.multiline_text((margin, 230), wrapped_content, font=content_font,
                                fill=(255, 255, 255, 230), spacing=15)

        # Draw decorative bottom border
        draw.rectangle([(margin, height - 85), (width - margin, height - 80)], fill=accent_color + (255,))

    except:
        pass


def draw_hero_layout(draw, title, subtitle, width, height, text_color, accent_color, title_font, subtitle_font):
    """Draw hero layout"""
    try:
        # Large centered text
        if title:
            wrapped_title = wrap_text_for_carousel(title, title_font, width - 160, draw)
            title_bbox = draw.multiline_textbbox((0, 0), wrapped_title, font=title_font, spacing=20)
            title_width = title_bbox[2] - title_bbox[0]
            title_height = title_bbox[3] - title_bbox[1]

            title_x = (width - title_width) // 2
            title_y = (height - title_height - 100) // 2

            # Large shadow for emphasis
            draw.multiline_text((title_x + 5, title_y + 5), wrapped_title, font=title_font,
                                fill=(0, 0, 0, 200), spacing=20, align='center')
            draw.multiline_text((title_x, title_y), wrapped_title, font=title_font,
                                fill=(255, 255, 255, 255), spacing=20, align='center')

        # Subtitle
        if subtitle:
            subtitle_bbox = draw.textbbox((0, 0), subtitle, font=subtitle_font)
            subtitle_width = subtitle_bbox[2] - subtitle_bbox[0]

            subtitle_x = (width - subtitle_width) // 2
            subtitle_y = title_y + title_height + 50

            draw.text((subtitle_x, subtitle_y), subtitle, font=subtitle_font, fill=(255, 255, 255, 230))

    except:
        pass


def draw_features_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font):
    """Draw features layout"""
    try:
        margin = 80

        # Draw title
        if title:
            draw.text((margin, 80), title, font=title_font, fill=(255, 255, 255, 255))

        # Draw features as bullet points
        if content:
            features = content.split('\n')
            y_pos = 200

            for feature in features[:5]:  # Max 5 features
                if feature.strip():
                    # Bullet point
                    draw.ellipse(
                        [(margin, y_pos + 10), (margin + 20, y_pos + 30)],
                        fill=accent_color + (255,)
                    )

                    # Feature text
                    wrapped_feature = wrap_text_for_carousel(feature, content_font, width - margin * 2 - 50, draw)
                    draw.multiline_text((margin + 40, y_pos), wrapped_feature, font=content_font,
                                        fill=(255, 255, 255, 230), spacing=10)

                    # Calculate height for next item
                    feature_bbox = draw.multiline_textbbox((margin + 40, y_pos), wrapped_feature,
                                                           font=content_font, spacing=10)
                    y_pos = feature_bbox[3] + 30

    except:
        pass


def draw_cta_layout(draw, title, subtitle, width, height, text_color, accent_color, title_font, subtitle_font):
    """Draw call-to-action layout"""
    try:
        # Centered CTA
        if title:
            title_bbox = draw.textbbox((0, 0), title, font=title_font)
            title_width = title_bbox[2] - title_bbox[0]
            title_height = title_bbox[3] - title_bbox[1]

            title_x = (width - title_width) // 2
            title_y = (height - 200) // 2

            # Draw CTA button background
            padding = 40
            button_rect = [
                (title_x - padding, title_y - padding),
                (title_x + title_width + padding, title_y + title_height + padding)
            ]

            draw.rounded_rectangle(button_rect, radius=20, fill=accent_color + (255,))

            # Draw title
            draw.text((title_x, title_y), title, font=title_font, fill=(255, 255, 255, 255))

        # Draw subtitle below
        if subtitle:
            subtitle_bbox = draw.textbbox((0, 0), subtitle, font=subtitle_font)
            subtitle_width = subtitle_bbox[2] - subtitle_bbox[0]

            subtitle_x = (width - subtitle_width) // 2
            subtitle_y = title_y + title_height + padding * 2 + 30

            draw.text((subtitle_x, subtitle_y), subtitle, font=subtitle_font, fill=(255, 255, 255, 230))

    except:
        pass


def draw_quote_layout(draw, content, subtitle, width, height, text_color, accent_color, content_font, subtitle_font):
    """Draw quote/testimonial layout"""
    try:
        margin = 120

        # Draw quotation marks
        try:
            quote_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 120)
        except:
            quote_font = ImageFont.load_default()

        draw.text((margin - 40, 100), '"', font=quote_font, fill=accent_color + (150,))

        # Draw quote content
        if content:
            wrapped_content = wrap_text_for_carousel(content, content_font, width - margin * 2, draw)
            draw.multiline_text((margin, 200), wrapped_content, font=content_font,
                                fill=(255, 255, 255, 255), spacing=15, align='center')

        # Draw attribution (subtitle)
        if subtitle:
            subtitle_bbox = draw.textbbox((0, 0), f"— {subtitle}", font=subtitle_font)
            subtitle_width = subtitle_bbox[2] - subtitle_bbox[0]

            subtitle_x = width - margin - subtitle_width
            subtitle_y = height - 150

            draw.text((subtitle_x, subtitle_y), f"— {subtitle}", font=subtitle_font,
                      fill=(255, 255, 255, 200))

    except:
        pass


def draw_stat_layout(draw, title, content, width, height, text_color, accent_color, title_font, content_font):
    """Draw statistics layout"""
    try:
        # Large centered statistic
        if title:
            title_bbox = draw.textbbox((0, 0), title, font=title_font)
            title_width = title_bbox[2] - title_bbox[0]
            title_height = title_bbox[3] - title_bbox[1]

            title_x = (width - title_width) // 2
            title_y = (height - title_height - 100) // 2

            # Draw stat with emphasis
            draw.text((title_x + 4, title_y + 4), title, font=title_font, fill=(0, 0, 0, 200))
            draw.text((title_x, title_y), title, font=title_font, fill=accent_color + (255,))

        # Draw description
        if content:
            content_bbox = draw.textbbox((0, 0), content, font=content_font)
            content_width = content_bbox[2] - content_bbox[0]

            content_x = (width - content_width) // 2
            content_y = title_y + title_height + 50

            draw.text((content_x, content_y), content, font=content_font, fill=(255, 255, 255, 230))

    except:
        pass


def draw_progress_indicator(draw, current, total, width, height, accent_color):
    """Draw progress indicator"""
    try:
        # Draw progress dots at bottom
        dot_radius = 8
        total_width = total * (dot_radius * 2 + 15) - 15
        start_x = (width - total_width) // 2
        y = height - 50

        for i in range(total):
            x = start_x + i * (dot_radius * 2 + 15)

            if i + 1 == current:
                # Current slide - filled dot
                draw.ellipse(
                    [(x, y), (x + dot_radius * 2, y + dot_radius * 2)],
                    fill=accent_color + (255,)
                )
            else:
                # Other slides - outline dot
                draw.ellipse(
                    [(x, y), (x + dot_radius * 2, y + dot_radius * 2)],
                    outline=accent_color + (150,),
                    width=3
                )

    except:
        pass


def wrap_text_for_carousel(text, font, max_width, draw):
    """Wrap text to fit within width"""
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
def generate_theme(request):
    """AI-powered theme generation based on brand colors"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        # Get base color from user
        base_color = request.POST.get('base_color', '#3498DB')
        theme_style = request.POST.get('style', 'vibrant')  # vibrant, professional, pastel, etc.

        # Generate complementary colors
        theme = generate_color_theme(base_color, theme_style)

        return JsonResponse({
            'success': True,
            'theme': theme
        })

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


def generate_color_theme(base_color, style):
    """Generate color theme from base color"""
    try:
        # Parse base color
        base_rgb = parse_hex_color(base_color)

        # Convert RGB to HSV for color manipulation
        hsv = cv2.cvtColor(np.uint8([[base_rgb]]), cv2.COLOR_RGB2HSV)[0][0]
        h, s, v = hsv

        # Generate complementary colors based on style
        colors = []

        if style == 'vibrant':
            # High saturation colors
            for i in range(5):
                new_h = (h + i * 40) % 180
                new_s = min(255, s + 20)
                new_v = max(200, v)
                color = cv2.cvtColor(np.uint8([[[new_h, new_s, new_v]]]), cv2.COLOR_HSV2RGB)[0][0]
                colors.append('#' + ''.join([f'{c:02x}' for c in color]))

        elif style == 'professional':
            # Muted, professional colors
            for i in range(5):
                new_h = (h + i * 30) % 180
                new_s = max(50, min(150, s - 30))
                new_v = min(200, v)
                color = cv2.cvtColor(np.uint8([[[new_h, new_s, new_v]]]), cv2.COLOR_HSV2RGB)[0][0]
                colors.append('#' + ''.join([f'{c:02x}' for c in color]))

        elif style == 'pastel':
            # Light, pastel colors
            for i in range(5):
                new_h = (h + i * 45) % 180
                new_s = max(50, min(100, s - 50))
                new_v = min(255, v + 50)
                color = cv2.cvtColor(np.uint8([[[new_h, new_s, new_v]]]), cv2.COLOR_HSV2RGB)[0][0]
                colors.append('#' + ''.join([f'{c:02x}' for c in color]))

        else:
            # Default monochromatic
            for i in range(5):
                new_v = max(50, min(255, v - i * 30))
                color = cv2.cvtColor(np.uint8([[[h, s, new_v]]]), cv2.COLOR_HSV2RGB)[0][0]
                colors.append('#' + ''.join([f'{c:02x}' for c in color]))

        # Determine text color (black or white) based on background brightness
        avg_brightness = sum(base_rgb) / 3
        text_color = '#000000' if avg_brightness > 128 else '#FFFFFF'

        return {
            'name': f'Custom {style.title()}',
            'colors': colors,
            'text_color': text_color,
            'accent_color': colors[0]
        }

    except Exception as e:
        # Return default theme on error
        return THEME_PALETTES['vibrant']


@require_http_methods(["GET"])
def get_templates(request):
    """Get list of available templates"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    templates_list = [
        {
            'id': key,
            'name': value['name'],
            'style': value['style'],
            'show_numbers': value['show_numbers'],
            'show_progress': value['show_progress']
        }
        for key, value in CAROUSEL_TEMPLATES.items()
    ]

    return JsonResponse({'templates': templates_list})


@require_http_methods(["GET"])
def get_themes(request):
    """Get list of available themes"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    themes_list = [
        {
            'id': key,
            'name': value['name'],
            'colors': value['colors']
        }
        for key, value in THEME_PALETTES.items()
    ]

    return JsonResponse({'themes': themes_list})


@require_http_methods(["POST"])
@csrf_exempt
def preview_transition(request):
    """Preview transition effect between two slides"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        # Get two images
        img1_file = request.FILES.get('image1')
        img2_file = request.FILES.get('image2')

        if not img1_file or not img2_file:
            return JsonResponse({'error': 'Two images required'}, status=400)

        transition_type = request.POST.get('transition', 'fade')

        # Validate images
        for img_file in [img1_file, img2_file]:
            validation_result = validate_image_file(img_file, request)
            if not validation_result['valid']:
                return JsonResponse({'error': validation_result['error']}, status=400)

        # Create transition preview (simplified - just return second image)
        # In a full implementation, you would create an animated GIF or video
        img2_file.seek(0)
        img2 = Image.open(img2_file)
        img2.load()

        # Convert to RGB
        if img2.mode != 'RGB':
            if img2.mode in ('RGBA', 'LA'):
                background = Image.new('RGB', img2.size, (255, 255, 255))
                if img2.mode == 'RGBA':
                    background.paste(img2, mask=img2.split()[3])
                else:
                    background.paste(img2)
                img2 = background
            else:
                img2 = img2.convert('RGB')

        # Save
        output = io.BytesIO()
        img2.save(output, format='JPEG', quality=90)
        output.seek(0)

        response = HttpResponse(output.read(), content_type='image/jpeg')
        response['Content-Disposition'] = 'inline; filename="transition_preview.jpg"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)