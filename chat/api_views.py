from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from .models import ChatRoom, Message
from .serializers import ChatRoomSerializer, MessageSerializer


class ChatRoomListAPIView(generics.ListAPIView):
    serializer_class = ChatRoomSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return self.request.user.chat_rooms.all()


class MessageListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = MessageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        room_id = self.kwargs['room_id']
        return Message.objects.filter(
            room_id=room_id, room__participants=self.request.user
        ).select_related('sender')

    def perform_create(self, serializer):
        room = generics.get_object_or_404(
            ChatRoom, pk=self.kwargs['room_id'], participants=self.request.user
        )
        serializer.save(sender=self.request.user, room=room)
