from django.shortcuts import render
from django.http import JsonResponse, HttpResponseForbidden
from PIL import Image
import time
from collections import Counter
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods
from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler
)

@require_http_methods(["GET", "POST"])
@csrf_exempt
def pick_colors(request):
    """Enhanced color picker with comprehensive security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'pick_colors'})
        return HttpResponseForbidden("Access Denied")

    if request.method != 'POST':
        return render(request, 'image_tools/color_picker.html')

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'color_pick')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} color picks reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Get palette size parameter
        palette_size = request.POST.get('palette_size', '8')
        try:
            palette_size = int(palette_size)
            palette_size = max(5, min(palette_size, 20))  # Limit between 5-20
        except (ValueError, TypeError):
            palette_size = 8

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'color_pick', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_color_extraction_secure(uploaded_file, palette_size)

        if not result['success']:
            if processing_task:
                processing_task.mark_failed(result['error'])
            return JsonResponse({'error': result['error']}, status=500)

        # Calculate processing time
        processing_time = time.time() - start_time

        # Mark task as completed
        if processing_task:
            processing_task.mark_completed(processing_time)

        # Return the color data
        return JsonResponse({'colors': result['colors']})

    except TimeoutError:
        if processing_task:
            processing_task.status = 'TIMEOUT'
            processing_task.save()
        log_security_event(request, 'PROCESSING_TIMEOUT', {'error': 'Processing timeout'})
        return JsonResponse({'error': 'Processing timeout. Please try with a smaller image.'}, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': 'Color extraction failed. Please try again.'}, status=500)


@timeout_handler(15)  # 15 second timeout
def process_color_extraction_secure(uploaded_file, palette_size=8):
    """Secure color extraction processing with enhanced algorithm"""
    try:
        # Open and validate image
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()  # Load image data
        except Exception as e:
            return {'success': False, 'error': 'Invalid image file'}

        # Size limits for processing efficiency and security
        max_pixels = 500000  # 500k pixel limit for color extraction
        if img.width * img.height > max_pixels:
            # Resize for faster processing
            ratio = (max_pixels / (img.width * img.height)) ** 0.5
            new_size = (int(img.width * ratio), int(img.height * ratio))
            img = img.resize(new_size, Image.LANCZOS)

        # Resize for faster processing if still large
        if max(img.size) > 400:
            ratio = 400 / max(img.size)
            new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
            img = img.resize(new_size, Image.LANCZOS)

        # Convert to RGB mode if needed
        if img.mode != 'RGB':
            img = img.convert('RGB')

        # Use quantization for better color extraction
        try:
            # Quantize to reduce colors and get dominant ones
            quantized = img.quantize(colors=palette_size * 2, method=Image.MEDIANCUT)
            quantized = quantized.convert('RGB')

            # Get pixel data with memory efficiency
            pixels = list(quantized.getdata())

            # Sample pixels if too many
            if len(pixels) > 30000:
                import random
                pixels = random.sample(pixels, 30000)

        except Exception:
            # Fallback to direct pixel sampling
            pixels = list(img.getdata())
            if len(pixels) > 20000:
                import random
                pixels = random.sample(pixels, 20000)

        # Count color frequencies
        color_count = Counter(pixels)
        most_common = color_count.most_common(palette_size)

        # Format results: RGB and HEX
        colors = []
        total_pixels = len(pixels)

        for color, count in most_common:
            try:
                # Ensure color is a valid RGB tuple
                if not isinstance(color, (tuple, list)) or len(color) != 3:
                    continue

                # Validate RGB values
                r, g, b = color
                if not all(0 <= val <= 255 for val in [r, g, b]):
                    continue

                percentage = (count / total_pixels) * 100
                hex_code = '#{:02x}{:02x}{:02x}'.format(int(r), int(g), int(b))

                colors.append({
                    'rgb': [int(r), int(g), int(b)],
                    'hex': hex_code,
                    'percentage': round(percentage, 2)
                })
            except (ValueError, TypeError, IndexError):
                continue  # Skip invalid colors

        # Ensure we have at least some colors
        if not colors:
            return {'success': False, 'error': 'No colors could be extracted from this image'}

        return {'success': True, 'colors': colors}

    except Exception as e:
        return {'success': False, 'error': f'Color extraction failed: {str(e)}'}