from datetime import date

from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from django.core.validators import MinValueValidator, MaxValueValidator
import uuid

class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)

    # Usage counters - reset daily
    compression_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    resize_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    crop_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    conversion_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    bg_removal_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    watermark_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    color_pick_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    metadata_removal_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    svg_conversion_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    gif_creation_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    meme_creation_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    sticker_creation_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    passport_photo_count = models.IntegerField(default=0, validators=[MinValueValidator(0)])

    # Security tracking - FIX THIS LINE
    last_reset = models.DateField(default=date.today)  # Changed from timezone.now
    last_activity = models.DateTimeField(auto_now=True)
    failed_attempts = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    is_blocked = models.BooleanField(default=False)
    blocked_until = models.DateTimeField(null=True, blank=True)

    # Privacy settings
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_profiles'
        indexes = [
            models.Index(fields=['last_reset']),
            models.Index(fields=['is_blocked']),
        ]

    def reset_if_new_day(self):
        """Reset counters if it's a new day"""
        today = timezone.now().date()
        if self.last_reset < today:
            # Reset all counters
            self.compression_count = 0
            self.resize_count = 0
            self.crop_count = 0
            self.conversion_count = 0
            self.bg_removal_count = 0
            self.watermark_count = 0
            self.color_pick_count = 0
            self.metadata_removal_count = 0
            self.svg_conversion_count = 0
            self.gif_creation_count = 0
            self.meme_creation_count = 0
            self.sticker_creation_count = 0
            self.passport_photo_count = 0
            self.last_reset = today
            self.failed_attempts = 0  # Reset failed attempts daily
            self.save()

    def is_user_blocked(self):
        """Check if user is currently blocked"""
        if self.is_blocked and self.blocked_until:
            if timezone.now() < self.blocked_until:
                return True
            else:
                # Unblock user if block period has expired
                self.is_blocked = False
                self.blocked_until = None
                self.save()
        return False

    def block_user(self, duration_hours=24):
        """Block user for specified duration"""
        self.is_blocked = True
        self.blocked_until = timezone.now() + timezone.timedelta(hours=duration_hours)
        self.save()


class SecurityLog(models.Model):
    """Log security events"""

    EVENT_TYPES = [
        ('BLOCKED_IP', 'Blocked IP Address'),
        ('SUSPICIOUS_ACTIVITY', 'Suspicious Activity'),
        ('RATE_LIMIT', 'Rate Limit Exceeded'),
        ('MALICIOUS_FILE', 'Malicious File Upload'),
        ('CSRF_FAILURE', 'CSRF Token Failure'),
        ('INVALID_REQUEST', 'Invalid Request'),
        ('BRUTE_FORCE', 'Brute Force Attempt'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_type = models.CharField(max_length=20, choices=EVENT_TYPES)
    ip_address = models.GenericIPAddressField()
    user_agent = models.TextField(blank=True)
    path = models.CharField(max_length=500)
    method = models.CharField(max_length=10)
    details = models.JSONField(default=dict)
    timestamp = models.DateTimeField(auto_now_add=True)
    resolved = models.BooleanField(default=False)

    class Meta:
        db_table = 'security_logs'
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['event_type', 'timestamp']),
            models.Index(fields=['ip_address', 'timestamp']),
            models.Index(fields=['resolved']),
        ]

    def __str__(self):
        return f"{self.event_type} - {self.ip_address} - {self.timestamp}"


class ProcessingTask(models.Model):
    """Track image processing tasks for monitoring"""

    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('PROCESSING', 'Processing'),
        ('COMPLETED', 'Completed'),
        ('FAILED', 'Failed'),
        ('TIMEOUT', 'Timeout'),
    ]

    TASK_TYPES = [
        ('compress', 'Image Compression'),
        ('resize', 'Image Resize'),
        ('crop', 'Image Crop'),
        ('convert', 'Image Conversion'),
        ('bg_removal', 'Background Removal'),
        ('watermark', 'Add Watermark'),
        ('color_pick', 'Color Picker'),
        ('metadata_removal', 'Remove Metadata'),
        ('svg_conversion', 'SVG Conversion'),
        ('gif_creation', 'GIF Creation'),
        ('meme_creation', 'Meme Creation'),
        ('sticker_creation', 'Sticker Creation'),
        ('passport_photo', 'Passport Photo'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task_type = models.CharField(max_length=20, choices=TASK_TYPES)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='PENDING')
    ip_address = models.GenericIPAddressField()
    file_count = models.IntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(50)])
    total_file_size = models.BigIntegerField(validators=[MinValueValidator(0)])
    processing_time = models.FloatField(null=True, blank=True, validators=[MinValueValidator(0)])
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'processing_tasks'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['task_type', 'created_at']),
            models.Index(fields=['ip_address', 'created_at']),
        ]

    def mark_completed(self, processing_time=None):
        """Mark task as completed"""
        self.status = 'COMPLETED'
        self.completed_at = timezone.now()
        if processing_time:
            self.processing_time = processing_time
        self.save()

    def mark_failed(self, error_message):
        """Mark task as failed"""
        self.status = 'FAILED'
        self.error_message = error_message
        self.completed_at = timezone.now()
        self.save()



from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
import json

class StickerCreationLog(models.Model):
    """Log sticker creation activities for analytics and monitoring"""

    STYLE_CHOICES = [
        ('standard', 'Standard'),
        ('cartoon', 'Cartoon'),
        ('vintage', 'Vintage'),
        ('neon', 'Neon'),
    ]

    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('PROCESSING', 'Processing'),
        ('COMPLETED', 'Completed'),
        ('FAILED', 'Failed'),
        ('TIMEOUT', 'Timeout'),
    ]

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    ip_address = models.GenericIPAddressField()
    session_key = models.CharField(max_length=40, blank=True)

    # File information
    original_filename = models.CharField(max_length=255)
    file_size = models.BigIntegerField()  # in bytes
    image_dimensions = models.CharField(max_length=20)  # "widthxheight"

    # Processing settings
    style = models.CharField(max_length=20, choices=STYLE_CHOICES, default='standard')
    has_border = models.BooleanField(default=False)
    border_color = models.CharField(max_length=7, default='#ffffff')
    border_width = models.IntegerField(default=5)
    has_shadow = models.BooleanField(default=False)
    shadow_opacity = models.IntegerField(default=50)
    has_glow = models.BooleanField(default=False)
    glow_color = models.CharField(max_length=7, default='#ffffff')
    glow_radius = models.IntegerField(default=10)
    smooth_edges = models.BooleanField(default=True)
    enhance_contrast = models.BooleanField(default=False)
    output_size = models.IntegerField(default=512)

    # Processing details
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    processing_time = models.FloatField(null=True, blank=True)  # in seconds
    error_message = models.TextField(blank=True)

    # Metadata
    user_agent = models.TextField(blank=True)
    referer = models.URLField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'sticker_creation_log'
        indexes = [
            models.Index(fields=['ip_address', 'created_at']),
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['style', 'created_at']),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f"Sticker {self.id} - {self.status} - {self.created_at}"

    def mark_completed(self, processing_time):
        """Mark the task as completed"""
        self.status = 'COMPLETED'
        self.processing_time = processing_time
        self.completed_at = timezone.now()
        self.save(update_fields=['status', 'processing_time', 'completed_at'])

    def mark_failed(self, error_message):
        """Mark the task as failed"""
        self.status = 'FAILED'
        self.error_message = error_message
        self.completed_at = timezone.now()
        self.save(update_fields=['status', 'error_message', 'completed_at'])

    @property
    def settings_summary(self):
        """Get a summary of the processing settings"""
        settings = []
        if self.has_border:
            settings.append(f"Border ({self.border_color}, {self.border_width}px)")
        if self.has_shadow:
            settings.append(f"Shadow ({self.shadow_opacity}%)")
        if self.has_glow:
            settings.append(f"Glow ({self.glow_color}, {self.glow_radius}px)")
        if self.smooth_edges:
            settings.append("Smooth Edges")
        if self.enhance_contrast:
            settings.append("Enhanced")

        return ", ".join(settings) if settings else "Basic"


class StickerTemplate(models.Model):
    """Predefined sticker templates for quick creation"""

    name = models.CharField(max_length=100)
    description = models.TextField()

    # Template settings
    style = models.CharField(max_length=20, choices=StickerCreationLog.STYLE_CHOICES)
    default_border = models.BooleanField(default=False)
    default_border_color = models.CharField(max_length=7, default='#ffffff')
    default_border_width = models.IntegerField(default=5)
    default_shadow = models.BooleanField(default=False)
    default_shadow_opacity = models.IntegerField(default=50)
    default_glow = models.BooleanField(default=False)
    default_glow_color = models.CharField(max_length=7, default='#ffffff')
    default_glow_radius = models.IntegerField(default=10)

    # Template metadata
    thumbnail = models.ImageField(upload_to='sticker_templates/', blank=True)
    is_featured = models.BooleanField(default=False)
    usage_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'sticker_template'
        ordering = ['-is_featured', '-usage_count', 'name']

    def __str__(self):
        return self.name

    def increment_usage(self):
        """Increment the usage counter"""
        self.usage_count += 1
        self.save(update_fields=['usage_count'])


class UserStickerPreferences(models.Model):
    """Store user preferences for sticker creation"""

    user = models.OneToOneField(User, on_delete=models.CASCADE)

    # Default preferences
    default_style = models.CharField(
        max_length=20,
        choices=StickerCreationLog.STYLE_CHOICES,
        default='standard'
    )
    default_output_size = models.IntegerField(default=512)
    auto_enhance = models.BooleanField(default=False)
    auto_smooth_edges = models.BooleanField(default=True)

    # Favorite templates
    favorite_templates = models.ManyToManyField(StickerTemplate, blank=True)

    # Usage statistics
    total_stickers_created = models.PositiveIntegerField(default=0)
    last_creation_date = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'user_sticker_preferences'

    def __str__(self):
        return f"{self.user.username} - Sticker Preferences"

    def increment_creation_count(self):
        """Increment the sticker creation counter"""
        self.total_stickers_created += 1
        self.last_creation_date = timezone.now()
        self.save(update_fields=['total_stickers_created', 'last_creation_date'])