"""
WebSocket authentication that supports BOTH the web app (session cookie)
and the Flutter mobile app (JWT access token passed as a query param,
since mobile WebSocket clients don't carry Django session cookies).

IMPORTANT: this middleware must sit INSIDE (closer to the consumer than)
Channels' own AuthMiddlewareStack, so that scope['user'] has already been
resolved from the session cookie (to AnonymousUser if there isn't one)
by the time this runs. We only fall back to JWT when that didn't
authenticate anyone — i.e. wire it up as:

    AuthMiddlewareStack(JWTAuthMiddleware(URLRouter(...)))

Mobile clients connect with ?token=<access_token> appended to the ws:// URL.
"""
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth.models import AnonymousUser


class JWTAuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        user = scope.get('user', None)
        if user is None or isinstance(user, AnonymousUser) or not user.is_authenticated:
            query_string = scope.get('query_string', b'').decode()
            token = parse_qs(query_string).get('token', [None])[0]
            if token:
                scope['user'] = await self._get_user_from_token(token)
        return await self.app(scope, receive, send)

    @database_sync_to_async
    def _get_user_from_token(self, token):
        from rest_framework_simplejwt.tokens import AccessToken
        from rest_framework_simplejwt.exceptions import TokenError
        from django.contrib.auth import get_user_model

        try:
            validated = AccessToken(token)
            user_id = validated['user_id']
            return get_user_model().objects.get(pk=user_id)
        except (TokenError, Exception):
            return AnonymousUser()
