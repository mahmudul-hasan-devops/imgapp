# urls.py
app_name = 'image_tools'  # at the top of the file

from django.urls import path

from .services.views import image_compressor, image_resizer, image_cropper, image_converter, background_remover, \
    image_watermarker, image_color_picker, metadata_remover, image_to_svg, image_to_gif, image_to_meme, \
    image_to_sticker, passport_photo, all_tools, universal_resizer, instagram_creator, facebook_creator, \
    twitter_creator, linkedin_creator, carousel_creator
from .services.views.home import home_view
from . import views


urlpatterns = [
    path('', home_view, name='home'),
    path('tools/', all_tools.all_tools, name='all_tools'),
    path('compress/', image_compressor.compress_image, name='compress'),
    path('batch-compress/', image_compressor.batch_compress, name='batch_compress'),
    path('compression-stats/', image_compressor.compression_stats, name='compression_stats'),
    path('resize/', image_resizer.resize_image, name='resize'),
    path('crop/', image_cropper.crop_image, name='crop'),
    path('convert/', image_converter.convert_image, name='convert'),
    path('remove-background/', background_remover.remove_background, name='remove_background'),
    path('watermark/', image_watermarker.add_watermark, name='watermark'),
    path('color-picker/', image_color_picker.pick_colors, name='color_picker'),
    path('remove-metadata/', metadata_remover.remove_metadata, name='remove_metadata'),
    path('to-svg/', image_to_svg.image_to_svg, name='to_svg'),
    path('to-gif/', image_to_gif.create_gif, name='to_gif'),
    path('to-meme/', image_to_meme.create_meme, name='to_meme'),
    path('to-sticker/', image_to_sticker.create_sticker, name='to_sticker'),
    path('passport-photo/', passport_photo.passport_photo_view, name='passport_photo'),


    # Universal Resizer
    path('universal-resizer/', universal_resizer.universal_resizer_home, name='universal_resizer_home'),
    path('universal-resizer/upload/', universal_resizer.upload_and_resize, name='upload_and_resize'),
    path('universal-resizer/platforms/<str:platform>/', universal_resizer.get_platform_specs, name='get_platform_specs'),
    path('universal-resizer/preview/', universal_resizer.preview_resize, name='preview_resize'),


    # Instagram Creator
    path('instagram/', instagram_creator.instagram_creator_home, name='instagram_home'),
    path('instagram/story-creator/', instagram_creator.create_story, name='create_story'),
    path('instagram/post-creator/', instagram_creator.create_post, name='create_post'),
    path('instagram/carousel-maker/', instagram_creator.create_carousel, name='create_carousel'),
    path('instagram/filters/', instagram_creator.get_filters_list, name='get_filters'),
    path('instagram/templates/<str:category>/', instagram_creator.get_templates, name='get_templates'),


    # Facebook Creator
    path('facebook/', facebook_creator.facebook_creator_home, name='facebook_home'),
    path('facebook/cover-photo-maker/', facebook_creator.create_cover_photo, name='create_cover_photo'),
    path('facebook/profile-picture/', facebook_creator.create_profile_picture, name='create_profile_picture'),
    path('facebook/event-covers/', facebook_creator.create_event_cover, name='create_event_cover'),
    path('facebook/mobile-preview/', facebook_creator.preview_mobile, name='preview_mobile'),
    path('facebook/templates/<str:category>/', facebook_creator.get_facebook_templates, name='get_facebook_templates'),


    # Twitter Creator
    path('twitter/', twitter_creator.twitter_creator_home, name='twitter_home'),
    path('twitter/header-maker/', twitter_creator.create_header, name='create_twitter_header'),
    path('twitter/thread-creator/', twitter_creator.create_thread_images, name='create_thread'),
    path('twitter/tweet-formatter/', twitter_creator.format_tweet_screenshot, name='format_tweet'),
    path('twitter/analytics-preview/', twitter_creator.analyze_engagement, name='analyze_engagement'),
    path('twitter/brand-palette/<str:palette_name>/', twitter_creator.get_brand_palette, name='get_brand_palette'),
    path('twitter/templates/', twitter_creator.get_thread_templates, name='get_thread_templates'),


    # LinkedIn Creator
    path('linkedin/', linkedin_creator.linkedin_creator_home, name='linkedin_home'),
    path('linkedin/banner-maker/', linkedin_creator.create_banner, name='create_linkedin_banner'),
    path('linkedin/profile-optimizer/', linkedin_creator.create_profile_picture, name='create_linkedin_profile'),
    path('linkedin/post-converter/', linkedin_creator.create_post_image, name='create_linkedin_post'),
    path('linkedin/infographic-creator/', linkedin_creator.create_infographic, name='create_infographic'),
    path('linkedin/document-converter/', linkedin_creator.convert_document, name='convert_document'),
    path('linkedin/industry-templates/<str:industry>/', linkedin_creator.get_industry_templates, name='get_industry_templates'),
    path('linkedin/industries/', linkedin_creator.get_all_industries, name='get_all_industries'),
    path('linkedin/analyze-photo/', linkedin_creator.analyze_profile_photo, name='analyze_profile_photo'),


    # Carousel Creator
    path('carousel/', carousel_creator.carousel_creator_home, name='carousel_home'),
    path('carousel/creator/', carousel_creator.create_carousel, name='create_carousel'),
    path('carousel/theme-generator/', carousel_creator.generate_theme, name='generate_theme'),
    path('carousel/templates/', carousel_creator.get_templates, name='get_carousel_templates'),
    path('carousel/themes/', carousel_creator.get_themes, name='get_carousel_themes'),
    path('carousel/transition-preview/', carousel_creator.preview_transition, name='preview_transition'),

    # PDF Converter
    # path('tools/pdf-converter/', pdf_converter.pdf_converter_home, name='pdf_converter_home'),
    # path('tools/pdf-to-word/', pdf_converter.pdf_to_word, name='pdf_to_words'),
    # path('tools/pdf-to-excel/', pdf_converter.pdf_to_excel, name='pdf_to_excel'),
    # path('tools/pdf-to-ppt/', pdf_converter.pdf_to_ppt, name='pdf_to_ppt'),
    # path('tools/pdf-to-images/', pdf_converter.pdf_to_images, name='pdf_to_images'),
    # path('tools/pdf-to-text/', pdf_converter.pdf_to_text, name='pdf_to_text'),
    #
    # # PDF Tools URLs
    # # Conversion tools - PDF to other formats
    # path('pdf-to-word/', pdf_to_word.pdf_to_word_home, name='pdf_to_word_home'),
    # path('pdf-to-word/convert/', pdf_to_word.convert_pdf_to_word, name='convert_pdf_to_word'),
    # path('pdf-to-word/analyze/', pdf_to_word.analyze_pdf_for_word, name='analyze_pdf_for_word'),
    # path('convert-pdf-to-word/', convert_pdf_to_word, name='convert_pdf_to_word'),
    # path('analyze-pdf/', analyze_pdf_for_word, name='analyze_pdf_for_word'),

    # path('pdf-to-excel/', pdf_to_excel.pdf_to_excel_home, name='pdf_to_excel_home'),
    # path('pdf-to-excel/convert/', pdf_to_excel.convert_pdf_to_excel, name='convert_pdf_to_excel'),
    # path('pdf-to-excel/detect/', pdf_to_excel.detect_tables_in_pdf, name='detect_tables_in_pdf'),
    #
    # path('pdf-to-powerpoint/', pdf_to_powerpoint.pdf_to_powerpoint_home, name='pdf_to_powerpoint_home'),
    # path('pdf-to-powerpoint/convert/', pdf_to_powerpoint.convert_pdf_to_powerpoint, name='convert_pdf_to_powerpoint'),
    #
    # path('pdf-to-images/', pdf_to_images.pdf_to_images_home, name='pdf_to_images_home'),
    # path('pdf-to-images/convert/', pdf_to_images.convert_pdf_to_images, name='convert_pdf_to_images'),
    #
    # path('pdf-to-text/', pdf_to_text.pdf_to_text_home, name='pdf_to_text_home'),
    # path('pdf-to-text/convert/', pdf_to_text.convert_pdf_to_text, name='convert_pdf_to_text'),
    #
    # # Conversion tools - Other formats to PDF
    # path('word-to-pdf/', office_to_pdf.word_to_pdf_home, name='word_to_pdf_home'),
    # path('word-to-pdf/convert/', office_to_pdf.convert_word_to_pdf, name='convert_word_to_pdf'),
    #
    # path('excel-to-pdf/convert/', office_to_pdf.convert_excel_to_pdf, name='convert_excel_to_pdf'),
    #
    # path('ppt-to-pdf/convert/', office_to_pdf.convert_ppt_to_pdf, name='convert_ppt_to_pdf'),
    #
    # path('image-to-pdf/', image_to_pdf.image_to_pdf_home, name='image_to_pdf_home'),
    # path('image-to-pdf/convert/', image_to_pdf.convert_images_to_pdf, name='convert_images_to_pdf'),
    #
    # path('text-to-pdf/', text_to_pdf.text_to_pdf_home, name='text_to_pdf_home'),
    # path('text-to-pdf/convert/', text_to_pdf.convert_text_to_pdf, name='convert_text_to_pdf'),
    #
    # # PDF manipulation tools
    # path('pdf-split/', pdf_split.pdf_split_home, name='pdf_split_home'),
    # path('pdf-split/process/', pdf_split.split_pdf, name='split_pdf'),
    #
    # path('pdf-compress/', pdf_compress.pdf_compress_home, name='pdf_compress_home'),
    # path('pdf-compress/process/', pdf_compress.compress_pdf, name='compress_pdf'),
    # path('pdf-compress/estimate/', pdf_compress.estimate_compression, name='estimate_compression'),
    #
    # path('pdf-rotate/', pdf_rotate.pdf_rotate_home, name='pdf_rotate_home'),
    # path('pdf-rotate/process/', pdf_rotate.rotate_pdf, name='rotate_pdf'),
    #
    # path('pdf-extract/', pdf_extract.pdf_extract_home, name='pdf_extract_home'),
    # path('pdf-extract/process/', pdf_extract.extract_pdf_pages, name='extract_pdf_pages'),
    #
    # # PDF security tools
    # path('pdf-unlock/', pdf_unlock.pdf_unlock_home, name='pdf_unlock_home'),
    # path('pdf-unlock/process/', pdf_unlock.unlock_pdf, name='unlock_pdf'),
    # path('pdf-unlock/check/', pdf_unlock.check_pdf_protection, name='check_pdf_protection'),
    #
    # path('pdf-protect/', pdf_protect.pdf_protect_home, name='pdf_protect_home'),
    # path('pdf-protect/process/', pdf_protect.protect_pdf, name='protect_pdf'),
    #
    # # PDF editing tools
    # path('pdf-annotate/', pdf_annotate.pdf_annotate_home, name='pdf_annotate_home'),
    # path('pdf-annotate/process/', pdf_annotate.annotate_pdf, name='annotate_pdf'),
    # path('pdf-annotate/get/', pdf_annotate.get_pdf_annotations, name='get_pdf_annotations'),
    #
    # path('pdf-resize/', pdf_resize.pdf_resize_home, name='pdf_resize_home'),
    # path('pdf-resize/process/', pdf_resize.resize_pdf, name='resize_pdf'),
    # path('pdf-crop/', pdf_resize.crop_pdf, name='crop_pdf'),
    #
    # path('pdf-metadata/', pdf_metadata.pdf_metadata_home, name='pdf_metadata_home'),
    # path('pdf-metadata/get/', pdf_metadata.get_pdf_metadata, name='get_pdf_metadata'),
    # path('pdf-metadata/edit/', pdf_metadata.edit_pdf_metadata, name='edit_pdf_metadata'),
    # path('pdf-metadata/remove/', pdf_metadata.remove_pdf_metadata, name='remove_pdf_metadata'),

    # Others API
    path('blog/', views.blog, name='blog'),
    path('about/', views.about, name='about'),
    path('contact', views.contact, name='contact'),
    path('terms/', views.terms, name='terms'),
    path('privacy/', views.privacy, name='privacy'),
    path('tutorials/', views.tutorials, name='tutorials'),
    path('faq/', views.faq, name='faq')
]