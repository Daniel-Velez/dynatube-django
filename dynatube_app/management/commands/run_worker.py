import time
from django.core.management.base import BaseCommand
from dynatube_app.queue_worker import get_queue_worker


class Command(BaseCommand):
    help = 'Ejecuta el worker de descargas de DynaTube'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS('Iniciando DynaTube Queue Worker...'))
        worker = get_queue_worker()
        worker.start()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING('Deteniendo DynaTube Queue Worker...'))
            worker.stop()
