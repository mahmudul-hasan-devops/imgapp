from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from PIL import Image
import io
import time
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods
from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)
from rembg import remove

@require_http_methods(["GET", "POST"])
@csrf_exempt
def create_sticker(request):
    """Enhanced sticker creation with comprehensive security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'create_sticker'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        # Render the sticker creation page
        context = {
            'title': 'Create Custom Stickers - Free Online Sticker Maker',
            'meta_description': 'Create custom stickers online for free. Remove backgrounds, add borders, and download high-quality PNG stickers for WhatsApp, Telegram, and more.',
        }
        return render(request, 'image_tools/image_to_sticker.html', context)

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'sticker_creation')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} sticker creations reached. Please try again tomorrow.',
                'status': 'error',
                'limit_reached': True
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded', 'status': 'error'}, status=400)

        # Get processing options
        add_border = request.POST.get('add_border', 'false').lower() == 'true'
        border_color = request.POST.get('border_color', '#FFFFFF')
        border_size = min(int(request.POST.get('border_size', '5')), 20)  # Limit max border size
        sticker_style = request.POST.get('sticker_style', 'clean')  # Options: clean, shadow, outline

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error'], 'status': 'error'}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'sticker_creation', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_sticker_creation_secure(
            uploaded_file,
            add_border,
            border_color,
            border_size,
            sticker_style
        )

        if not result['success']:
            if processing_task:
                processing_task.mark_failed(result['error'])
            return JsonResponse({'error': result['error'], 'status': 'error'}, status=500)

        # Calculate processing time
        processing_time = time.time() - start_time

        # Mark task as completed
        if processing_task:
            processing_task.mark_completed(processing_time)

        # Create secure response
        response = HttpResponse(result['data'], content_type='image/png')
        safe_filename = sanitize_filename(f'sticker_{uploaded_file.name.rsplit(".", 1)[0]}.png')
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
        return JsonResponse({'error': 'Processing timeout. Please try with a smaller image.', 'status': 'error'}, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'INVALID_REQUEST', {'error': str(e)})
        return JsonResponse({'error': 'Sticker creation failed. Please try again.', 'status': 'error'}, status=500)


@timeout_handler(45)  # 45 second timeout
def process_sticker_creation_secure(uploaded_file, add_border, border_color='#FFFFFF', border_size=5, sticker_style='clean'):
    """Secure sticker creation processing with enhanced options"""
    try:
        # Open and validate image
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()  # Load image data
        except Exception as e:
            return {'success': False, 'error': 'Invalid image file'}

        # Additional size validation
        if img.width * img.height > 50000000:  # 50MP limit for sticker creation
            return {'success': False, 'error': 'Image resolution too high for sticker creation'}

        # Limit image size for processing
        max_dimension = 1500
        if max(img.width, img.height) > max_dimension:
            ratio = max_dimension / max(img.width, img.height)
            new_size = (int(img.width * ratio), int(img.height * ratio))
            img = img.resize(new_size, Image.LANCZOS)

        # Convert to RGBA if needed
        if img.mode != 'RGBA':
            img = img.convert('RGBA')

        # Remove background
        try:
            sticker_img = remove(img)
        except Exception as e:
            return {'success': False, 'error': f'Background removal failed: {str(e)}'}

        # Validate result
        if sticker_img.size == (0, 0):
            return {'success': False, 'error': 'Background removal produced invalid result'}

        # Parse border color from hex to RGB
        try:
            border_color = border_color.lstrip('#')
            border_rgb = tuple(int(border_color[i:i+2], 16) for i in (0, 2, 4))
            border_rgba = border_rgb + (200,)  # Add alpha channel
        except:
            border_rgba = (255, 255, 255, 200)  # Default to white if parsing fails

        # Apply different sticker effects based on style
        if sticker_style == 'clean':
            final_img = sticker_img
            # Just add border if requested
            if add_border:
                final_img = add_border_to_image(sticker_img, border_rgba, border_size)

        elif sticker_style == 'shadow':
            # Create shadow effect
            shadow_img = create_shadow_effect(sticker_img)
            final_img = shadow_img
            if add_border:
                final_img = add_border_to_image(shadow_img, border_rgba, border_size)

        elif sticker_style == 'outline':
            # Create outline effect
            outline_img = create_outline_effect(sticker_img, border_rgba, border_size)
            final_img = outline_img

        else:
            final_img = sticker_img
            if add_border:
                final_img = add_border_to_image(sticker_img, border_rgba, border_size)

        # Validate final result
        if final_img.width == 0 or final_img.height == 0:
            return {'success': False, 'error': 'Invalid sticker dimensions'}

        # Save to output buffer
        output = io.BytesIO()
        final_img.save(output, format='PNG', optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Sticker creation failed: {str(e)}'}


def add_border_to_image(image, border_color, border_size):
    """Add border to image"""
    try:
        # Create a slightly larger transparent image for the border
        border_width = min(max(1, border_size), 20)  # Between 1 and 20px

        bordered_img = Image.new('RGBA', (
            image.width + 2 * border_width,
            image.height + 2 * border_width
        ), (255, 255, 255, 0))

        # Create border layer
        border_layer = Image.new('RGBA', bordered_img.size, (0, 0, 0, 0))

        # Create mask from alpha channel for border
        if len(image.split()) >= 4:
            mask = image.split()[3]
            # Expand the mask for border
            expanded_mask = mask.resize((
                mask.width + 2 * border_width,
                mask.height + 2 * border_width
            ), resample=Image.LANCZOS)

            # Draw expanded colored shape
            color_layer = Image.new('RGBA', bordered_img.size, border_color)
            border_layer.paste(color_layer, (0, 0), expanded_mask)

            # Paste original sticker on top
            border_layer.paste(image, (border_width, border_width), image)

            return border_layer
        else:
            # If no alpha channel, just center the image
            bordered_img.paste(image, (border_width, border_width))
            return bordered_img
    except:
        # If border addition fails, return original
        return image


def create_shadow_effect(image):
    """Create a drop shadow effect"""
    try:
        # Create shadow with 10px offset
        shadow_offset = 10
        canvas_width = image.width + shadow_offset * 2
        canvas_height = image.height + shadow_offset * 2

        # Create canvas with transparent background
        canvas = Image.new('RGBA', (canvas_width, canvas_height), (0, 0, 0, 0))

        # Create shadow from original image
        shadow = Image.new('RGBA', (image.width, image.height), (0, 0, 0, 0))
        if len(image.split()) >= 4:
            mask = image.split()[3]
            shadow_layer = Image.new('RGBA', shadow.size, (0, 0, 0, 90))  # Semi-transparent black
            shadow.paste(shadow_layer, (0, 0), mask)

        # Add blur to shadow (simulated by pasting multiple times with offset)
        blur_range = 3
        for x in range(-blur_range, blur_range + 1):
            for y in range(-blur_range, blur_range + 1):
                if x == 0 and y == 0:
                    continue
                offset = (shadow_offset + x, shadow_offset + y)
                canvas.paste(shadow, offset, shadow)

        # Paste original image on top
        canvas.paste(image, (shadow_offset, shadow_offset), image)

        return canvas
    except:
        # Return original if shadow creation fails
        return image


def create_outline_effect(image, outline_color, outline_size):
    """Create an outline effect around the sticker"""
    try:
        # Ensure we have a reasonable outline size
        outline_width = min(max(1, outline_size), 10)

        # Create a canvas for the outlined image
        canvas_width = image.width + outline_width * 2
        canvas_height = image.height + outline_width * 2
        canvas = Image.new('RGBA', (canvas_width, canvas_height), (0, 0, 0, 0))

        # Extract alpha mask
        if len(image.split()) >= 4:
            mask = image.split()[3]

            # Create dilated mask for outline
            for x in range(-outline_width, outline_width + 1):
                for y in range(-outline_width, outline_width + 1):
                    if abs(x) + abs(y) <= outline_width:  # Diamond pattern for smoother outline
                        offset = (outline_width + x, outline_width + y)
                        outline_layer = Image.new('RGBA', image.size, outline_color)
                        canvas.paste(outline_layer, offset, mask)

            # Paste original image on top
            canvas.paste(image, (outline_width, outline_width), image)

            return canvas
        else:
            # If no alpha channel, return original
            return image
    except:
        # Return original if outline creation fails
        return image