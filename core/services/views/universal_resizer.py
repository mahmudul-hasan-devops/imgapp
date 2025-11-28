from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from PIL import Image, ImageFilter, ImageEnhance
import io
import time
import zipfile
import numpy as np
import cv2
from django.conf import settings

from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

# Platform specifications with all required dimensions
PLATFORM_SPECS = {
    'instagram': {
        'name': 'Instagram',
        'formats': {
            'profile': {'width': 320, 'height': 320, 'name': 'Profile Picture', 'aspect': '1:1'},
            'post_square': {'width': 1080, 'height': 1080, 'name': 'Square Post', 'aspect': '1:1'},
            'post_portrait': {'width': 1080, 'height': 1350, 'name': 'Portrait Post', 'aspect': '4:5'},
            'post_landscape': {'width': 1080, 'height': 566, 'name': 'Landscape Post', 'aspect': '1.91:1'},
            'story': {'width': 1080, 'height': 1920, 'name': 'Story/Reels', 'aspect': '9:16'},
            'carousel': {'width': 1080, 'height': 1080, 'name': 'Carousel', 'aspect': '1:1'},
        }
    },
    'facebook': {
        'name': 'Facebook',
        'formats': {
            'profile': {'width': 180, 'height': 180, 'name': 'Profile Picture', 'aspect': '1:1'},
            'cover': {'width': 820, 'height': 312, 'name': 'Cover Photo', 'aspect': '2.63:1'},
            'post': {'width': 1200, 'height': 630, 'name': 'Post Image', 'aspect': '1.91:1'},
            'story': {'width': 1080, 'height': 1920, 'name': 'Story', 'aspect': '9:16'},
            'event_cover': {'width': 1920, 'height': 1080, 'name': 'Event Cover', 'aspect': '16:9'},
            'group_cover': {'width': 1640, 'height': 856, 'name': 'Group Cover', 'aspect': '1.91:1'},
        }
    },
    'twitter': {
        'name': 'Twitter/X',
        'formats': {
            'profile': {'width': 400, 'height': 400, 'name': 'Profile Picture', 'aspect': '1:1'},
            'header': {'width': 1500, 'height': 500, 'name': 'Header/Banner', 'aspect': '3:1'},
            'post': {'width': 1200, 'height': 675, 'name': 'Post Image', 'aspect': '16:9'},
            'card': {'width': 800, 'height': 418, 'name': 'Twitter Card', 'aspect': '1.91:1'},
        }
    },
    'linkedin': {
        'name': 'LinkedIn',
        'formats': {
            'profile': {'width': 400, 'height': 400, 'name': 'Profile Picture', 'aspect': '1:1'},
            'banner': {'width': 1584, 'height': 396, 'name': 'Banner', 'aspect': '4:1'},
            'post': {'width': 1200, 'height': 627, 'name': 'Post Image', 'aspect': '1.91:1'},
            'company_logo': {'width': 300, 'height': 300, 'name': 'Company Logo', 'aspect': '1:1'},
            'company_cover': {'width': 1128, 'height': 191, 'name': 'Company Cover', 'aspect': '5.9:1'},
        }
    },
    'pinterest': {
        'name': 'Pinterest',
        'formats': {
            'profile': {'width': 165, 'height': 165, 'name': 'Profile Picture', 'aspect': '1:1'},
            'pin_standard': {'width': 1000, 'height': 1500, 'name': 'Standard Pin', 'aspect': '2:3'},
            'pin_long': {'width': 1000, 'height': 2100, 'name': 'Long Pin', 'aspect': '1:2.1'},
            'board_cover': {'width': 600, 'height': 600, 'name': 'Board Cover', 'aspect': '1:1'},
        }
    },
    'tiktok': {
        'name': 'TikTok',
        'formats': {
            'profile': {'width': 200, 'height': 200, 'name': 'Profile Picture', 'aspect': '1:1'},
            'video': {'width': 1080, 'height': 1920, 'name': 'Video', 'aspect': '9:16'},
            'thumbnail': {'width': 1080, 'height': 1920, 'name': 'Thumbnail', 'aspect': '9:16'},
        }
    },
    'youtube': {
        'name': 'YouTube',
        'formats': {
            'profile': {'width': 800, 'height': 800, 'name': 'Profile Picture', 'aspect': '1:1'},
            'channel_banner': {'width': 2560, 'height': 1440, 'name': 'Channel Banner', 'aspect': '16:9'},
            'thumbnail': {'width': 1280, 'height': 720, 'name': 'Video Thumbnail', 'aspect': '16:9'},
        }
    },
}

# Output format configurations
OUTPUT_FORMATS = {
    'jpg': {'mime': 'image/jpeg', 'quality': 95, 'optimize': True},
    'png': {'mime': 'image/png', 'optimize': True},
    'webp': {'mime': 'image/webp', 'quality': 90, 'method': 6},
}


@require_http_methods(["GET", "POST"])
@csrf_exempt
def universal_resizer_home(request):
    """Main universal resizer page"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'universal_resizer'})
        return HttpResponseForbidden("Access Denied")

    if request.method == 'GET':
        context = {
            'platforms': PLATFORM_SPECS,
            'output_formats': OUTPUT_FORMATS.keys(),
        }
        return render(request, 'image_tools/universal_resizer/home.html', context)


@require_http_methods(["POST"])
@csrf_exempt
def upload_and_resize(request):
    """Upload and resize images for multiple platforms"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'upload_and_resize'})
        return HttpResponseForbidden("Access Denied")

    start_time = time.time()
    processing_task = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'resize')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} operations reached. Please try again tomorrow.'
            }, status=429)

        # Get uploaded files
        image_files = request.FILES.getlist('images')
        if not image_files:
            return JsonResponse({'error': 'No files uploaded'}, status=400)

        # Limit number of files
        max_files = getattr(settings, 'MAX_FILES_PER_REQUEST', 20)
        if len(image_files) > max_files:
            return JsonResponse({'error': f'Maximum {max_files} files allowed'}, status=400)

        # Validate all files
        total_size = 0
        for img_file in image_files:
            validation_result = validate_image_file(img_file, request)
            if not validation_result['valid']:
                return JsonResponse({'error': validation_result['error']}, status=400)
            total_size += img_file.size

        # Get processing parameters
        platform = request.POST.get('platform', 'instagram')
        format_type = request.POST.get('format_type', 'post_square')
        output_format = request.POST.get('output_format', 'jpg')
        crop_mode = request.POST.get('crop_mode', 'smart')  # smart, center, fit, fill
        quality = request.POST.get('quality', 'high')  # high, medium, balanced
        detect_faces = request.POST.get('detect_faces', 'true').lower() == 'true'
        optimize_compression = request.POST.get('optimize_compression', 'true').lower() == 'true'

        # Validate parameters
        if platform not in PLATFORM_SPECS:
            return JsonResponse({'error': 'Invalid platform'}, status=400)

        if format_type not in PLATFORM_SPECS[platform]['formats']:
            return JsonResponse({'error': 'Invalid format type'}, status=400)

        if output_format not in OUTPUT_FORMATS:
            return JsonResponse({'error': 'Invalid output format'}, status=400)

        # Create processing task
        processing_task = create_processing_task(
            request, 'resize', len(image_files), total_size
        )
        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Get target specs
        target_specs = PLATFORM_SPECS[platform]['formats'][format_type]

        # Process images
        if len(image_files) == 1:
            # Single image - return directly
            result = process_single_resize(
                image_files[0], target_specs, output_format,
                crop_mode, quality, detect_faces, optimize_compression
            )

            if not result['success']:
                if processing_task:
                    processing_task.mark_failed(result['error'])
                return JsonResponse({'error': result['error']}, status=500)

            # Calculate processing time
            processing_time = time.time() - start_time
            if processing_task:
                processing_task.mark_completed(processing_time)

            # Return single image
            response = HttpResponse(result['data'], content_type=OUTPUT_FORMATS[output_format]['mime'])
            safe_filename = sanitize_filename(f"{platform}_{format_type}.{output_format}")
            response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
            response['X-Content-Type-Options'] = 'nosniff'
            response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

            return response

        else:
            # Multiple images - return as ZIP
            result = process_batch_resize(
                image_files, target_specs, output_format,
                crop_mode, quality, detect_faces, optimize_compression,
                platform, format_type
            )

            if not result['success']:
                if processing_task:
                    processing_task.mark_failed(result['error'])
                return JsonResponse({'error': result['error']}, status=500)

            # Calculate processing time
            processing_time = time.time() - start_time
            if processing_task:
                processing_task.mark_completed(processing_time)

            # Return ZIP file
            response = HttpResponse(result['data'], content_type='application/zip')
            safe_filename = sanitize_filename(f"{platform}_{format_type}_batch.zip")
            response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
            response['X-Content-Type-Options'] = 'nosniff'
            response['Cache-Control'] = 'no-cache, no-store, must-revalidate'

            return response

    except TimeoutError:
        if processing_task:
            processing_task.status = 'TIMEOUT'
            processing_task.save()
        log_security_event(request, 'TIMEOUT_ERROR', {'view': 'upload_and_resize'})
        return JsonResponse({'error': 'Processing timeout. Please try with fewer or smaller images.'}, status=408)

    except Exception as e:
        if processing_task:
            processing_task.mark_failed(str(e))
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e), 'view': 'upload_and_resize'})
        return JsonResponse({'error': 'Processing failed. Please try again.'}, status=500)


@timeout_handler(60)
def process_single_resize(img_file, target_specs, output_format, crop_mode, quality, detect_faces, optimize_compression):
    """Process single image resize with smart cropping"""
    try:
        # Open image
        img_file.seek(0)
        img = Image.open(img_file)
        img.load()

        # Convert to RGB if necessary
        if img.mode in ('RGBA', 'LA', 'P'):
            if output_format == 'jpg':
                # Create white background for JPEG
                background = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'P':
                    img = img.convert('RGBA')
                if 'transparency' in img.info:
                    background.paste(img, mask=img.split()[-1])
                else:
                    background.paste(img)
                img = background
            else:
                img = img.convert('RGBA')
        elif img.mode != 'RGB' and output_format == 'jpg':
            img = img.convert('RGB')

        # Get target dimensions
        target_width = target_specs['width']
        target_height = target_specs['height']

        # Apply smart cropping/resizing based on mode
        if crop_mode == 'smart' and detect_faces:
            resized = smart_crop_with_face_detection(img, target_width, target_height)
        elif crop_mode == 'center':
            resized = center_crop(img, target_width, target_height)
        elif crop_mode == 'fit':
            resized = fit_resize(img, target_width, target_height)
        elif crop_mode == 'fill':
            resized = fill_resize(img, target_width, target_height)
        else:
            resized = smart_crop_content_aware(img, target_width, target_height)

        # Apply quality enhancements
        if quality == 'high':
            resized = enhance_image_quality(resized)

        # Save to buffer
        output = io.BytesIO()
        save_params = OUTPUT_FORMATS[output_format].copy()

        if output_format == 'jpg':
            if quality == 'high':
                save_params['quality'] = 95
            elif quality == 'medium':
                save_params['quality'] = 85
            else:
                save_params['quality'] = 75
            resized.save(output, format='JPEG', **save_params)
        elif output_format == 'png':
            if optimize_compression:
                save_params['compress_level'] = 9
            else:
                save_params['compress_level'] = 6
            resized.save(output, format='PNG', **save_params)
        elif output_format == 'webp':
            if quality == 'high':
                save_params['quality'] = 95
            elif quality == 'medium':
                save_params['quality'] = 85
            else:
                save_params['quality'] = 75
            resized.save(output, format='WEBP', **save_params)

        output.seek(0)
        return {'success': True, 'data': output.read()}

    except Exception as e:
        return {'success': False, 'error': f'Processing failed: {str(e)}'}


@timeout_handler(180)
def process_batch_resize(image_files, target_specs, output_format, crop_mode, quality, detect_faces, optimize_compression, platform, format_type):
    """Process batch of images and return as ZIP"""
    try:
        zip_buffer = io.BytesIO()

        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for i, img_file in enumerate(image_files):
                result = process_single_resize(
                    img_file, target_specs, output_format,
                    crop_mode, quality, detect_faces, optimize_compression
                )

                if result['success']:
                    # Generate filename
                    original_name = img_file.name.rsplit('.', 1)[0] if '.' in img_file.name else img_file.name
                    safe_filename = sanitize_filename(f"{original_name}_{platform}_{format_type}.{output_format}")

                    # Add to ZIP
                    zip_file.writestr(safe_filename, result['data'])

        zip_buffer.seek(0)
        return {'success': True, 'data': zip_buffer.read()}

    except Exception as e:
        return {'success': False, 'error': f'Batch processing failed: {str(e)}'}


def smart_crop_with_face_detection(img, target_width, target_height):
    """Smart crop with face detection using OpenCV"""
    try:
        # Convert PIL to OpenCV
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)

        # Detect faces
        face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, 1.1, 4)

        if len(faces) > 0:
            # Get the largest face
            largest_face = max(faces, key=lambda f: f[2] * f[3])
            x, y, w, h = largest_face

            # Calculate center of face
            face_center_x = x + w // 2
            face_center_y = y + h // 2

            # Calculate crop box centered on face
            img_width, img_height = img.size
            target_ratio = target_width / target_height
            img_ratio = img_width / img_height

            if img_ratio > target_ratio:
                # Image is wider
                crop_height = img_height
                crop_width = int(crop_height * target_ratio)
            else:
                # Image is taller
                crop_width = img_width
                crop_height = int(crop_width / target_ratio)

            # Center crop on face
            left = max(0, min(face_center_x - crop_width // 2, img_width - crop_width))
            top = max(0, min(face_center_y - crop_height // 2, img_height - crop_height))
            right = left + crop_width
            bottom = top + crop_height

            # Crop and resize
            cropped = img.crop((left, top, right, bottom))
            resized = cropped.resize((target_width, target_height), Image.LANCZOS)

            return resized

        else:
            # No face detected, fall back to content-aware crop
            return smart_crop_content_aware(img, target_width, target_height)

    except Exception:
        # Fall back to center crop on error
        return center_crop(img, target_width, target_height)


def smart_crop_content_aware(img, target_width, target_height):
    """Content-aware smart crop using edge detection"""
    try:
        # Convert to numpy array
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)

        # Edge detection
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)

        # Find center of mass of edges
        moments = cv2.moments(edges)
        if moments['m00'] != 0:
            center_x = int(moments['m10'] / moments['m00'])
            center_y = int(moments['m01'] / moments['m00'])
        else:
            center_x = img.width // 2
            center_y = img.height // 2

        # Calculate crop box
        img_width, img_height = img.size
        target_ratio = target_width / target_height
        img_ratio = img_width / img_height

        if img_ratio > target_ratio:
            crop_height = img_height
            crop_width = int(crop_height * target_ratio)
        else:
            crop_width = img_width
            crop_height = int(crop_width / target_ratio)

        # Center crop on content
        left = max(0, min(center_x - crop_width // 2, img_width - crop_width))
        top = max(0, min(center_y - crop_height // 2, img_height - crop_height))
        right = left + crop_width
        bottom = top + crop_height

        # Crop and resize
        cropped = img.crop((left, top, right, bottom))
        resized = cropped.resize((target_width, target_height), Image.LANCZOS)

        return resized

    except Exception:
        return center_crop(img, target_width, target_height)


def center_crop(img, target_width, target_height):
    """Simple center crop"""
    img_width, img_height = img.size
    target_ratio = target_width / target_height
    img_ratio = img_width / img_height

    if img_ratio > target_ratio:
        # Image is wider
        crop_height = img_height
        crop_width = int(crop_height * target_ratio)
    else:
        # Image is taller
        crop_width = img_width
        crop_height = int(crop_width / target_ratio)

    left = (img_width - crop_width) // 2
    top = (img_height - crop_height) // 2
    right = left + crop_width
    bottom = top + crop_height

    cropped = img.crop((left, top, right, bottom))
    resized = cropped.resize((target_width, target_height), Image.LANCZOS)

    return resized


def fit_resize(img, target_width, target_height):
    """Fit image within dimensions (letterbox/pillarbox)"""
    img.thumbnail((target_width, target_height), Image.LANCZOS)

    # Create background
    background = Image.new('RGB', (target_width, target_height), (255, 255, 255))

    # Paste image centered
    offset_x = (target_width - img.width) // 2
    offset_y = (target_height - img.height) // 2
    background.paste(img, (offset_x, offset_y))

    return background


def fill_resize(img, target_width, target_height):
    """Fill dimensions (may crop edges)"""
    img_ratio = img.width / img.height
    target_ratio = target_width / target_height

    if img_ratio > target_ratio:
        # Image is wider - fit to height
        new_height = target_height
        new_width = int(new_height * img_ratio)
    else:
        # Image is taller - fit to width
        new_width = target_width
        new_height = int(new_width / img_ratio)

    resized = img.resize((new_width, new_height), Image.LANCZOS)

    # Crop to exact dimensions
    left = (new_width - target_width) // 2
    top = (new_height - target_height) // 2
    right = left + target_width
    bottom = top + target_height

    cropped = resized.crop((left, top, right, bottom))

    return cropped


def enhance_image_quality(img):
    """Enhance image quality"""
    try:
        # Sharpen
        img = img.filter(ImageFilter.UnsharpMask(radius=1, percent=150, threshold=3))

        # Enhance contrast slightly
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(1.1)

        # Enhance color slightly
        enhancer = ImageEnhance.Color(img)
        img = enhancer.enhance(1.05)

        return img
    except:
        return img


@require_http_methods(["GET"])
def get_platform_specs(request, platform):
    """Get specifications for a specific platform"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    if platform not in PLATFORM_SPECS:
        return JsonResponse({'error': 'Platform not found'}, status=404)

    return JsonResponse({
        'platform': platform,
        'specs': PLATFORM_SPECS[platform]
    })


@require_http_methods(["POST"])
@csrf_exempt
def preview_resize(request):
    """Preview resize without downloading"""
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        return HttpResponseForbidden("Access Denied")

    try:
        # Get single image
        img_file = request.FILES.get('image')
        if not img_file:
            return JsonResponse({'error': 'No file uploaded'}, status=400)

        # Validate
        validation_result = validate_image_file(img_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Get parameters
        platform = request.POST.get('platform', 'instagram')
        format_type = request.POST.get('format_type', 'post_square')

        if platform not in PLATFORM_SPECS or format_type not in PLATFORM_SPECS[platform]['formats']:
            return JsonResponse({'error': 'Invalid parameters'}, status=400)

        # Open image
        img_file.seek(0)
        img = Image.open(img_file)

        # Get image info
        original_width, original_height = img.size
        target_specs = PLATFORM_SPECS[platform]['formats'][format_type]

        return JsonResponse({
            'success': True,
            'original': {
                'width': original_width,
                'height': original_height,
                'aspect_ratio': f"{original_width}:{original_height}"
            },
            'target': target_specs
        })

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)