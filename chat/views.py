from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views import View
from django.views.generic import ListView

from care.models import Booking
from .models import ChatRoom


def get_or_create_room(booking):
    room, created = ChatRoom.objects.get_or_create(booking=booking)
    if created:
        room.participants.add(booking.care_request.receiver, booking.carer.user)
    return room


class StartChatView(LoginRequiredMixin, View):
    """Open (creating if needed) the chat room for a booking."""
    def get(self, request, booking_id):
        booking = get_object_or_404(Booking, pk=booking_id)
        is_party = request.user in (booking.care_request.receiver, booking.carer.user)
        if not is_party:
            messages.error(request, 'Access denied.')
            return redirect('care:dashboard')
        if booking.status in ('rejected', 'cancelled'):
            messages.error(request, 'This booking is closed, so chat is unavailable.')
            return redirect('care:dashboard')
        room = get_or_create_room(booking)
        return redirect('chat:room', room_id=room.id)


class ChatRoomView(LoginRequiredMixin, View):
    template_name = 'chat/room.html'

    def get(self, request, room_id):
        room = get_object_or_404(ChatRoom, pk=room_id)
        if not room.participants.filter(pk=request.user.id).exists():
            messages.error(request, 'Access denied.')
            return redirect('chat:inbox')

        # Mark incoming messages as read.
        room.messages.exclude(sender=request.user).filter(is_read=False).update(is_read=True)

        other = room.participants.exclude(pk=request.user.id).first()
        return render(request, self.template_name, {
            'room': room,
            'messages_list': room.messages.select_related('sender'),
            'other_user': other,
            'booking': room.booking,
        })


class InboxView(LoginRequiredMixin, ListView):
    template_name = 'chat/inbox.html'
    context_object_name = 'rooms'

    def get_queryset(self):
        return (
            self.request.user.chat_rooms
            .select_related('booking', 'booking__care_request')
            .prefetch_related('participants', 'messages')
        )
