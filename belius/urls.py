from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Belius Store — Administration"
admin.site.site_title = "Belius Store"

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/", include("store.urls")),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
