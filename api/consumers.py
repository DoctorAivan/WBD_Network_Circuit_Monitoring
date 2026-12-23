import json
from channels.generic.websocket import AsyncWebsocketConsumer


class CircuitNotificationConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        await self.channel_layer.group_add(
            "circuit_notifications",
            self.channel_name,
        )
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(
            "circuit_notifications",
            self.channel_name,
        )

    async def send_circuit_notification(self, event):
        payload = event.get("payload", {})
        await self.send(text_data=json.dumps(payload))
