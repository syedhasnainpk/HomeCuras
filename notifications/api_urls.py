from django.urls import path
from . import api_views

urlpatterns = [
    path('', api_views.NotificationListAPIView.as_view(), name='api-notif-list'),
    path('unread-count/', api_views.UnreadCountAPIView.as_view(), name='api-notif-unread'),
    path('<int:pk>/read/', api_views.MarkReadAPIView.as_view(), name='api-notif-read'),
    path('read-all/', api_views.MarkAllReadAPIView.as_view(), name='api-notif-read-all'),
]
