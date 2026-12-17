"""Telas da importação em lote (regras e validações em servicos/importacao.py).

Módulos e pacotes são gravados logo após o envio. Testes e ações passam antes pelo painel de
vínculo de analista, onde o usuário confere as linhas e escolhe quem responde por cada uma.
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.views import View
from django.views.generic import ListView, TemplateView

from argus.acesso import INCLUIR, perfil_da_requisicao
from argus.models import Analista, LogImportacao, Projeto
from argus.servicos import importacao
from argus.views import Acesso

CHAVE_PENDENTE = "argus_importacao"          # carga lida, aguardando o painel (testes e ações)
CHAVE_RESULTADO = "argus_importacao_resultado"
COLUNAS_PAINEL = {"testes": (("status", "Status"), ("horas", "Horas")), "acoes": (("tipo", "Ação"), ("horas", "Horas"))}


class ImportarIndice(LoginRequiredMixin, TemplateView):
    """Lista só as importações que o nível de acesso do usuário permite (quem inclui registros)."""

    template_name = "argus/importar.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.permitidas = [e for e in importacao.ENTIDADES.values() if perfil_da_requisicao(request).pode(e.recurso, INCLUIR)]
            if not self.permitidas:
                messages.error(request, "Seu nível de acesso não permite importar dados.")
                return redirect("argus:painel")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(entidades=self.permitidas, **kwargs)


class ImportacaoDoTipo(Acesso):
    """Base das telas de um tipo (`<tipo>` na URL): resolve a entidade e exige permissão de incluir."""

    operacao = INCLUIR

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.entidade = importacao.ENTIDADES.get(kwargs.get("tipo"))
        if self.entidade is None:
            raise Http404
        self.recurso = self.entidade.recurso


class ImportarModelo(ImportacaoDoTipo, View):
    def get(self, request, tipo):
        if request.GET.get("formato") == "csv":
            resposta = HttpResponse(importacao.gerar_modelo_csv(self.entidade), content_type="text/csv; charset=utf-8")
            resposta["Content-Disposition"] = f'attachment; filename="modelo_{tipo}.csv"'
            return resposta
        resposta = HttpResponse(importacao.gerar_modelo_xlsx(self.entidade),
                                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resposta["Content-Disposition"] = f'attachment; filename="modelo_{tipo}.xlsx"'
        return resposta


def _guardar_resultado(request, entidade, arquivo, itens, projeto=None):
    """Grava o log permanente da carga (usuário, data/hora, arquivo, projeto, linhas) e guarda seu id para a tela de resultado."""
    contagem = {s: sum(1 for i in itens if i["situacao"] == s) for s in ("criado", "ignorado", "erro")}
    log = LogImportacao.objects.create(
        tipo=entidade.slug, arquivo=arquivo[:255], usuario=request.user, usuario_nome=request.user.get_full_name() or request.user.get_username(),
        projeto=projeto, projeto_texto=f"{projeto.numero_identificador} — {projeto.titulo}"[:255] if projeto else "",
        incluidos=contagem["criado"], ignorados=contagem["ignorado"], erros=contagem["erro"], detalhes=itens,
    )
    request.session[CHAVE_RESULTADO] = log.pk
    request.session.pop(CHAVE_PENDENTE, None)


class ImportarEnviar(ImportacaoDoTipo, View):
    def post(self, request, tipo):
        arquivo = request.FILES.get("arquivo")
        if arquivo is None:
            messages.error(request, "Escolha o arquivo (.xlsx ou .csv) para importar.")
            return redirect("argus:importar")
        try:
            linhas = importacao.ler_arquivo(arquivo, self.entidade)
        except importacao.ErroImportacao as exc:
            messages.error(request, str(exc))
            return redirect("argus:importar")
        if self.entidade.vincula_analista:
            request.session[CHAVE_PENDENTE] = {"tipo": tipo, "arquivo": arquivo.name, "linhas": linhas}
            return redirect("argus:importar_painel", tipo=tipo)
        _guardar_resultado(request, self.entidade, arquivo.name, importacao.gravar(self.entidade, linhas, request.user))
        return redirect("argus:importar_resultado")


class ImportarPainel(ImportacaoDoTipo, TemplateView):
    """Painel de vínculo de analista: confere as linhas lidas e atribui o analista antes de gravar."""

    template_name = "argus/importar_painel.html"

    def pendente(self):
        dados = self.request.session.get(CHAVE_PENDENTE)
        return dados if dados and dados.get("tipo") == self.entidade.slug else None

    def get(self, request, *args, **kwargs):
        if self.pendente() is None:
            messages.info(request, "Não há carga aguardando vínculo de analista. Envie o arquivo novamente.")
            return redirect("argus:importar")
        return super().get(request, *args, **kwargs)

    def escolhas_do_formulario(self, ativos):
        """{nº da linha: pk do analista} a partir dos selects; ignora valores fora dos analistas ativos."""
        escolhas = {}
        for chave, valor in self.request.POST.items():
            if chave.startswith("analista_") and valor.isdigit() and int(valor) in ativos:
                escolhas[int(chave.removeprefix("analista_"))] = int(valor)
        return escolhas

    def projeto_do_formulario(self):
        """Projeto escolhido no painel (vale para a carga inteira); None se vazio ou inexistente."""
        valor = self.request.POST.get("projeto", "")
        return Projeto.objects.filter(pk=int(valor)).first() if valor.isdigit() else None

    def post(self, request, *args, **kwargs):
        pendente = self.pendente()
        if pendente is None:
            return redirect("argus:importar")
        acao = request.POST.get("acao")
        if acao == "cancelar":
            request.session.pop(CHAVE_PENDENTE, None)
            messages.info(request, "Importação cancelada; nada foi gravado.")
            return redirect("argus:importar")
        ativos = set(Analista.objects.filter(ativo=True).values_list("pk", flat=True))
        escolhas = self.escolhas_do_formulario(ativos)
        projeto = self.projeto_do_formulario()
        if acao == "aplicar":  # "mesmo analista para todas": só preenche; a gravação é outro clique
            todos = request.POST.get("todos", "")
            if todos.isdigit() and int(todos) in ativos:
                substituir = bool(request.POST.get("substituir"))
                for linha in pendente["linhas"]:
                    if substituir or linha["n"] not in escolhas:
                        escolhas[linha["n"]] = int(todos)
            return self.render_to_response(self.get_context_data(escolhas=escolhas, projeto=projeto))
        if projeto is None:  # a gravação nunca adivinha o projeto
            messages.error(request, "Escolha o projeto antes de importar.")
            return self.render_to_response(self.get_context_data(escolhas=escolhas))
        itens = importacao.gravar(self.entidade, pendente["linhas"], request.user, escolhas=escolhas, projeto=projeto)
        _guardar_resultado(request, self.entidade, pendente["arquivo"], itens, projeto)
        return redirect("argus:importar_resultado")

    def get_context_data(self, escolhas=None, projeto=None, **kwargs):
        pendente = self.pendente()
        escolhas = escolhas or {}
        linhas = []
        for linha, analise in importacao.analisar(self.entidade, pendente["linhas"], escolhas=escolhas, projeto=projeto):
            escolhido = escolhas.get(linha["n"]) or analise.dados.get("analista_id")
            linhas.append({
                "n": linha["n"], "descricao": importacao.descrever(self.entidade, linha["v"]), "situacao": analise.situacao,
                "mensagens": analise.mensagens, "avisos": analise.avisos, "escolhido": escolhido,
                "extra": [linha["v"].get(chave, "") for chave, _ in COLUNAS_PAINEL[self.entidade.slug]],
            })
        contagem = {s: sum(1 for x in linhas if x["situacao"] == s) for s in ("novo", "existe", "erro")}
        return super().get_context_data(
            entidade=self.entidade, arquivo=pendente["arquivo"], projeto=projeto,
            projetos=Projeto.objects.order_by("numero_identificador"), linhas=linhas, contagem=contagem,
            colunas_extra=[titulo for _, titulo in COLUNAS_PAINEL[self.entidade.slug]],
            analistas=Analista.objects.filter(ativo=True).order_by("nome"), **kwargs,
        )


class ImportarResultado(Acesso, TemplateView):
    """Resultado da carga recém-gravada (lido do log) ou, com <pk>, de uma carga antiga do histórico."""

    recurso, operacao = "importacao", INCLUIR
    template_name = "argus/importar_resultado.html"

    def get(self, request, *args, **kwargs):
        pk = kwargs.get("pk") or request.session.get(CHAVE_RESULTADO)
        self.log = LogImportacao.objects.filter(pk=pk).first() if pk else None
        if self.log is None:
            return redirect("argus:importar")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        log = self.log
        contagem = {"criado": log.incluidos, "ignorado": log.ignorados, "erro": log.erros}
        return super().get_context_data(log=log, itens=log.detalhes, contagem=contagem, **kwargs)


class ImportarHistorico(Acesso, ListView):
    """Histórico das cargas (quem, quando, arquivo), da mais recente para a mais antiga."""

    recurso, operacao = "importacao", INCLUIR
    template_name = "argus/importar_historico.html"
    context_object_name = "logs"

    def get_queryset(self):
        return LogImportacao.objects.defer("detalhes")[:300]
