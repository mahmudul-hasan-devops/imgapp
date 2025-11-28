# core/sitemaps.py
from django.contrib.sitemaps import Sitemap
from django.urls import reverse
from django.utils import timezone


class UnifiedSitemap(Sitemap):
    """Unified sitemap for all pages with SEO-optimized structure"""
    protocol = 'https'  # Use https in production

    def items(self):
        """Return all URLs with their priority and changefreq as tuples"""
        return [
            # Home & Main Pages (Highest Priority)
            ('image_tools:home', 1.0, 'daily'),
            ('image_tools:all_tools', 0.9, 'daily'),

            # Core Image Tools (High Priority)
            ('image_tools:compress', 0.9, 'daily'),
            ('image_tools:resize', 0.9, 'daily'),
            ('image_tools:crop', 0.9, 'daily'),
            ('image_tools:convert', 0.9, 'daily'),
            ('image_tools:remove_background', 0.9, 'daily'),
            ('image_tools:watermark', 0.8, 'daily'),
            ('image_tools:color_picker', 0.8, 'weekly'),
            ('image_tools:remove_metadata', 0.8, 'weekly'),

            # Creative Tools
            ('image_tools:to_svg', 0.8, 'weekly'),
            ('image_tools:to_gif', 0.8, 'weekly'),
            ('image_tools:to_meme', 0.8, 'weekly'),
            ('image_tools:to_sticker', 0.8, 'weekly'),
            ('image_tools:passport_photo', 0.9, 'daily'),

            # Universal Resizer
            ('image_tools:universal_resizer_home', 0.9, 'daily'),
            ('image_tools:upload_and_resize', 0.8, 'daily'),

            # Instagram Creator
            ('image_tools:instagram_home', 0.9, 'daily'),
            ('image_tools:create_story', 0.8, 'daily'),
            ('image_tools:create_post', 0.8, 'daily'),
            ('image_tools:create_carousel', 0.8, 'daily'),

            # Facebook Creator
            ('image_tools:facebook_home', 0.9, 'daily'),
            ('image_tools:create_cover_photo', 0.8, 'daily'),
            ('image_tools:create_profile_picture', 0.8, 'daily'),
            ('image_tools:create_event_cover', 0.7, 'weekly'),

            # Twitter Creator
            ('image_tools:twitter_home', 0.9, 'daily'),
            ('image_tools:create_twitter_header', 0.8, 'daily'),
            ('image_tools:create_thread', 0.8, 'daily'),
            ('image_tools:format_tweet', 0.7, 'weekly'),

            # LinkedIn Creator
            ('image_tools:linkedin_home', 0.9, 'daily'),
            ('image_tools:create_linkedin_banner', 0.8, 'daily'),
            ('image_tools:create_linkedin_profile', 0.8, 'daily'),
            ('image_tools:create_linkedin_post', 0.8, 'daily'),
            ('image_tools:create_infographic', 0.7, 'weekly'),

            # Carousel Creator
            ('image_tools:carousel_home', 0.9, 'daily'),
            ('image_tools:create_carousel', 0.8, 'daily'),

            # Informational Pages
            ('image_tools:about', 0.6, 'monthly'),
            ('image_tools:contact', 0.6, 'monthly'),
            ('image_tools:blog', 0.7, 'weekly'),
            ('image_tools:tutorials', 0.7, 'weekly'),
            ('image_tools:faq', 0.7, 'weekly'),

            # Legal Pages
            ('image_tools:privacy', 0.5, 'yearly'),
            ('image_tools:terms', 0.5, 'yearly'),
        ]

    def location(self, item):
        """Return the URL for each item"""
        url_name = item[0]
        return reverse(url_name)

    def priority(self, item):
        """Return priority for each item"""
        return item[1]

    def changefreq(self, item):
        """Return change frequency for each item"""
        return item[2]

    def lastmod(self, item):
        """Return last modification date"""
        return timezone.now()