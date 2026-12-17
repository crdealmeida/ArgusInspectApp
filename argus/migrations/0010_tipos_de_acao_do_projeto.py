"""Marca o tipo TESTAR e cadastra os tipos de ação do projeto (sem módulo) previstos para registro de mudança e testes amplos."""

from django.db import migrations

# (código, nome, registra_teste, ordem)
NOVOS = [("REGISTRAR_RDM", "Registrar RDM", False, 90), ("TESTAR_ACEITACAO", "Testar aceitação", True, 100),
         ("TESTAR_INTEGRACAO", "Testar integração", True, 110)]


def aplicar(apps, schema_editor):
    TipoAcao = apps.get_model("argus", "TipoAcao")
    TipoAcao.objects.filter(codigo="TESTAR").update(registra_teste=True, mede_cobertura=True)
    for codigo, nome, registra, ordem in NOVOS:
        TipoAcao.objects.get_or_create(codigo=codigo, defaults={"nome": nome, "escopo": "PROJETO", "registra_teste": registra, "ordem": ordem})


class Migration(migrations.Migration):
    dependencies = [("argus", "0009_acoes_do_projeto")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
