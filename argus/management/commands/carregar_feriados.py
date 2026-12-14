"""Carrega feriados nacionais e do DF num intervalo de anos (idempotente)."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from argus.servicos.feriados import carregar_feriados


class Command(BaseCommand):
    help = "Carrega feriados nacionais e do Distrito Federal (sem pontos facultativos)."

    def add_arguments(self, parser):
        ano = timezone.localdate().year
        parser.add_argument("--de", type=int, default=ano - 1)
        parser.add_argument("--ate", type=int, default=ano + 10)

    def handle(self, *args, **opcoes):
        criados = carregar_feriados(opcoes["de"], opcoes["ate"])
        self.stdout.write(self.style.SUCCESS(f"Feriados de {opcoes['de']} a {opcoes['ate']}: {criados} novos."))
