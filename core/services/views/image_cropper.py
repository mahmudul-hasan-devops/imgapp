from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from PIL import Image
import io
import json
import time
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods
from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

@require_http_methods(["GET", "POST"])
@csrf_exempt
def crop_image(request):
    """Enhanced image cropping with comprehensive security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'crop_image'})
        return HttpResponseForbidden("Access Denied")

    if request.method != 'POST':
        return render(request, 'image_tools/crop.html')

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'crop')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} crops reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Get crop coordinates from request
        crop_data = request.POST.get('crop_data')
        if not crop_data:
            return JsonResponse({'error': 'No crop coordinates provided'}, status=400)

        # Parse and validate coordinates
        try:
            crop_coords = json.loads(crop_data)
            x = float(crop_coords.get('x', 0))
            y = float(crop_coords.get('y', 0))
            width = float(crop_coords.get('width', 0))
            height = float(crop_coords.get('height', 0))

            # Validate crop parameters
            if x < 0 or y < 0 or width <= 0 or height <= 0:
                return JsonResponse({'error': 'Invalid crop coordinates'}, status=400)

            if width > 20000 or height > 20000:
                return JsonResponse({'error': 'Crop dimensions too large'}, status=400)

        except (ValueError, KeyError, json.JSONDecodeError) as e:
            return JsonResponse({'error': f'Invalid crop coordinates: {str(e)}'}, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'crop', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_image_crop_secure(uploaded_file, x, y, width, height)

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
        safe_filename = sanitize_filename(f'cropped_{uploaded_file.name}')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        # Security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

    except TimeoutError:
        if processing_task:
            processing_task.status = 'TIMEOUT'
            processing_task.save()
        log_security_event(request, 'PROCESSING_TIMEOUT', {'view': 'crop_image'})
        return JsonResponse({'error': 'Processing timeout. Please try with a smaller image.'}, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'view': 'crop_image', 'error': str(e)})
        return JsonResponse({'error': 'Cropping failed. Please try again.'}, status=500)


@timeout_handler(20)  # 20 second timeout
def process_image_crop_secure(uploaded_file, x, y, width, height):
    """Secure image cropping processing"""
    img = None
    output = None

    try:
        # Open and validate image
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()  # Load image data to ensure it's valid
        except Exception as e:
            return {'success': False, 'error': 'Invalid or corrupted image file'}

        original_format = img.format
        if not original_format:
            return {'success': False, 'error': 'Cannot determine image format'}

        # Additional size validation
        if img.width * img.height > 100000000:  # 100MP limit
            return {'success': False, 'error': 'Image resolution too high for cropping'}

        # Convert relative coordinates to absolute if needed
        img_width = img.width
        img_height = img.height

        # If coordinates are between 0 and 1, treat as relative
        if x <= 1 and y <= 1 and width <= 1 and height <= 1:
            x = int(x * img_width)
            y = int(y * img_height)
            width = int(width * img_width)
            height = int(height * img_height)
        else:
            # Convert to integers
            x = int(x)
            y = int(y)
            width = int(width)
            height = int(height)

        # Validate crop boundaries
        if x >= img_width or y >= img_height:
            return {'success': False, 'error': 'Crop coordinates outside image bounds'}

        if x + width > img_width:
            width = img_width - x

        if y + height > img_height:
            height = img_height - y

        if width <= 0 or height <= 0:
            return {'success': False, 'error': 'Invalid crop area after boundary adjustment'}

        # Perform cropping (PIL uses box coordinates: left, upper, right, lower)
        left = x
        upper = y
        right = x + width
        lower = y + height

        try:
            cropped_img = img.crop((left, upper, right, lower))
        except Exception as e:
            return {'success': False, 'error': f'Cropping operation failed: {str(e)}'}

        # Validate cropped result
        if cropped_img.width == 0 or cropped_img.height == 0:
            return {'success': False, 'error': 'Invalid crop result - zero dimensions'}

        # Create output buffer
        output = io.BytesIO()

        # Save with appropriate settings based on original format
        save_kwargs = {'optimize': True}

        if original_format == 'JPEG':
            # Handle transparency for JPEG
            if cropped_img.mode in ('RGBA', 'LA', 'P'):
                background = Image.new('RGB', cropped_img.size, (255, 255, 255))

                if cropped_img.mode == 'P':
                    cropped_img = cropped_img.convert('RGBA')

                if cropped_img.mode == 'RGBA':
                    background.paste(cropped_img, mask=cropped_img.split()[3] if len(cropped_img.split()) == 4 else None)
                elif cropped_img.mode == 'LA':
                    background.paste(cropped_img, mask=cropped_img.split()[1] if len(cropped_img.split()) == 2 else None)

                cropped_img = background

            # Ensure RGB mode
            if cropped_img.mode != 'RGB':
                cropped_img = cropped_img.convert('RGB')

            save_kwargs['format'] = 'JPEG'
            save_kwargs['quality'] = 95
            content_type = 'image/jpeg'

        elif original_format == 'PNG':
            save_kwargs['format'] = 'PNG'
            content_type = 'image/png'

        elif original_format == 'WEBP':
            save_kwargs['format'] = 'WEBP'
            save_kwargs['quality'] = 95
            content_type = 'image/webp'

        elif original_format == 'GIF':
            # Handle GIF format
            if cropped_img.mode not in ('P', 'L'):
                cropped_img = cropped_img.convert('P', palette=Image.ADAPTIVE, colors=256)
            save_kwargs['format'] = 'GIF'
            content_type = 'image/gif'
        else:
            # Default to PNG for unknown formats
            save_kwargs['format'] = 'PNG'
            content_type = 'image/png'

        # Save the cropped image
        cropped_img.save(output, **save_kwargs)
        output.seek(0)

        # Read the data
        output_data = output.read()

        if not output_data:
            return {'success': False, 'error': 'Failed to generate cropped image'}

        return {
            'success': True,
            'data': output_data,
            'content_type': content_type
        }

    except Exception as e:
        return {'success': False, 'error': f'Cropping failed: {str(e)}'}

    finally:
        # Clean up resources
        try:
            if img:
                img.close()
            if output:
                output.close()
        except:
            pass