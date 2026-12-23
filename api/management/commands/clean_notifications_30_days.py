from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from api.models import CircuitNotification


class Command(BaseCommand):
    help = 'Elimina todas las notificaciones con una antigüedad mayor a 30 días'

    def handle(self, *args, **options):
        cutoff_date = timezone.now() - timedelta(days=30)
        deleted_count, _ = CircuitNotification.objects.filter(created_at__lt=cutoff_date).delete()

        self.stdout.write(
            self.style.SUCCESS(
                f'Limpieza completada. Se eliminaron {deleted_count} notificaciones más antiguas a 30 días.'
            )
        )
