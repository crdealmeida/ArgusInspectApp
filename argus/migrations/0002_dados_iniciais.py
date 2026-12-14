"""Domínio inicial de tipos de ação (lista unificada) e configuração padrão."""

from django.db import migrations

TIPOS = [
    ("IMPLEMENTAR", "Implementar"), ("ALTERAR", "Alterar"), ("INCLUIR", "Incluir"), ("TESTAR", "Testar"),
    ("ANALISAR", "Analisar"), ("PARAMETRIZAR", "Parametrizar"), ("LIBERAR", "Liberar"), ("ACOMPANHAR", "Acompanhar"),
]


def criar(apps, schema_editor):
    TipoAcao = apps.get_model("argus", "TipoAcao")
    for ordem, (codigo, nome) in enumerate(TIPOS, start=1):
        TipoAcao.objects.get_or_create(codigo=codigo, defaults={"nome": nome, "ordem": ordem * 10})
    apps.get_model("argus", "Configuracao").objects.get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("argus", "0001_initial")]
    operations = [migrations.RunPython(criar, migrations.RunPython.noop)]
