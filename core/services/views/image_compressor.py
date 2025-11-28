from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from PIL import Image
import io
import time
import os
import zipfile

from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_http_methods
from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

def validate_processing_parameters(params):
    """Validate processing parameters to prevent injection"""
    import re

    # Define safe parameter patterns
    safe_patterns = {
        'quality': r'^\d{1,3}$',  # 1-3 digits
        'width': r'^\d{1,5}$',   # 1-5 digits
        'height': r'^\d{1,5}$',  # 1-5 digits
        'format': r'^(JPEG|PNG|WEBP|GIF)$',
        'position': r'^(top-left|top-right|bottom-left|bottom-right|center)$',
        'background_color': r'^(white|light_blue|blue|light_gray|gray|red|green|navy|custom)$',
        'output_format': r'^(auto|jpg|jpeg|png|webp|gif)$',
        'optimization_level': r'^(standard|aggressive|maximum)$',
        'metadata': r'^(keep-essential|keep-all|remove-all)$',
        'resize': r'^(true|false)$',
        'maintain_ratio': r'^(true|false)$',
    }

    for param, value in params.items():
        if param in safe_patterns:
            if not re.match(safe_patterns[param], str(value)):
                return False, f"Invalid parameter: {param}"
        elif isinstance(value, str) and len(value) > 1000:
            return False, f"Parameter too long: {param}"

    return True, "Valid"

@require_http_methods(["GET", "POST"])
@csrf_exempt
def compress_image(request):
    """Enhanced image compression with comprehensive security"""

    if request.method == 'GET':
        return render(request, 'image_tools/compress.html')

    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'compress_image'})
        return HttpResponseForbidden("Access Denied")

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'compression')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} compressions reached. Please try again tomorrow.'
            }, status=429)

        # Get and validate uploaded file
        uploaded_file = request.FILES.get('image')
        if not uploaded_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Comprehensive file validation
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Validate processing parameters
        quality = request.POST.get('quality', '80')
        output_format = request.POST.get('output_format', 'auto')
        optimization_level = request.POST.get('optimization_level', 'standard')
        metadata_handling = request.POST.get('metadata', 'keep-essential')
        resize = request.POST.get('resize', 'false')
        width = request.POST.get('width', '0')
        height = request.POST.get('height', '0')
        maintain_ratio = request.POST.get('maintain_ratio', 'true')

        params = {
            'quality': quality,
            'output_format': output_format,
            'optimization_level': optimization_level,
            'metadata': metadata_handling,
        }

        if resize == 'true':
            params['resize'] = resize
            params['width'] = width
            params['height'] = height
            params['maintain_ratio'] = maintain_ratio

        params_valid, params_error = validate_processing_parameters(params)
        if not params_valid:
            return JsonResponse({'error': params_error}, status=400)

        # Create processing task for monitoring
        processing_task = create_processing_task(
            request, 'compression', 1, uploaded_file.size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Process with timeout protection
        result = process_image_compression_secure(uploaded_file, params)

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
        safe_filename = sanitize_filename(f'compressed_{uploaded_file.name}')

        # If format changed, update filename extension
        if result.get('format_changed'):
            name_parts = safe_filename.rsplit('.', 1)
            if len(name_parts) > 1:
                safe_filename = f"{name_parts[0]}.{result['format'].lower()}"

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
        return JsonResponse({'error': 'Compression failed. Please try again.'}, status=500)


@timeout_handler(60)  # 60 second timeout for more advanced processing
def process_image_compression_secure(uploaded_file, params):
    """Secure image compression processing with advanced options"""
    try:
        # Extract params with defaults
        quality = int(params.get('quality', 80))
        output_format = params.get('output_format', 'auto').upper()
        optimization_level = params.get('optimization_level', 'standard')
        metadata_handling = params.get('metadata', 'keep-essential')
        resize = params.get('resize') == 'true'
        width = int(params.get('width', 0))
        height = int(params.get('height', 0))
        maintain_aspect_ratio = params.get('maintain_ratio', 'true') == 'true'

        # Normalize format names
        if output_format == 'JPG':
            output_format = 'JPEG'

        # Open and validate image
        uploaded_file.seek(0)
        try:
            img = Image.open(uploaded_file)
            img.load()  # Load image data
        except Exception as e:
            return {'success': False, 'error': f'Invalid image file: {str(e)}'}

        # Get format information
        original_format = img.format
        if not original_format:
            # Try to guess format from file extension
            filename = uploaded_file.name.lower()
            if filename.endswith(('.jpg', '.jpeg')):
                original_format = 'JPEG'
            elif filename.endswith('.png'):
                original_format = 'PNG'
            elif filename.endswith('.webp'):
                original_format = 'WEBP'
            elif filename.endswith('.gif'):
                original_format = 'GIF'
            else:
                return {'success': False, 'error': 'Cannot determine image format'}

        # Validate format
        allowed_formats = ['JPEG', 'PNG', 'WEBP', 'GIF']
        if original_format not in allowed_formats:
            return {'success': False, 'error': f'Unsupported format: {original_format}'}

        # Additional size validation
        if img.width * img.height > 100000000:  # 100MP limit
            return {'success': False, 'error': 'Image resolution too high for compression'}

        # Validate quality parameter
        if not 1 <= quality <= 100:
            quality = 80  # Default fallback

        # Handle resize if enabled
        if resize and (width > 0 or height > 0):
            original_width, original_height = img.size
            new_width, new_height = width, height

            # If only one dimension is specified, calculate the other maintaining aspect ratio
            if width > 0 and height == 0:
                ratio = width / original_width
                new_height = int(original_height * ratio)
            elif height > 0 and width == 0:
                ratio = height / original_height
                new_width = int(original_width * ratio)

            # If both dimensions specified but maintaining aspect ratio is enabled
            elif maintain_aspect_ratio:
                # Calculate which dimension to prioritize for resizing
                ratio_width = width / original_width if width > 0 else float('inf')
                ratio_height = height / original_height if height > 0 else float('inf')

                # Use the smaller ratio to ensure image fits within specified dimensions
                if ratio_width < ratio_height:
                    new_height = int(original_height * ratio_width)
                else:
                    new_width = int(original_width * ratio_height)

            # Perform resize with high-quality resampling
            img = img.resize((new_width, new_height), Image.LANCZOS)

        # Determine output format
        output_format_changed = False
        final_format = original_format
        if output_format != 'AUTO':
            if output_format in allowed_formats:
                final_format = output_format
                output_format_changed = True
            else:
                return {'success': False, 'error': f'Invalid output format: {output_format}'}

        # Output buffer
        output = io.BytesIO()

        # Prepare image metadata based on settings
        keep_metadata = {}
        if metadata_handling == 'keep-all':
            # Keep all metadata (exif, etc.)
            keep_metadata = img.info
        elif metadata_handling == 'keep-essential':
            # Keep only essential metadata
            essential_tags = ['dpi', 'icc_profile']
            keep_metadata = {k: v for k, v in img.info.items() if k in essential_tags}
        # For remove-all, keep_metadata remains empty

        # Configure optimization level
        optimize = True
        if optimization_level == 'aggressive':
            # More aggressive settings based on format
            if final_format == 'PNG':
                optimize = True
            else:
                quality = max(quality - 10, 10)  # Reduce quality slightly
        elif optimization_level == 'maximum':
            # Maximum compression regardless of quality loss
            if final_format == 'PNG':
                optimize = True
            else:
                quality = max(quality - 20, 10)  # Reduce quality further

        # Compress based on format
        if final_format in ['JPEG', 'JPG']:
            # Convert to RGB mode for JPEG
            if img.mode in ('RGBA', 'LA', 'P'):
                background = Image.new('RGB', img.size, (255, 255, 255))
                if 'transparency' in img.info:
                    mask = img.convert('RGBA').split()[-1]
                    background.paste(img, mask=mask)
                else:
                    background.paste(img, (0, 0))
                img = background
            elif img.mode != 'RGB':
                img = img.convert('RGB')

            # Save with quality setting
            img.save(
                output,
                format='JPEG',
                quality=quality,
                optimize=optimize,
                progressive=True,
                **keep_metadata
            )
            content_type = 'image/jpeg'

        elif final_format == 'PNG':
            # PNG compression with optimization
            if img.mode not in ('RGB', 'RGBA', 'L', 'LA'):
                if 'transparency' in img.info:
                    img = img.convert('RGBA')
                else:
                    img = img.convert('RGB')

            # PNG doesn't use quality, but has optimization and compression levels
            compression_level = 6  # Default
            if optimization_level == 'aggressive':
                compression_level = 7
            elif optimization_level == 'maximum':
                compression_level = 9

            img.save(
                output,
                format='PNG',
                optimize=optimize,
                compress_level=compression_level,
                **keep_metadata
            )
            content_type = 'image/png'

        elif final_format == 'WEBP':
            # WebP compression with quality setting
            lossless = False
            if quality >= 95 and optimization_level == 'standard':
                lossless = True  # Use lossless for very high quality requests

            img.save(
                output,
                format='WEBP',
                quality=quality,
                optimize=optimize,
                lossless=lossless,
                method=6,  # Higher value means better compression but slower
                **keep_metadata
            )
            content_type = 'image/webp'

        elif final_format == 'GIF':
            # Handle animated GIFs
            if hasattr(img, 'is_animated') and img.is_animated:
                # For animated GIFs, preserve animation
                img.save(
                    output,
                    format='GIF',
                    save_all=True,
                    optimize=optimize,
                    **keep_metadata
                )
            else:
                # For static GIFs, consider mode conversion
                if img.mode not in ('RGB', 'RGBA', 'L', 'P'):
                    img = img.convert('P', palette=Image.ADAPTIVE, colors=256)

                img.save(
                    output,
                    format='GIF',
                    optimize=optimize,
                    **keep_metadata
                )
            content_type = 'image/gif'
        else:
            return {'success': False, 'error': 'Unsupported image format'}

        # Reset file pointer
        output.seek(0)
        output_data = output.read()

        # Ensure we actually have data
        if len(output_data) == 0:
            return {'success': False, 'error': 'Compression resulted in empty file'}

        # Check if compression actually helped
        if len(output_data) >= uploaded_file.size and final_format == original_format:
            # If compression didn't reduce size and format didn't change, use original
            uploaded_file.seek(0)
            output_data = uploaded_file.read()
            return {
                'success': True,
                'data': output_data,
                'content_type': content_type,
                'format': final_format,
                'format_changed': output_format_changed,
                'compression_ratio': 1.0  # No change
            }

        # Calculate compression ratio
        compression_ratio = len(output_data) / uploaded_file.size

        return {
            'success': True,
            'data': output_data,
            'content_type': content_type,
            'format': final_format,
            'format_changed': output_format_changed,
            'compression_ratio': compression_ratio
        }

    except Exception as e:
        import traceback
        return {'success': False, 'error': f'Compression failed: {str(e)}\n{traceback.format_exc()}'}

# Optional: Add batch processing endpoint for multiple files
@require_http_methods(["POST"])
def batch_compress(request):
    """Process multiple images in a batch"""
    # Security checks
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'batch_compress'})
        return HttpResponseForbidden("Access Denied")

    try:
        # Get uploaded files
        files = request.FILES.getlist('images')
        if not files:
            return JsonResponse({'error': 'No files uploaded'}, status=400)

        # Check usage limits (more strict for batch)
        allowed, limit = check_usage_limit(request, 'batch_compression')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} batch compressions reached. Please try again tomorrow.'
            }, status=429)

        # Limit number of files
        max_files = 20
        if len(files) > max_files:
            return JsonResponse({'error': f'Maximum {max_files} files allowed per batch'}, status=400)

        # Get compression parameters
        params = {
            'quality': request.POST.get('quality', '80'),
            'output_format': request.POST.get('output_format', 'auto'),
            'optimization_level': request.POST.get('optimization_level', 'standard'),
            'metadata': request.POST.get('metadata', 'keep-essential'),
            'resize': request.POST.get('resize', 'false'),
            'width': request.POST.get('width', '0'),
            'height': request.POST.get('height', '0'),
            'maintain_ratio': request.POST.get('maintain_ratio', 'true'),
        }

        # Validate parameters
        params_valid, params_error = validate_processing_parameters(params)
        if not params_valid:
            return JsonResponse({'error': params_error}, status=400)

        # Create a zip file to store results
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for file in files:
                # Validate each file
                validation_result = validate_image_file(file, request)
                if not validation_result['valid']:
                    continue  # Skip invalid files

                # Process the file
                result = process_image_compression_secure(file, params)
                if result['success']:
                    # Add to zip with sanitized filename
                    safe_filename = sanitize_filename(f"compressed_{file.name}")

                    # Update extension if format changed
                    if result.get('format_changed'):
                        name_parts = safe_filename.rsplit('.', 1)
                        if len(name_parts) > 1:
                            safe_filename = f"{name_parts[0]}.{result['format'].lower()}"

                    zip_file.writestr(safe_filename, result['data'])

        # Return the zip file
        zip_buffer.seek(0)
        response = HttpResponse(zip_buffer.read(), content_type='application/zip')
        response['Content-Disposition'] = 'attachment; filename="compressed_images.zip"'
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

        return response

    except Exception as e:
        log_security_event(request, 'BATCH_PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': 'Batch compression failed. Please try again.'}, status=500)


# Add stats endpoint to track usage and performance
@require_http_methods(["GET"])
def compression_stats(request):
    """Get statistics about image compression usage"""
    # Implement authentication/authorization here
    if not request.user.is_staff:
        return HttpResponseForbidden("Access Denied")

    try:
        # Gather statistics from your task or analytics models
        from django.db.models import Avg, Count, Sum
        from core.models import ProcessingTask

        # Get statistics for the last 30 days
        thirty_days_ago = timezone.now() - timezone.timedelta(days=30)
        compression_tasks = ProcessingTask.objects.filter(
            task_type='compression',
            created_at__gte=thirty_days_ago
        )

        stats = {
            'total_compressions': compression_tasks.count(),
            'total_bytes_saved': compression_tasks.filter(status='COMPLETED').aggregate(
                Sum('result_data__bytes_saved')
            )['result_data__bytes_saved__sum'] or 0,
            'avg_compression_ratio': compression_tasks.filter(status='COMPLETED').aggregate(
                Avg('result_data__compression_ratio')
            )['result_data__compression_ratio__avg'] or 0,
            'success_rate': (
                                    compression_tasks.filter(status='COMPLETED').count() /
                                    max(compression_tasks.count(), 1)
                            ) * 100,
            'most_common_format': compression_tasks.filter(status='COMPLETED').values(
                'result_data__output_format'
            ).annotate(
                count=Count('id')
            ).order_by('-count').first()
        }

        return JsonResponse({'stats': stats})

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)