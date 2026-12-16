"""Metas de cobertura passam a 84% (código novo) e 74% (total), "acima de"."""

from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


def ajustar_registro_existente(apps, schema_editor):
    """Só troca o registro que ainda está no padrão antigo (90/90); valores já ajustados ficam."""
    Configuracao = apps.get_model("argus", "Configuracao")
    Configuracao.objects.filter(
        meta_cobertura_nova=Decimal("90"), meta_cobertura_total=Decimal("90"),
    ).update(meta_cobertura_nova=Decimal("84"), meta_cobertura_total=Decimal("74"))


class Migration(migrations.Migration):

    dependencies = [
        ("argus", "0003_analista_nivel_acesso"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="configuracao",
            options={"verbose_name": "parâmetros", "verbose_name_plural": "parâmetros"},
        ),
        migrations.AlterField(
            model_name="configuracao",
            name="meta_cobertura_nova",
            field=models.DecimalField(
                decimal_places=2, default=Decimal("84"), max_digits=5,
                help_text="Satisfatória quando a cobertura do código novo está acima deste valor.",
                validators=[MinValueValidator(0), MaxValueValidator(100)],
                verbose_name="cobertura mínima do código novo (%)",
            ),
        ),
        migrations.AlterField(
            model_name="configuracao",
            name="meta_cobertura_total",
            field=models.DecimalField(
                decimal_places=2, default=Decimal("74"), max_digits=5,
                help_text="Satisfatória quando a cobertura total (pré-existente) está acima deste valor.",
                validators=[MinValueValidator(0), MaxValueValidator(100)],
                verbose_name="cobertura mínima do código total/pré-existente (%)",
            ),
        ),
        migrations.RunPython(ajustar_registro_existente, migrations.RunPython.noop),
    ]
