from rest_framework import serializers
from .models import ChatRoom, Message


class MessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.CharField(source='sender.name', read_only=True)

    class Meta:
        model = Message
        fields = ['id', 'room', 'sender', 'sender_name', 'content', 'is_read', 'created_at']
        read_only_fields = ['room', 'sender', 'is_read', 'created_at']
        extra_kwargs = {'content': {'max_length': 2000, 'allow_blank': False, 'trim_whitespace': True}}


class ChatRoomSerializer(serializers.ModelSerializer):
    last_message = serializers.SerializerMethodField()
    title = serializers.SerializerMethodField()
    other_name = serializers.SerializerMethodField()

    class Meta:
        model = ChatRoom
        fields = ['id', 'booking', 'title', 'other_name', 'participants', 'last_message', 'created_at']

    def get_last_message(self, obj):
        msg = obj.last_message
        return MessageSerializer(msg).data if msg else None

    def get_title(self, obj):
        return obj.booking.care_request.title

    def get_other_name(self, obj):
        request = self.context.get('request')
        if not request:
            return ''
        other = obj.participants.exclude(pk=request.user.pk).first()
        return other.name if other else ''
