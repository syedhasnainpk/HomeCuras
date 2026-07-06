from django.urls import path
from . import views

app_name = 'chat'

urlpatterns = [
    path('', views.InboxView.as_view(), name='inbox'),
    path('start/<int:booking_id>/', views.StartChatView.as_view(), name='start'),
    path('<int:room_id>/', views.ChatRoomView.as_view(), name='room'),
]
