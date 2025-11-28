from django.shortcuts import render
from django.http import HttpResponseForbidden

from core.utils import get_client_ip, is_ip_blocked, log_security_event


def all_tools(request):
    """
    View to display all available image tools with descriptions and icons.
    Enhanced with security checks.
    """
    # Security check
    client_ip = get_client_ip(request)
    if is_ip_blocked(client_ip):
        log_security_event(request, 'BLOCKED_IP', {'view': 'all_tools'})
        return HttpResponseForbidden("Access Denied")

    tools = [
        {
            'name': 'Image Compressor',
            'description': 'Reduce image file size while preserving quality. Optimize JPG, PNG, and WebP images for faster loading websites.',
            'icon': 'fa-compress-alt',
            'url': '/compress',
            'category': 'optimization',
            'popular': True
        },
        {
            'name': 'Image Resizer',
            'description': 'Resize images to exact dimensions or by percentage. Maintain aspect ratio with professional quality interpolation.',
            'icon': 'fa-expand-arrows-alt',
            'url': '/resize',
            'category': 'transformation',
            'popular': True
        },
        {
            'name': 'Image Cropper',
            'description': 'Crop unwanted areas from your images. Perfect for focusing on specific parts or creating custom aspect ratios.',
            'icon': 'fa-crop-alt',
            'url': '/crop',
            'category': 'transformation',
            'popular': False
        },
        {
            'name': 'Image Converter',
            'description': 'Convert images between formats (JPG, PNG, WebP, GIF). Choose the right format for your specific needs.',
            'icon': 'fa-exchange-alt',
            'url': '/convert',
            'category': 'conversion',
            'popular': True
        },
        {
            'name': 'Background Remover',
            'description': 'Remove image backgrounds automatically. Create transparent PNG images with AI-powered background removal.',
            'icon': 'fa-eraser',
            'url': '/remove-background',
            'category': 'editing',
            'popular': True
        },
        {
            'name': 'Image Watermarker',
            'description': 'Add text or logo watermarks to protect your images. Customize opacity, position, and style of your watermarks.',
            'icon': 'fa-copyright',
            'url': '/watermark',
            'category': 'protection',
            'popular': False
        },
        {
            'name': 'Color Picker',
            'description': 'Extract color palettes from images. Identify dominant colors and get their HEX and RGB values.',
            'icon': 'fa-palette',
            'url': '/color-picker',
            'category': 'analysis',
            'popular': False
        },
        {
            'name': 'Metadata Remover',
            'description': 'Remove personal metadata from images. Protect your privacy by stripping EXIF data before sharing.',
            'icon': 'fa-user-secret',
            'url': '/remove-metadata',
            'category': 'privacy',
            'popular': False
        },
        {
            'name': 'Image to SVG',
            'description': 'Convert raster images to scalable vector graphics (SVG). Perfect for logos and illustrations that need to scale.',
            'icon': 'fa-bezier-curve',
            'url': '/to-svg',
            'category': 'conversion',
            'popular': False
        },
        {
            'name': 'GIF Creator',
            'description': 'Create animated GIFs from multiple images. Set animation speed and loop settings for perfect animations.',
            'icon': 'fa-film',
            'url': '/to-gif',
            'category': 'creation',
            'popular': True
        },
        {
            'name': 'Meme Generator',
            'description': 'Create custom memes with classic or your own images. Add text with the iconic meme font and styling.',
            'icon': 'fa-laugh-squint',
            'url': '/to-meme',
            'category': 'creation',
            'popular': True
        },
        {
            'name': 'Sticker Creator',
            'description': 'Create custom stickers from your images. Auto-remove backgrounds and add optional borders.',
            'icon': 'fa-sticky-note',
            'url': '/to-sticker',
            'category': 'creation',
            'popular': False
        },
        {
            'name': 'Passport Photo',
            'description': 'Generate passport and ID photos that meet official requirements. Choose from multiple country standards.',
            'icon': 'fa-id-card',
            'url': '/passport-photo',
            'category': 'official',
            'popular': True
        },
    ]

    # Group tools by category
    categories = {}
    for tool in tools:
        if tool['category'] not in categories:
            categories[tool['category']] = []
        categories[tool['category']].append(tool)

    # Get popular tools
    popular_tools = [tool for tool in tools if tool['popular']]

    context = {
        'tools': tools,
        'categories': categories,
        'popular_tools': popular_tools,
    }

    return render(request, 'image_tools/all_tools.html', context)