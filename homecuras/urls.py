from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from django.views.generic import RedirectView

urlpatterns = [
    path('admin/', admin.site.urls),

    # HTML views
    path('accounts/', include('accounts.urls')),
    path('care/', include('care.urls')),
    path('payments/', include('payments.urls')),
    path('chat/', include('chat.urls')),
    path('notifications/', include('notifications.urls')),

    # REST API
    path('api/accounts/', include('accounts.api_urls')),
    path('api/care/', include('care.api_urls')),
    path('api/payments/', include('payments.api_urls')),
    path('api/chat/', include('chat.api_urls')),
    path('api/notifications/', include('notifications.api_urls')),

    path('', RedirectView.as_view(url='/care/dashboard/', permanent=False)),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Serve static files (admin CSS/JS/icons, etc.) in dev — needed because
# daphne (unlike `manage.py runserver`) doesn't auto-serve them.
if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()
