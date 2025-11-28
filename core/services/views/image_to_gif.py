from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.conf import settings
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
    """Validate processing parameters for GIF creation"""
    try:
        for key, value in params.items():
            if key == 'duration':
                if not str(value).isdigit() or not (50 <= int(value) <= 5000):
                    return False, "Duration must be between 50 and 5000 milliseconds"
            elif key == 'loop':
                if not str(value).isdigit() or not (0 <= int(value) <= 100):
                    return False, "Loop count must be between 0 and 100"
            elif key in ['width', 'height']:
                if not str(value).isdigit() or not (50 <= int(value) <= 2000):
                    return False, f"{key.title()} must be between 50 and 2000 pixels"
        return True, None
    except Exception as e:
        return False, f"Parameter validation error: {str(e)}"

@require_http_methods(["GET", "POST"])
@csrf_exempt
def create_gif(request):
    """Enhanced GIF creation with comprehensive security"""

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'create_gif'})
        return HttpResponseForbidden("Access Denied")

    if request.method != 'POST':
        return render(request, 'image_tools/image_to_gif.html')

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'gif_creation')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} GIF creations reached. Please try again tomorrow.',
                'success': False
            }, status=429)

        # Multiple images should be uploaded
        image_files = request.FILES.getlist('images')
        if not image_files or len(image_files) < 2:
            return JsonResponse({
                'error': 'Please upload at least 2 images to create a GIF',
                'success': False
            }, status=400)

        # Security limit on number of files
        max_files = getattr(settings, 'MAX_FILES_PER_REQUEST', 50)
        if len(image_files) > max_files:
            return JsonResponse({
                'error': f'Too many files. Maximum {max_files} images allowed',
                'success': False
            }, status=400)

        # Get parameters with defaults
        duration = request.POST.get('duration', '500').strip()
        loop = request.POST.get('loop', '0').strip()
        resize_mode = request.POST.get('resize_mode', 'auto')
        custom_width = request.POST.get('custom_width', '').strip()
        custom_height = request.POST.get('custom_height', '').strip()
        quality = request.POST.get('quality', 'medium')

        # Validate processing parameters
        params = {'duration': duration, 'loop': loop}
        if custom_width:
            params['width'] = custom_width
        if custom_height:
            params['height'] = custom_height

        params_valid, params_error = validate_processing_parameters(params)
        if not params_valid:
            return JsonResponse({
                'error': params_error,
                'success': False
            }, status=400)

        try:
            duration = int(duration)
            loop = int(loop)
            custom_width = int(custom_width) if custom_width else None
            custom_height = int(custom_height) if custom_height else None
        except (ValueError, TypeError):
            return JsonResponse({
                'error': 'Invalid numeric parameters',
                'success': False
            }, status=400)

        # Validate all files
        total_size = 0
        for i, image_file in enumerate(image_files):
            validation_result = validate_image_file(image_file, request)
            if not validation_result['valid']:
                return JsonResponse({
                    'error': f'Image {i+1} ({image_file.name}): {validation_result["error"]}',
                    'success': False
                }, status=400)
            total_size += image_file.size

        # Check total size limit (100MB for GIF creation)
        max_total_size = 100 * 1024 * 1024
        if total_size > max_total_size:
            return JsonResponse({
                'error': f'Total file size exceeds {max_total_size//(1024*1024)}MB limit',
                'success': False
            }, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'gif_creation', len(image_files), total_size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_gif_creation_secure(
            image_files, duration, loop, resize_mode,
            custom_width, custom_height, quality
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
        response = HttpResponse(result['data'], content_type='image/gif')
        safe_filename = sanitize_filename('animated_gif.gif')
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
        log_security_event(request, 'TIMEOUT_ERROR', {'view': 'create_gif'})
        return JsonResponse({
            'error': 'Processing timeout. Please try with fewer or smaller images.',
            'success': False
        }, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e), 'view': 'create_gif'})
        return JsonResponse({
            'error': 'GIF creation failed. Please try again.',
            'success': False
        }, status=500)


@timeout_handler(120)  # 120 second timeout for GIF creation
def process_gif_creation_secure(image_files, duration, loop, resize_mode='auto',
                                custom_width=None, custom_height=None, quality='medium'):
    """Secure GIF creation processing with advanced options"""
    try:
        frames = []

        # Quality settings
        quality_settings = {
            'low': {'colors': 64, 'optimize': True},
            'medium': {'colors': 128, 'optimize': True},
            'high': {'colors': 256, 'optimize': False}
        }

        gif_quality = quality_settings.get(quality, quality_settings['medium'])

        # Process each image
        for i, image_file in enumerate(image_files):
            image_file.seek(0)
            try:
                img = Image.open(image_file)
                img.load()  # Load image data completely
            except Exception as e:
                return {'success': False, 'error': f'Cannot open image {i+1}: Invalid image file'}

            # Basic validation
            if img.width < 10 or img.height < 10:
                return {'success': False, 'error': f'Image {i+1} is too small (minimum 10x10 pixels)'}

            if img.width * img.height > 50000000:  # 50MP limit per frame
                return {'success': False, 'error': f'Image {i+1} resolution too high (max 50MP per frame)'}

            frames.append(img)

        if not frames:
            return {'success': False, 'error': 'No valid frames found'}

        # Determine target size based on resize mode
        if resize_mode == 'custom' and custom_width and custom_height:
            target_size = (custom_width, custom_height)
        elif resize_mode == 'first':
            target_size = frames[0].size
        elif resize_mode == 'largest':
            max_area = 0
            target_size = frames[0].size
            for frame in frames:
                area = frame.width * frame.height
                if area > max_area:
                    max_area = area
                    target_size = frame.size
        elif resize_mode == 'smallest':
            min_area = float('inf')
            target_size = frames[0].size
            for frame in frames:
                area = frame.width * frame.height
                if area < min_area:
                    min_area = area
                    target_size = frame.size
        else:  # auto mode
            # Use average dimensions
            total_width = sum(frame.width for frame in frames)
            total_height = sum(frame.height for frame in frames)
            avg_width = total_width // len(frames)
            avg_height = total_height // len(frames)
            target_size = (avg_width, avg_height)

        # Limit final dimensions for performance
        max_dimension = 1500
        if target_size[0] > max_dimension or target_size[1] > max_dimension:
            ratio = max_dimension / max(target_size[0], target_size[1])
            target_size = (
                int(target_size[0] * ratio),
                int(target_size[1] * ratio)
            )

        # Process and normalize frames
        processed_frames = []

        for i, frame in enumerate(frames):
            try:
                # Resize frame if needed
                if frame.size != target_size:
                    frame = frame.resize(target_size, Image.LANCZOS)

                # Handle different color modes
                if frame.mode == 'RGBA':
                    # Create white background for transparent images
                    background = Image.new('RGB', frame.size, (255, 255, 255))
                    background.paste(frame, mask=frame.split()[3])
                    frame = background
                elif frame.mode == 'P':
                    # Convert palette mode to RGB
                    frame = frame.convert('RGB')
                elif frame.mode not in ['RGB', 'L']:
                    # Convert other modes to RGB
                    frame = frame.convert('RGB')

                processed_frames.append(frame)

            except Exception as e:
                return {'success': False, 'error': f'Failed to process frame {i+1}: {str(e)}'}

        # Validate frame count
        if len(processed_frames) > 200:  # Limit frame count
            return {'success': False, 'error': 'Too many frames. Maximum 200 frames allowed'}

        # Estimate memory usage
        frame_size = target_size[0] * target_size[1] * 3  # RGB
        total_memory = frame_size * len(processed_frames)

        if total_memory > 2 * 1024 * 1024 * 1024:  # 2GB limit
            return {'success': False, 'error': 'Animation would require too much memory'}

        # Create GIF
        output = io.BytesIO()

        try:
            # Save the first frame with all subsequent frames
            processed_frames[0].save(
                output,
                format='GIF',
                append_images=processed_frames[1:],
                save_all=True,
                duration=duration,
                loop=loop,
                optimize=gif_quality['optimize'],
                colors=gif_quality['colors'] if 'colors' in gif_quality else None
            )
        except Exception as e:
            return {'success': False, 'error': f'GIF encoding failed: {str(e)[:100]}'}

        output.seek(0)
        gif_data = output.getvalue()

        # Check final file size
        max_output_size = 200 * 1024 * 1024  # 200MB final size limit
        if len(gif_data) > max_output_size:
            return {'success': False, 'error': f'Generated GIF exceeds {max_output_size//(1024*1024)}MB limit'}

        # Return success with metadata
        return {
            'success': True,
            'data': gif_data,
            'metadata': {
                'frame_count': len(processed_frames),
                'dimensions': f'{target_size[0]}x{target_size[1]}',
                'duration_per_frame': duration,
                'loop_count': loop,
                'file_size': len(gif_data),
                'quality': quality
            }
        }

    except MemoryError:
        return {'success': False, 'error': 'Not enough memory to process this animation'}
    except Exception as e:
        return {'success': False, 'error': f'GIF creation failed: {str(e)[:100]}'}


# Additional helper view for image preview
@csrf_exempt
def preview_gif_frames(request):
    """Preview frames before creating GIF"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    try:
        image_files = request.FILES.getlist('images')
        if not image_files:
            return JsonResponse({'error': 'No images uploaded'}, status=400)

        previews = []
        total_size = 0

        for i, image_file in enumerate(image_files[:10]):  # Limit preview to 10 images
            # Quick validation
            validation_result = validate_image_file(image_file, request)
            if not validation_result['valid']:
                continue

            try:
                image_file.seek(0)
                img = Image.open(image_file)

                previews.append({
                    'index': i,
                    'filename': image_file.name,
                    'size': f'{img.width}x{img.height}',
                    'file_size': image_file.size
                })
                total_size += image_file.size

            except Exception:
                continue

        return JsonResponse({
            'success': True,
            'previews': previews,
            'total_frames': len(previews),
            'total_size': total_size
        })

    except Exception as e:
        return JsonResponse({'error': 'Preview generation failed'}, status=400)