"""Etapa 3 de 3: troca as colunas de texto do módulo pelas chaves de domínio."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("argus", "0007_copiar_dominios_modulo")]
    operations = [
        migrations.RemoveField("modulo", "linguagem"),
        migrations.RemoveField("modulo", "plataforma"),
        migrations.RenameField("modulo", "linguagem_nova", "linguagem"),
        migrations.RenameField("modulo", "plataforma_nova", "plataforma"),
        migrations.AlterField("modulo", "linguagem", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="modulos", to="argus.linguagem")),
        migrations.AlterField("modulo", "plataforma", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="modulos", to="argus.plataforma")),
    ]
