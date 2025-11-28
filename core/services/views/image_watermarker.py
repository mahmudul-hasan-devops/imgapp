from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from PIL import Image, ImageDraw, ImageFont
import io
import os
import time
import re
import math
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
def add_watermark(request):
    """Enhanced watermark addition with comprehensive security and dynamic positioning"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'add_watermark'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        return render(request, 'image_tools/watermark.html')

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'watermark')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} watermarks reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Get watermark type and content
        watermark_type = request.POST.get('type', 'text')
        if watermark_type not in ['text', 'logo']:
            return JsonResponse({'error': 'Invalid watermark type'}, status=400)

        # Validate processing parameters
        opacity = request.POST.get('opacity', '0.8')
        output_format = request.POST.get('output_format', 'PNG')
        tiled = request.POST.get('tiled', 'false').lower() == 'true'

        # If not tiled, we need position
        if not tiled:
            position_x = request.POST.get('position_x', '0.5')
            position_y = request.POST.get('position_y', '0.5')

            try:
                position_x = float(position_x)
                position_y = float(position_y)
                if not (0 <= position_x <= 1 and 0 <= position_y <= 1):
                    return JsonResponse({'error': 'Position values must be between 0 and 1'}, status=400)
            except (ValueError, TypeError):
                return JsonResponse({'error': 'Invalid position values'}, status=400)
        else:
            position_x = 0.5
            position_y = 0.5

        # Validate output format
        valid_formats = ['PNG', 'JPEG']
        if output_format not in valid_formats:
            return JsonResponse({'error': 'Invalid output format'}, status=400)

        try:
            opacity = float(opacity)
            if not 0.1 <= opacity <= 1.0:
                return JsonResponse({'error': 'Opacity must be between 0.1 and 1.0'}, status=400)
        except (ValueError, TypeError):
            return JsonResponse({'error': 'Invalid opacity value'}, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'watermark', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Type-specific validation and processing
        if watermark_type == 'text':
            text = request.POST.get('text', 'Watermark').strip()
            font_size = request.POST.get('font_size', '36')
            color = request.POST.get('text_color', '#ffffff')
            font_weight = request.POST.get('font_weight', 'normal')
            font_style = request.POST.get('font_style', 'normal')
            has_shadow = request.POST.get('has_shadow', 'true').lower() == 'true'
            rotation = request.POST.get('rotation', '0')

            # Validate text content
            if not text:
                return JsonResponse({'error': 'Watermark text cannot be empty'}, status=400)

            if len(text) > 100:
                return JsonResponse({'error': 'Watermark text too long (max 100 characters)'}, status=400)

            if not is_safe_watermark_text(text):
                log_security_event(request, 'SUSPICIOUS_ACTIVITY', {
                    'reason': 'Suspicious watermark text',
                    'text': text[:50]
                })
                return JsonResponse({'error': 'Watermark text contains prohibited characters'}, status=400)

            try:
                font_size = int(font_size)
                if not 10 <= font_size <= 200:
                    return JsonResponse({'error': 'Font size must be between 10 and 200'}, status=400)
            except (ValueError, TypeError):
                return JsonResponse({'error': 'Invalid font size'}, status=400)

            try:
                rotation = float(rotation)
                if not -180 <= rotation <= 180:
                    rotation = rotation % 360
                    if rotation > 180:
                        rotation -= 360
            except (ValueError, TypeError):
                rotation = 0

            # Validate font weight and style
            if font_weight not in ['normal', 'bold']:
                font_weight = 'normal'
            if font_style not in ['normal', 'italic']:
                font_style = 'normal'

            # Process text watermark
            if tiled:
                tiled_spacing = request.POST.get('tiled_spacing', '100')
                try:
                    tiled_spacing = int(tiled_spacing)
                    if not 50 <= tiled_spacing <= 500:
                        tiled_spacing = 100
                except:
                    tiled_spacing = 100

                result = process_tiled_text_watermark_secure(
                    uploaded_file, text, opacity, font_size, output_format,
                    color, font_weight, font_style, has_shadow, rotation, tiled_spacing
                )
            else:
                result = process_text_watermark_secure(
                    uploaded_file, text, opacity, position_x, position_y, font_size,
                    output_format, color, font_weight, font_style, has_shadow, rotation
                )

        else:  # Logo watermark
            logo_file = request.FILES.get('logo')
            if not logo_file:
                return JsonResponse({'error': 'No logo uploaded'}, status=400)

            # Validate logo file
            logo_validation = validate_image_file(logo_file, request)
            if not logo_validation['valid']:
                return JsonResponse({'error': f'Logo file: {logo_validation["error"]}'}, status=400)

            # Get logo scale and rotation
            logo_scale = request.POST.get('logo_scale', '1.0')
            logo_rotation = request.POST.get('logo_rotation', '0')

            try:
                logo_scale = float(logo_scale)
                if not 0.1 <= logo_scale <= 2.0:
                    return JsonResponse({'error': 'Logo scale must be between 0.1 and 2.0'}, status=400)
            except (ValueError, TypeError):
                logo_scale = 1.0

            try:
                logo_rotation = float(logo_rotation)
                if not -180 <= logo_rotation <= 180:
                    logo_rotation = logo_rotation % 360
                    if logo_rotation > 180:
                        logo_rotation -= 360
            except (ValueError, TypeError):
                logo_rotation = 0

            # Process logo watermark
            if tiled:
                tiled_spacing = request.POST.get('tiled_spacing', '100')
                try:
                    tiled_spacing = int(tiled_spacing)
                    if not 50 <= tiled_spacing <= 500:
                        tiled_spacing = 100
                except:
                    tiled_spacing = 100

                result = process_tiled_logo_watermark_secure(
                    uploaded_file, logo_file, opacity, output_format,
                    logo_scale, logo_rotation, tiled_spacing
                )
            else:
                result = process_logo_watermark_secure(
                    uploaded_file, logo_file, opacity, position_x, position_y,
                    output_format, logo_scale, logo_rotation
                )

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
        response = HttpResponse(result['data'], content_type=result['content_type'])
        safe_filename = sanitize_filename(f'watermarked_{uploaded_file.name}')

        # Update filename extension based on output format
        if output_format.upper() == 'JPEG':
            safe_filename = safe_filename.rsplit('.', 1)[0] + '.jpg'
        else:
            safe_filename = safe_filename.rsplit('.', 1)[0] + '.png'

        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        # Security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

    except TimeoutError:
        if processing_task:
            processing_task.status = 'TIMEOUT'
            processing_task.save()
        log_security_event(request, 'PROCESSING_TIMEOUT', {'view': 'add_watermark'})
        return JsonResponse({'error': 'Processing timeout. Please try with a smaller image.'}, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e), 'view': 'add_watermark'})
        return JsonResponse({'error': 'Watermark addition failed. Please try again.'}, status=500)


def is_safe_watermark_text(text):
    """Enhanced watermark text validation"""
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
        r'\\u[0-9a-fA-F]{4}',  # Unicode escape
        r'eval\s*\(',  # Eval function
        r'expression\s*\(',  # CSS expression
    ]

    text_lower = text.lower()
    for pattern in suspicious_patterns:
        if re.search(pattern, text_lower, re.IGNORECASE):
            return False

    # Check for excessive special characters
    special_chars = sum(1 for c in text if not c.isalnum() and not c.isspace() and c not in '.,!?@#()-_+=[]{}|\\:;"\'<>/')
    if special_chars > len(text) * 0.3:
        return False

    # Check for control characters
    if any(ord(c) < 32 and c not in '\t\n\r' for c in text):
        return False

    return True


@timeout_handler(30)
def process_text_watermark_secure(uploaded_file, text, opacity, position_x, position_y, font_size, output_format, color='#ffffff', font_weight='normal', font_style='normal', has_shadow=True, rotation=0):
    """Secure text watermark processing with exact positioning"""
    try:
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()
        except Exception as e:
            return {'success': False, 'error': f'Invalid image file: {str(e)}'}

        if img.width * img.height > 100000000:
            return {'success': False, 'error': 'Image resolution too high for watermarking'}

        # Create text image with proper handling for rotation and shadow
        text_img = create_text_image_advanced(text, font_size, color, font_weight, font_style, has_shadow, rotation)

        if text_img is None:
            return {'success': False, 'error': 'Failed to create text watermark'}

        # Calculate exact position based on relative coordinates
        # Adjusted to properly center the watermark at the specified position
        x_pos = int(position_x * img.width - text_img.width / 2)
        y_pos = int(position_y * img.height - text_img.height / 2)

        # Ensure watermark stays within image bounds
        x_pos = max(0, min(x_pos, img.width - text_img.width))
        y_pos = max(0, min(y_pos, img.height - text_img.height))

        # Apply opacity to text image
        if opacity < 1.0:
            text_img = apply_opacity_to_image(text_img, opacity)

        # Composite images
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        try:
            watermarked = img.copy()
            watermarked.paste(text_img, (x_pos, y_pos), text_img)
        except Exception as e:
            return {'success': False, 'error': f'Failed to composite watermark: {str(e)}'}

        return save_image(watermarked, output_format)

    except Exception as e:
        return {'success': False, 'error': f'Text watermark failed: {str(e)}'}


@timeout_handler(45)
def process_logo_watermark_secure(uploaded_file, logo_file, opacity, position_x, position_y, output_format, logo_scale=1.0, logo_rotation=0):
    """Secure logo watermark processing with exact positioning"""
    try:
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()
        except Exception as e:
            return {'success': False, 'error': f'Invalid main image file: {str(e)}'}

        logo_file.seek(0)
        try:
            logo = Image.open(logo_file)
            logo.load()
        except Exception as e:
            return {'success': False, 'error': f'Invalid logo image file: {str(e)}'}

        if img.width * img.height > 100000000:
            return {'success': False, 'error': 'Main image resolution too high for watermarking'}

        if logo.width * logo.height > 10000000:
            return {'success': False, 'error': 'Logo image resolution too high'}

        # Process logo with proper handling of transparency
        logo = prepare_logo_advanced(logo, logo_scale, logo_rotation)

        if logo is None:
            return {'success': False, 'error': 'Failed to prepare logo'}

        # Calculate exact position based on relative coordinates
        # Adjusted to properly center the logo at the specified position
        x_pos = int(position_x * img.width - logo.width / 2)
        y_pos = int(position_y * img.height - logo.height / 2)

        # Ensure logo stays within image bounds
        x_pos = max(0, min(x_pos, img.width - logo.width))
        y_pos = max(0, min(y_pos, img.height - logo.height))

        # Apply opacity
        if opacity < 1.0:
            logo = apply_opacity_to_image(logo, opacity)

        # Composite images
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        try:
            watermarked = img.copy()
            watermarked.paste(logo, (x_pos, y_pos), logo)
        except Exception as e:
            return {'success': False, 'error': f'Failed to apply logo watermark: {str(e)}'}

        return save_image(watermarked, output_format)

    except Exception as e:
        return {'success': False, 'error': f'Logo watermark failed: {str(e)}'}


@timeout_handler(60)
def process_tiled_text_watermark_secure(uploaded_file, text, opacity, font_size, output_format, color='#ffffff', font_weight='normal', font_style='normal', has_shadow=True, rotation=0, spacing=100):
    """Process tiled text watermark with better handling for cut-off text"""
    try:
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
        img.load()

        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Create text image with proper handling for rotation and shadow
        text_img = create_text_image_advanced(text, font_size, color, font_weight, font_style, has_shadow, rotation)

        if text_img is None:
            return {'success': False, 'error': 'Failed to create text watermark'}

        # Apply opacity
        if opacity < 1.0:
            text_img = apply_opacity_to_image(text_img, opacity)

        # Create tiled watermark
        watermarked = img.copy()

        # Calculate offset for better distribution
        x_offset = text_img.width // 4
        y_offset = text_img.height // 4

        # Calculate spacing with padding to prevent text cutoff
        x_spacing = text_img.width + spacing
        y_spacing = text_img.height + spacing

        # Tile the watermark across the image with offset pattern
        for y in range(-y_offset, img.height, y_spacing):
            for x in range(-x_offset, img.width, x_spacing):
                # Check if we need to paste the watermark at this position
                if x + text_img.width <= 0 or y + text_img.height <= 0:
                    continue  # Skip if entirely off the left/top edge

                if x >= img.width or y >= img.height:
                    continue  # Skip if entirely off the right/bottom edge

                # Calculate visible portion coordinates
                paste_x = max(0, x)
                paste_y = max(0, y)

                # Calculate how much of the watermark to crop
                crop_left = max(0, -x)
                crop_top = max(0, -y)
                crop_right = min(text_img.width, img.width - x)
                crop_bottom = min(text_img.height, img.height - y)

                if crop_right > crop_left and crop_bottom > crop_top:
                    # Crop the appropriate part of the watermark
                    cropped_text = text_img.crop((crop_left, crop_top, crop_right, crop_bottom))
                    # Paste it at the correct position
                    watermarked.paste(cropped_text, (paste_x, paste_y), cropped_text)

        return save_image(watermarked, output_format)

    except Exception as e:
        return {'success': False, 'error': f'Tiled text watermark failed: {str(e)}'}


@timeout_handler(60)
def process_tiled_logo_watermark_secure(uploaded_file, logo_file, opacity, output_format, logo_scale=1.0, logo_rotation=0, spacing=100):
    """Process tiled logo watermark with better handling for cut-off edges"""
    try:
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
        img.load()

        logo_file.seek(0)
        logo = Image.open(logo_file)
        logo.load()

        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Process logo with proper handling of transparency
        logo = prepare_logo_advanced(logo, logo_scale, logo_rotation)

        if logo is None:
            return {'success': False, 'error': 'Failed to prepare logo'}

        # Apply opacity
        if opacity < 1.0:
            logo = apply_opacity_to_image(logo, opacity)

        # Create tiled watermark
        watermarked = img.copy()

        # Calculate offset for better distribution
        x_offset = logo.width // 4
        y_offset = logo.height // 4

        # Calculate spacing with padding to prevent logo cutoff
        x_spacing = logo.width + spacing
        y_spacing = logo.height + spacing

        # Tile the logo across the image with offset pattern
        for y in range(-y_offset, img.height, y_spacing):
            for x in range(-x_offset, img.width, x_spacing):
                # Check if we need to paste the logo at this position
                if x + logo.width <= 0 or y + logo.height <= 0:
                    continue  # Skip if entirely off the left/top edge

                if x >= img.width or y >= img.height:
                    continue  # Skip if entirely off the right/bottom edge

                # Calculate visible portion coordinates
                paste_x = max(0, x)
                paste_y = max(0, y)

                # Calculate how much of the logo to crop
                crop_left = max(0, -x)
                crop_top = max(0, -y)
                crop_right = min(logo.width, img.width - x)
                crop_bottom = min(logo.height, img.height - y)

                if crop_right > crop_left and crop_bottom > crop_top:
                    # Crop the appropriate part of the logo
                    cropped_logo = logo.crop((crop_left, crop_top, crop_right, crop_bottom))
                    # Paste it at the correct position
                    watermarked.paste(cropped_logo, (paste_x, paste_y), cropped_logo)

        return save_image(watermarked, output_format)

    except Exception as e:
        return {'success': False, 'error': f'Tiled logo watermark failed: {str(e)}'}


def create_text_image_advanced(text, font_size, color, font_weight, font_style, has_shadow, rotation):
    """Create text image with proper handling for rotation and shadow"""
    try:
        # Get appropriate font
        font = get_font(font_size, font_weight, font_style)

        # Parse color with fallback
        r, g, b = parse_color(color)

        # Create a temporary image to calculate text dimensions
        temp_img = Image.new('RGBA', (1, 1), (0, 0, 0, 0))
        temp_draw = ImageDraw.Draw(temp_img)

        # Calculate text dimensions based on font
        if font:
            try:
                # Try newer Pillow method first
                if hasattr(temp_draw, 'textbbox'):
                    bbox = temp_draw.textbbox((0, 0), text, font=font)
                    text_width = bbox[2] - bbox[0]
                    text_height = bbox[3] - bbox[1]
                else:
                    # Fallback to older method
                    text_width, text_height = temp_draw.textsize(text, font=font)
            except:
                # Fallback if both methods fail
                text_width = len(text) * (font_size * 0.6)
                text_height = font_size * 1.2
        else:
            text_width = len(text) * (font_size * 0.6)
            text_height = font_size * 1.2

        # Add extra padding for shadow and rotation
        padding = font_size // 3 if has_shadow else font_size // 6
        padding = max(padding, 10)  # Ensure minimum padding

        # Calculate dimensions for rotated text
        angle_rad = math.radians(abs(float(rotation)))
        sin_a = abs(math.sin(angle_rad))
        cos_a = abs(math.cos(angle_rad))

        # Calculate final dimensions with extra padding to prevent cutoff
        final_width = int((text_width * cos_a + text_height * sin_a) + padding * 2)
        final_height = int((text_width * sin_a + text_height * cos_a) + padding * 2)

        # Create image with transparent background
        text_img = Image.new('RGBA', (final_width, final_height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(text_img)

        # Calculate center position for text
        center_x = final_width // 2
        center_y = final_height // 2

        # Calculate text position (centered)
        text_x = center_x - text_width // 2
        text_y = center_y - text_height // 2

        # Prepare colors
        text_color = (r, g, b, 255)
        shadow_color = (0, 0, 0, 180)  # Semi-transparent black

        # Draw shadow if enabled
        if has_shadow:
            shadow_offset = max(2, font_size // 15)
            if font:
                draw.text((text_x + shadow_offset, text_y + shadow_offset), text, font=font, fill=shadow_color)
            else:
                draw.text((text_x + shadow_offset, text_y + shadow_offset), text, fill=shadow_color)

        # Draw main text
        if font:
            draw.text((text_x, text_y), text, font=font, fill=text_color)
        else:
            draw.text((text_x, text_y), text, fill=text_color)

        # Apply rotation if needed
        if rotation != 0:
            text_img = text_img.rotate(float(rotation), resample=Image.BICUBIC, expand=False, fillcolor=(0, 0, 0, 0))

        return text_img

    except Exception as e:
        print(f"Error creating text image: {str(e)}")
        return None


def prepare_logo_advanced(logo, scale, rotation):
    """Prepare logo with proper handling of transparency and rotation"""
    try:
        # Ensure logo is in RGBA mode
        if logo.mode != 'RGBA':
            logo = logo.convert('RGBA')

        # Apply scaling
        if scale != 1.0:
            new_width = max(1, int(logo.width * scale))
            new_height = max(1, int(logo.height * scale))
            logo = logo.resize((new_width, new_height), Image.LANCZOS)

        # Apply rotation with transparent background
        if rotation != 0:
            # Calculate expanded size to accommodate rotation
            angle_rad = math.radians(abs(float(rotation)))
            sin_a = abs(math.sin(angle_rad))
            cos_a = abs(math.cos(angle_rad))

            new_width = int(logo.width * cos_a + logo.height * sin_a)
            new_height = int(logo.width * sin_a + logo.height * cos_a)

            # Create transparent canvas for rotation
            rotated = Image.new('RGBA', (new_width, new_height), (0, 0, 0, 0))

            # Calculate position to paste logo (centered)
            paste_x = (new_width - logo.width) // 2
            paste_y = (new_height - logo.height) // 2

            # Paste logo
            rotated.paste(logo, (paste_x, paste_y), logo)

            # Rotate with transparent background
            logo = rotated.rotate(float(rotation), resample=Image.BICUBIC, expand=False, fillcolor=(0, 0, 0, 0))

        return logo

    except Exception as e:
        print(f"Error preparing logo: {str(e)}")
        return None


def parse_color(color_string):
    """Parse color string with robust error handling"""
    try:
        # Default white
        default_color = (255, 255, 255)

        if not color_string:
            return default_color

        color_string = color_string.strip().lower()

        # Handle hex notation
        if color_string.startswith('#'):
            hex_color = color_string[1:]

            if len(hex_color) == 6:
                try:
                    r = int(hex_color[0:2], 16)
                    g = int(hex_color[2:4], 16)
                    b = int(hex_color[4:6], 16)
                    return (r, g, b)
                except:
                    pass
            elif len(hex_color) == 3:
                try:
                    r = int(hex_color[0] + hex_color[0], 16)
                    g = int(hex_color[1] + hex_color[1], 16)
                    b = int(hex_color[2] + hex_color[2], 16)
                    return (r, g, b)
                except:
                    pass

        # Handle common color names
        color_map = {
            'black': (0, 0, 0),
            'white': (255, 255, 255),
            'red': (255, 0, 0),
            'green': (0, 255, 0),
            'blue': (0, 0, 255),
            'yellow': (255, 255, 0),
            'cyan': (0, 255, 255),
            'magenta': (255, 0, 255),
        }

        if color_string in color_map:
            return color_map[color_string]

        # Default fallback
        return default_color

    except Exception:
        # Fallback to white
        return (255, 255, 255)


def apply_opacity_to_image(img, opacity):
    """Apply opacity to an image with better handling for different image modes"""
    try:
        # Ensure image is in RGBA mode
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Fast implementation using NumPy if available
        try:
            import numpy as np

            # Convert to numpy array
            data = np.array(img)
            # Apply opacity to alpha channel
            alpha = data[:, :, 3]
            alpha = (alpha * opacity).astype(np.uint8)
            data[:, :, 3] = alpha

            # Create new image from array
            output = Image.fromarray(data)
            return output

        except ImportError:
            # Fallback implementation
            data = list(img.getdata())
            new_data = []

            for item in data:
                # Apply opacity to alpha channel
                r, g, b, a = item
                new_alpha = int(a * opacity)
                new_data.append((r, g, b, new_alpha))

            img.putdata(new_data)
            return img

    except Exception as e:
        print(f"Error applying opacity: {str(e)}")
        return img


def save_image(img, output_format):
    """Save image with optimizations for different formats"""
    try:
        output = io.BytesIO()

        if output_format.upper() == 'JPEG':
            # JPEG doesn't support transparency, so use white background
            if img.mode == 'RGBA':
                bg = Image.new('RGB', img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[3])
                img = bg

            # Save with compression and quality settings
            img.save(
                output,
                format='JPEG',
                quality=95,
                optimize=True,
                progressive=True
            )
            content_type = 'image/jpeg'

        else:  # Default to PNG
            # Save with compression settings
            img.save(
                output,
                format='PNG',
                optimize=True,
                compress_level=6
            )
            content_type = 'image/png'

        output.seek(0)
        output_data = output.read()

        if not output_data:
            return {'success': False, 'error': 'Failed to generate output image'}

        return {
            'success': True,
            'data': output_data,
            'content_type': content_type
        }

    except Exception as e:
        return {'success': False, 'error': f'Error saving image: {str(e)}'}


def get_font(font_size, font_weight='normal', font_style='normal'):
    """Get font with improved fallback mechanism"""
    font_paths = []

    # Build combinations based on requested style
    if font_weight == 'bold' and font_style == 'italic':
        font_names = ['arial-bold-italic.ttf', 'ArialBI.ttf', 'DejaVuSans-BoldOblique.ttf']
    elif font_weight == 'bold':
        font_names = ['arial-bold.ttf', 'arialbd.ttf', 'DejaVuSans-Bold.ttf']
    elif font_style == 'italic':
        font_names = ['arial-italic.ttf', 'ariali.ttf', 'DejaVuSans-Oblique.ttf']
    else:
        font_names = ['arial.ttf', 'Arial.ttf', 'DejaVuSans.ttf']

    # Common font paths
    system_paths = [
        os.path.join(settings.BASE_DIR, 'static', 'fonts'),
        '/usr/share/fonts/truetype',
        '/System/Library/Fonts',
        '/Library/Fonts',
        'C:\\Windows\\Fonts',
    ]

    # Build full paths to try
    for base_path in system_paths:
        if os.path.exists(base_path):
            for font_name in font_names:
                font_path = os.path.join(base_path, font_name)
                font_paths.append(font_path)

    # Try each font path
    for font_path in font_paths:
        try:
            if os.path.exists(font_path):
                return ImageFont.truetype(font_path, font_size)
        except:
            continue

    # Last resort: try to load default font
    try:
        return ImageFont.load_default()
    except:
        return None