from django.urls import re_path
from . import consumers

websocket_urlpatterns = [
    re_path(r'ws/care-feed/(?P<category>[\w-]+)/$', consumers.CareFeedConsumer.as_asgi()),
    re_path(r'ws/quote-feed/(?P<request_id>\d+)/$', consumers.QuoteFeedConsumer.as_asgi()),
    re_path(r'ws/tracking/(?P<booking_id>\d+)/$', consumers.LocationConsumer.as_asgi()),
]
