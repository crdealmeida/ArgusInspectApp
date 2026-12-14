"""Administração: tabelas de apoio (sistemas, feriados, tipos de ação, configuração) e consultas."""

from django.contrib import admin

from argus import models


@admin.register(models.Sistema)
class SistemaAdmin(admin.ModelAdmin):
    list_display = ["sigla", "nome", "ativo"]
    search_fields = ["sigla", "nome"]


@admin.register(models.Feriado)
class FeriadoAdmin(admin.ModelAdmin):
    list_display = ["data", "descricao", "abrangencia"]
    list_filter = ["abrangencia"]
    date_hierarchy = "data"


@admin.register(models.TipoAcao)
class TipoAcaoAdmin(admin.ModelAdmin):
    list_display = ["nome", "codigo", "ordem", "ativo"]
    list_editable = ["ordem", "ativo"]

    def get_readonly_fields(self, request, obj=None):
        # O código TESTAR é usado pelas regras; trocar o código quebraria o vínculo com os testes.
        return ["codigo"] if obj else []


@admin.register(models.Configuracao)
class ConfiguracaoAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not models.Configuracao.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(models.HistoricoStatus)
class HistoricoStatusAdmin(admin.ModelAdmin):
    list_display = ["registrado_em", "tipo_conteudo", "objeto_id", "status_anterior", "status_novo", "usuario"]
    list_filter = ["tipo_conteudo"]

    def has_change_permission(self, request, obj=None):
        return False  # log é imutável

    def has_delete_permission(self, request, obj=None):
        return False


for modelo in (models.Analista, models.Modulo, models.Projeto, models.Acao, models.Apontamento,
               models.RegistroTeste, models.Pacote, models.Inspecao):
    admin.site.register(modelo)
