import os
from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'homecuras.settings')

# Initialise Django ASGI app early so apps are loaded before importing
# anything that touches the ORM (e.g. Channels auth middleware / consumers).
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.auth import AuthMiddlewareStack
from channels.security.websocket import AllowedHostsOriginValidator
from homecuras.jwt_ws_auth import JWTAuthMiddleware
import chat.routing
import care.routing

application = ProtocolTypeRouter({
    'http': django_asgi_app,
    # Session auth runs first (web browser clients); JWTAuthMiddleware then
    # fills in scope['user'] from a ?token= query param for anyone it left
    # anonymous (the Flutter mobile app, which has no session cookie).
    'websocket': AllowedHostsOriginValidator(
        AuthMiddlewareStack(
            JWTAuthMiddleware(
                URLRouter(chat.routing.websocket_urlpatterns + care.routing.websocket_urlpatterns)
            )
        )
    ),
})
