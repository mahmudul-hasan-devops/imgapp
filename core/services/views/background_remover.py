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
try:
    from rembg import remove
    REMBG_AVAILABLE = True
except ImportError:
    REMBG_AVAILABLE = False
    print("Warning: rembg not installed. Background removal will not work.")

@require_http_methods(["GET", "POST"])
@csrf_exempt
def remove_background(request):
    """Enhanced background removal with comprehensive security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'remove_background'})
        return HttpResponseForbidden("Access Denied")

    if request.method != 'POST':
        return render(request, 'image_tools/bg_remove.html')

    if not REMBG_AVAILABLE:
        return JsonResponse({
            'error': 'Background removal service is temporarily unavailable. Please try again later.'
        }, status=503)

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'bg_removal')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} background removals reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'bg_removal', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_background_removal_secure(uploaded_file)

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
        response = HttpResponse(result['data'], content_type='image/png')
        safe_filename = sanitize_filename(f'no_bg_{uploaded_file.name.rsplit(".", 1)[0]}.png')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        # Security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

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
        return JsonResponse({'error': 'Processing failed. Please try again.'}, status=500)


@timeout_handler(30)  # 30 second timeout
def process_background_removal_secure(uploaded_file):
    """Secure background removal processing"""
    try:
        if not REMBG_AVAILABLE:
            return {'success': False, 'error': 'Background removal service not available'}

        # Open and validate image
        uploaded_file.seek(0)
        try:
            input_img = Image.open(uploaded_file)
            input_img.load()  # Load image data
        except Exception as e:
            return {'success': False, 'error': 'Invalid image file'}

        # Additional size validation
        if input_img.width * input_img.height > 50000000:  # 50MP limit
            return {'success': False, 'error': 'Image resolution too high'}

        # Convert RGBA to RGB if necessary for processing
        if input_img.mode == 'RGBA':
            background = Image.new('RGB', input_img.size, (255, 255, 255))
            background.paste(input_img, mask=input_img.split()[3])
            input_img = background
        elif input_img.mode != 'RGB':
            input_img = input_img.convert('RGB')

        # Remove background
        output_img = remove(input_img)

        # Save to memory buffer
        output = io.BytesIO()
        output_img.save(output, format='PNG', optimize=True)
        output.seek(0)

        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Background removal failed: {str(e)}'}