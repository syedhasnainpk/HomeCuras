import json

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async


class ChatConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.user = self.scope['user']
        if not self.user.is_authenticated:
            await self.close()
            return

        self.room_id = self.scope['url_route']['kwargs']['room_id']
        self.group_name = f'chat_{self.room_id}'

        allowed = await self.is_participant()
        if not allowed:
            await self.close()
            return

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            content = data.get('message') if isinstance(data, dict) else None
        except (ValueError, TypeError):
            return
        if not isinstance(content, str):
            return
        content = content.strip()
        if not content or len(content) > 2000:
            return

        message = await self.save_message(content)

        await self.channel_layer.group_send(
            self.group_name,
            {
                'type': 'chat_message',
                'message': content,
                'sender_id': self.user.id,
                'sender_name': self.user.name,
                'timestamp': message['timestamp'],
                'message_id': message['id'],
            },
        )

    async def chat_message(self, event):
        await self.send(text_data=json.dumps({
            'message': event['message'],
            'sender_id': event['sender_id'],
            'sender_name': event['sender_name'],
            'timestamp': event['timestamp'],
            'message_id': event['message_id'],
        }))

    # --- DB helpers -------------------------------------------------------
    @database_sync_to_async
    def is_participant(self):
        from .models import ChatRoom
        try:
            room = ChatRoom.objects.get(pk=self.room_id)
        except ChatRoom.DoesNotExist:
            return False
        return room.participants.filter(pk=self.user.id).exists()

    @database_sync_to_async
    def save_message(self, content):
        from .models import ChatRoom, Message
        room = ChatRoom.objects.get(pk=self.room_id)
        msg = Message.objects.create(room=room, sender=self.user, content=content)
        # Notify the other participant.
        other = room.participants.exclude(pk=self.user.id).first()
        if other:
            from notifications.services import notify
            notify(
                other, 'message',
                f'New message from {self.user.name}',
                content[:120],
                f'/chat/{room.id}/',
            )
        return {'id': msg.id, 'timestamp': msg.created_at.strftime('%b %d, %I:%M %p')}
