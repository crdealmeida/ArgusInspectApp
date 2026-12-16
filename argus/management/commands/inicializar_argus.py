"""Prepara um banco recém-migrado: configuração padrão e feriados.

Pode ser executado de novo sem duplicar nada (usado pelos instaladores).
O acesso às telas é definido pelo nível do analista vinculado ao usuário (argus/acesso.py),
não por grupos do Django.
"""

from django.core.management.base import BaseCommand
from django.utils import timezone

from argus.models import Configuracao
from argus.servicos.feriados import carregar_feriados


class Command(BaseCommand):
    help = "Cria a configuração padrão e carrega os feriados."

    def handle(self, *args, **opcoes):
        Configuracao.obter()
        ano = timezone.localdate().year
        novos = carregar_feriados(ano - 1, ano + 10)
        self.stdout.write(self.style.SUCCESS(f"Argus inicializado. Feriados novos: {novos}."))
