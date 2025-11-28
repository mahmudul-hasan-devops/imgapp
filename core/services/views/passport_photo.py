from django.shortcuts import render
from django.http import HttpResponse, JsonResponse
import cv2
import numpy as np
from PIL import Image
import io
import zipfile
import os
import tempfile
from django.views.decorators.csrf import csrf_exempt, csrf_protect
import mediapipe as mp
import math

from core.utils import check_usage_limit, validate_image_file, create_processing_task, log_security_event, \
    timeout_handler, sanitize_filename

# For background removal - using multiple libraries for best results
try:
    from rembg import remove as rembg_remove, new_session
    REMBG_AVAILABLE = True
except ImportError:
    REMBG_AVAILABLE = False

try:
    import torch
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False


# Document specifications dictionary with optimized ratios
DOCUMENT_SPECS = {
    'passport_us': {
        'name': 'US Passport',
        'width_px': 600,
        'height_px': 600,
        'head_ratio': 0.78,
        'eye_position': 0.58,
        'dpi': 300,
        'description': 'Official US passport photo requirements'
    },
    'passport_uk': {
        'name': 'UK Passport',
        'width_px': 450,
        'height_px': 550,
        'head_ratio': 0.72,
        'eye_position': 0.6,
        'dpi': 300,
        'description': 'UK passport photo specifications'
    },
    'passport_schengen': {
        'name': 'Schengen Passport',
        'width_px': 413,
        'height_px': 531,
        'head_ratio': 0.75,
        'eye_position': 0.62,
        'dpi': 300,
        'description': 'European Schengen area passport'
    },
    'passport_canada': {
        'name': 'Canadian Passport',
        'width_px': 413,
        'height_px': 531,
        'head_ratio': 0.73,
        'eye_position': 0.6,
        'dpi': 300,
        'description': 'Canadian passport photo requirements'
    },
    'visa_us': {
        'name': 'US Visa',
        'width_px': 600,
        'height_px': 600,
        'head_ratio': 0.7,
        'eye_position': 0.62,
        'dpi': 300,
        'description': 'US visa application photo'
    },
    'visa_schengen': {
        'name': 'Schengen Visa',
        'width_px': 413,
        'height_px': 531,
        'head_ratio': 0.75,
        'eye_position': 0.62,
        'dpi': 300,
        'description': 'European visa application photo'
    },
    'id_generic': {
        'name': 'Generic ID Card',
        'width_px': 413,
        'height_px': 531,
        'head_ratio': 0.8,
        'eye_position': 0.58,
        'dpi': 300,
        'description': 'Standard identification card'
    },
    'id_eu': {
        'name': 'EU ID Card',
        'width_px': 413,
        'height_px': 531,
        'head_ratio': 0.76,
        'eye_position': 0.6,
        'dpi': 300,
        'description': 'European Union ID card'
    },
    'driving_license_us': {
        'name': 'US Driving License',
        'width_px': 400,
        'height_px': 500,
        'head_ratio': 0.82,
        'eye_position': 0.56,
        'dpi': 300,
        'description': 'US driver license photo'
    },
    'driving_license_eu': {
        'name': 'EU Driving License',
        'width_px': 407,
        'height_px': 531,
        'head_ratio': 0.78,
        'eye_position': 0.58,
        'dpi': 300,
        'description': 'European driving license'
    },
    'custom': {
        'name': 'Custom Dimensions',
        'width_px': 600,
        'height_px': 600,
        'head_ratio': 0.75,
        'eye_position': 0.6,
        'dpi': 300,
        'description': 'Custom size specifications'
    },
}

# Background colors with proper RGB values
BACKGROUND_COLORS = {
    'white': (255, 255, 255),
    'light_blue': (232, 240, 254),
    'blue': (78, 120, 160),
    'light_gray': (230, 230, 230),
    'gray': (200, 200, 200),
    'red': (200, 50, 50),
    'green': (50, 160, 50),
    'navy': (25, 25, 112),
    'custom': None,
}

# Initialize MediaPipe components
mp_face_detection = mp.solutions.face_detection
mp_face_mesh = mp.solutions.face_mesh
mp_drawing = mp.solutions.drawing_utils

def passport_photo_view(request):
    """Main view for passport photo generation"""
    if request.method == 'GET':
        return render(request, 'image_tools/passport_photo.html', {
            'document_specs': DOCUMENT_SPECS,
            'background_colors': BACKGROUND_COLORS
        })

    return create_passport_photo(request)

@csrf_protect
def create_passport_photo(request):
    """Process passport photo creation with comprehensive error handling"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    try:
        # Check usage limits using utils function
        allowed, limit = check_usage_limit(request, 'passport_photo')
        if not allowed:
            return JsonResponse({'error': f'Daily limit of {limit} passport photos reached'}, status=429)

        # Get and validate image files
        image_files = request.FILES.getlist('images')
        if not image_files:
            return JsonResponse({'error': 'No files uploaded'}, status=400)

        # Validate files using utils function
        for img_file in image_files:
            validation_result = validate_image_file(img_file, request)
            if not validation_result['valid']:
                return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task for monitoring
        total_size = sum(img_file.size for img_file in image_files)
        task = create_processing_task(request, 'passport_photo', len(image_files), total_size)

        is_batch = len(image_files) > 1

        # Get and validate photo specifications
        document_type = request.POST.get('document_type', 'passport_us')
        if document_type not in DOCUMENT_SPECS:
            return JsonResponse({'error': 'Invalid document type'}, status=400)

        specs = DOCUMENT_SPECS[document_type].copy()

        # Handle custom dimensions
        if document_type == 'custom':
            try:
                custom_width = int(request.POST.get('custom_width', specs['width_px']))
                custom_height = int(request.POST.get('custom_height', specs['height_px']))
                custom_head_ratio = float(request.POST.get('custom_head_ratio', specs['head_ratio']))
                custom_eye_position = float(request.POST.get('custom_eye_position', specs['eye_position']))
                custom_dpi = int(request.POST.get('custom_dpi', specs['dpi']))

                # Validate custom values
                if not (100 <= custom_width <= 5000) or not (100 <= custom_height <= 5000):
                    return JsonResponse({'error': 'Custom dimensions must be between 100 and 5000 pixels'}, status=400)

                if not (0.4 <= custom_head_ratio <= 0.95):
                    return JsonResponse({'error': 'Head ratio must be between 0.4 and 0.95'}, status=400)

                if not (0.45 <= custom_eye_position <= 0.85):
                    return JsonResponse({'error': 'Eye position must be between 0.45 and 0.85'}, status=400)

                if not (72 <= custom_dpi <= 600):
                    return JsonResponse({'error': 'DPI must be between 72 and 600'}, status=400)

                specs.update({
                    'width_px': custom_width,
                    'height_px': custom_height,
                    'head_ratio': custom_head_ratio,
                    'eye_position': custom_eye_position,
                    'dpi': custom_dpi
                })
            except (ValueError, TypeError) as e:
                return JsonResponse({'error': f'Invalid custom dimensions: {str(e)}'}, status=400)

        # Get and validate background color
        background_color = request.POST.get('background_color', 'white')
        bg_color = get_background_color(background_color, request)
        if bg_color is None:
            return JsonResponse({'error': 'Invalid background color'}, status=400)

        # Get processing options
        replace_bg = request.POST.get('replace_background', 'true').lower() == 'true'
        enhance_image = request.POST.get('enhance_image', 'true').lower() == 'true'
        apply_airbrushing = request.POST.get('apply_airbrushing', 'false').lower() == 'true'
        preserve_quality = request.POST.get('preserve_quality', 'true').lower() == 'true'

        # Process images with timeout handling
        if is_batch:
            return process_batch_images(image_files, specs, bg_color, document_type,
                                        replace_bg, enhance_image, apply_airbrushing, preserve_quality)
        else:
            return process_single_image(image_files[0], specs, bg_color, document_type,
                                        replace_bg, enhance_image, apply_airbrushing, preserve_quality)

    except Exception as e:
        # Log security event for unexpected errors
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)})
        return JsonResponse({'error': f'Server error: {str(e)}'}, status=500)

def get_background_color(background_color, request):
    """Get and validate background color from request"""
    try:
        if background_color == 'custom':
            custom_red = int(request.POST.get('custom_red', 255))
            custom_green = int(request.POST.get('custom_green', 255))
            custom_blue = int(request.POST.get('custom_blue', 255))

            # Validate RGB values
            if not all(0 <= val <= 255 for val in [custom_red, custom_green, custom_blue]):
                return None

            return (custom_red, custom_green, custom_blue)
        else:
            return BACKGROUND_COLORS.get(background_color, (255, 255, 255))
    except (ValueError, TypeError):
        return None

@timeout_handler(timeout_duration=120)  # 2 minute timeout
def process_single_image(img_file, specs, bg_color, document_type, replace_bg, enhance_image, apply_airbrushing, preserve_quality=True):
    """Process a single image and return HTTP response"""
    try:
        result = process_image_advanced(img_file, specs, bg_color, replace_bg, enhance_image, apply_airbrushing, preserve_quality)

        if not result['success']:
            return JsonResponse({'error': result['error']}, status=400)

        # Convert to high-quality PIL image
        rgb_image = cv2.cvtColor(result['image'], cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(rgb_image)

        # Save with maximum quality
        output = io.BytesIO()

        # For maximum quality, use PNG if preserve_quality is True
        if preserve_quality:
            pil_image.save(
                output,
                format='PNG',
                compress_level=0,  # No compression for maximum quality
                dpi=(specs['dpi'], specs['dpi'])
            )
        else:
            # Otherwise use high quality JPEG
            pil_image.save(
                output,
                format='JPEG',
                quality=100,
                optimize=True,
                dpi=(specs['dpi'], specs['dpi']),
                subsampling=0,  # No chroma subsampling for maximum quality
                progressive=True
            )

        output.seek(0)

        # Create response with proper mimetype
        content_type = 'image/png' if preserve_quality else 'image/jpeg'
        extension = 'png' if preserve_quality else 'jpg'

        # Create safe filename using utils function
        safe_filename = sanitize_filename(f"{document_type}_photo.{extension}")

        # Create response
        response = HttpResponse(output.read(), content_type=content_type)
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        return response

    except TimeoutError:
        return JsonResponse({'error': 'Processing timeout. Please try with a smaller image or contact support.'}, status=408)
    except Exception as e:
        return JsonResponse({'error': f'Processing error: {str(e)}'}, status=500)

@timeout_handler(timeout_duration=300)  # 5 minute timeout for batch
def process_batch_images(image_files, specs, bg_color, document_type, replace_bg, enhance_image, apply_airbrushing, preserve_quality=True):
    """Process multiple images and return as ZIP"""
    try:
        temp_dir = tempfile.mkdtemp()
        zip_filename = sanitize_filename(f"passport_photos_{document_type}.zip")
        zip_path = os.path.join(temp_dir, zip_filename)

        successful_count = 0
        errors = []

        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for i, img_file in enumerate(image_files):
                try:
                    result = process_image_advanced(img_file, specs, bg_color, replace_bg, enhance_image, apply_airbrushing, preserve_quality)

                    if result['success']:
                        # Choose format based on preserve_quality flag
                        extension = 'png' if preserve_quality else 'jpg'
                        safe_img_filename = sanitize_filename(f"{document_type}_{i+1:03d}.{extension}")
                        img_path = os.path.join(temp_dir, safe_img_filename)

                        # Convert and save with high quality
                        rgb_image = cv2.cvtColor(result['image'], cv2.COLOR_BGR2RGB)
                        pil_image = Image.fromarray(rgb_image)

                        if preserve_quality:
                            pil_image.save(
                                img_path,
                                format='PNG',
                                compress_level=0,  # No compression for maximum quality
                                dpi=(specs['dpi'], specs['dpi'])
                            )
                        else:
                            pil_image.save(
                                img_path,
                                format='JPEG',
                                quality=100,
                                optimize=True,
                                dpi=(specs['dpi'], specs['dpi']),
                                subsampling=0,
                                progressive=True
                            )

                        zip_file.write(img_path, arcname=safe_img_filename)
                        os.remove(img_path)
                        successful_count += 1
                    else:
                        errors.append(f"{img_file.name}: {result['error']}")

                except Exception as e:
                    errors.append(f"{img_file.name}: {str(e)}")

        if successful_count == 0:
            # Cleanup
            try:
                os.remove(zip_path)
                os.rmdir(temp_dir)
            except:
                pass
            return JsonResponse({'error': 'No images could be processed successfully. Errors: ' + '; '.join(errors)}, status=400)

        # Read ZIP file
        with open(zip_path, 'rb') as f:
            zip_data = f.read()

        # Cleanup
        try:
            os.remove(zip_path)
            os.rmdir(temp_dir)
        except:
            pass

        # Create response
        response = HttpResponse(zip_data, content_type='application/zip')
        response['Content-Disposition'] = f'attachment; filename="{zip_filename}"'
        return response

    except TimeoutError:
        return JsonResponse({'error': 'Batch processing timeout. Please try with fewer images or contact support.'}, status=408)
    except Exception as e:
        return JsonResponse({'error': f'Batch processing error: {str(e)}'}, status=500)

def process_image_advanced(img_file, specs, bg_color, replace_bg=True, enhance_image=True, apply_airbrushing=False, preserve_quality=True):
    """Advanced image processing with best quality and accuracy"""
    try:
        # Read image with error handling
        img_stream = io.BytesIO(img_file.read())
        img_stream.seek(0)

        try:
            # Use PIL's options to preserve quality
            pil_img = Image.open(img_stream)
            pil_img.load()  # Load the image data before closing the stream
        except Exception as e:
            return {'success': False, 'error': f'Cannot open image: {str(e)}'}

        # Validate image
        if pil_img.width < 200 or pil_img.height < 200:
            return {'success': False, 'error': 'Image too small. Minimum size is 200x200 pixels.'}

        # Better alpha handling while preserving quality
        if pil_img.mode == 'RGBA':
            # Create white background for transparency
            background = Image.new('RGB', pil_img.size, (255, 255, 255))
            # Use alpha_composite for better quality
            if 'A' in pil_img.getbands():
                background.paste(pil_img, mask=pil_img.getchannel('A'))
            else:
                background.paste(pil_img, mask=pil_img.split()[3] if len(pil_img.split()) == 4 else None)
            pil_img = background
        elif pil_img.mode != 'RGB':
            pil_img = pil_img.convert('RGB')

        # High-quality conversion to OpenCV format
        # Avoid multiple color space conversions
        cv_img = np.array(pil_img)
        if cv_img.shape[2] == 3:
            cv_img = cv2.cvtColor(cv_img, cv2.COLOR_RGB2BGR)
        else:
            cv_img = cv2.cvtColor(cv_img, cv2.COLOR_RGBA2BGR)

        # Pre-process image for better quality
        cv_img = preprocess_image(cv_img, preserve_quality)

        # Advanced face detection
        face_data = detect_face_comprehensive(cv_img)
        if not face_data['detected']:
            return {'success': False, 'error': 'No face detected. Please ensure the face is clearly visible, well-lit, and looking directly at the camera.'}

        # Validate face detection quality
        if face_data['confidence'] < 0.3:
            return {'success': False, 'error': 'Face detection confidence too low. Please use a clearer image with better lighting.'}

        # Advanced cropping with head preservation
        cropped = crop_image_precise(cv_img, face_data, specs, preserve_quality)
        if cropped is None:
            return {'success': False, 'error': 'Failed to crop image properly. Face might be too close to edges.'}

        # Apply enhancements
        if enhance_image:
            cropped = enhance_image_quality(cropped, preserve_quality)

        # Background replacement
        if replace_bg:
            final_img = replace_background_advanced(cropped, bg_color, preserve_quality)
        else:
            final_img = cropped

        # Apply skin retouching if requested
        if apply_airbrushing:
            final_img = apply_skin_retouching(final_img, preserve_quality)

        # Final quality optimization
        final_img = finalize_image_quality(final_img, preserve_quality)

        return {'success': True, 'image': final_img}

    except Exception as e:
        return {'success': False, 'error': f'Processing failed: {str(e)}'}

def preprocess_image(image, preserve_quality=True):
    """Preprocess image for optimal quality"""
    try:
        # Upscale if too small
        height, width = image.shape[:2]
        min_dimension = min(width, height)

        if min_dimension < 600:
            scale_factor = 600 / min_dimension
            new_width = int(width * scale_factor)
            new_height = int(height * scale_factor)

            # Use higher quality interpolation method
            if preserve_quality:
                # Lanczos4 for highest quality
                image = cv2.resize(image, (new_width, new_height), interpolation=cv2.INTER_LANCZOS4)
            else:
                image = cv2.resize(image, (new_width, new_height), interpolation=cv2.INTER_CUBIC)

        # Conditional noise reduction to preserve details
        if not preserve_quality or min_dimension < 800:
            # Noise reduction only if not preserving quality or if image is smaller
            # Use bilateral filter for edge-preserving noise reduction
            image = cv2.bilateralFilter(image, 5, 25, 25)

        return image
    except:
        return image

def detect_face_comprehensive(image):
    """Comprehensive face detection using multiple methods"""
    try:
        # Method 1: MediaPipe Face Detection (Primary)
        rgb_image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

        # Try with high-quality model first, then fall back to speed model if needed
        detected = False
        confidence_threshold = 0.2  # Start with a lower threshold

        for model_selection in [1, 0]:  # Try accuracy model (1) first, then speed model (0)
            with mp_face_detection.FaceDetection(
                    model_selection=model_selection,
                    min_detection_confidence=confidence_threshold
            ) as face_detection:
                results = face_detection.process(rgb_image)

                if results.detections and len(results.detections) > 0:
                    # Get best detection
                    detection = max(results.detections, key=lambda d: d.score[0] if d.score else 0)
                    bbox = detection.location_data.relative_bounding_box

                    h, w, _ = image.shape
                    x = max(0, int(bbox.xmin * w))
                    y = max(0, int(bbox.ymin * h))
                    width = min(w - x, int(bbox.width * w))
                    height = min(h - y, int(bbox.height * h))

                    if width <= 0 or height <= 0:
                        continue  # Skip invalid detection

                    # Extract keypoints
                    keypoints = {}
                    if hasattr(detection.location_data, 'relative_keypoints') and detection.location_data.relative_keypoints:
                        for i, kp in enumerate(detection.location_data.relative_keypoints):
                            keypoints[f'point_{i}'] = (int(kp.x * w), int(kp.y * h))

                    # Enhanced eye detection
                    eye_coords = detect_eyes_advanced(image, (x, y, x + width, y + height))
                    if eye_coords:
                        keypoints.update(eye_coords)

                    confidence = detection.score[0] if detection.score else 0.5
                    detected = True

                    return {
                        'detected': True,
                        'bbox': (x, y, x + width, y + height),
                        'keypoints': keypoints,
                        'confidence': confidence,
                        'method': 'mediapipe'
                    }

        # Method 2: OpenCV Cascade Fallback
        if not detected:
            return detect_face_opencv_advanced(image)

        return {'detected': False}

    except Exception as e:
        print(f"Face detection error: {e}")
        return detect_face_opencv_advanced(image)

def detect_eyes_advanced(image, face_bbox):
    """Advanced eye detection within face region"""
    try:
        x1, y1, x2, y2 = face_bbox
        face_roi = image[y1:y2, x1:x2]

        if face_roi.size == 0:
            return None

        gray_roi = cv2.cvtColor(face_roi, cv2.COLOR_BGR2GRAY)

        # Use multiple eye cascade classifiers
        eye_cascades = []
        cascade_files = [
            'haarcascade_eye.xml',
            'haarcascade_eye_tree_eyeglasses.xml',
            'haarcascade_lefteye_2splits.xml',
            'haarcascade_righteye_2splits.xml'
        ]

        for cascade_file in cascade_files:
            try:
                cascade_path = cv2.data.haarcascades + cascade_file
                cascade = cv2.CascadeClassifier(cascade_path)
                if not cascade.empty():
                    eye_cascades.append(cascade)
            except:
                continue

        all_eyes = []

        # Adaptive parameters for different face sizes
        face_width = x2 - x1
        min_eye_size = max(15, int(face_width * 0.05))
        max_eye_size = int(face_width * 0.3)

        for cascade in eye_cascades:
            try:
                eyes = cascade.detectMultiScale(
                    gray_roi,
                    scaleFactor=1.1,
                    minNeighbors=5,
                    minSize=(min_eye_size, min_eye_size),
                    maxSize=(max_eye_size, max_eye_size)
                )
                all_eyes.extend(eyes)
            except:
                continue

        if len(all_eyes) >= 2:
            # Filter eyes by position (should be in upper half of face)
            valid_eyes = []
            for ex, ey, ew, eh in all_eyes:
                if ey < face_roi.shape[0] * 0.65:  # Upper 65% of face
                    valid_eyes.append((ex, ey, ew, eh))

            if len(valid_eyes) >= 2:
                # Better eye selection logic - group by left/right position
                left_side_eyes = [eye for eye in valid_eyes if eye[0] < face_roi.shape[1] / 2]
                right_side_eyes = [eye for eye in valid_eyes if eye[0] >= face_roi.shape[1] / 2]

                # Select best eyes from each side based on size and position
                if left_side_eyes and right_side_eyes:
                    # Choose best eye from each side
                    left_eye = max(left_side_eyes, key=lambda e: e[2] * e[3])  # Largest eye on left
                    right_eye = max(right_side_eyes, key=lambda e: e[2] * e[3])  # Largest eye on right
                else:
                    # Sort by x position if we don't have clear sides
                    valid_eyes.sort(key=lambda e: e[0])
                    left_eye = valid_eyes[0]
                    right_eye = valid_eyes[-1]

                return {
                    'left_eye': (x1 + left_eye[0] + left_eye[2]//2, y1 + left_eye[1] + left_eye[3]//2),
                    'right_eye': (x1 + right_eye[0] + right_eye[2]//2, y1 + right_eye[1] + right_eye[3]//2)
                }

        # Fallback method with facial landmarks if MediaPipe is available
        try:
            with mp_face_mesh.FaceMesh(
                    static_image_mode=True,
                    max_num_faces=1,
                    min_detection_confidence=0.5
            ) as face_mesh:
                results = face_mesh.process(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))

                if results.multi_face_landmarks:
                    landmarks = results.multi_face_landmarks[0].landmark

                    # MediaPipe face mesh eye landmarks
                    # Left eye: landmarks 362, 263
                    # Right eye: landmarks 33, 133
                    left_eye_x = int((landmarks[362].x + landmarks[263].x) / 2 * image.shape[1])
                    left_eye_y = int((landmarks[362].y + landmarks[263].y) / 2 * image.shape[0])

                    right_eye_x = int((landmarks[33].x + landmarks[133].x) / 2 * image.shape[1])
                    right_eye_y = int((landmarks[33].y + landmarks[133].y) / 2 * image.shape[0])

                    return {
                        'left_eye': (left_eye_x, left_eye_y),
                        'right_eye': (right_eye_x, right_eye_y)
                    }
        except:
            pass

        return None

    except Exception as e:
        print(f"Eye detection error: {e}")
        return None

def detect_face_opencv_advanced(image):
    """Advanced OpenCV face detection with multiple cascades"""
    try:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

        # Using more cascade classifiers
        cascade_files = [
            'haarcascade_frontalface_default.xml',
            'haarcascade_frontalface_alt.xml',
            'haarcascade_frontalface_alt2.xml',
            'haarcascade_frontalface_alt_tree.xml',
            'haarcascade_profileface.xml'
        ]

        all_faces = []

        # Adaptive parameters based on image size
        img_height, img_width = image.shape[:2]
        min_face_size = max(80, int(min(img_width, img_height) * 0.15))
        max_face_size = int(min(img_width, img_height) * 0.9)

        for cascade_file in cascade_files:
            try:
                cascade_path = cv2.data.haarcascades + cascade_file
                cascade = cv2.CascadeClassifier(cascade_path)
                if not cascade.empty():
                    faces = cascade.detectMultiScale(
                        gray,
                        scaleFactor=1.1,
                        minNeighbors=4,
                        minSize=(min_face_size, min_face_size),
                        maxSize=(max_face_size, max_face_size)
                    )
                    all_faces.extend(faces)
            except:
                continue

        if len(all_faces) > 0:
            # Select the most likely face based on position and size
            # Prefer central faces and larger faces
            central_x = img_width / 2
            central_y = img_height / 2

            best_face = None
            best_score = -float('inf')

            for face in all_faces:
                x, y, w, h = face
                face_center_x = x + w/2
                face_center_y = y + h/2

                # Calculate distance from center (normalized)
                distance_from_center = math.sqrt((face_center_x - central_x)**2 +
                                                 (face_center_y - central_y)**2) / math.sqrt(img_width**2 + img_height**2)

                # Calculate size score (normalized between 0-1)
                size_score = (w * h) / (img_width * img_height)

                # Combined score - prioritize centered and larger faces
                score = size_score - 0.5 * distance_from_center

                if score > best_score:
                    best_score = score
                    best_face = face

            if best_face is not None:
                x, y, w, h = best_face

                # Get eye coordinates
                keypoints = {}
                eye_coords = detect_eyes_advanced(image, (x, y, x + w, y + h))
                if eye_coords:
                    keypoints.update(eye_coords)

                return {
                    'detected': True,
                    'bbox': (x, y, x + w, y + h),
                    'keypoints': keypoints,
                    'confidence': 0.6,
                    'method': 'opencv'
                }

        return {'detected': False}

    except Exception as e:
        print(f"OpenCV face detection error: {e}")
        return {'detected': False}

def crop_image_precise(image, face_data, specs, preserve_quality=True):
    """Precise image cropping that preserves the complete head"""
    try:
        face_x, face_y, face_right, face_bottom = face_data['bbox']
        face_width = face_right - face_x
        face_height = face_bottom - face_y
        face_center_x = (face_x + face_right) // 2
        face_center_y = (face_y + face_bottom) // 2

        # Calculate eye position
        if 'left_eye' in face_data['keypoints'] and 'right_eye' in face_data['keypoints']:
            left_eye = face_data['keypoints']['left_eye']
            right_eye = face_data['keypoints']['right_eye']
            avg_eye_y = (left_eye[1] + right_eye[1]) // 2
            avg_eye_x = (left_eye[0] + right_eye[0]) // 2

            # Calculate head rotation angle with more precision
            eye_angle = math.atan2(right_eye[1] - left_eye[1], right_eye[0] - left_eye[0])
            if abs(eye_angle) > 0.1:  # If head is tilted more than ~6 degrees
                # Rotate image to straighten face
                center = (face_center_x, face_center_y)

                # High-quality rotation
                rotation_matrix = cv2.getRotationMatrix2D(center, math.degrees(eye_angle), 1.0)

                # Get image dimensions
                h, w = image.shape[:2]

                # Calculate new image dimensions to avoid cropping
                cos = abs(rotation_matrix[0, 0])
                sin = abs(rotation_matrix[0, 1])
                new_w = int((h * sin) + (w * cos))
                new_h = int((h * cos) + (w * sin))

                # Adjust transformation matrix
                rotation_matrix[0, 2] += (new_w / 2) - center[0]
                rotation_matrix[1, 2] += (new_h / 2) - center[1]

                # Use better interpolation for quality preservation
                interp_method = cv2.INTER_LANCZOS4 if preserve_quality else cv2.INTER_CUBIC
                image = cv2.warpAffine(image, rotation_matrix, (new_w, new_h),
                                       flags=interp_method, borderMode=cv2.BORDER_REFLECT_101)

                # Recalculate coordinates after rotation
                face_data = detect_face_comprehensive(image)
                if not face_data['detected']:
                    return None
                face_x, face_y, face_right, face_bottom = face_data['bbox']
                face_width = face_right - face_x
                face_height = face_bottom - face_y
                face_center_x = (face_x + face_right) // 2

                if 'left_eye' in face_data['keypoints'] and 'right_eye' in face_data['keypoints']:
                    left_eye = face_data['keypoints']['left_eye']
                    right_eye = face_data['keypoints']['right_eye']
                    avg_eye_y = (left_eye[1] + right_eye[1]) // 2
                    avg_eye_x = (left_eye[0] + right_eye[0]) // 2
                else:
                    avg_eye_y = face_y + int(face_height * 0.38)
                    avg_eye_x = face_center_x
        else:
            # Estimate eye position
            avg_eye_y = face_y + int(face_height * 0.38)
            avg_eye_x = face_center_x

        # Calculate head dimensions more accurately
        # Facial proportions research shows the head is typically larger than face detection box
        estimated_head_height = int(face_height * 1.5)  # Increased from 1.45 for better head coverage
        estimated_head_width = int(face_width * 1.3)    # Increased from 1.25 for better side coverage

        # Calculate target dimensions
        target_width = specs['width_px']
        target_height = specs['height_px']
        head_ratio = specs['head_ratio']
        eye_position = specs['eye_position']

        # Calculate scale factor
        target_head_height = int(target_height * head_ratio)
        scale_factor = target_head_height / estimated_head_height

        # Calculate crop dimensions with extra safety margin
        crop_width = int(target_width / scale_factor)
        crop_height = int(target_height / scale_factor)

        # Calculate crop position based on eye position with better precision
        target_eye_y_in_crop = int(crop_height * (1 - eye_position))

        # Position crop
        crop_center_x = avg_eye_x
        crop_top = avg_eye_y - target_eye_y_in_crop

        # Add extra padding for head top to ensure no cutting
        head_top_estimate = face_y - int(face_height * 0.4)  # Increased from 0.35 for better forehead coverage
        crop_top = min(crop_top, head_top_estimate - int(crop_height * 0.08))  # Increased from 0.05

        crop_left = crop_center_x - crop_width // 2
        crop_right = crop_left + crop_width
        crop_bottom = crop_top + crop_height

        # Handle image boundaries with intelligent padding
        img_height, img_width = image.shape[:2]

        # Calculate required padding
        pad_left = max(0, -crop_left)
        pad_top = max(0, -crop_top)
        pad_right = max(0, crop_right - img_width)
        pad_bottom = max(0, crop_bottom - img_height)

        if any([pad_left, pad_top, pad_right, pad_bottom]):
            # Add symmetric padding with edge reflection for better quality
            # Use reflect101 for more natural edges
            max_pad = max(pad_left, pad_top, pad_right, pad_bottom)
            image_padded = cv2.copyMakeBorder(
                image,
                max_pad, max_pad, max_pad, max_pad,
                cv2.BORDER_REFLECT_101
            )

            # Adjust crop coordinates
            crop_left += max_pad
            crop_top += max_pad
            crop_right += max_pad
            crop_bottom += max_pad

            # Crop from padded image
            cropped = image_padded[crop_top:crop_bottom, crop_left:crop_right]
        else:
            # Ensure crop coordinates are within bounds
            crop_left = max(0, crop_left)
            crop_top = max(0, crop_top)
            crop_right = min(img_width, crop_right)
            crop_bottom = min(img_height, crop_bottom)

            # Crop normally
            cropped = image[crop_top:crop_bottom, crop_left:crop_right]

        # Validate crop result
        if cropped.size == 0 or cropped.shape[0] == 0 or cropped.shape[1] == 0:
            return None

        # Resize to target dimensions with high quality
        interp_method = cv2.INTER_LANCZOS4 if preserve_quality else cv2.INTER_CUBIC
        resized = cv2.resize(
            cropped,
            (target_width, target_height),
            interpolation=interp_method
        )

        return resized

    except Exception as e:
        print(f"Cropping error: {e}")
        return None

def replace_background_advanced(image, bg_color, preserve_quality=True):
    """Advanced background replacement using best available libraries"""
    try:
        # Convert to PIL for background removal
        rgb_image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(rgb_image)

        # Use best available background removal method
        if REMBG_AVAILABLE:
            try:
                # Try different models for best results
                models_to_try = ['u2net_human_seg', 'u2net', 'silueta', 'isnet-general-use']
                result = None
                session = None

                for model_name in models_to_try:
                    try:
                        session = new_session(model_name)
                        result = rembg_remove(pil_image, session=session, alpha_matting=preserve_quality,
                                              alpha_matting_foreground_threshold=240,
                                              alpha_matting_background_threshold=10,
                                              alpha_matting_erode_size=10)
                        break
                    except:
                        continue

                if result is None:
                    # Fallback to default model
                    result = rembg_remove(pil_image)

            except Exception as e:
                print(f"REMBG failed: {e}")
                return apply_color_based_background_removal(image, bg_color, preserve_quality)
        else:
            return apply_color_based_background_removal(image, bg_color, preserve_quality)

        # Convert result to numpy array
        result_np = np.array(result)

        if result_np.shape[2] == 4:  # RGBA image
            # Extract alpha channel
            alpha = result_np[:, :, 3] / 255.0
            foreground = result_np[:, :, :3]

            # Smoother edges for better quality
            if preserve_quality:
                # More refined alpha edge processing
                # First apply a small blur to the alpha for anti-aliasing
                alpha_smooth = cv2.GaussianBlur(alpha, (3, 3), 0.8)

                # Use a larger kernel for border refinement only at edges
                edge_mask = cv2.Canny(
                    (alpha_smooth * 255).astype(np.uint8),
                    threshold1=50,
                    threshold2=150
                )
                edge_mask = cv2.dilate(edge_mask, np.ones((3, 3), np.uint8), iterations=2)
                edge_mask = edge_mask.astype(float) / 255.0

                # Only apply stronger smoothing at the edges, keep the rest sharp
                alpha_refined = alpha_smooth * edge_mask + alpha * (1 - edge_mask)
                alpha_smooth = alpha_refined
            else:
                # Simple smoothing for standard quality
                alpha_smooth = cv2.GaussianBlur(alpha, (3, 3), 0.8)

            # Create new background
            background = np.full((image.shape[0], image.shape[1], 3), bg_color, dtype=np.uint8)

            # Alpha blending with smooth edges
            for c in range(3):
                background[:, :, c] = (
                        alpha_smooth * foreground[:, :, c] +
                        (1 - alpha_smooth) * background[:, :, c]
                )

            # Convert back to BGR
            final_image = cv2.cvtColor(background.astype(np.uint8), cv2.COLOR_RGB2BGR)

            # Post-process edges for cleaner result
            if preserve_quality:
                final_image = clean_background_edges(final_image, alpha_smooth)

            return final_image
        else:
            # Fallback if no alpha channel
            return cv2.cvtColor(result_np, cv2.COLOR_RGB2BGR)

    except Exception as e:
        print(f"Advanced background removal failed: {e}")
        return apply_color_based_background_removal(image, bg_color, preserve_quality)

def apply_color_based_background_removal(image, bg_color, preserve_quality=True):
    """Fallback background removal using color segmentation"""
    try:
        # Convert to HSV for better color segmentation
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

        # More comprehensive skin tone detection covering diverse skin tones
        skin_ranges = [
            # Light skin
            (np.array([0, 20, 70]), np.array([20, 255, 255])),
            # Medium skin
            (np.array([0, 25, 50]), np.array([25, 255, 255])),
            # Dark skin
            (np.array([0, 15, 30]), np.array([30, 255, 200])),
            # Yellow undertone
            (np.array([10, 30, 60]), np.array([35, 255, 255])),
            # Red undertone
            (np.array([0, 50, 50]), np.array([10, 255, 255])),
        ]

        skin_mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
        for lower, upper in skin_ranges:
            mask_range = cv2.inRange(hsv, lower, upper)
            skin_mask = cv2.bitwise_or(skin_mask, mask_range)

        # YCrCb color space for better skin detection
        ycrcb = cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb)
        ycrcb_ranges = [
            (np.array([0, 135, 85]), np.array([255, 180, 135])),
            (np.array([0, 130, 75]), np.array([255, 185, 140]))  # Wider range
        ]

        ycrcb_mask = np.zeros(ycrcb.shape[:2], dtype=np.uint8)
        for lower, upper in ycrcb_ranges:
            mask_range = cv2.inRange(ycrcb, lower, upper)
            ycrcb_mask = cv2.bitwise_or(ycrcb_mask, mask_range)

        # Combine masks from different color spaces
        combined_mask = cv2.bitwise_and(skin_mask, ycrcb_mask)

        # Better mask cleanup for higher quality
        if preserve_quality:
            # Use morphological operations to clean up the mask
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_CLOSE, kernel, iterations=2)
            combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_OPEN, kernel)

            # Fill holes
            contours, _ = cv2.findContours(combined_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.fillPoly(combined_mask, contours, 255)

            # Find the largest contour - assume it's the face
            if contours:
                largest_contour = max(contours, key=cv2.contourArea)
                mask = np.zeros_like(combined_mask)
                cv2.fillPoly(mask, [largest_contour], 255)
                combined_mask = mask
        else:
            # Standard cleanup
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
            combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_CLOSE, kernel)
            combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_OPEN, kernel)

        # High quality edge smoothing
        if preserve_quality:
            combined_mask = cv2.GaussianBlur(combined_mask, (5, 5), 0)
            combined_mask = cv2.GaussianBlur(combined_mask, (5, 5), 0)
        else:
            combined_mask = cv2.GaussianBlur(combined_mask, (7, 7), 0)

        # Create background
        background = np.full_like(image, bg_color)

        # Blend using the mask
        mask_3ch = cv2.cvtColor(combined_mask, cv2.COLOR_GRAY2BGR) / 255.0
        result = (image * mask_3ch + background * (1 - mask_3ch)).astype(np.uint8)

        return result

    except Exception as e:
        print(f"Color-based background removal failed: {e}")
        # Last resort: just return original image
        return image

def clean_background_edges(image, alpha_mask):
    """Clean edges after background replacement"""
    try:
        # Find edges in alpha mask
        alpha_8bit = (alpha_mask * 255).astype(np.uint8)
        edges = cv2.Canny(alpha_8bit, 50, 150)

        # Dilate edges slightly
        kernel = np.ones((3, 3), np.uint8)
        edges_dilated = cv2.dilate(edges, kernel, iterations=1)

        # Apply slight blur to edge areas only
        blurred = cv2.GaussianBlur(image, (3, 3), 0)
        edge_mask = cv2.cvtColor(edges_dilated, cv2.COLOR_GRAY2BGR) / 255.0

        # Blend original with blurred version at edges
        result = (image * (1 - edge_mask * 0.3) + blurred * (edge_mask * 0.3)).astype(np.uint8)

        return result

    except:
        return image

def enhance_image_quality(image, preserve_quality=True):
    """Enhance image quality while preserving natural appearance"""
    try:
        enhanced = image.copy()

        # Conditional enhancement based on preserve_quality flag
        if preserve_quality:
            # Convert to LAB color space for better luminance processing
            lab = cv2.cvtColor(enhanced, cv2.COLOR_BGR2LAB)
            l, a, b = cv2.split(lab)

            # Apply gentle CLAHE to luminance channel with optimized parameters
            clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8))
            l_enhanced = clahe.apply(l)

            # Merge channels
            enhanced_lab = cv2.merge((l_enhanced, a, b))
            enhanced = cv2.cvtColor(enhanced_lab, cv2.COLOR_LAB2BGR)

            # Light enhancement with unsharp masking
            gaussian = cv2.GaussianBlur(enhanced, (0, 0), 1.5)
            enhanced = cv2.addWeighted(enhanced, 1.4, gaussian, -0.4, 0)

            # Very light noise reduction
            enhanced = cv2.bilateralFilter(enhanced, 5, 25, 25)
        else:
            # Standard enhancement
            lab = cv2.cvtColor(enhanced, cv2.COLOR_BGR2LAB)
            l, a, b = cv2.split(lab)

            # Apply CLAHE to luminance channel with optimized parameters
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            l_enhanced = clahe.apply(l)

            # Merge channels
            enhanced_lab = cv2.merge((l_enhanced, a, b))
            enhanced = cv2.cvtColor(enhanced_lab, cv2.COLOR_LAB2BGR)

            # Enhance sharpness with unsharp masking
            gaussian = cv2.GaussianBlur(enhanced, (0, 0), 1.5)
            enhanced = cv2.addWeighted(enhanced, 1.6, gaussian, -0.6, 0)

            # Reduce noise while preserving edges
            enhanced = cv2.bilateralFilter(enhanced, 7, 40, 40)

        # Slight color enhancement without oversaturation
        hsv = cv2.cvtColor(enhanced, cv2.COLOR_BGR2HSV)
        # Gentle saturation boost
        saturation_factor = 1.03 if preserve_quality else 1.05
        hsv[:, :, 1] = cv2.multiply(hsv[:, :, 1], saturation_factor)
        enhanced = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

        # Ensure values are in valid range
        enhanced = np.clip(enhanced, 0, 255)

        return enhanced.astype(np.uint8)

    except Exception as e:
        print(f"Image enhancement failed: {e}")
        return image

def apply_skin_retouching(image, preserve_quality=True):
    """Apply professional skin retouching while preserving natural details"""
    try:
        retouched = image.copy()

        # Create skin mask using multiple color spaces
        skin_mask = create_advanced_skin_mask(image)

        if skin_mask is None:
            return image

        # Create multiple smoothed versions with different levels of smoothing
        # Gentler smoothing for preserve_quality mode
        if preserve_quality:
            smooth_light = cv2.bilateralFilter(retouched, 9, 30, 30)
            smooth_medium = cv2.bilateralFilter(retouched, 15, 45, 45)
            blend_factor = 0.15  # Reduced blend factor for more natural look
        else:
            smooth_light = cv2.bilateralFilter(retouched, 12, 60, 60)
            smooth_medium = cv2.GaussianBlur(retouched, (15, 15), 0)
            blend_factor = 0.2

        # Create detail preservation mask
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

        # Better facial feature detection to preserve
        edges = cv2.Canny(gray, 30, 90)  # More sensitive edge detection
        edges_dilated = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=3)
        preserve_mask = 255 - edges_dilated

        # Combine masks
        final_mask = cv2.bitwise_and(skin_mask, preserve_mask)
        final_mask = cv2.GaussianBlur(final_mask, (7, 7), 0)
        final_mask_3ch = cv2.cvtColor(final_mask, cv2.COLOR_GRAY2BGR) / 255.0

        # Apply subtle retouching
        retouched = (
                retouched * (1 - final_mask_3ch * blend_factor) +
                smooth_light * (final_mask_3ch * blend_factor)
        ).astype(np.uint8)

        return retouched

    except Exception as e:
        print(f"Skin retouching failed: {e}")
        return image

def create_advanced_skin_mask(image):
    """Create accurate skin mask using multiple methods"""
    try:
        # Convert to multiple color spaces
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        ycrcb = cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb)

        # More comprehensive skin detection for diverse skin tones
        # HSV skin detection
        hsv_masks = []
        hsv_ranges = [
            # Light skin
            (np.array([0, 15, 60]), np.array([20, 170, 255])),
            # Medium skin
            (np.array([0, 20, 60]), np.array([20, 170, 255])),
            # Dark skin
            (np.array([0, 10, 40]), np.array([25, 150, 255])),
        ]

        for lower, upper in hsv_ranges:
            hsv_masks.append(cv2.inRange(hsv, lower, upper))

        mask_hsv = hsv_masks[0]
        for m in hsv_masks[1:]:
            mask_hsv = cv2.bitwise_or(mask_hsv, m)

        # YCrCb skin detection - works well for diverse skin tones
        ycrcb_masks = []
        ycrcb_ranges = [
            # General skin range
            (np.array([0, 135, 85]), np.array([255, 180, 135])),
            # Darker skin
            (np.array([0, 140, 85]), np.array([255, 190, 140])),
            # Lighter skin
            (np.array([0, 130, 80]), np.array([255, 170, 130])),
        ]

        for lower, upper in ycrcb_ranges:
            ycrcb_masks.append(cv2.inRange(ycrcb, lower, upper))

        mask_ycrcb = ycrcb_masks[0]
        for m in ycrcb_masks[1:]:
            mask_ycrcb = cv2.bitwise_or(mask_ycrcb, m)

        # Combine masks
        skin_mask = cv2.bitwise_and(mask_hsv, mask_ycrcb)

        # Clean up mask
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        skin_mask = cv2.morphologyEx(skin_mask, cv2.MORPH_OPEN, kernel)
        skin_mask = cv2.morphologyEx(skin_mask, cv2.MORPH_CLOSE, kernel, iterations=2)

        # Fill holes
        contours, _ = cv2.findContours(skin_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.fillPoly(skin_mask, contours, 255)

        # Smooth mask
        skin_mask = cv2.GaussianBlur(skin_mask, (7, 7), 0)

        return skin_mask

    except Exception as e:
        print(f"Skin mask creation failed: {e}")
        return None

def finalize_image_quality(image, preserve_quality=True):
    """Final quality optimization before output"""
    try:
        final = image.copy()

        # Conditional sharpening based on quality preference
        if preserve_quality:
            # Gentler sharpening for highest quality output
            kernel_sharpen = np.array([
                [-0.2, -0.4, -0.2],
                [-0.4,  3.8, -0.4],
                [-0.2, -0.4, -0.2]
            ])
            final = cv2.filter2D(final, -1, kernel_sharpen)

            # Very subtle contrast enhancement
            final = cv2.convertScaleAbs(final, alpha=1.01, beta=1.5)

            # Extremely light noise reduction to preserve details
            final = cv2.fastNlMeansDenoisingColored(final, None, 2, 2, 5, 15)
        else:
            # Standard sharpening for normal quality
            kernel_sharpen = np.array([
                [-0.3, -0.6, -0.3],
                [-0.6,  4.2, -0.6],
                [-0.3, -0.6, -0.3]
            ])
            final = cv2.filter2D(final, -1, kernel_sharpen)

            # Ensure proper contrast and brightness
            final = cv2.convertScaleAbs(final, alpha=1.02, beta=2)

            # Final noise reduction
            final = cv2.fastNlMeansDenoisingColored(final, None, 3, 3, 7, 21)

        # Apply a final color accuracy check
        # Convert to LAB color space for more perceptually accurate adjustments
        lab = cv2.cvtColor(final, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)

        # Ensure neutral colors are preserved
        if preserve_quality:
            # For high quality, make very subtle adjustments if needed
            a_mean, b_mean = np.mean(a), np.mean(b)
            if abs(a_mean - 128) > 2:  # If a channel is biased
                a = a - (a_mean - 128) * 0.3  # Reduce the bias by 30%
            if abs(b_mean - 128) > 2:  # If b channel is biased
                b = b - (b_mean - 128) * 0.3  # Reduce the bias by 30%

            merged = cv2.merge((l, a, b))
            final = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)

        # Ensure values are in valid range
        final = np.clip(final, 0, 255)

        return final.astype(np.uint8)

    except Exception as e:
        print(f"Final quality optimization failed: {e}")
        return image