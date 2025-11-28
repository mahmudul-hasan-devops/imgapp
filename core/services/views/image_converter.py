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

def validate_processing_parameters(params):
    """Validate processing parameters"""
    try:
        format_param = params.get('format', '').upper()
        valid_formats = ['JPEG', 'PNG', 'WEBP', 'GIF']

        if not format_param:
            return False, "Format parameter is required"

        if format_param not in valid_formats:
            return False, f"Invalid format. Must be one of: {', '.join(valid_formats)}"

        return True, None
    except Exception as e:
        return False, f"Parameter validation error: {str(e)}"

@require_http_methods(["GET", "POST"])
@csrf_exempt
def convert_image(request):
    """Enhanced image conversion with comprehensive security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'convert_image'})
        return HttpResponseForbidden("Access Denied")

    if request.method != 'POST':
        return render(request, 'image_tools/convert.html')

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'conversion')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} conversions reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Get target format
        target_format = request.POST.get('format', '').upper()

        # Validate processing parameters
        params_valid, params_error = validate_processing_parameters({'format': target_format})
        if not params_valid:
            return JsonResponse({'error': params_error}, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'conversion', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_image_conversion_secure(uploaded_file, target_format)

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
        safe_filename = sanitize_filename(result['filename'])
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        # Security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

    except TimeoutError:
        if processing_task:
            processing_task.status = 'TIMEOUT'
            processing_task.save()
        log_security_event(request, 'PROCESSING_TIMEOUT', {'view': 'convert_image'})
        return JsonResponse({'error': 'Processing timeout. Please try with a smaller image.'}, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'view': 'convert_image', 'error': str(e)})
        return JsonResponse({'error': 'Conversion failed. Please try again.'}, status=500)


@timeout_handler(30)  # 30 second timeout
def process_image_conversion_secure(uploaded_file, target_format):
    """Secure image conversion processing"""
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
            return {'success': False, 'error': 'Cannot determine original image format'}

        # Additional size validation
        if img.width * img.height > 100000000:  # 100MP limit
            return {'success': False, 'error': 'Image resolution too high for conversion'}

        # Handle GIF conversion (single frame only for security)
        if original_format == 'GIF' and hasattr(img, 'is_animated') and img.is_animated:
            # Take only the first frame for security
            img.seek(0)
            if img.mode != 'RGBA':
                img = img.convert('RGBA')

        # Handle transparency for JPEG (which doesn't support it)
        if target_format == 'JPEG' and img.mode in ('RGBA', 'LA', 'P'):
            # Create white background
            background = Image.new('RGB', img.size, (255, 255, 255))

            if img.mode == 'P':
                # Convert palette mode to RGBA first
                img = img.convert('RGBA')

            if img.mode == 'RGBA':
                # Use alpha channel as mask
                background.paste(img, mask=img.split()[3] if len(img.split()) == 4 else None)
            elif img.mode == 'LA':
                # Luminance with alpha
                background.paste(img, mask=img.split()[1] if len(img.split()) == 2 else None)

            img = background

        # Create output buffer
        output = io.BytesIO()

        # Generate safe filename
        original_name = uploaded_file.name
        base_name = original_name.rsplit('.', 1)[0] if '.' in original_name else original_name

        # Save with appropriate settings
        save_kwargs = {'format': target_format, 'optimize': True}

        if target_format == 'JPEG':
            # Ensure RGB mode for JPEG
            if img.mode != 'RGB':
                img = img.convert('RGB')
            save_kwargs['quality'] = 90
            filename = f"{base_name}.jpg"
            content_type = 'image/jpeg'

        elif target_format == 'PNG':
            # PNG can handle any mode
            filename = f"{base_name}.png"
            content_type = 'image/png'

        elif target_format == 'WEBP':
            save_kwargs['quality'] = 90
            filename = f"{base_name}.webp"
            content_type = 'image/webp'

        elif target_format == 'GIF':
            # Ensure proper mode for GIF
            if img.mode not in ('P', 'L'):
                img = img.convert('P', palette=Image.ADAPTIVE, colors=256)
            filename = f"{base_name}.gif"
            content_type = 'image/gif'
        else:
            return {'success': False, 'error': 'Unsupported target format'}

        # Save the image
        img.save(output, **save_kwargs)
        output.seek(0)

        # Read the data
        output_data = output.read()

        if not output_data:
            return {'success': False, 'error': 'Failed to generate converted image'}

        return {
            'success': True,
            'data': output_data,
            'content_type': content_type,
            'filename': filename
        }

    except Exception as e:
        return {'success': False, 'error': f'Conversion failed: {str(e)}'}

    finally:
        # Clean up resources
        try:
            if img:
                img.close()
            if output:
                output.close()
        except:
            pass