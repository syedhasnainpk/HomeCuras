from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from care.models import Booking
from .models import ChatRoom, Message
from .serializers import ChatRoomSerializer, MessageSerializer
from .views import get_or_create_room


class ChatRoomListAPIView(generics.ListAPIView):
    serializer_class = ChatRoomSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return self.request.user.chat_rooms.all()


class StartChatRoomAPIView(APIView):
    """POST {booking_id} -> {id, ...} — creates the room if needed and
    returns it, so the app can open ws/chat/<id>/ right after."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            booking = generics.get_object_or_404(Booking, pk=int(request.data.get('booking_id')))
        except (TypeError, ValueError):
            return Response({'error': 'booking_id is required.'}, status=400)
        is_party = request.user in (booking.care_request.receiver, booking.carer.user)
        if not is_party:
            return Response({'error': 'Access denied.'}, status=status.HTTP_403_FORBIDDEN)
        if booking.status in ('rejected', 'cancelled'):
            return Response({'error': 'This booking is closed, so chat is unavailable.'}, status=400)

        room = get_or_create_room(booking)
        return Response(ChatRoomSerializer(room, context={'request': request}).data)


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
        msg = serializer.save(sender=self.request.user, room=room)
        # Same side effects as a websocket message: live broadcast + notification.
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        from notifications.services import notify
        layer = get_channel_layer()
        if layer:
            async_to_sync(layer.group_send)(f'chat_{room.id}', {
                'type': 'chat_message', 'message': msg.content, 'sender_id': self.request.user.id,
                'sender_name': self.request.user.name,
                'timestamp': msg.created_at.strftime('%b %d, %I:%M %p'), 'message_id': msg.id,
            })
        other = room.participants.exclude(pk=self.request.user.pk).first()
        if other:
            notify(other, 'message', f'New message from {self.request.user.name}', msg.content[:120], f'/chat/{room.id}/')
