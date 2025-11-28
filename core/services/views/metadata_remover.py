from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from PIL import Image
import io
import time
import logging
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods
from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    sanitize_filename
)

logger = logging.getLogger(__name__)

@require_http_methods(["GET", "POST"])
@csrf_exempt
def remove_metadata(request):
    """Metadata removal view with enhanced security"""

    # Security checks
    client_ip = get_client_ip(request)
    request.client_ip = client_ip  # Store IP for use in other functions

    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'remove_metadata', 'ip': client_ip})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        return render(request, 'image_tools/metadata_remover.html')

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'metadata_removal')
        if not allowed:
            log_security_event(request, 'RATE_LIMIT_EXCEEDED', {'view': 'remove_metadata', 'ip': client_ip})
            return JsonResponse({
                'error': f'Daily limit of {limit} metadata removals reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            log_security_event(request, 'INVALID_FILE', {
                'view': 'remove_metadata',
                'error': validation_result['error'],
                'filename': uploaded_file.name,
                'size': uploaded_file.size
            })
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'metadata_removal', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process the image to remove metadata
        result = process_metadata_removal(uploaded_file)

        if not result['success']:
            if processing_task:
                processing_task.status = 'FAILED'
                processing_task.error_message = result['error']
                processing_task.save()
            logger.error(f"Metadata removal failed: {result['error']}")
            return JsonResponse({'error': result['error']}, status=500)

        # Calculate processing time
        processing_time = time.time() - start_time

        # Mark task as completed
        if processing_task:
            processing_task.status = 'COMPLETED'
            processing_task.processing_time = processing_time
            processing_task.save()

        # Create secure response
        safe_filename = sanitize_filename(f'no_metadata_{uploaded_file.name}')
        response = HttpResponse(result['data'], content_type=result['content_type'])
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'

        # Security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

    except Exception as e:
        if processing_task:
            processing_task.status = 'FAILED'
            processing_task.error_message = str(e)
            processing_task.save()
        logger.exception("Metadata removal exception")
        log_security_event(request, 'PROCESSING_ERROR', {
            'view': 'remove_metadata',
            'error': str(e),
            'ip': client_ip
        })
        return JsonResponse({'error': 'Metadata removal failed. Please try again.'}, status=500)


def process_metadata_removal(uploaded_file):
    """Process metadata removal while preserving image quality and transparency"""
    try:
        # Open and validate image
        uploaded_file.seek(0)

        try:
            img = Image.open(uploaded_file)
            img.load()  # Load image data to verify it's valid
        except Exception as e:
            return {'success': False, 'error': 'Invalid image file format'}

        # Get the original format
        original_format = img.format
        if not original_format:
            return {'success': False, 'error': 'Cannot determine image format'}

        # Create output buffer
        output = io.BytesIO()

        # Standardize format name
        if original_format in ['JPEG', 'JPG']:
            content_type = 'image/jpeg'
            save_format = 'JPEG'
        elif original_format == 'PNG':
            content_type = 'image/png'
            save_format = 'PNG'
        elif original_format == 'GIF':
            content_type = 'image/gif'
            save_format = 'GIF'
        elif original_format == 'WEBP':
            content_type = 'image/webp'
            save_format = 'WEBP'
        else:
            # Default to JPEG for unsupported formats
            content_type = 'image/jpeg'
            save_format = 'JPEG'

        # Handle animated GIFs specially
        if save_format == 'GIF' and hasattr(img, 'n_frames') and img.n_frames > 1:
            frames = []
            durations = []

            try:
                for frame_num in range(0, img.n_frames):
                    img.seek(frame_num)
                    frame_copy = img.copy()
                    frames.append(frame_copy)
                    durations.append(img.info.get('duration', 100))

                # Reset frame position
                img.seek(0)

                # Save as new GIF without metadata
                frames[0].save(
                    output,
                    format='GIF',
                    save_all=True,
                    append_images=frames[1:],
                    optimize=False,  # Sometimes optimize=True causes issues with animated GIFs
                    duration=durations,
                    loop=img.info.get('loop', 0)
                )
            except Exception as gif_error:
                return {'success': False, 'error': f'Failed to process animated GIF: {str(gif_error)}'}
        else:
            # For non-animated images

            # Preserve transparency for formats that support it
            if save_format in ['PNG', 'GIF', 'WEBP'] and img.mode in ['RGBA', 'LA', 'P']:
                if img.mode != 'RGBA':
                    img = img.convert('RGBA')
            else:
                img = img.convert('RGB')

            # Set format-specific save parameters
            save_kwargs = {'format': save_format}

            if save_format == 'JPEG':
                save_kwargs.update({'quality': 95, 'optimize': True, 'exif': b''})
            elif save_format == 'PNG':
                save_kwargs.update({'optimize': True})
            elif save_format == 'WEBP':
                save_kwargs.update({'quality': 95, 'method': 6})  # High quality WebP
            elif save_format == 'GIF':
                save_kwargs.update({'optimize': True})

            # Save the image without metadata
            img.save(output, **save_kwargs)

        # Get the processed data
        output.seek(0)
        return {
            'success': True,
            'data': output.getvalue(),
            'content_type': content_type
        }

    except Exception as e:
        return {'success': False, 'error': f'Metadata removal failed: {str(e)}'}