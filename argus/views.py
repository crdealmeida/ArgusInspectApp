"""Telas do Argus Inspect.

As views só orquestram: regras de status ficam em servicos/status.py e
validações de cadastro nos modelos/formulários.
"""

import csv
import io
from collections import Counter

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, TemplateView, UpdateView

from argus import forms
from argus.acesso import ALTERAR, EXCLUIR, INCLUIR, VER, perfil_da_requisicao  # noqa: F401
from argus.models import (
    Acao, Analista, Configuracao, Inspecao, Linguagem, Modulo, Pacote, Projeto, RegistroTeste, Sistema, TipoAcao,
)
from argus.servicos import graficos, relatorio
from argus.servicos import status as servico

POR_PAGINA = 50


class Acesso(LoginRequiredMixin):
    """Exige login e o nível de acesso do analista vinculado (regras em argus/acesso.py).

    Views de edição de um registro também checam o vínculo do registro (nível 3).
    """

    recurso = ""
    operacao = VER

    @property
    def perfil(self):
        return perfil_da_requisicao(self.request)

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not self.perfil.pode(self.recurso, self.operacao):
            return self.negar()
        try:
            return super().dispatch(request, *args, **kwargs)
        except PermissionDenied:
            return self.negar()

    def negar(self):
        messages.error(self.request, "Seu nível de acesso não permite esta operação.")
        return redirect("argus:painel")

    def checar_edicao(self, objeto):
        if not self.perfil.pode_editar(self.recurso, objeto):
            raise PermissionDenied

    def get_object(self, queryset=None):
        objeto = super().get_object(queryset)
        if self.operacao == ALTERAR:
            self.checar_edicao(objeto)
        return objeto

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        objeto = getattr(self, "object", None)
        if objeto is not None and objeto.pk and self.recurso:
            # Templates usam para mostrar/ocultar botões e formulários de edição do registro.
            contexto["pode_editar"] = self.perfil.pode_editar(self.recurso, objeto)
        return contexto


class CriacaoComAutor(Acesso, CreateView):
    """Cria registro guardando o usuário que incluiu."""

    template_name = "argus/form.html"
    titulo = ""

    def form_valid(self, form):
        form.instance.criado_por = self.request.user
        messages.success(self.request, f"{self.model._meta.verbose_name.capitalize()} incluído(a).")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        return super().get_context_data(titulo=self.titulo, **kwargs)


class EdicaoSimples(Acesso, UpdateView):
    template_name = "argus/form.html"
    titulo = ""

    def form_valid(self, form):
        messages.success(self.request, "Alterações gravadas.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        return super().get_context_data(titulo=f"{self.titulo} — {self.object}", **kwargs)


def _executar(request, funcao, *args, **kwargs):
    """Roda uma transição e converte ValidationError em mensagem na tela."""
    try:
        funcao(*args, **kwargs)
    except ValidationError as erro:
        for texto in erro.messages:
            messages.error(request, texto)
        return False
    messages.success(request, "Status atualizado.")
    return True


# ---------------------------------------------------------------- painel


class PainelView(LoginRequiredMixin, TemplateView):
    template_name = "argus/painel.html"

    def get_template_names(self):
        # Sem vínculo com analista: painel enxuto só com o que ele pode consultar.
        if perfil_da_requisicao(self.request).sem_vinculo:
            return ["argus/painel_consulta.html"]
        return [self.template_name]

    def projeto_filtrado(self):
        """Projeto escolhido no filtro (?projeto=id); id inválido ou inexistente vale como 'todos'."""
        bruto = self.request.GET.get("projeto", "")
        return Projeto.objects.filter(pk=bruto).first() if bruto.isdigit() else None

    def get_context_data(self, **kwargs):
        hoje = timezone.localdate()
        projeto = self.projeto_filtrado()
        acoes = Acao.objects.all()
        inspecoes_qs, testes = Inspecao.objects.all(), RegistroTeste.objects.all()
        pacotes_qs = Pacote.objects.filter(status=Pacote.Status.PENDENTE, data_prevista_implantacao__gte=hoje)
        if projeto:
            acoes, inspecoes_qs = acoes.filter(projeto=projeto), inspecoes_qs.filter(projeto=projeto)
            testes, pacotes_qs = testes.filter(acao__projeto=projeto), pacotes_qs.filter(inspecoes__projeto=projeto).distinct()
        acoes_ativas = acoes.filter(status__in=[Acao.Status.EM_ANDAMENTO, Acao.Status.BLOQUEADO])
        atrasadas = (acoes_ativas.filter(data_fim_prevista__lt=hoje)
                     .select_related("modulo", "tipo", "analista", "projeto").order_by("data_fim_prevista"))
        por_status = Counter(dict(acoes.values_list("status").annotate(n=Count("id"))))
        inspecoes = Counter(dict(inspecoes_qs.values_list("status").annotate(n=Count("id"))))
        testes = testes.exclude(status=RegistroTeste.Status.CANCELADO)
        config = Configuracao.obter()
        indicadores = Counter(t.calcular_indicador(config) for t in testes)
        pacotes = pacotes_qs.order_by("data_prevista_implantacao", "horario_previsto_implantacao")[:8]
        return super().get_context_data(
            projetos=Projeto.objects.order_by("numero_identificador"), projeto_sel=projeto,
            filtro_qs=f"&projeto={projeto.pk}" if projeto else "",
            graficos=graficos.montar(projeto) if projeto else None,
            acoes_status=[(s.label, por_status.get(s.value, 0), s.value) for s in Acao.Status],
            atrasadas=atrasadas[:10], total_atrasadas=atrasadas.count(),
            inspecoes_status=[(s.label, inspecoes.get(s.value, 0), s.value) for s in Inspecao.Status],
            indicadores=indicadores, pacotes=pacotes, **kwargs,
        )


# ---------------------------------------------------------------- analistas e módulos


class AnalistaLista(Acesso, ListView):
    recurso, operacao = "analista", VER
    model = Analista
    template_name = "argus/analista_lista.html"
    paginate_by = POR_PAGINA

    def get_queryset(self):
        qs = Analista.objects.select_related("usuario")
        if termo := self.request.GET.get("q", "").strip():
            # Fora do nível 1 a busca é só por nome, para não expor dados restritos do cadastro.
            filtro = Q(nome__icontains=termo)
            if self.perfil.pode("analista", ALTERAR):
                filtro |= Q(apelido__icontains=termo) | Q(id_funcional__icontains=termo)
            qs = qs.filter(filtro)
        return qs


class AnalistaNovo(CriacaoComAutor):
    recurso, operacao = "analista", INCLUIR
    model, form_class, titulo = Analista, forms.AnalistaForm, "Novo analista"

    def get_success_url(self):
        return reverse("argus:analistas")


class AnalistaEditar(EdicaoSimples):
    recurso, operacao = "analista", ALTERAR
    model, form_class, titulo = Analista, forms.AnalistaForm, "Editar analista"

    def get_success_url(self):
        return reverse("argus:analistas")


class ParametrosEditar(Acesso, UpdateView):
    """Tabela de parâmetros (registro único): consulta para todos os níveis, edição só no nível 1."""

    recurso, operacao = "parametro", VER
    form_class = forms.ParametrosForm
    template_name = "argus/parametros.html"

    def get_object(self, queryset=None):
        return Configuracao.obter()

    def post(self, request, *args, **kwargs):
        if not self.perfil.pode("parametro", ALTERAR):
            return self.negar()
        return super().post(request, *args, **kwargs)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if not self.perfil.pode("parametro", ALTERAR):
            for campo in form.fields.values():
                campo.disabled = True
        return form

    def form_valid(self, form):
        messages.success(self.request, "Parâmetros gravados.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("argus:parametros")

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["pode_editar"] = self.perfil.pode("parametro", ALTERAR)
        return contexto


class ModuloLista(Acesso, ListView):
    recurso, operacao = "modulo", VER
    model = Modulo
    template_name = "argus/modulo_lista.html"
    paginate_by = POR_PAGINA

    def get_queryset(self):
        qs = Modulo.objects.select_related("sistema", "linguagem", "plataforma").annotate(n_acoes=Count("acoes", distinct=True))
        g = self.request.GET
        if termo := g.get("q", "").strip():
            qs = qs.filter(Q(nome__icontains=termo) | Q(titulo__icontains=termo))
        if g.get("linguagem"):
            qs = qs.filter(linguagem_id=g["linguagem"]) if g["linguagem"].isdigit() else qs
        if g.get("sistema"):
            qs = qs.filter(sistema_id=g["sistema"])
        return qs

    def get_context_data(self, **kwargs):
        return super().get_context_data(linguagens=Linguagem.objects.all(), sistemas=Sistema.objects.all(), **kwargs)


class ModuloNovo(CriacaoComAutor):
    recurso, operacao = "modulo", INCLUIR
    model, form_class, titulo = Modulo, forms.ModuloForm, "Incluir módulo"

    def get_success_url(self):
        return reverse("argus:modulo", args=[self.object.pk])


class ModuloEditar(EdicaoSimples):
    recurso, operacao = "modulo", ALTERAR
    model, form_class, titulo = Modulo, forms.ModuloForm, "Editar módulo"

    def get_success_url(self):
        return reverse("argus:modulo", args=[self.object.pk])


class ModuloDetalhe(Acesso, DetailView):
    recurso, operacao = "modulo", VER
    model = Modulo
    template_name = "argus/modulo_detalhe.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            acoes=self.object.acoes.select_related("tipo", "analista", "projeto"),
            pacotes=self.object.pacotes.all(), inspecoes=self.object.inspecoes.select_related("projeto", "pacote"),
            **kwargs,
        )


# ---------------------------------------------------------------- projetos


class ProjetoLista(Acesso, ListView):
    recurso, operacao = "projeto", VER
    model = Projeto
    template_name = "argus/projeto_lista.html"
    paginate_by = POR_PAGINA

    def get_queryset(self):
        qs = Projeto.objects.annotate(n_acoes=Count("acoes", distinct=True), n_inspecoes=Count("inspecoes", distinct=True))
        g = self.request.GET
        if termo := g.get("q", "").strip():
            qs = qs.filter(Q(titulo__icontains=termo) | Q(numero_identificador__icontains=termo))
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        return qs

    def get_context_data(self, **kwargs):
        return super().get_context_data(status_opcoes=Projeto.Status.choices, **kwargs)


class ProjetoNovo(CriacaoComAutor):
    recurso, operacao = "projeto", INCLUIR
    model, form_class, titulo = Projeto, forms.ProjetoForm, "Novo projeto"

    def form_valid(self, form):
        resposta = super().form_valid(form)
        servico.registrar_historico(self.object, "", self.object.status, self.request.user, "Inclusão")
        return resposta

    def get_success_url(self):
        return reverse("argus:projeto", args=[self.object.pk])


class ProjetoEditar(EdicaoSimples):
    recurso, operacao = "projeto", ALTERAR
    model, form_class, titulo = Projeto, forms.ProjetoForm, "Editar projeto"

    def get_success_url(self):
        return reverse("argus:projeto", args=[self.object.pk])


class ProjetoDetalhe(Acesso, DetailView):
    recurso, operacao = "projeto", VER
    model = Projeto
    template_name = "argus/projeto_detalhe.html"

    def get_context_data(self, **kwargs):
        acoes = (self.object.acoes.select_related("modulo", "tipo", "analista")
                 .annotate(total_horas_gastas=Sum("apontamentos__horas")))
        return super().get_context_data(
            acoes=acoes, inspecoes=self.object.inspecoes.select_related("modulo", "pacote"),
            acoes_projeto=acoes.filter(modulo__isnull=True).exclude(status=Acao.Status.INVALIDADO),
            form_status=forms.StatusProjetoForm(initial={"status": self.object.status}), **kwargs,
        )


class ProjetoRelatorio(Acesso, View):
    """Gera o PDF de apoio do projeto aberto; consulta, então vale para quem vê projetos."""

    recurso, operacao = "projeto", VER

    def get(self, request, pk):
        projeto = get_object_or_404(Projeto, pk=pk)
        dados = relatorio.coletar(projeto)
        return FileResponse(io.BytesIO(relatorio.gerar_pdf(dados)), as_attachment=True,
                            filename=relatorio.nome_arquivo(projeto, dados.gerado_em), content_type="application/pdf")


class ProjetoStatus(Acesso, View):
    recurso, operacao = "projeto", ALTERAR

    def post(self, request, pk):
        projeto = get_object_or_404(Projeto, pk=pk)
        self.checar_edicao(projeto)
        form = forms.StatusProjetoForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            _executar(request, servico.alterar_status_projeto, projeto, d["status"], request.user,
                      d["justificativa"], d["data_implantacao"])
        return redirect("argus:projeto", pk=pk)


# ---------------------------------------------------------------- ações


def _acoes_anotadas():
    return (Acao.objects.select_related("projeto", "modulo", "tipo", "analista")
            .annotate(total_horas_gastas=Sum("apontamentos__horas")))


class AcaoLista(Acesso, ListView):
    recurso, operacao = "acao", VER
    model = Acao
    template_name = "argus/acao_lista.html"
    paginate_by = POR_PAGINA

    def get_queryset(self):
        qs = _acoes_anotadas()
        g = self.request.GET
        if termo := g.get("q", "").strip():
            qs = qs.filter(Q(modulo__nome__icontains=termo) | Q(descricao__icontains=termo))
        for campo in ("status", "projeto", "analista", "tipo"):
            if g.get(campo):
                qs = qs.filter(**{f"{campo}_id" if campo != "status" else "status": g[campo]})
        if g.get("meus"):
            qs = qs.filter(self.perfil.filtro_proprios("acao"))
        if g.get("atraso"):
            qs = qs.filter(status__in=[Acao.Status.EM_ANDAMENTO, Acao.Status.BLOQUEADO],
                           data_fim_prevista__lt=timezone.localdate())
        return qs

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            status_opcoes=Acao.Status.choices, projetos=Projeto.objects.all(),
            analistas=Analista.objects.all(), tipos=TipoAcao.objects.all(), **kwargs,
        )


class AcaoNova(Acesso, CreateView):
    recurso, operacao = "acao", INCLUIR
    model, form_class = Acao, forms.AcaoForm
    template_name = "argus/form.html"

    def get_initial(self):
        # Permite abrir o formulário já com projeto/módulo vindos de outra tela.
        return {k: self.request.GET[k] for k in ("projeto", "modulo") if self.request.GET.get(k)}

    def form_valid(self, form):
        self.object = servico.criar_acao(form.save(commit=False), self.request.user)
        messages.success(self.request, "Ação registrada como Pendente.")
        return redirect("argus:acao", pk=self.object.pk)

    def get_context_data(self, **kwargs):
        return super().get_context_data(titulo="Registrar ação", **kwargs)


class AcaoEditar(EdicaoSimples):
    recurso, operacao = "acao", ALTERAR
    model, form_class, titulo = Acao, forms.AcaoForm, "Editar ação"

    @transaction.atomic
    def form_valid(self, form):
        self.object = form.save()
        servico.sincronizar_registro_teste(self.object, self.request.user)
        servico.recalcular_prazo_se_ativa(self.object)
        messages.success(self.request, "Ação atualizada.")
        return redirect("argus:acao", pk=self.object.pk)


class AcaoDetalhe(Acesso, DetailView):
    recurso, operacao = "acao", VER
    template_name = "argus/acao_detalhe.html"

    def get_queryset(self):
        return _acoes_anotadas()

    def get_context_data(self, **kwargs):
        acao = self.object
        form_transicao = None
        if servico.destinos_acao(acao) and self.perfil.pode_editar("acao", acao):
            form_transicao = forms.TransicaoAcaoForm(acao, initial={"analista": acao.analista_id})
            if self.perfil.nivel == 3:
                del form_transicao.fields["analista"]  # o responsável será ele mesmo
        return super().get_context_data(
            form_transicao=form_transicao,
            apontamentos=acao.apontamentos.select_related("analista", "registrado_por"),
            teste=getattr(acao, "registro_teste", None) if acao.tipo.e_teste else None,
            **kwargs,
        )


class AcaoTransicao(Acesso, View):
    recurso, operacao = "acao", ALTERAR

    def post(self, request, pk):
        acao = get_object_or_404(Acao, pk=pk)
        self.checar_edicao(acao)
        form = forms.TransicaoAcaoForm(acao, request.POST)
        if form.is_valid():
            d = form.cleaned_data
            analista = d["analista"]
            if self.perfil.nivel == 3:
                # Nível 3 só atua em nome próprio: ao iniciar/retomar, o responsável é ele mesmo.
                analista = self.perfil.analista if d["status"] == Acao.Status.EM_ANDAMENTO else None
            _executar(request, servico.alterar_status_acao, acao, d["status"], request.user,
                      justificativa=d["justificativa"], horas=d["horas"], analista=analista)
        else:
            messages.error(request, "Verifique os dados da mudança de status.")
        return redirect("argus:acao", pk=pk)


# ---------------------------------------------------------------- testes


class TesteLista(Acesso, ListView):
    recurso, operacao = "teste", VER
    model = RegistroTeste
    template_name = "argus/teste_lista.html"
    paginate_by = POR_PAGINA

    def get_queryset(self):
        qs = RegistroTeste.objects.select_related("acao__modulo", "acao__projeto", "analista")
        g = self.request.GET
        if g.get("meus"):
            qs = qs.filter(self.perfil.filtro_proprios("teste"))
        if termo := g.get("q", "").strip():
            qs = qs.filter(Q(acao__modulo__nome__icontains=termo) | Q(acao__descricao__icontains=termo))
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        return qs

    def get_context_data(self, **kwargs):
        return super().get_context_data(status_opcoes=RegistroTeste.Status.choices, **kwargs)


class TesteEditar(Acesso, UpdateView):
    """Detalhe do teste: todos que consultam veem; só quem pode editar grava (POST)."""

    recurso, operacao = "teste", VER
    model, form_class = RegistroTeste, forms.RegistroTesteForm
    template_name = "argus/teste_detalhe.html"

    def post(self, request, *args, **kwargs):
        self.checar_edicao(self.get_object())
        return super().post(request, *args, **kwargs)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if not self.perfil.pode_editar("teste", self.object):
            for campo in form.fields.values():
                campo.disabled = True
        return form

    def get_context_data(self, **kwargs):
        teste = self.object
        editar = self.perfil.pode_editar("teste", teste)
        return super().get_context_data(
            form_transicao=forms.TransicaoTesteForm(teste) if servico.destinos_teste(teste) and editar else None, **kwargs)

    def form_valid(self, form):
        messages.success(self.request, "Registro de teste atualizado.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("argus:teste", args=[self.object.pk])


class TesteTransicao(Acesso, View):
    recurso, operacao = "teste", ALTERAR

    def post(self, request, pk):
        teste = get_object_or_404(RegistroTeste, pk=pk)
        self.checar_edicao(teste)
        form = forms.TransicaoTesteForm(teste, request.POST)
        if form.is_valid():
            d = form.cleaned_data
            _executar(request, servico.alterar_status_teste, teste, d["status"], request.user,
                      justificativa=d["justificativa"], analista=d["analista"])
        return redirect("argus:teste", pk=pk)


# ---------------------------------------------------------------- pacotes


class PacoteLista(Acesso, ListView):
    recurso, operacao = "pacote", VER
    model = Pacote
    template_name = "argus/pacote_lista.html"
    paginate_by = POR_PAGINA

    def get_queryset(self):
        qs = Pacote.objects.select_related("sistema", "modulo_guia").annotate(n_modulos=Count("modulos"))
        g = self.request.GET
        if termo := g.get("q", "").strip():
            qs = qs.filter(Q(numero_requisicao__icontains=termo) | Q(modulos__nome__icontains=termo)).distinct()
        if g.get("status"):
            qs = qs.filter(status=g["status"])
        return qs

    def get_context_data(self, **kwargs):
        return super().get_context_data(status_opcoes=Pacote.Status.choices, **kwargs)


class PacoteNovo(CriacaoComAutor):
    recurso, operacao = "pacote", INCLUIR
    model, form_class, titulo = Pacote, forms.PacoteForm, "Novo pacote"

    def form_valid(self, form):
        resposta = super().form_valid(form)
        servico.registrar_historico(self.object, "", self.object.status, self.request.user, "Inclusão")
        return resposta

    def get_success_url(self):
        return reverse("argus:pacote", args=[self.object.pk])


class PacoteEditar(EdicaoSimples):
    recurso, operacao = "pacote", ALTERAR
    model, form_class, titulo = Pacote, forms.PacoteForm, "Editar pacote"

    def get_success_url(self):
        return reverse("argus:pacote", args=[self.object.pk])


class PacoteDetalhe(Acesso, DetailView):
    recurso, operacao = "pacote", VER
    model = Pacote
    template_name = "argus/pacote_detalhe.html"

    def get_context_data(self, **kwargs):
        destinos = servico.TRANSICOES_PACOTE.get(self.object.status)
        return super().get_context_data(
            modulos=self.object.modulos.select_related("sistema"),
            inspecoes=self.object.inspecoes.select_related("modulo", "projeto"),
            form_transicao=forms.TransicaoPacoteForm(self.object) if destinos else None, **kwargs,
        )


class PacoteTransicao(Acesso, View):
    recurso, operacao = "pacote", ALTERAR

    def post(self, request, pk):
        pacote = get_object_or_404(Pacote, pk=pk)
        self.checar_edicao(pacote)
        form = forms.TransicaoPacoteForm(pacote, request.POST)
        if form.is_valid():
            _executar(request, servico.alterar_status_pacote, pacote, form.cleaned_data["status"],
                      request.user, form.cleaned_data["justificativa"])
        return redirect("argus:pacote", pk=pk)


# ---------------------------------------------------------------- inspeções


def montar_linha(inspecao, config):
    """Uma linha equivalente à da planilha antiga, montada a partir das entidades."""
    dev, teste_acao = inspecao.acao_desenvolvimento, inspecao.acao_teste
    teste = getattr(teste_acao, "registro_teste", None) if teste_acao else None
    return {
        "inspecao": inspecao,
        "analista": dev.analista if dev else None,
        "acao_dev": dev,
        "testador": (teste.analista if teste and teste.analista_id else (teste_acao.analista if teste_acao else None)),
        "teste": teste,
        "indicador": teste.calcular_indicador(config) if teste else "sem_dados",
    }


class InspecaoLista(Acesso, ListView):
    recurso, operacao = "inspecao", VER
    model = Inspecao
    template_name = "argus/inspecao_lista.html"
    paginate_by = POR_PAGINA

    def get_queryset(self):
        qs = Inspecao.objects.select_related("modulo__sistema", "projeto", "pacote__modulo_guia")
        g = self.request.GET
        if termo := g.get("q", "").strip():
            qs = qs.filter(Q(modulo__nome__icontains=termo) | Q(pacote__numero_requisicao__icontains=termo)
                           | Q(observacao__icontains=termo))
        for campo in ("status", "projeto"):
            if g.get(campo):
                qs = qs.filter(**{"status" if campo == "status" else "projeto_id": g[campo]})
        return qs

    def get(self, request, *args, **kwargs):
        if request.GET.get("formato") == "csv":
            return self.exportar_csv()
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        config = Configuracao.obter()
        contexto["linhas"] = [montar_linha(i, config) for i in contexto["object_list"]]
        contexto["status_opcoes"] = Inspecao.Status.choices
        contexto["projetos"] = Projeto.objects.all()
        # Com um projeto filtrado, mostra também o trabalho dele que não é de módulo (RDM, testes de aceitação/integração).
        projeto_id = self.request.GET.get("projeto", "")
        if projeto_id.isdigit():
            contexto["acoes_projeto"] = (Acao.objects.filter(projeto_id=projeto_id, modulo__isnull=True)
                                         .exclude(status=Acao.Status.INVALIDADO).select_related("tipo", "analista").order_by("tipo__ordem", "id"))
        return contexto

    def exportar_csv(self):
        """CSV com ; e BOM para abrir direto no Excel em português."""
        resposta = HttpResponse(content_type="text/csv; charset=utf-8")
        resposta["Content-Disposition"] = f'attachment; filename="inspecoes_{timezone.localdate():%Y%m%d}.csv"'
        resposta.write("﻿")
        escritor = csv.writer(resposta, delimiter=";")
        escritor.writerow(["Módulo", "Analista", "Testador", "Pacote", "Status", "ID Requisição", "Tipo",
                           "Início alteração", "Conclusão dos testes", "Data atualização % cob", "Indicador",
                           "% Cob. total", "% Cob. novo", "% Cob. pré-existente", "Pendência?", "Testes OK",
                           "Total testes", "Projeto", "Observações"])
        config = Configuracao.obter()

        def fmt(dia):
            return dia.strftime("%d/%m/%Y") if dia else ""

        for inspecao in self.get_queryset():
            linha = montar_linha(inspecao, config)
            t, p, dev = linha["teste"], inspecao.pacote, linha["acao_dev"]
            escritor.writerow([
                inspecao.modulo.nome, linha["analista"] or "", linha["testador"] or "",
                (p.modulo_guia.nome if p and p.modulo_guia_id else ""), inspecao.get_status_display(),
                p.numero_requisicao if p else "", inspecao.modulo.linguagem,
                fmt(timezone.localtime(dev.data_inicio).date() if dev and dev.data_inicio else None),
                fmt(t.data_finalizacao if t else None), fmt(t.data_atualizacao_cobertura if t else None),
                linha["indicador"], t.cobertura_total if t else "", t.cobertura_nova if t else "",
                t.cobertura_preexistente if t else "", ("Sim" if t and t.pendencia else ""),
                t.scripts_ok if t else "", t.scripts_codificados if t else "", inspecao.projeto, inspecao.observacao,
            ])
        return resposta


class InspecaoNova(CriacaoComAutor):
    recurso, operacao = "inspecao", INCLUIR
    model, form_class, titulo = Inspecao, forms.InspecaoForm, "Nova inspeção"

    def get_initial(self):
        return {k: self.request.GET[k] for k in ("projeto", "modulo") if self.request.GET.get(k)}

    def form_valid(self, form):
        resposta = super().form_valid(form)
        servico.registrar_historico(self.object, "", self.object.status, self.request.user, "Inclusão")
        return resposta

    def get_success_url(self):
        return reverse("argus:inspecao", args=[self.object.pk])


class InspecaoEditar(EdicaoSimples):
    recurso, operacao = "inspecao", ALTERAR
    model, form_class, titulo = Inspecao, forms.InspecaoForm, "Editar inspeção"

    def get_success_url(self):
        return reverse("argus:inspecao", args=[self.object.pk])


class InspecaoDetalhe(Acesso, DetailView):
    recurso, operacao = "inspecao", VER
    model = Inspecao
    template_name = "argus/inspecao_detalhe.html"

    def get_context_data(self, **kwargs):
        linha = montar_linha(self.object, Configuracao.obter())
        acoes = self.object.acoes_validas().annotate(total_horas_gastas=Sum("apontamentos__horas"))
        return super().get_context_data(linha=linha, acoes=acoes,
                                        form_revisar=forms.RevisarInspecaoForm(initial={"status": self.object.status}),
                                        **kwargs)


class InspecaoRevisar(Acesso, View):
    recurso, operacao = "inspecao", ALTERAR

    def post(self, request, pk):
        inspecao = get_object_or_404(Inspecao, pk=pk)
        self.checar_edicao(inspecao)
        form = forms.RevisarInspecaoForm(request.POST)
        if form.is_valid():
            _executar(request, servico.alterar_status_inspecao, inspecao, form.cleaned_data["status"],
                      request.user, form.cleaned_data["justificativa"])
        return redirect("argus:inspecao", pk=pk)
