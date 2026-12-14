"""Prepara um banco recém-migrado: perfis de acesso, configuração e feriados.

Pode ser executado de novo sem duplicar nada (usado pelos instaladores).
"""

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.utils import timezone

from argus.models import Configuracao
from argus.servicos.feriados import carregar_feriados

MODELOS = ["analista", "modulo", "projeto", "acao", "apontamento", "registroteste", "pacote", "inspecao",
           "historicostatus", "sistema", "feriado", "tipoacao", "configuracao"]

# Gestor: tudo. Analista: opera o dia a dia (ações, testes, inspeções). Consulta: só leitura.
PERFIS = {
    "Gestor": {m: ["view", "add", "change", "delete"] for m in MODELOS},
    "Analista": {
        **{m: ["view"] for m in MODELOS},
        "modulo": ["view", "add", "change"],
        "acao": ["view", "add", "change"],
        "apontamento": ["view", "add"],
        "registroteste": ["view", "change"],
        "pacote": ["view", "add", "change"],
        "inspecao": ["view", "add", "change"],
        "historicostatus": ["view", "add"],
    },
    "Consulta": {m: ["view"] for m in MODELOS},
}


class Command(BaseCommand):
    help = "Cria perfis de acesso, configuração padrão e carga de feriados."

    def handle(self, *args, **opcoes):
        for nome, regras in PERFIS.items():
            grupo, _ = Group.objects.get_or_create(name=nome)
            codigos = [f"{acao}_{modelo}" for modelo, acoes in regras.items() for acao in acoes]
            grupo.permissions.set(Permission.objects.filter(content_type__app_label="argus", codename__in=codigos))
            self.stdout.write(f"Perfil {nome}: {grupo.permissions.count()} permissões")
        Configuracao.obter()
        ano = timezone.localdate().year
        novos = carregar_feriados(ano - 1, ano + 10)
        self.stdout.write(self.style.SUCCESS(f"Argus inicializado. Feriados novos: {novos}."))
