import os
import time
import signal
import shutil
import tempfile
import logging
import subprocess
from PIL import Image
from xml.parsers import expat  # Added for SVG validation

# Import lxml for SVG sanitization with fallback
try:
    from lxml import etree
    LXML_AVAILABLE = True
except ImportError:
    LXML_AVAILABLE = False

from django.shortcuts import render
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect, csrf_exempt
from django.views.decorators.http import require_http_methods
from django.conf import settings

from core.utils import (
    check_usage_limit, validate_image_file, get_client_ip,
    is_ip_blocked, log_security_event, create_processing_task,
    timeout_handler, sanitize_filename
)

logger = logging.getLogger('image_tools')

# SVG validation helper function
def validate_svg(svg_content):
    """Validate if SVG content is well-formed XML"""
    try:
        parser = expat.ParserCreate()
        parser.Parse(svg_content)
        return True
    except expat.ExpatError:
        return False

# SVG sanitization helper function
def sanitize_svg(svg_content):
    """Sanitize SVG content using lxml if available"""
    if not LXML_AVAILABLE:
        return svg_content

    try:
        parser = etree.XMLParser(remove_comments=True, remove_pis=True)
        tree = etree.fromstring(svg_content, parser)
        return etree.tostring(tree, pretty_print=True)
    except Exception:
        return svg_content  # Fall back to original if parsing fails

@ensure_csrf_cookie
@require_http_methods(["GET", "POST"])
@csrf_exempt
def image_to_svg(request):
    """Image to SVG conversion view with enhanced security"""

    # Handle GET request - just render the page
    if request.method == 'GET':
        return render(request, 'image_tools/image_to_svg.html')

    # Security check for IP
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'image_to_svg'})
        return HttpResponseForbidden("Access denied")

    # Initialize variables
    start_time = time.time()
    processing_task = None
    temp_dir = None

    try:
        # Check usage limits
        allowed, limit = check_usage_limit(request, 'svg_conversion')
        if not allowed:
            return JsonResponse({
                'error': f'Daily limit of {limit} SVG conversions reached. Please try again tomorrow.'
            }, status=429)

        # Get uploaded file
        if 'image' not in request.FILES:
            return JsonResponse({'error': 'No file was uploaded'}, status=400)

        uploaded_file = request.FILES['image']

        # Validate uploaded file
        validation_result = validate_image_file(uploaded_file, request)
        if not validation_result['valid']:
            return JsonResponse({'error': validation_result['error']}, status=400)

        # Create processing task record
        processing_task = create_processing_task(
            request, 'svg_conversion', 1, uploaded_file.size
        )

        if processing_task:
            processing_task.status = 'PROCESSING'
            processing_task.save()

        # Get conversion parameters with validation
        try:
            threshold = int(request.POST.get('threshold', 128))
            threshold = max(0, min(255, threshold))  # Ensure value is between 0-255
        except (ValueError, TypeError):
            threshold = 128

        try:
            smoothing = float(request.POST.get('smoothing', 10)) / 100.0
            smoothing = max(0, min(1, smoothing))  # Ensure value is between 0-1
        except (ValueError, TypeError):
            smoothing = 0.1

        optimize = request.POST.get('optimize', 'off') == 'on'

        # Create secure temp directory
        temp_dir = tempfile.mkdtemp(prefix='svg_conv_')
        os.chmod(temp_dir, 0o700)  # Restrict permissions

        # Process the image
        result = convert_image_to_svg(
            uploaded_file,
            temp_dir=temp_dir,
            threshold=threshold,
            smoothing=smoothing,
            optimize=optimize
        )

        # Handle conversion result
        if not result['success']:
            if processing_task:
                processing_task.status = 'FAILED'
                processing_task.error_message = result['error']
                processing_task.save()
            return JsonResponse({'error': result['error']}, status=500)

        # Update processing task
        processing_time = time.time() - start_time
        if processing_task:
            processing_task.status = 'COMPLETED'
            processing_task.processing_time = processing_time
            processing_task.save()

        # Prepare file for download
        original_name = os.path.splitext(uploaded_file.name)[0]
        safe_filename = sanitize_filename(f'{original_name}.svg')

        # Create HTTP response with the SVG content
        response = HttpResponse(result['data'], content_type='image/svg+xml')
        response['Content-Disposition'] = f'attachment; filename="{safe_filename}"'
        response['Content-Length'] = len(result['data'])

        # Add security headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response['Pragma'] = 'no-cache'
        response['Expires'] = '0'

        return response

    except Exception as e:
        logger.error(f"SVG conversion error: {str(e)}", exc_info=True)
        if processing_task:
            processing_task.status = 'ERROR'
            processing_task.error_message = str(e)[:200]
            processing_task.save()
        log_security_event(request, 'PROCESSING_ERROR', {'error': str(e)[:200]})
        return JsonResponse({'error': 'SVG conversion failed. Please try again.'}, status=500)

    finally:
        # Clean up temporary directory
        if temp_dir and os.path.exists(temp_dir):
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except Exception as e:
                logger.warning(f"Failed to clean up temp directory: {str(e)}")


def convert_image_to_svg(uploaded_file, temp_dir, threshold=128, smoothing=0.1, optimize=False):
    """Convert image to SVG with enhanced security and error handling"""
    bmp_path = None
    svg_path = None

    try:
        # Reset file pointer
        uploaded_file.seek(0)

        # Open and validate the image
        try:
            img = Image.open(uploaded_file)
            img.verify()  # Verify that it's a valid image
        except Exception as e:
            return {'success': False, 'error': f'Invalid image file: {str(e)}'}

        # Reset file pointer after verify
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)

        # Check image dimensions
        if img.width * img.height > 10000000:  # 10MP limit
            return {'success': False, 'error': 'Image resolution too high. Please resize to less than 10MP.'}

        # Optimize image size if needed
        max_dimension = 800
        if max(img.width, img.height) > max_dimension:
            ratio = max_dimension / max(img.width, img.height)
            new_size = (int(img.width * ratio), int(img.height * ratio))
            try:
                img = img.resize(new_size, Image.LANCZOS)
            except AttributeError:  # For older Pillow versions
                img = img.resize(new_size, Image.ANTIALIAS)

        # Convert to black and white with threshold
        img = img.convert('L')
        img = img.point(lambda p: 255 if p > threshold else 0, '1')

        # Generate secure filenames
        pid = os.getpid()
        timestamp = int(time.time())
        bmp_filename = f"input_{pid}_{timestamp}.bmp"
        bmp_path = os.path.join(temp_dir, bmp_filename)
        svg_path = os.path.join(temp_dir, f"output_{pid}_{timestamp}.svg")

        # Save as BMP (format potrace requires)
        try:
            img.save(bmp_path, format='BMP')
        except Exception as e:
            return {'success': False, 'error': f'Failed to save temporary file: {str(e)}'}

        # Verify the BMP file was created successfully
        if not os.path.exists(bmp_path) or os.path.getsize(bmp_path) == 0:
            return {'success': False, 'error': 'Failed to create temporary file'}

        if os.path.getsize(bmp_path) > 50 * 1024 * 1024:  # 50MB limit
            return {'success': False, 'error': 'Temporary file too large'}

        # Find potrace executable
        potrace_paths = [
            getattr(settings, 'POTRACE_PATH', None),
            '/usr/local/bin/potrace',
            '/usr/bin/potrace',
            'potrace'  # Search in PATH
        ]

        potrace_path = None
        for path in potrace_paths:
            if path and (os.path.exists(path) or path == 'potrace'):
                # For 'potrace', we trust it exists in PATH
                potrace_path = path
                break

        if not potrace_path:
            return {'success': False, 'error': 'SVG conversion tool not found'}

        # Build potrace command
        command = [potrace_path, '-s', '-o', svg_path]

        # Apply smoothing parameter
        if smoothing > 0:
            turdsize = max(2, min(int(smoothing * 20), 20))  # Convert to potrace turdsize (2-20)
            command.extend(['-t', str(turdsize)])

        # Add smoothing and optimization parameters
        command.extend(['-a', '1'])  # Anti-aliasing for smoother curves

        # Add input file to command
        command.append(bmp_path)

        # Run potrace with security measures
        try:
            # Create minimal environment
            secure_env = {
                'PATH': os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin'),
                'LANG': 'C.UTF-8',
                'LC_ALL': 'C.UTF-8',
            }

            # Run process with timeout
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=temp_dir,
                env=secure_env,
                start_new_session=True
            )

            # Wait for process to complete with timeout
            try:
                stdout, stderr = process.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                # Kill process if it takes too long
                try:
                    os.killpg(os.getpgid(process.pid), signal.SIGTERM)
                except:
                    pass  # Process might already be gone
                process.kill()
                process.wait()
                return {'success': False, 'error': 'SVG conversion timed out'}

            # Check process exit code
            if process.returncode != 0:
                error_msg = stderr.decode('utf-8', errors='ignore')[:200]
                return {'success': False, 'error': f'SVG conversion failed: {error_msg}'}

        except FileNotFoundError:
            return {'success': False, 'error': 'SVG conversion tool not found'}
        except Exception as e:
            return {'success': False, 'error': f'Error running SVG conversion: {str(e)}'}

        # Verify SVG output
        if not os.path.exists(svg_path) or os.path.getsize(svg_path) == 0:
            return {'success': False, 'error': 'SVG conversion produced no output'}

        # Check SVG file size
        if os.path.getsize(svg_path) > 10 * 1024 * 1024:  # 10MB limit
            return {'success': False, 'error': 'Generated SVG is too large'}

        # Read and validate SVG content
        try:
            with open(svg_path, 'rb') as svg_file:
                svg_content = svg_file.read()

            # Fix XML declaration
            svg_text = svg_content.decode('utf-8', errors='ignore')

            # Fix XML declaration issues - this is the key change
            if not svg_text.startswith('<?xml'):
                # If no XML declaration exists, add a proper one with no extra whitespace
                svg_content = b'<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' + svg_content
            else:
                # Fix existing declaration - ensure there's only ONE declaration and it's properly formatted
                xml_parts = svg_text.split('?>', 1)
                if len(xml_parts) > 1:
                    # Replace the existing declaration with a clean one
                    svg_content = ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' +
                                   xml_parts[1].lstrip()).encode('utf-8')

            # Check if SVG namespace is correctly specified
            if b'xmlns="http://www.w3.org/2000/svg"' not in svg_content:
                # Extract the SVG tag and add namespace if missing
                svg_text = svg_content.decode('utf-8', errors='ignore')
                svg_text = svg_text.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
                svg_content = svg_text.encode('utf-8')

            # Security: Check for potentially dangerous content
            svg_text = svg_content.decode('utf-8', errors='ignore').lower()
            dangerous_patterns = [
                '<script', 'javascript:', 'onload=', 'onerror=', 'onclick=',
                '<iframe', '<object', '<embed', 'xlink:href=', 'data:',
                'fetch(', 'eval(', 'settimeout(', 'setinterval('
            ]

            if any(pattern in svg_text for pattern in dangerous_patterns):
                return {'success': False, 'error': 'Generated SVG contains potentially unsafe content'}

            # Optimize SVG if requested
            if optimize:
                if LXML_AVAILABLE:
                    try:
                        # Use lxml for more robust cleaning
                        svg_content = sanitize_svg(svg_content)
                    except Exception:
                        # Fall back to manual optimization on failure
                        try:
                            # Ensure we have clean XML text to work with
                            svg_text = svg_content.decode('utf-8', errors='ignore')
                            if svg_text.startswith('<?xml'):
                                xml_declaration = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>'
                                svg_body = svg_text.split('?>', 1)[1].lstrip()
                            else:
                                xml_declaration = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>'
                                svg_body = svg_text

                            # Process the SVG body content
                            lines = svg_body.splitlines()
                            optimized_lines = []
                            in_comment = False

                            for line in lines:
                                # Skip empty lines
                                if not line.strip():
                                    continue

                                # Handle multi-line comments
                                if '<!--' in line and '-->' not in line:
                                    in_comment = True
                                    continue
                                elif '-->' in line and in_comment:
                                    in_comment = False
                                    continue
                                elif in_comment:
                                    continue

                                # Remove single-line comments
                                if '<!--' in line and '-->' in line:
                                    parts = []
                                    current = 0
                                    in_comment = False
                                    for i in range(len(line) - 3):
                                        if line[i:i+4] == '<!--':
                                            if not in_comment:
                                                parts.append(line[current:i])
                                                in_comment = True
                                        elif line[i:i+3] == '-->':
                                            if in_comment:
                                                current = i + 3
                                                in_comment = False
                                    if not in_comment:
                                        parts.append(line[current:])
                                    line = ''.join(parts)

                                # Clean up whitespace but preserve essential structure
                                line = line.strip()
                                if line:
                                    optimized_lines.append(line)

                            # Properly join with a single newline after XML declaration
                            optimized_svg = xml_declaration + '\n' + '\n'.join(optimized_lines)
                            svg_content = optimized_svg.encode('utf-8')
                        except Exception:
                            # If optimization fails, use original but with fixed declaration
                            xml_declaration = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
                            svg_text = svg_content.decode('utf-8', errors='ignore')
                            if svg_text.startswith('<?xml'):
                                svg_body = svg_text.split('?>', 1)[1].lstrip()
                                svg_content = (xml_declaration + svg_body).encode('utf-8')
                            else:
                                svg_content = (xml_declaration + svg_text).encode('utf-8')
                else:
                    # Manual optimization when lxml is not available
                    try:
                        # Ensure we keep the correct XML declaration
                        xml_declaration = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>'

                        svg_text = svg_content.decode('utf-8', errors='ignore')
                        if svg_text.startswith('<?xml'):
                            # Extract content after XML declaration
                            svg_content_part = svg_text.split('?>', 1)[1]
                        else:
                            svg_content_part = svg_text

                        # Remove comments and excessive whitespace
                        lines = svg_content_part.splitlines()
                        optimized_lines = []
                        in_comment = False

                        for line in lines:
                            # Skip empty lines
                            if not line.strip():
                                continue

                            # Handle multi-line comments
                            if '<!--' in line and '-->' not in line:
                                in_comment = True
                                continue
                            elif '-->' in line and in_comment:
                                in_comment = False
                                continue
                            elif in_comment:
                                continue

                            # Remove single-line comments
                            if '<!--' in line and '-->' in line:
                                parts = []
                                current = 0
                                in_comment = False
                                for i in range(len(line) - 3):
                                    if line[i:i+4] == '<!--':
                                        if not in_comment:
                                            parts.append(line[current:i])
                                            in_comment = True
                                    elif line[i:i+3] == '-->':
                                        if in_comment:
                                            current = i + 3
                                            in_comment = False
                                if not in_comment:
                                    parts.append(line[current:])
                                line = ''.join(parts)

                            # Clean up whitespace but preserve essential structure
                            line = line.strip()
                            if line:
                                optimized_lines.append(line)

                        # Rejoin optimized content with proper XML declaration
                        optimized_svg = xml_declaration + '\n' + '\n'.join(optimized_lines)
                        svg_content = optimized_svg.encode('utf-8')
                    except Exception:
                        # If optimization fails, use original content but with fixed XML declaration
                        xml_declaration = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
                        svg_text = svg_content.decode('utf-8', errors='ignore')
                        if svg_text.startswith('<?xml'):
                            svg_body = svg_text.split('?>', 1)[1].lstrip()
                            svg_content = (xml_declaration + svg_body).encode('utf-8')
                        else:
                            svg_content = (xml_declaration + svg_text).encode('utf-8')

            # Final SVG validation before returning
            if not validate_svg(svg_content):
                return {'success': False, 'error': 'Generated SVG is not valid XML'}

            # Return successful result with SVG data
            return {'success': True, 'data': svg_content}

        except Exception as e:
            return {'success': False, 'error': f'Failed to process SVG: {str(e)}'}

    except Exception as e:
        return {'success': False, 'error': f'SVG conversion failed: {str(e)}'}

    finally:
        # Clean up temporary files
        try:
            if bmp_path and os.path.exists(bmp_path):
                os.unlink(bmp_path)
            if svg_path and os.path.exists(svg_path):
                os.unlink(svg_path)
        except Exception:
            pass  # Ignore cleanup errors