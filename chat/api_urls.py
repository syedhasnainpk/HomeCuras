from django.urls import path
from . import api_views

urlpatterns = [
    path('rooms/', api_views.ChatRoomListAPIView.as_view(), name='api-chat-rooms'),
    path('rooms/start/', api_views.StartChatRoomAPIView.as_view(), name='api-chat-start'),
    path('rooms/<int:room_id>/messages/', api_views.MessageListCreateAPIView.as_view(), name='api-chat-messages'),
]
