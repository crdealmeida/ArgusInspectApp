"""Etapa 2 de 3: copia linguagem e plataforma (texto) dos módulos existentes para as chaves das tabelas de domínio."""

from django.db import migrations

PLATAFORMA_POR_CODIGO = {"ALTA": "Alta", "BAIXA_ESTATICO": "Baixa estático", "BAIXA_NAO_ESTATICO": "Baixa não estático"}


def copiar(apps, schema_editor):
    Modulo = apps.get_model("argus", "Modulo")
    Linguagem = apps.get_model("argus", "Linguagem")
    Plataforma = apps.get_model("argus", "Plataforma")
    linguagens = {x.nome: x for x in Linguagem.objects.all()}
    plataformas = {x.nome: x for x in Plataforma.objects.all()}
    for m in Modulo.objects.all():
        m.linguagem_nova = linguagens.get(m.linguagem) or Linguagem.objects.get_or_create(nome=m.linguagem)[0]
        nome_plataforma = PLATAFORMA_POR_CODIGO.get(m.plataforma)
        m.plataforma_nova = plataformas.get(nome_plataforma) if nome_plataforma else None
        m.save(update_fields=["linguagem_nova", "plataforma_nova"])


class Migration(migrations.Migration):
    dependencies = [("argus", "0006_dominios_linguagem_plataforma")]
    operations = [migrations.RunPython(copiar, migrations.RunPython.noop)]
