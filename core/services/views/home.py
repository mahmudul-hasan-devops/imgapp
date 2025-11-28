# views/home.py
from django.shortcuts import render

def home_view(request):
    """
    View function for home page.
    """
    # Track popular tools to highlight them
    popular_tools = [
        {
            'name': 'Image Compressor',
            'description': 'Reduce file size without losing quality',
            'icon': 'fa-compress-alt',
            'url': '/compress/',
            'color': 'blue',
        },
        {
            'name': 'Background Remover',
            'description': 'Automatically remove image backgrounds',
            'icon': 'fa-cut',
            'url': '/remove-background/',
            'color': 'purple',
        },
        {
            'name': 'Image Resizer',
            'description': 'Resize images to specific dimensions',
            'icon': 'fa-expand-arrows-alt',
            'url': '/resize/',
            'color': 'green',
        },
        {
            'name': 'Format Converter',
            'description': 'Convert between JPG, PNG, WEBP and GIF',
            'icon': 'fa-exchange-alt',
            'url': '/convert/',
            'color': 'red',
        }
    ]

    # All tools for the complete grid
    all_tools = [
        {
            'name': 'Image Compressor',
            'description': 'Reduce file size without losing quality',
            'icon': 'fa-compress-alt',
            'url': '/compress/',
            'color': 'blue',
        },
        {
            'name': 'Image Resizer',
            'description': 'Resize images to specific dimensions',
            'icon': 'fa-expand-arrows-alt',
            'url': '/resize/',
            'color': 'green',
        },
        {
            'name': 'Image Cropper',
            'description': 'Crop unwanted parts from your images',
            'icon': 'fa-crop-alt',
            'url': '/crop/',
            'color': 'yellow',
        },
        {
            'name': 'Format Converter',
            'description': 'Convert between JPG, PNG, WEBP and GIF',
            'icon': 'fa-exchange-alt',
            'url': '/convert/',
            'color': 'red',
        },
        {
            'name': 'Background Remover',
            'description': 'Automatically remove image backgrounds',
            'icon': 'fa-cut',
            'url': '/remove-background/',
            'color': 'purple',
        },
        {
            'name': 'Image Watermarker',
            'description': 'Add text or logo watermarks to images',
            'icon': 'fa-copyright',
            'url': '/watermark/',
            'color': 'indigo',
        },
        {
            'name': 'Color Picker',
            'description': 'Extract color codes from any image',
            'icon': 'fa-eye-dropper',
            'url': '/color-picker/',
            'color': 'pink',
        },
        {
            'name': 'Metadata Remover',
            'description': 'Remove EXIF and other metadata',
            'icon': 'fa-eraser',
            'url': '/remove-metadata/',
            'color': 'gray',
        },
        {
            'name': 'Image to SVG',
            'description': 'Convert raster images to vector SVG',
            'icon': 'fa-bezier-curve',
            'url': '/to-svg/',
            'color': 'yellow',
        },
        {
            'name': 'Image to GIF',
            'description': 'Create animated GIFs from image sequences',
            'icon': 'fa-film',
            'url': '/to-gif/',
            'color': 'cyan',
        },
        {
            'name': 'Meme Generator',
            'description': 'Add captions to images to create memes',
            'icon': 'fa-laugh',
            'url': '/to-meme/',
            'color': 'orange',
        },
        {
            'name': 'Sticker Maker',
            'description': 'Create stickers with transparent backgrounds',
            'icon': 'fa-sticky-note',
            'url': '/to-sticker/',
            'color': 'lime',
        },
        {
            'name': 'Passport Photo',
            'description': 'Create passport and ID photos',
            'icon': 'fa-id-card',
            'url': '/passport-photo/',
            'color': 'teal',
        },
    ]

    # Usage statistics (for visual appeal)
    stats = [
        {'value': '10M+', 'label': 'Images Processed'},
        {'value': '50+', 'label': 'Countries'},
        {'value': '100%', 'label': 'Secure Processing'},
        {'value': '0', 'label': 'Data Stored'},
    ]

    # Benefits
    benefits = [
        {
            'title': 'No Account Required',
            'description': 'Use all tools without registration or login',
            'icon': 'fa-user-lock',
        },
        {
            'title': 'Privacy First',
            'description': 'Your images are never saved on our servers',
            'icon': 'fa-shield-alt',
        },
        {
            'title': 'Lightning Fast',
            'description': 'Advanced algorithms for quick processing',
            'icon': 'fa-bolt',
        },
        {
            'title': 'Completely Free',
            'description': 'No hidden fees or premium features',
            'icon': 'fa-gift',
        },
    ]

    context = {
        'popular_tools': popular_tools,
        'all_tools': all_tools,
        'stats': stats,
        'benefits': benefits,
    }

    return render(request, 'image_tools/home.html', context)
