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
        for key, value in params.items():
            if key in ['width', 'height']:
                if not str(value).isdigit() or int(value) <= 0:
                    return False, f"Invalid {key} value"
        return True, None
    except Exception as e:
        return False, f"Parameter validation error: {str(e)}"

@require_http_methods(["GET", "POST"])
@csrf_exempt
def resize_image(request):
    """Enhanced image resizing with comprehensive security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'resize_image'})
        return HttpResponseForbidden("Access Denied")

    if request.method != 'POST':
        return render(request, 'image_tools/resize.html')

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} resizes reached. Please try again tomorrow.',
                'success': False
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded', 'success': False}, status=400)

        # Get resize parameters
        width = request.POST.get('width', '').strip()
        height = request.POST.get('height', '').strip()
        maintain_aspect = request.POST.get('maintain_aspect', 'true').lower() == 'true'
        resize_mode = request.POST.get('resize_mode', 'stretch')  # stretch, fit, fill

        if not width and not height:
            return JsonResponse({
                'error': 'Please specify at least one dimension (width or height)',
                'success': False
            }, status=400)

        # Validate and convert dimensions
        try:
            width = int(width) if width else None
            height = int(height) if height else None

            # Validate dimension limits
            max_dimension = 15000  # 15K max dimension for security
            min_dimension = 1

            if width and (width < min_dimension or width > max_dimension):
                return JsonResponse({
                    'error': f'Width must be between {min_dimension} and {max_dimension} pixels',
                    'success': False
                }, status=400)

            if height and (height < min_dimension or height > max_dimension):
                return JsonResponse({
                    'error': f'Height must be between {min_dimension} and {max_dimension} pixels',
                    'success': False
                }, status=400)

        except (ValueError, TypeError):
            return JsonResponse({
                'error': 'Invalid dimension values. Please enter valid numbers.',
                'success': False
            }, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({
                'error': validation_result['error'],
                'success': False
            }, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'resize', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_image_resize_secure(
            uploaded_file, width, height, maintain_aspect, resize_mode
        )

        if not result['success']:
            if processing_task:
                processing_task.mark_failed(result['error'])
            return JsonResponse({
                'error': result['error'],
                'success': False
            }, status=500)

        # Calculate processing time
        processing_time = time.time() - start_time

        # Mark task as completed
        if processing_task:
            processing_task.mark_completed(processing_time)

        # Create secure response
        response = HttpResponse(result['data'], content_type=result['content_type'])
        safe_filename = sanitize_filename(f'resized_{uploaded_file.name}')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        # Security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response['X-Frame-Options'] = 'DENY'

        return response

    except TimeoutError:
        if processing_task:
            processing_task.status = 'TIMEOUT'
            processing_task.save()
        log_security_event(request, 'TIMEOUT_ERROR', {'view': 'resize_image'})
        return JsonResponse({
            'error': 'Processing timeout. Please try with a smaller image.',
            'success': False
        }, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e), 'view': 'resize_image'})
        return JsonResponse({
            'error': 'Resizing failed. Please try again.',
            'success': False
        }, status=500)


@timeout_handler(60)  # 60 second timeout for large images
def process_image_resize_secure(uploaded_file, width, height, maintain_aspect=True, resize_mode='stretch'):
    """Secure image resizing processing with multiple resize modes"""
    try:
        # Open and validate image
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()  # Load image data completely
        except Exception as e:
            return {'success': False, 'error': 'Invalid or corrupted image file'}

        # Get original format and dimensions
        original_format = img.format or 'PNG'
        original_width, original_height = img.size

        # Additional size validation
        if original_width * original_height > 100000000:  # 100MP limit
            return {'success': False, 'error': 'Image resolution too high for processing (max 100MP)'}

        # Calculate new dimensions based on mode
        if maintain_aspect and width and height:
            # Calculate dimensions maintaining aspect ratio
            original_ratio = original_width / original_height
            target_ratio = width / height

            if resize_mode == 'fit':
                # Fit within bounds (letterbox/pillarbox)
                if original_ratio > target_ratio:
                    # Image is wider, fit to width
                    new_width = width
                    new_height = int(width / original_ratio)
                else:
                    # Image is taller, fit to height
                    new_height = height
                    new_width = int(height * original_ratio)
            elif resize_mode == 'fill':
                # Fill bounds (crop if necessary)
                if original_ratio > target_ratio:
                    # Image is wider, fit to height and crop width
                    new_height = height
                    new_width = int(height * original_ratio)
                else:
                    # Image is taller, fit to width and crop height
                    new_width = width
                    new_height = int(width / original_ratio)
            else:  # stretch mode
                new_width = width
                new_height = height

        elif width and not height:
            # Only width specified
            if maintain_aspect:
                ratio = width / original_width
                new_width = width
                new_height = int(original_height * ratio)
            else:
                new_width = width
                new_height = original_height

        elif height and not width:
            # Only height specified
            if maintain_aspect:
                ratio = height / original_height
                new_height = height
                new_width = int(original_width * ratio)
            else:
                new_height = height
                new_width = original_width
        else:
            # Both specified without aspect ratio maintenance
            new_width = width
            new_height = height

        # Validate final dimensions
        if new_width <= 0 or new_height <= 0:
            return {'success': False, 'error': 'Calculated dimensions are invalid'}

        # Check output size limits
        if new_width * new_height > 200000000:  # 200MP output limit
            return {'success': False, 'error': 'Output image would be too large (max 200MP)'}

        # Handle different resize modes
        if resize_mode == 'fill' and width and height and maintain_aspect:
            # For fill mode, we need to crop after resizing
            img_resized = img.resize((new_width, new_height), Image.LANCZOS)

            # Calculate crop area to center the image
            left = (new_width - width) // 2
            top = (new_height - height) // 2
            right = left + width
            bottom = top + height

            resized_img = img_resized.crop((left, top, right, bottom))
        else:
            # Standard resize
            resized_img = img.resize((new_width, new_height), Image.LANCZOS)

        # Convert mode if necessary
        if resized_img.mode == 'P':
            resized_img = resized_img.convert('RGBA')

        # Save to output buffer with format preservation
        output = io.BytesIO()

        # Handle different formats
        if original_format.upper() in ['JPEG', 'JPG']:
            # Handle transparency for JPEG
            if resized_img.mode in ('RGBA', 'LA'):
                background = Image.new('RGB', resized_img.size, (255, 255, 255))
                if resized_img.mode == 'RGBA':
                    background.paste(resized_img, mask=resized_img.split()[3])
                else:
                    background.paste(resized_img, mask=resized_img.split()[1])
                resized_img = background
            elif resized_img.mode != 'RGB':
                resized_img = resized_img.convert('RGB')

            resized_img.save(output, format='JPEG', quality=95, optimize=True)
            content_type = 'image/jpeg'

        elif original_format.upper() == 'PNG':
            resized_img.save(output, format='PNG', optimize=True)
            content_type = 'image/png'

        elif original_format.upper() == 'WEBP':
            resized_img.save(output, format='WEBP', quality=95, optimize=True)
            content_type = 'image/webp'

        elif original_format.upper() == 'GIF':
            # Handle GIF specially
            if resized_img.mode != 'P':
                resized_img = resized_img.convert('P', palette=Image.ADAPTIVE)
            resized_img.save(output, format='GIF', optimize=True)
            content_type = 'image/gif'

        else:
            # Default to PNG for unknown formats
            resized_img.save(output, format='PNG', optimize=True)
            content_type = 'image/png'

        output.seek(0)
        output_size = len(output.getvalue())

        return {
            'success': True,
            'data': output.getvalue(),
            'content_type': content_type,
            'original_size': f'{original_width}x{original_height}',
            'new_size': f'{resized_img.width}x{resized_img.height}',
            'file_size': output_size
        }

    except MemoryError:
        return {'success': False, 'error': 'Image too large to process in memory'}
    except Exception as e:
        return {'success': False, 'error': f'Resizing failed: {str(e)[:100]}'}


# Additional helper view for getting image info
@csrf_exempt
def get_image_info(request):
    """Get image information without processing"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    try:
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Quick validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Get image info
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)

        info = {
            'width': img.width,
            'height': img.height,
            'format': img.format,
            'mode': img.mode,
            'size': uploaded_file.size,
            'filename': uploaded_file.name
        }

        return JsonResponse({'success': True, 'info': info})

    except Exception as e:
        return JsonResponse({'error': 'Could not read image information'}, status=400)