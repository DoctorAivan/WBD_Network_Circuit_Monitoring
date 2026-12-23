from django.urls import re_path
from api.consumers import CircuitNotificationConsumer

websocket_urlpatterns = [
    re_path(r"^ws/circuits/notifications/$", CircuitNotificationConsumer.as_asgi()),
]
