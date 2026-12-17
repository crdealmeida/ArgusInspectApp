"""Tipos de ação que não dependem de um módulo passam a aceitá-lo como opcional (só relaxa a regra anterior)."""

from django.db import migrations


def aplicar(apps, schema_editor):
    apps.get_model("argus", "TipoAcao").objects.filter(codigo__in=["ANALISAR", "PARAMETRIZAR", "LIBERAR", "ACOMPANHAR"]).update(escopo="AMBOS")


class Migration(migrations.Migration):
    dependencies = [("argus", "0011_escopo_modulo_opcional")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
