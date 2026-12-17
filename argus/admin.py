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
    """Domínio de tipos de ação. Tipo já usado por ações não pode ser excluído (só inativado)."""

    list_display = ["nome", "codigo", "escopo", "registra_teste", "mede_cobertura", "ordem", "ativo", "em_uso"]
    list_filter = ["escopo", "ativo"]
    list_editable = ["ordem"]  # "ativo" só na ficha: lá o tipo Testar é protegido
    search_fields = ["nome", "codigo"]

    @admin.display(description="ações")
    def em_uso(self, obj):
        return obj.acoes.count()

    def get_readonly_fields(self, request, obj=None):
        # O código TESTAR é usado pelas regras; trocar o código quebraria o vínculo com os testes.
        return ["codigo"] if obj else []

    def has_delete_permission(self, request, obj=None):
        return not (obj and obj.e_teste) and super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        if obj.e_teste:  # o tipo Testar é a base do teste unitário: sempre ativo, de módulo, com registro de teste e cobertura
            obj.ativo, obj.escopo, obj.registra_teste, obj.mede_cobertura = True, obj.Escopo.MODULO, True, True
        super().save_model(request, obj, form, change)


@admin.register(models.Plataforma)
class PlataformaAdmin(admin.ModelAdmin):
    list_display = ["nome", "ordem", "ativo", "em_uso"]
    list_editable = ["ordem", "ativo"]
    search_fields = ["nome"]

    @admin.display(description="módulos")
    def em_uso(self, obj):
        return obj.modulos.count()


@admin.register(models.Linguagem)
class LinguagemAdmin(admin.ModelAdmin):
    list_display = ["nome", "mainframe", "plataforma_padrao", "ordem", "ativo", "em_uso"]
    list_editable = ["ordem", "ativo"]
    list_filter = ["mainframe", "ativo"]
    search_fields = ["nome"]

    @admin.display(description="módulos")
    def em_uso(self, obj):
        return obj.modulos.count()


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
