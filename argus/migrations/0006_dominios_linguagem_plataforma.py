"""Etapa 1 de 3: cria as tabelas de domínio (Plataforma, Linguagem) com os valores atuais e as colunas novas do módulo."""

import django.db.models.deletion
from django.db import migrations, models

PLATAFORMAS = [("Alta", 10), ("Baixa estático", 20), ("Baixa não estático", 30)]
# (nome, mainframe, ordem)
LINGUAGENS = [("COBOL", True, 10), ("NATURAL", True, 20), ("JCL", True, 30), ("JAVA", False, 40), ("HTML", False, 50)]


def semear(apps, schema_editor):
    Plataforma = apps.get_model("argus", "Plataforma")
    Linguagem = apps.get_model("argus", "Linguagem")
    alta = None
    for nome, ordem in PLATAFORMAS:
        p, _ = Plataforma.objects.get_or_create(nome=nome, defaults={"ordem": ordem})
        alta = alta or p
    for nome, mainframe, ordem in LINGUAGENS:
        Linguagem.objects.get_or_create(
            nome=nome, defaults={"mainframe": mainframe, "ordem": ordem, "plataforma_padrao": alta if mainframe else None})


class Migration(migrations.Migration):
    dependencies = [("argus", "0005_log_importacao")]
    operations = [
        migrations.CreateModel(
            name="Plataforma",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nome", models.CharField(max_length=30, unique=True)),
                ("ordem", models.PositiveSmallIntegerField(default=0)),
                ("ativo", models.BooleanField(default=True, help_text="Inativa não aparece nas telas de cadastro, mas preserva os módulos que já a usam.")),
            ],
            options={"verbose_name": "plataforma", "ordering": ["ordem", "nome"]},
        ),
        migrations.CreateModel(
            name="Linguagem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nome", models.CharField(max_length=20, unique=True)),
                ("mainframe", models.BooleanField(default=False, verbose_name="padrão mainframe", help_text="Nome de 3 a 8 letras maiúsculas ou números, iniciado pela sigla de um sistema.")),
                ("ordem", models.PositiveSmallIntegerField(default=0)),
                ("ativo", models.BooleanField(default=True, help_text="Inativa não aparece nas telas de cadastro, mas preserva os módulos que já a usam.")),
                ("plataforma_padrao", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="argus.plataforma", verbose_name="plataforma sugerida", help_text="Preenchida sozinha no cadastro do módulo quando o usuário não escolhe outra.")),
            ],
            options={"verbose_name": "linguagem", "verbose_name_plural": "linguagens", "ordering": ["ordem", "nome"]},
        ),
        migrations.RunPython(semear, migrations.RunPython.noop),
        migrations.AddField("modulo", "linguagem_nova", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="argus.linguagem")),
        migrations.AddField("modulo", "plataforma_nova", models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="argus.plataforma")),
    ]
