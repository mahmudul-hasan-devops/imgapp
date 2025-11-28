from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
import io
import os
import time
import re
import json
import uuid
import base64
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods
from django.conf import settings
from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

@require_http_methods(["GET", "POST"])
@csrf_exempt
def create_meme(request):
    """Advanced meme creation with comprehensive template system and security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'create_meme'})
        return HttpResponseForbidden("Access Denied")

    if request.method != 'POST':
        # Render the form page for GET requests with templates data
        templates = get_meme_templates()
        available_fonts = get_available_fonts()
        return render(request, 'image_tools/image_to_meme.html', {
            'page_title': 'Free Online Meme Generator | Create Custom Memes',
            'meta_description': 'Create custom memes for free! Choose from popular templates or upload your own image. Add text with custom styling, no watermarks, no login required.',
            'templates': templates,
            'available_fonts': available_fonts
        })

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'meme_creation')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} meme creations reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate input
        if 'template_id' in request.POST and request.POST.get('template_id'):
            # Using a template
            template_id = request.POST.get('template_id')
            templates = get_meme_templates()

            template = next((t for t in templates if t['id'] == template_id), None)
            if not template:
                return JsonResponse({'error': 'Invalid template ID'}, status=400)

            template_path = os.path.join(settings.BASE_DIR, 'static', template['image_path'].lstrip('/'))
            if not os.path.exists(template_path):
                return JsonResponse({'error': 'Template image not found'}, status=400)

            # Use template as the image
            with open(template_path, 'rb') as f:
                image_content = f.read()

            # Create a file-like object
            from io import BytesIO
            uploaded_file = BytesIO(image_content)
            uploaded_file.name = os.path.basename(template_path)
        else:
            # Using uploaded image
            uploaded_file = request.FILES.get('image')
            if not uploaded_file:
                return JsonResponse({'error': 'No image uploaded and no template selected'}, status=400)

        # Get text content - support multiple text fields via JSON
        try:
            if 'text_fields' in request.POST and request.POST.get('text_fields'):
                text_fields = json.loads(request.POST.get('text_fields'))
                if not isinstance(text_fields, list):
                    text_fields = []
            else:
                # Legacy support for just top and bottom text
                text_fields = [
                    {
                        'text': request.POST.get('top_text', '').strip(),
                        'position': 'top',
                        'color': request.POST.get('text_color', '#FFFFFF'),
                        'outline_color': request.POST.get('outline_color', '#000000'),
                        'uppercase': request.POST.get('uppercase', 'off') == 'on',
                        'font_family': request.POST.get('font_family', 'impact'),
                        'font_size': int(request.POST.get('font_size', 40)),
                        'font_style': request.POST.get('font_style', 'bold'),
                        'alignment': request.POST.get('alignment', 'center'),
                        'rotation': int(request.POST.get('rotation', 0)),
                        'shadow': request.POST.get('shadow', 'off') == 'on',
                        'shadow_color': request.POST.get('shadow_color', '#808080')
                    },
                    {
                        'text': request.POST.get('bottom_text', '').strip(),
                        'position': 'bottom',
                        'color': request.POST.get('text_color', '#FFFFFF'),
                        'outline_color': request.POST.get('outline_color', '#000000'),
                        'uppercase': request.POST.get('uppercase', 'off') == 'on',
                        'font_family': request.POST.get('font_family', 'impact'),
                        'font_size': int(request.POST.get('font_size', 40)),
                        'font_style': request.POST.get('font_style', 'bold'),
                        'alignment': request.POST.get('alignment', 'center'),
                        'rotation': int(request.POST.get('rotation', 0)),
                        'shadow': request.POST.get('shadow', 'off') == 'on',
                        'shadow_color': request.POST.get('shadow_color', '#808080')
                    }
                ]
        except json.JSONDecodeError:
            return JsonResponse({'error': 'Invalid text fields data'}, status=400)

        # Validate at least one text field has content
        if not any(field.get('text', '').strip() for field in text_fields):
            return JsonResponse({'error': 'Please add text to at least one text field'}, status=400)

        # Validate and sanitize text content
        max_text_length = 200
        for field in text_fields:
            text = field.get('text', '').strip()
            if len(text) > max_text_length:
                return JsonResponse({'error': f'Text must be less than {max_text_length} characters'}, status=400)

            if not is_safe_text(text):
                log_security_event(request, 'SUSPICIOUS_ACTIVITY', {
                    'reason': 'Suspicious text content in meme',
                    'text': text[:50]
                })
                return JsonResponse({'error': 'Text content contains prohibited characters'}, status=400)

            # Convert to uppercase if requested
            if field.get('uppercase', False):
                field['text'] = text.upper()
            else:
                field['text'] = text

            # Validate font size
            font_size = field.get('font_size', 40)
            if font_size < 10 or font_size > 200:
                field['font_size'] = max(10, min(200, font_size))

            # Validate rotation
            rotation = field.get('rotation', 0)
            if rotation < -180 or rotation > 180:
                field['rotation'] = max(-180, min(180, rotation))

        # Get image effects
        effects = {
            'brightness': float(request.POST.get('brightness', 1.0)),
            'contrast': float(request.POST.get('contrast', 1.0)),
            'blur': int(request.POST.get('blur', 0)),
            'saturation': float(request.POST.get('saturation', 1.0)),
        }

        # Validate effects
        for key, value in effects.items():
            if key in ['brightness', 'contrast', 'saturation']:
                if value < 0.5 or value > 1.5:
                    effects[key] = 1.0  # Reset to default if out of range
            elif key == 'blur':
                if value < 0 or value > 5:
                    effects[key] = 0  # Reset to default if out of range

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'meme_creation', 1, getattr(uploaded_file, 'size', 0)
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_meme_creation_advanced(uploaded_file, text_fields, effects)

        if not result['success']:
            if processing_task:
                processing_task.mark_failed(result['error'])
            return JsonResponse({'error': result['error']}, status=500)

        # Calculate processing time
        processing_time = time.time() - start_time

        # Mark task as completed
        if processing_task:
            processing_task.mark_completed(processing_time)

        # Create secure response
        response = HttpResponse(result['data'], content_type='image/jpeg')

        # Generate unique filename
        original_name = getattr(uploaded_file, 'name', 'meme.jpg')
        safe_filename = sanitize_filename(f'meme_{original_name}')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        # Security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

    except TimeoutError:
        if processing_task:
            processing_task.status = 'TIMEOUT'
            processing_task.save()
        log_security_event(request, 'INVALID_REQUEST', {'error': 'Processing timeout'})
        return JsonResponse({'error': 'Processing timeout. Please try with a smaller image.'}, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'INVALID_REQUEST', {'error': str(e)})
        return JsonResponse({'error': 'Meme creation failed. Please try again.'}, status=500)


def get_available_fonts():
    """Return available fonts for meme creation"""
    return [
        {'id': 'impact', 'name': 'Impact', 'file': 'impact.ttf', 'category': 'classic'},
        {'id': 'arial', 'name': 'Arial', 'file': 'arial.ttf', 'category': 'clean'},
        {'id': 'comic', 'name': 'Comic Sans', 'file': 'comic.ttf', 'category': 'fun'},
        {'id': 'helvetica', 'name': 'Helvetica', 'file': 'helvetica.ttf', 'category': 'modern'},
        {'id': 'times', 'name': 'Times New Roman', 'file': 'times.ttf', 'category': 'classic'},
        {'id': 'roboto', 'name': 'Roboto', 'file': 'roboto.ttf', 'category': 'modern'},
        {'id': 'oswald', 'name': 'Oswald', 'file': 'oswald.ttf', 'category': 'bold'},
        {'id': 'bebas', 'name': 'Bebas Neue', 'file': 'bebas.ttf', 'category': 'display'}
    ]


def get_meme_templates():
    """Return a list of available meme templates"""
    templates = [
        {
            'id': 'drake',
            'name': 'Drake Hotline Bling',
            'description': 'Drake appears to reject one option in favor of another',
            'image_path': '/static/images/meme-templates/drake.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/drake.jpg',
            'text_positions': [
                {'position': 'top-right', 'x_percent': 75, 'y_percent': 25},
                {'position': 'bottom-right', 'x_percent': 75, 'y_percent': 75}
            ],
            'category': 'popular'
        },
        {
            'id': 'distracted-boyfriend',
            'name': 'Distracted Boyfriend',
            'description': 'A man looking at another woman while his girlfriend looks at him disapprovingly',
            'image_path': '/static/images/meme-templates/distracted-boyfriend.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/distracted-boyfriend.jpg',
            'text_positions': [
                {'position': 'other-girl', 'x_percent': 70, 'y_percent': 40},
                {'position': 'boyfriend', 'x_percent': 30, 'y_percent': 40},
                {'position': 'girlfriend', 'x_percent': 50, 'y_percent': 70}
            ],
            'category': 'popular'
        },
        {
            'id': 'change-my-mind',
            'name': 'Change My Mind',
            'description': 'Steven Crowder sitting at a table with a "change my mind" sign',
            'image_path': '/static/images/meme-templates/change-my-mind.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/change-my-mind.jpg',
            'text_positions': [
                {'position': 'sign', 'x_percent': 50, 'y_percent': 66}
            ],
            'category': 'opinion'
        },
        {
            'id': 'two-buttons',
            'name': 'Two Buttons',
            'description': 'A character sweating while deciding which of two buttons to press',
            'image_path': '/static/images/meme-templates/two-buttons.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/two-buttons.jpg',
            'text_positions': [
                {'position': 'top-button', 'x_percent': 30, 'y_percent': 30},
                {'position': 'bottom-button', 'x_percent': 70, 'y_percent': 30},
                {'position': 'person', 'x_percent': 50, 'y_percent': 82}
            ],
            'category': 'choice'
        },
        {
            'id': 'expanding-brain',
            'name': 'Expanding Brain',
            'description': 'Four-panel image with increasingly larger brains representing deeper realizations',
            'image_path': '/static/images/meme-templates/expanding-brain.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/expanding-brain.jpg',
            'text_positions': [
                {'position': 'brain1', 'x_percent': 80, 'y_percent': 15},
                {'position': 'brain2', 'x_percent': 80, 'y_percent': 40},
                {'position': 'brain3', 'x_percent': 80, 'y_percent': 65},
                {'position': 'brain4', 'x_percent': 80, 'y_percent': 90}
            ],
            'category': 'intelligence'
        },
        {
            'id': 'surprised-pikachu',
            'name': 'Surprised Pikachu',
            'description': 'Pikachu with a shocked expression',
            'image_path': '/static/images/meme-templates/surprised-pikachu.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/surprised-pikachu.jpg',
            'text_positions': [
                {'position': 'top', 'x_percent': 50, 'y_percent': 15},
                {'position': 'bottom', 'x_percent': 50, 'y_percent': 85}
            ],
            'category': 'reaction'
        },
        {
            'id': 'woman-yelling-at-cat',
            'name': 'Woman Yelling at Cat',
            'description': 'Woman yelling at confused cat at dinner table',
            'image_path': '/static/images/meme-templates/woman-yelling-at-cat.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/woman-yelling-at-cat.jpg',
            'text_positions': [
                {'position': 'woman', 'x_percent': 25, 'y_percent': 50},
                {'position': 'cat', 'x_percent': 75, 'y_percent': 50}
            ],
            'category': 'argument'
        },
        {
            'id': 'one-does-not-simply',
            'name': 'One Does Not Simply',
            'description': 'Boromir from Lord of the Rings saying "One does not simply..."',
            'image_path': '/static/images/meme-templates/one-does-not-simply.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/one-does-not-simply.jpg',
            'text_positions': [
                {'position': 'top', 'x_percent': 50, 'y_percent': 15},
                {'position': 'bottom', 'x_percent': 50, 'y_percent': 85}
            ],
            'category': 'classic'
        },
        {
            'id': 'success-kid',
            'name': 'Success Kid',
            'description': 'Toddler with a determined expression and clenched fist',
            'image_path': '/static/images/meme-templates/success-kid.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/success-kid.jpg',
            'text_positions': [
                {'position': 'top', 'x_percent': 50, 'y_percent': 15},
                {'position': 'bottom', 'x_percent': 50, 'y_percent': 85}
            ],
            'category': 'classic'
        },
        {
            'id': 'disaster-girl',
            'name': 'Disaster Girl',
            'description': 'Girl smirking at the camera with a house on fire in the background',
            'image_path': '/static/images/meme-templates/disaster-girl.jpg',
            'thumbnail_path': '/static/images/meme-templates/thumbs/disaster-girl.jpg',
            'text_positions': [
                {'position': 'top', 'x_percent': 50, 'y_percent': 15},
                {'position': 'bottom', 'x_percent': 50, 'y_percent': 85}
            ],
            'category': 'classic'
        }
    ]
    return templates


def is_safe_text(text):
    """Validate text content for security"""
    if not text:
        return True

    # Check for suspicious patterns
    suspicious_patterns = [
        r'<[^>]*>',  # HTML tags
        r'javascript:',  # JavaScript URLs
        r'data:',  # Data URLs
        r'vbscript:',  # VBScript
        r'on\w+\s*=',  # Event handlers
        r'\\x[0-9a-fA-F]{2}',  # Hex encoded chars
        r'%[0-9a-fA-F]{2}',  # URL encoded chars
    ]

    for pattern in suspicious_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return False

    # Check for excessive special characters
    special_char_count = sum(1 for c in text if not c.isalnum() and not c.isspace())
    if special_char_count > len(text) * 0.3:  # More than 30% special chars
        return False

    return True


@timeout_handler(30)  # 30 second timeout
def process_meme_creation_advanced(uploaded_file, text_fields, effects=None):
    """Advanced meme creation processing with multiple text fields and effects"""
    try:
        # Set defaults if not provided
        if effects is None:
            effects = {
                'brightness': 1.0,
                'contrast': 1.0,
                'blur': 0,
                'saturation': 1.0,
            }

        # Open and validate image
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()  # Load image data
        except Exception as e:
            return {'success': False, 'error': 'Invalid image file'}

        # Additional size validation
        if img.width * img.height > 50000000:  # 50MP limit for meme creation
            return {'success': False, 'error': 'Image resolution too high for meme creation'}

        # Limit image size for processing
        max_dimension = 1500
        if max(img.width, img.height) > max_dimension:
            ratio = max_dimension / max(img.width, img.height)
            new_size = (int(img.width * ratio), int(img.height * ratio))
            img = img.resize(new_size, Image.LANCZOS)

        # Convert to RGB if needed
        if img.mode != 'RGB':
            if img.mode == 'RGBA':
                background = Image.new('RGB', img.size, (255, 255, 255))
                background.paste(img, mask=img.split()[3])
                img = background
            else:
                img = img.convert('RGB')

        # Apply image effects
        if effects.get('brightness', 1.0) != 1.0:
            enhancer = ImageEnhance.Brightness(img)
            img = enhancer.enhance(effects['brightness'])

        if effects.get('contrast', 1.0) != 1.0:
            enhancer = ImageEnhance.Contrast(img)
            img = enhancer.enhance(effects['contrast'])

        if effects.get('saturation', 1.0) != 1.0:
            enhancer = ImageEnhance.Color(img)
            img = enhancer.enhance(effects['saturation'])

        if effects.get('blur', 0) > 0:
            img = img.filter(ImageFilter.GaussianBlur(radius=effects['blur']))

        # Create a drawing context
        draw = ImageDraw.Draw(img)

        # Function to get font
        def get_font(font_family, font_size, font_style='normal'):
            try:
                # Map font families to files
                font_files = {
                    'impact': 'impact.ttf',
                    'arial': 'arial.ttf',
                    'comic': 'comic.ttf',
                    'helvetica': 'helvetica.ttf',
                    'times': 'times.ttf',
                    'roboto': 'roboto.ttf',
                    'oswald': 'oswald.ttf',
                    'bebas': 'bebas.ttf'
                }

                font_file = font_files.get(font_family, 'impact.ttf')
                font_path = os.path.join(settings.BASE_DIR, 'static', 'fonts', font_file)

                if os.path.exists(font_path):
                    return ImageFont.truetype(font_path, font_size)
                else:
                    # Fallback to default font
                    return ImageFont.load_default()
            except Exception:
                return ImageFont.load_default()

        # Function to draw text with outline and shadow
        def draw_text_advanced(draw, text, position, font, text_color=(255, 255, 255),
                               outline_color=(0, 0, 0), shadow=False, shadow_color=(128, 128, 128),
                               rotation=0, alignment='center'):
            if not text:
                return

            # Create a temporary image for rotation if needed
            if rotation != 0:
                # Get text dimensions
                bbox = draw.textbbox((0, 0), text, font=font)
                text_width = bbox[2] - bbox[0]
                text_height = bbox[3] - bbox[1]

                # Create temporary image for the text
                temp_img = Image.new('RGBA', (text_width + 100, text_height + 100), (0, 0, 0, 0))
                temp_draw = ImageDraw.Draw(temp_img)

                # Draw outline
                outline_thickness = max(2, int(font.size / 20))
                for offset_x in range(-outline_thickness, outline_thickness + 1):
                    for offset_y in range(-outline_thickness, outline_thickness + 1):
                        if offset_x == 0 and offset_y == 0:
                            continue
                        temp_draw.text((50 + offset_x, 50 + offset_y), text, font=font, fill=outline_color)

                # Draw shadow if enabled
                if shadow:
                    temp_draw.text((52, 52), text, font=font, fill=shadow_color)

                # Draw main text
                temp_draw.text((50, 50), text, font=font, fill=text_color)

                # Rotate the temporary image
                rotated = temp_img.rotate(rotation, expand=True)

                # Paste onto main image
                img.paste(rotated, position, rotated)
            else:
                # Draw shadow if enabled
                if shadow:
                    draw.text((position[0] + 2, position[1] + 2), text, font=font, fill=shadow_color)

                # Draw outline
                outline_thickness = max(2, int(font.size / 20))
                for offset_x in range(-outline_thickness, outline_thickness + 1):
                    for offset_y in range(-outline_thickness, outline_thickness + 1):
                        if offset_x == 0 and offset_y == 0:
                            continue
                        draw.text((position[0] + offset_x, position[1] + offset_y), text, font=font, fill=outline_color)

                # Draw main text
                draw.text(position, text, font=font, fill=text_color)

        # Function to fit text to width with line breaks
        def fit_text_to_width(text, font, max_width):
            if not text:
                return ""

            words = text.split()
            if not words:
                return ""

            lines = []
            current_line = words[0]

            for word in words[1:]:
                test_line = f"{current_line} {word}"
                try:
                    bbox = draw.textbbox((0, 0), test_line, font=font)
                    text_width = bbox[2] - bbox[0]
                except AttributeError:
                    text_width = len(test_line) * (font.size * 0.6)

                if text_width <= max_width:
                    current_line = test_line
                else:
                    lines.append(current_line)
                    current_line = word

            lines.append(current_line)
            return '\n'.join(lines)

        # Function to parse colors
        def parse_color(color_str):
            if not color_str or not isinstance(color_str, str):
                return (255, 255, 255)

            if color_str.startswith('#'):
                color_str = color_str.lstrip('#')
                try:
                    return tuple(int(color_str[i:i+2], 16) for i in (0, 2, 4))
                except (ValueError, IndexError):
                    return (255, 255, 255)

            if color_str.startswith('rgb'):
                try:
                    nums = re.findall(r'\d+', color_str)
                    if len(nums) >= 3:
                        return tuple(int(nums[i]) for i in range(3))
                except Exception:
                    pass

            return (255, 255, 255)

        # Process each text field
        for field in text_fields:
            if not field.get('text', '').strip():
                continue

            text = field.get('text', '').strip()
            position_type = field.get('position', 'custom')
            x_percent = field.get('x_percent', 50)
            y_percent = field.get('y_percent', 50)

            # Get font properties
            font_family = field.get('font_family', 'impact')
            font_size = field.get('font_size', 40)
            font_style = field.get('font_style', 'normal')
            alignment = field.get('alignment', 'center')
            rotation = field.get('rotation', 0)

            # Get font
            font = get_font(font_family, font_size, font_style)

            # Parse colors
            text_color = parse_color(field.get('color', '#FFFFFF'))
            outline_color = parse_color(field.get('outline_color', '#000000'))
            shadow_color = parse_color(field.get('shadow_color', '#808080'))
            shadow = field.get('shadow', False)

            # Calculate margins
            margin_percent = 5
            margin_x = int(img.width * margin_percent / 100)
            margin_y = int(img.height * margin_percent / 100)
            max_width = img.width - (2 * margin_x)

            # Format text
            formatted_text = fit_text_to_width(text, font, max_width)

            # Calculate position
            if position_type == 'top':
                bbox = draw.textbbox((0, 0), formatted_text.split('\n')[0], font=font)
                text_width = bbox[2] - bbox[0]
                x_position = (img.width - text_width) // 2
                y_position = margin_y
            elif position_type == 'bottom':
                bbox = draw.textbbox((0, 0), formatted_text.split('\n')[0], font=font)
                text_width = bbox[2] - bbox[0]
                text_height = bbox[3] - bbox[1]
                x_position = (img.width - text_width) // 2
                line_count = formatted_text.count('\n') + 1
                total_text_height = text_height * line_count
                y_position = img.height - margin_y - total_text_height
            else:
                # Custom position
                x_position = int(img.width * x_percent / 100) - (max_width // 4)
                y_position = int(img.height * y_percent / 100) - (font_size // 2)

            # Draw text with advanced features
            draw_text_advanced(
                draw, formatted_text, (x_position, y_position), font,
                text_color, outline_color, shadow, shadow_color, rotation, alignment
            )

        # Save to output buffer
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=95, optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Meme creation failed: {str(e)}'}