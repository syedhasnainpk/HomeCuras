from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView
from . import api_views

urlpatterns = [
    path('register/', api_views.RegisterAPIView.as_view(), name='api-register'),
    path('login/', api_views.LoginAPIView.as_view(), name='api-login'),
    path('token/refresh/', TokenRefreshView.as_view(), name='token-refresh'),
    path('me/', api_views.MeAPIView.as_view(), name='api-me'),
    path('mobile-login-link/', api_views.MobileLoginLinkAPIView.as_view(), name='api-mobile-login-link'),
]
