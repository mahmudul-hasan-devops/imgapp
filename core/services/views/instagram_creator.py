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
import os
from django.conf import settings

from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

# Instagram specifications
INSTAGRAM_SPECS = {
    'story': {
        'width': 1080,
        'height': 1920,
        'aspect': '9:16',
        'name': 'Story'
    },
    'post_square': {
        'width': 1080,
        'height': 1080,
        'aspect': '1:1',
        'name': 'Square Post'
    },
    'post_portrait': {
        'width': 1080,
        'height': 1350,
        'aspect': '4:5',
        'name': 'Portrait Post'
    },
    'carousel': {
        'width': 1080,
        'height': 1080,
        'aspect': '1:1',
        'name': 'Carousel'
    },
    'reels': {
        'width': 1080,
        'height': 1920,
        'aspect': '9:16',
        'name': 'Reels'
    }
}

# Built-in filters
FILTERS = {
    'normal': {'name': 'Normal', 'adjustments': {}},
    'clarendon': {
        'name': 'Clarendon',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.2,
            'saturation': 1.35
        }
    },
    'gingham': {
        'name': 'Gingham',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 0.95,
            'saturation': 0.85
        }
    },
    'moon': {
        'name': 'Moon',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.1,
            'saturation': 0.0,  # Grayscale
            'grain': True
        }
    },
    'lark': {
        'name': 'Lark',
        'adjustments': {
            'brightness': 1.08,
            'contrast': 0.9,
            'saturation': 1.2
        }
    },
    'reyes': {
        'name': 'Reyes',
        'adjustments': {
            'brightness': 1.15,
            'contrast': 0.85,
            'saturation': 0.75,
            'warmth': 1.2
        }
    },
    'juno': {
        'name': 'Juno',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 1.15,
            'saturation': 1.4,
            'warmth': 1.1
        }
    },
    'slumber': {
        'name': 'Slumber',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 0.95,
            'saturation': 0.7,
            'warmth': 1.15
        }
    },
    'crema': {
        'name': 'Crema',
        'adjustments': {
            'brightness': 1.08,
            'contrast': 0.9,
            'saturation': 0.9,
            'warmth': 1.05
        }
    },
    'ludwig': {
        'name': 'Ludwig',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 1.2,
            'saturation': 1.0
        }
    },
    'aden': {
        'name': 'Aden',
        'adjustments': {
            'brightness': 1.15,
            'contrast': 0.9,
            'saturation': 0.85,
            'hue_shift': 10
        }
    },
    'perpetua': {
        'name': 'Perpetua',
        'adjustments': {
            'brightness': 1.02,
            'contrast': 1.15,
            'saturation': 1.1
        }
    },
    'amaro': {
        'name': 'Amaro',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.1,
            'saturation': 1.3,
            'warmth': 1.05
        }
    },
    'mayfair': {
        'name': 'Mayfair',
        'adjustments': {
            'brightness': 1.08,
            'contrast': 1.05,
            'saturation': 1.1,
            'warmth': 1.1
        }
    },
    'rise': {
        'name': 'Rise',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.05,
            'saturation': 1.1,
            'warmth': 1.15
        }
    },
    'hudson': {
        'name': 'Hudson',
        'adjustments': {
            'brightness': 1.2,
            'contrast': 1.1,
            'saturation': 1.0,
            'blue_tint': 1.15
        }
    },
    'valencia': {
        'name': 'Valencia',
        'adjustments': {
            'brightness': 1.08,
            'contrast': 1.08,
            'saturation': 1.1,
            'warmth': 1.08
        }
    },
    'xpro2': {
        'name': 'X-Pro II',
        'adjustments': {
            'brightness': 0.95,
            'contrast': 1.3,
            'saturation': 1.2,
            'vignette': True
        }
    },
    'sierra': {
        'name': 'Sierra',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.05,
            'saturation': 1.2,
            'warmth': 0.95
        }
    },
    'willow': {
        'name': 'Willow',
        'adjustments': {
            'brightness': 1.0,
            'contrast': 0.95,
            'saturation': 0.0,
            'grain': True
        }
    },
    'lofi': {
        'name': 'Lo-Fi',
        'adjustments': {
            'brightness': 0.95,
            'contrast': 1.5,
            'saturation': 1.1
        }
    },
    'inkwell': {
        'name': 'Inkwell',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.1,
            'saturation': 0.0
        }
    },
    'hefe': {
        'name': 'Hefe',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.3,
            'saturation': 1.3,
            'warmth': 1.1
        }
    },
    'nashville': {
        'name': 'Nashville',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.2,
            'saturation': 1.2,
            'warmth': 1.2
        }
    },
    'stinson': {
        'name': 'Stinson',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 0.75,
            'saturation': 0.85,
            'warmth': 1.1
        }
    },
    'vesper': {
        'name': 'Vesper',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 1.1,
            'saturation': 0.7,
            'warmth': 1.05
        }
    },
    'earlybird': {
        'name': 'Earlybird',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 1.1,
            'saturation': 1.0,
            'warmth': 1.15
        }
    },
    'brannan': {
        'name': 'Brannan',
        'adjustments': {
            'brightness': 1.0,
            'contrast': 1.4,
            'saturation': 1.0,
            'warmth': 0.9
        }
    },
    'sutro': {
        'name': 'Sutro',
        'adjustments': {
            'brightness': 0.9,
            'contrast': 1.2,
            'saturation': 0.9
        }
    },
    'toaster': {
        'name': 'Toaster',
        'adjustments': {
            'brightness': 1.0,
            'contrast': 1.5,
            'saturation': 1.0,
            'vignette': True
        }
    },
    'walden': {
        'name': 'Walden',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.0,
            'saturation': 1.6,
            'warmth': 1.1
        }
    },
    '1977': {
        'name': '1977',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.1,
            'saturation': 1.3,
            'warmth': 1.05
        }
    },
    'kelvin': {
        'name': 'Kelvin',
        'adjustments': {
            'brightness': 1.15,
            'contrast': 1.5,
            'saturation': 1.0,
            'warmth': 1.2
        }
    },
    'maven': {
        'name': 'Maven',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 0.95,
            'saturation': 1.5,
            'warmth': 0.95
        }
    },
    'ginza': {
        'name': 'Ginza',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.5,
            'saturation': 1.1,
            'warmth': 1.1
        }
    },
    'skyline': {
        'name': 'Skyline',
        'adjustments': {
            'brightness': 1.0,
            'contrast': 1.2,
            'saturation': 1.35,
            'cool': 1.1
        }
    },
    'dogpatch': {
        'name': 'Dogpatch',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.2,
            'saturation': 1.15,
            'warmth': 1.1
        }
    },
    'brooklyn': {
        'name': 'Brooklyn',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.0,
            'saturation': 1.25
        }
    },
    'helena': {
        'name': 'Helena',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 1.05,
            'saturation': 1.5,
            'warmth': 1.1
        }
    },
    'ashby': {
        'name': 'Ashby',
        'adjustments': {
            'brightness': 1.1,
            'contrast': 1.0,
            'saturation': 1.2,
            'warmth': 1.15
        }
    },
    'charmes': {
        'name': 'Charmes',
        'adjustments': {
            'brightness': 1.05,
            'contrast': 1.05,
            'saturation': 1.4,
            'warmth': 1.1
        }
    }
}

# Template categories
TEMPLATE_CATEGORIES = {
    'stories': [
        'quote', 'announcement', 'product_showcase', 'behind_scenes',
        'poll', 'countdown', 'question', 'tutorial'
    ],
    'posts': [
        'minimal', 'bold', 'elegant', 'modern', 'vintage', 'professional'
    ],
    'carousels': [
        'tutorial_steps', 'before_after', 'product_features', 'testimonials'
    ]
}


@require_http_methods(["GET", "POST"])
@csrf_exempt
def instagram_creator_home(request):
    """Instagram creator main page"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'instagram_creator'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        context = {
            'specs': INSTAGRAM_SPECS,
            'filters': FILTERS,
            'template_categories': TEMPLATE_CATEGORIES,
        }
        return render(request, 'image_tools/instagram/home.html', context)


@require_http_methods(["POST"])
@csrf_exempt
def create_story(request):
    """Create Instagram story"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit reached. Please try again tomorrow.'
            }, status=429)

        # Get uploaded image
        img_file = request.FILES.get('image')
        if not img_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Validate
        validation_result = validate_image_file(img_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Get parameters
        filter_name = request.POST.get('filter', 'normal')
        text_overlay = request.POST.get('text_overlay', '')
        text_position = request.POST.get('text_position', 'bottom')  # top, center, bottom
        text_color = request.POST.get('text_color', '#FFFFFF')
        text_size = int(request.POST.get('text_size', '60'))
        text_font = request.POST.get('text_font', 'bold')  # bold, regular, light
        add_gradient = request.POST.get('add_gradient', 'false').lower() == 'true'
        gradient_position = request.POST.get('gradient_position', 'bottom')  # top, bottom
        sticker_data = request.POST.get('sticker_data', '[]')

        # Parse sticker data
        try:
            stickers = json.loads(sticker_data)
        except:
            stickers = []

        # Validate filter
        if filter_name not in FILTERS:
            filter_name = 'normal'

        # Create processing task
        processing_task = create_processing_task(
            request, 'resize', 1, img_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process story
        result = process_instagram_story(
            img_file, filter_name, text_overlay, text_position,
            text_color, text_size, text_font, add_gradient,
            gradient_position, stickers
        )

        if not result['success']:
            if processing_task:
                processing_task.mark_failed(result['error'])
            return JsonResponse({'error': result['error']}, status=500)

        # Calculate processing time
        processing_time = time.time() - start_time
        if processing_task:
            processing_task.mark_completed(processing_time)

        # Return image
        response = HttpResponse(result['data'], content_type='image/jpeg')
        safe_filename = sanitize_filename('instagram_story.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': 'Processing failed'}, status=500)


@timeout_handler(60)
def process_instagram_story(img_file, filter_name, text_overlay, text_position,
                            text_color, text_size, text_font, add_gradient,
                            gradient_position, stickers):
    """Process Instagram story with filters and overlays"""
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

        # Resize to story dimensions (9:16)
        target_width = 1080
        target_height = 1920

        # Smart resize and crop
        img = resize_to_story_format(img, target_width, target_height)

        # Apply filter
        if filter_name != 'normal':
            img = apply_instagram_filter(img, filter_name)

        # Add gradient overlay if requested
        if add_gradient:
            img = add_gradient_overlay(img, gradient_position)

        # Add text overlay if provided
        if text_overlay:
            img = add_text_to_story(
                img, text_overlay, text_position,
                text_color, text_size, text_font
            )

        # Add stickers if provided
        for sticker in stickers:
            img = add_sticker_to_story(img, sticker)

        # Save to buffer
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Story creation failed: {str(e)}'}


def resize_to_story_format(img, target_width, target_height):
    """Resize image to Instagram story format with smart cropping"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    if img_ratio > target_ratio:
        # Image is wider - fit to height
        new_height = target_height
        new_width = int(new_height * img_ratio)
    else:
        # Image is taller - fit to width
        new_width = target_width
        new_height = int(new_width / img_ratio)

    # Resize
    resized = img.resize((new_width, new_height), Image.LANCZOS)

    # Center crop
    left = (new_width - target_width) // 2
    top = (new_height - target_height) // 2
    right = left + target_width
    bottom = top + target_height

    cropped = resized.crop((left, top, right, bottom))

    return cropped


def apply_instagram_filter(img, filter_name):
    """Apply Instagram-like filter to image"""
    try:
        filter_config = FILTERS[filter_name]['adjustments']
        filtered = img.copy()

        # Apply brightness
        if 'brightness' in filter_config and filter_config['brightness'] != 1.0:
            enhancer = ImageEnhance.Brightness(filtered)
            filtered = enhancer.enhance(filter_config['brightness'])

        # Apply contrast
        if 'contrast' in filter_config and filter_config['contrast'] != 1.0:
            enhancer = ImageEnhance.Contrast(filtered)
            filtered = enhancer.enhance(filter_config['contrast'])

        # Apply saturation
        if 'saturation' in filter_config:
            if filter_config['saturation'] == 0.0:
                # Convert to grayscale
                filtered = filtered.convert('L').convert('RGB')
            elif filter_config['saturation'] != 1.0:
                enhancer = ImageEnhance.Color(filtered)
                filtered = enhancer.enhance(filter_config['saturation'])

        # Apply warmth (color temperature)
        if 'warmth' in filter_config and filter_config['warmth'] != 1.0:
            filtered = adjust_warmth(filtered, filter_config['warmth'])

        # Apply cool tone
        if 'cool' in filter_config and filter_config['cool'] != 1.0:
            filtered = adjust_cool(filtered, filter_config['cool'])

        # Apply blue tint
        if 'blue_tint' in filter_config and filter_config['blue_tint'] != 1.0:
            filtered = adjust_blue_tint(filtered, filter_config['blue_tint'])

        # Apply hue shift
        if 'hue_shift' in filter_config:
            filtered = adjust_hue(filtered, filter_config['hue_shift'])

        # Add vignette
        if filter_config.get('vignette', False):
            filtered = add_vignette(filtered)

        # Add grain
        if filter_config.get('grain', False):
            filtered = add_grain(filtered)

        return filtered

    except Exception as e:
        return img


def adjust_warmth(img, factor):
    """Add warmth to image (increase red/yellow tones)"""
    try:
        # Convert to numpy array
        img_array = np.array(img).astype(np.float32)

        # Increase red channel
        img_array[:, :, 0] = np.clip(img_array[:, :, 0] * factor, 0, 255)
        # Slightly increase green channel
        img_array[:, :, 1] = np.clip(img_array[:, :, 1] * (1 + (factor - 1) * 0.5), 0, 255)

        # Convert back to PIL
        return Image.fromarray(img_array.astype(np.uint8))
    except:
        return img


def adjust_cool(img, factor):
    """Add cool tones to image (increase blue tones)"""
    try:
        img_array = np.array(img).astype(np.float32)

        # Increase blue channel
        img_array[:, :, 2] = np.clip(img_array[:, :, 2] * factor, 0, 255)
        # Slightly increase green channel
        img_array[:, :, 1] = np.clip(img_array[:, :, 1] * (1 + (factor - 1) * 0.3), 0, 255)

        return Image.fromarray(img_array.astype(np.uint8))
    except:
        return img


def adjust_blue_tint(img, factor):
    """Add blue tint to image"""
    try:
        img_array = np.array(img).astype(np.float32)

        # Increase blue channel more aggressively
        img_array[:, :, 2] = np.clip(img_array[:, :, 2] * factor, 0, 255)

        return Image.fromarray(img_array.astype(np.uint8))
    except:
        return img


def adjust_hue(img, shift_degrees):
    """Shift hue of image"""
    try:
        # Convert to HSV
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2HSV)

        # Shift hue
        img_cv[:, :, 0] = (img_cv[:, :, 0] + shift_degrees) % 180

        # Convert back to RGB
        img_rgb = cv2.cvtColor(img_cv, cv2.COLOR_HSV2RGB)

        return Image.fromarray(img_rgb)
    except:
        return img


def add_vignette(img, intensity=0.5):
    """Add vignette effect to image"""
    try:
        width, height = img.size

        # Create radial gradient
        center_x, center_y = width // 2, height // 2
        max_dist = np.sqrt(center_x**2 + center_y**2)

        # Create coordinate grids
        x = np.arange(width)
        y = np.arange(height)
        xx, yy = np.meshgrid(x, y)

        # Calculate distance from center
        distances = np.sqrt((xx - center_x)**2 + (yy - center_y)**2)

        # Normalize and create vignette mask
        vignette = 1 - (distances / max_dist) * intensity
        vignette = np.clip(vignette, 0, 1)

        # Apply to image
        img_array = np.array(img).astype(np.float32)
        for c in range(3):
            img_array[:, :, c] = img_array[:, :, c] * vignette

        return Image.fromarray(img_array.astype(np.uint8))
    except:
        return img


def add_grain(img, intensity=0.05):
    """Add film grain effect to image"""
    try:
        img_array = np.array(img).astype(np.float32)

        # Generate random noise
        noise = np.random.normal(0, intensity * 255, img_array.shape)

        # Add noise to image
        img_array = img_array + noise
        img_array = np.clip(img_array, 0, 255)

        return Image.fromarray(img_array.astype(np.uint8))
    except:
        return img


def add_gradient_overlay(img, position='bottom', intensity=0.5):
    """Add gradient overlay to image"""
    try:
        width, height = img.size

        # Create gradient
        gradient = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(gradient)

        if position == 'bottom':
            # Bottom gradient
            for y in range(height // 2, height):
                alpha = int(255 * intensity * ((y - height // 2) / (height // 2)))
                draw.rectangle([(0, y), (width, y + 1)], fill=(0, 0, 0, alpha))

        elif position == 'top':
            # Top gradient
            for y in range(0, height // 2):
                alpha = int(255 * intensity * (1 - y / (height // 2)))
                draw.rectangle([(0, y), (width, y + 1)], fill=(0, 0, 0, alpha))

        # Convert base image to RGBA if needed
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Composite gradient onto image
        img = Image.alpha_composite(img, gradient)

        # Convert back to RGB
        img = img.convert('RGB')

        return img
    except:
        return img


def add_text_to_story(img, text, position, color, size, font_style):
    """Add text overlay to story"""
    try:
        # Convert to RGBA for text overlay
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Create text layer
        txt_layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(txt_layer)

        # Load font
        font = get_story_font(size, font_style)

        # Parse color
        try:
            if color.startswith('#'):
                color = color.lstrip('#')
                r = int(color[0:2], 16)
                g = int(color[2:4], 16)
                b = int(color[4:6], 16)
                text_color = (r, g, b, 255)
            else:
                text_color = (255, 255, 255, 255)
        except:
            text_color = (255, 255, 255, 255)

        # Word wrap text
        max_width = img.width - 80  # 40px padding on each side
        wrapped_text = wrap_text(text, font, max_width)

        # Get text bounding box
        bbox = draw.multiline_textbbox((0, 0), wrapped_text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]

        # Calculate position
        x = (img.width - text_width) // 2

        if position == 'top':
            y = 100
        elif position == 'center':
            y = (img.height - text_height) // 2
        else:  # bottom
            y = img.height - text_height - 100

        # Add text shadow for better readability
        shadow_color = (0, 0, 0, 180)
        draw.multiline_text((x + 2, y + 2), wrapped_text, font=font, fill=shadow_color, align='center')

        # Add main text
        draw.multiline_text((x, y), wrapped_text, font=font, fill=text_color, align='center')

        # Composite text layer onto image
        img = Image.alpha_composite(img, txt_layer)

        # Convert back to RGB
        img = img.convert('RGB')

        return img
    except:
        return img.convert('RGB') if img.mode == 'RGBA' else img


def get_story_font(size, style):
    """Get font for story text"""
    try:
        # Try to load system fonts
        font_paths = []

        if style == 'bold':
            font_names = ['Arial-Bold.ttf', 'arialbd.ttf', 'DejaVuSans-Bold.ttf']
        elif style == 'light':
            font_names = ['Arial.ttf', 'arial.ttf', 'DejaVuSans.ttf']
        else:  # regular
            font_names = ['Arial.ttf', 'arial.ttf', 'DejaVuSans.ttf']

        # Common font directories
        font_dirs = [
            os.path.join(settings.BASE_DIR, 'static', 'fonts'),
            '/usr/share/fonts/truetype',
            '/System/Library/Fonts',
            '/Library/Fonts',
            'C:\\Windows\\Fonts',
        ]

        for font_dir in font_dirs:
            if os.path.exists(font_dir):
                for font_name in font_names:
                    font_path = os.path.join(font_dir, font_name)
                    if os.path.exists(font_path):
                        try:
                            return ImageFont.truetype(font_path, size)
                        except:
                            continue

        # Fallback to default font
        return ImageFont.load_default()
    except:
        return ImageFont.load_default()


def wrap_text(text, font, max_width):
    """Wrap text to fit within max width"""
    try:
        words = text.split()
        lines = []
        current_line = []

        for word in words:
            test_line = ' '.join(current_line + [word])
            # Create temporary draw object for measurement
            temp_img = Image.new('RGB', (1, 1))
            temp_draw = ImageDraw.Draw(temp_img)
            bbox = temp_draw.textbbox((0, 0), test_line, font=font)
            text_width = bbox[2] - bbox[0]

            if text_width <= max_width:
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


def add_sticker_to_story(img, sticker_config):
    """Add sticker/emoji to story"""
    try:
        # Sticker configuration: {type, content, x, y, size, rotation}
        # For now, just add text-based emojis/stickers
        # In a full implementation, you'd load actual sticker images

        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        txt_layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(txt_layer)

        # Get sticker properties
        content = sticker_config.get('content', '❤️')
        x = int(sticker_config.get('x', img.width // 2))
        y = int(sticker_config.get('y', img.height // 2))
        size = int(sticker_config.get('size', 80))

        # Load font for emoji
        font = get_story_font(size, 'regular')

        # Draw sticker/emoji
        draw.text((x, y), content, font=font, embedded_color=True)

        # Composite
        img = Image.alpha_composite(img, txt_layer)

        return img.convert('RGB')
    except:
        return img.convert('RGB') if img.mode == 'RGBA' else img


@require_http_methods(["POST"])
@csrf_exempt
def create_post(request):
    """Create Instagram post (square or portrait)"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({'error': 'Daily limit reached'}, status=429)

        # Get parameters
        img_file = request.FILES.get('image')
        if not img_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        validation_result = validate_image_file(img_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        post_type = request.POST.get('post_type', 'post_square')  # post_square or post_portrait
        filter_name = request.POST.get('filter', 'normal')

        # Process post
        result = process_instagram_post(img_file, post_type, filter_name)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        # Return image
        response = HttpResponse(result['data'], content_type='image/jpeg')
        safe_filename = sanitize_filename(f'instagram_{post_type}.jpg')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(60)
def process_instagram_post(img_file, post_type, filter_name):
    """Process Instagram post"""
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

        # Get target dimensions
        specs = INSTAGRAM_SPECS[post_type]
        target_width = specs['width']
        target_height = specs['height']

        # Resize and crop
        img = smart_crop_for_post(img, target_width, target_height)

        # Apply filter
        if filter_name != 'normal' and filter_name in FILTERS:
            img = apply_instagram_filter(img, filter_name)

        # Save
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


def smart_crop_for_post(img, target_width, target_height):
    """Smart crop for Instagram post"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    if img_ratio > target_ratio:
        # Image is wider
        new_height = img_height
        new_width = int(new_height * target_ratio)
    else:
        # Image is taller or equal
        new_width = img_width
        new_height = int(new_width / target_ratio)

    # Center crop
    left = (img_width - new_width) // 2
    top = (img_height - new_height) // 2
    right = left + new_width
    bottom = top + new_height

    cropped = img.crop((left, top, right, bottom))

    # Resize to target dimensions
    resized = cropped.resize((target_width, target_height), Image.LANCZOS)

    return resized


@require_http_methods(["POST"])
@csrf_exempt
def create_carousel(request):
    """Create Instagram carousel"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({'error': 'Daily limit reached'}, status=429)

        # Get images
        image_files = request.FILES.getlist('images')
        if not image_files or len(image_files) < 2:
            return JsonResponse({'error': 'Carousel requires at least 2 images'}, status=400)

        if len(image_files) > 10:
            return JsonResponse({'error': 'Maximum 10 images for carousel'}, status=400)

        # Validate all images
        for img_file in image_files:
            validation_result = validate_image_file(img_file, request)
            if not validation_result['valid']:
                return JsonResponse({'error': validation_result['error']}, status=400)

        filter_name = request.POST.get('filter', 'normal')

        # Process carousel
        result = process_instagram_carousel(image_files, filter_name)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=500)

        # Return ZIP
        response = HttpResponse(result['data'], content_type='application/zip')
        safe_filename = sanitize_filename('instagram_carousel.zip')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        return response

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@timeout_handler(120)
def process_instagram_carousel(image_files, filter_name):
    """Process carousel images"""
    try:
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for i, img_file in enumerate(image_files):
                # Process each image
                result = process_instagram_post(img_file, 'carousel', filter_name)

                if result['success']:
                    filename = f'carousel_{i+1:02d}.jpg'
                    zip_file.writestr(filename, result['data'])

        zip_buffer.seek(0)
        return {'success': True, 'data': zip_buffer.read()}

    except Exception as e:
        return {'success': False, 'error': str(e)}


@require_http_methods(["GET"])
def get_filters_list(request):
    """Get list of available filters"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    filters_list = [
        {'id': key, 'name': value['name']}
        for key, value in FILTERS.items()
    ]

    return JsonResponse({'filters': filters_list})


@require_http_methods(["GET"])
def get_templates(request, category):
    """Get templates for a category"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    if category not in TEMPLATE_CATEGORIES:
        return JsonResponse({'error': 'Invalid category'}, status=404)

    templates = TEMPLATE_CATEGORIES[category]

    return JsonResponse({
        'category': category,
        'templates': templates
    })