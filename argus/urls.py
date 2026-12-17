"""Rotas do Argus Inspect."""

from django.urls import path

from argus import views as v
from argus import views_ajuda as va
from argus import views_importacao as vi

app_name = "argus"

urlpatterns = [
    path("", v.PainelView.as_view(), name="painel"),
    path("analistas/", v.AnalistaLista.as_view(), name="analistas"),
    path("analistas/novo/", v.AnalistaNovo.as_view(), name="analista_novo"),
    path("analistas/<int:pk>/editar/", v.AnalistaEditar.as_view(), name="analista_editar"),
    path("ajuda/", va.AjudaIndice.as_view(), name="ajuda"),
    path("ajuda/<slug:slug>/", va.AjudaSecao.as_view(), name="ajuda_secao"),
    path("importar/", vi.ImportarIndice.as_view(), name="importar"),
    path("importar/resultado/", vi.ImportarResultado.as_view(), name="importar_resultado"),
    path("importar/historico/", vi.ImportarHistorico.as_view(), name="importar_historico"),
    path("importar/historico/<int:pk>/", vi.ImportarResultado.as_view(), name="importar_log"),
    path("importar/<slug:tipo>/modelo/", vi.ImportarModelo.as_view(), name="importar_modelo"),
    path("importar/<slug:tipo>/enviar/", vi.ImportarEnviar.as_view(), name="importar_enviar"),
    path("importar/<slug:tipo>/painel/", vi.ImportarPainel.as_view(), name="importar_painel"),
    path("parametros/", v.ParametrosEditar.as_view(), name="parametros"),
    path("modulos/", v.ModuloLista.as_view(), name="modulos"),
    path("modulos/novo/", v.ModuloNovo.as_view(), name="modulo_novo"),
    path("modulos/<int:pk>/", v.ModuloDetalhe.as_view(), name="modulo"),
    path("modulos/<int:pk>/editar/", v.ModuloEditar.as_view(), name="modulo_editar"),
    path("projetos/", v.ProjetoLista.as_view(), name="projetos"),
    path("projetos/novo/", v.ProjetoNovo.as_view(), name="projeto_novo"),
    path("projetos/<int:pk>/", v.ProjetoDetalhe.as_view(), name="projeto"),
    path("projetos/<int:pk>/editar/", v.ProjetoEditar.as_view(), name="projeto_editar"),
    path("projetos/<int:pk>/relatorio/", v.ProjetoRelatorio.as_view(), name="projeto_relatorio"),
    path("projetos/<int:pk>/status/", v.ProjetoStatus.as_view(), name="projeto_status"),
    path("acoes/", v.AcaoLista.as_view(), name="acoes"),
    path("acoes/nova/", v.AcaoNova.as_view(), name="acao_nova"),
    path("acoes/<int:pk>/", v.AcaoDetalhe.as_view(), name="acao"),
    path("acoes/<int:pk>/editar/", v.AcaoEditar.as_view(), name="acao_editar"),
    path("acoes/<int:pk>/status/", v.AcaoTransicao.as_view(), name="acao_status"),
    path("testes/", v.TesteLista.as_view(), name="testes"),
    path("testes/<int:pk>/", v.TesteEditar.as_view(), name="teste"),
    path("testes/<int:pk>/status/", v.TesteTransicao.as_view(), name="teste_status"),
    path("pacotes/", v.PacoteLista.as_view(), name="pacotes"),
    path("pacotes/novo/", v.PacoteNovo.as_view(), name="pacote_novo"),
    path("pacotes/<int:pk>/", v.PacoteDetalhe.as_view(), name="pacote"),
    path("pacotes/<int:pk>/editar/", v.PacoteEditar.as_view(), name="pacote_editar"),
    path("pacotes/<int:pk>/status/", v.PacoteTransicao.as_view(), name="pacote_status"),
    path("inspecoes/", v.InspecaoLista.as_view(), name="inspecoes"),
    path("inspecoes/nova/", v.InspecaoNova.as_view(), name="inspecao_nova"),
    path("inspecoes/<int:pk>/", v.InspecaoDetalhe.as_view(), name="inspecao"),
    path("inspecoes/<int:pk>/editar/", v.InspecaoEditar.as_view(), name="inspecao_editar"),
    path("inspecoes/<int:pk>/revisar/", v.InspecaoRevisar.as_view(), name="inspecao_revisar"),
]
