"""Formulários das telas do Argus (cadastros e transições de status)."""

from django import forms
from django.db.models import Exists, OuterRef, Q

from argus.models import (
    Acao, Analista, Configuracao, Inspecao, Linguagem, Modulo, Pacote, Plataforma, Projeto, RegistroTeste, Sistema, TipoAcao,
)
from argus.servicos.status import TRANSICOES_PACOTE, destinos_acao, destinos_teste


class EstiloBootstrap:
    """Aplica as classes do Bootstrap a todos os campos, sem repetir em cada formulário."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            widget = campo.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                widget.attrs.setdefault("class", "form-select")
            else:
                widget.attrs.setdefault("class", "form-control")


DATA = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
HORA = forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
HORAS = forms.NumberInput(attrs={"step": "0.5", "min": "0"})


class AnalistaForm(EstiloBootstrap, forms.ModelForm):
    class Meta:
        model = Analista
        fields = ["nome", "apelido", "id_funcional", "cargo", "horas_dia", "usuario", "nivel_acesso", "ativo"]
        help_texts = {
            "usuario": "Sem usuário vinculado, a pessoa só consulta inspeções e ações.",
            "nivel_acesso": "1: tudo · 2: tudo menos o cadastro de analistas · 3: consulta e edita só os próprios registros.",
        }


class ParametrosForm(EstiloBootstrap, forms.ModelForm):
    class Meta:
        model = Configuracao
        fields = ["meta_cobertura_nova", "meta_cobertura_total"]
        widgets = {c: forms.NumberInput(attrs={"step": "0.01", "min": "0", "max": "100"})
                   for c in fields}


class SelectLinguagem(forms.Select):
    """Leva a cada opção as regras da linguagem (padrão mainframe, plataforma sugerida) para o script da tela."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcao = super().create_option(name, value, label, selected, index, subindex, attrs)
        linguagem = getattr(value, "instance", None)
        if linguagem is not None:
            opcao["attrs"]["data-mainframe"] = "1" if linguagem.mainframe else "0"
            opcao["attrs"]["data-plataforma"] = str(linguagem.plataforma_padrao_id or "")
        return opcao


def _ativos_ou_atual(modelo, atual_id):
    """Só os itens ativos do domínio, mais o já gravado no registro (mesmo inativo) para ele não perder o valor ao editar."""
    return modelo.objects.filter(Q(ativo=True) | Q(pk=atual_id))


class ModuloForm(EstiloBootstrap, forms.ModelForm):
    class Meta:
        model = Modulo
        fields = ["nome", "linguagem", "sistema", "plataforma", "titulo", "descricao"]
        widgets = {"linguagem": SelectLinguagem}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["linguagem"].queryset = _ativos_ou_atual(Linguagem, self.instance.linguagem_id)
        self.fields["plataforma"].queryset = _ativos_ou_atual(Plataforma, self.instance.plataforma_id)
        self.fields["sistema"].queryset = Sistema.objects.filter(ativo=True)
        self.fields["nome"].widget.attrs["autocomplete"] = "off"


class ProjetoForm(EstiloBootstrap, forms.ModelForm):
    class Meta:
        model = Projeto
        fields = ["titulo", "tipo", "numero_identificador", "descricao", "data_inicio",
                  "data_prevista_conclusao", "data_implantacao"]
        widgets = {"data_inicio": DATA, "data_prevista_conclusao": DATA, "data_implantacao": DATA,
                   "descricao": forms.Textarea(attrs={"rows": 3})}


class StatusProjetoForm(EstiloBootstrap, forms.Form):
    status = forms.ChoiceField(choices=Projeto.Status.choices)
    data_implantacao = forms.DateField(label="Data de implantação", required=False, widget=DATA)
    justificativa = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))


class AcaoForm(EstiloBootstrap, forms.ModelForm):
    class Meta:
        model = Acao
        fields = ["projeto", "modulo", "tipo", "descricao", "horas_previstas", "analista"]
        widgets = {"descricao": forms.Textarea(attrs={"rows": 3}), "horas_previstas": HORAS}
        help_texts = {"analista": "Opcional na inclusão; obrigatório ao iniciar."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tipo"].queryset = _ativos_ou_atual(TipoAcao, self.instance.tipo_id)
        self.fields["modulo"].required = False  # ações do projeto não têm módulo; a regra por tipo está em Acao.clean
        self.fields["modulo"].help_text = "Vazio nas ações do projeto (ex.: Registrar RDM, Testar aceitação)."
        self.fields["analista"].queryset = Analista.objects.filter(ativo=True)
        self.fields["projeto"].queryset = Projeto.objects.exclude(status__in=[Projeto.Status.CANCELADO, Projeto.Status.IMPLANTADO])
        if self.instance.pk:
            if self.instance.status != Acao.Status.PENDENTE:
                for nome in ("projeto", "modulo", "tipo"):
                    self.fields[nome].disabled = True
                self.fields["projeto"].queryset = Projeto.objects.all()
            # Analista muda pelas transições, para o histórico e o apontamento ficarem coerentes.
            self.fields["analista"].disabled = self.instance.status != Acao.Status.PENDENTE


class TransicaoAcaoForm(EstiloBootstrap, forms.Form):
    status = forms.ChoiceField(label="Novo status")
    analista = forms.ModelChoiceField(queryset=Analista.objects.filter(ativo=True), required=False,
                                      help_text="Ao iniciar/retomar: quem vai executar. Na suspensão: novo responsável (opcional).")
    horas = forms.DecimalField(label="Horas gastas desde o último apontamento", required=False, min_value=0,
                               decimal_places=1, widget=HORAS,
                               help_text="Obrigatório ao concluir, bloquear ou suspender (múltiplos de 0,5).")
    justificativa = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}),
                                    help_text="Obrigatória para bloquear, suspender, cancelar, invalidar ou reabrir.")

    def __init__(self, acao, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [(s, Acao.Status(s).label) for s in Acao.Status.values if s in destinos_acao(acao)]


class RegistroTesteForm(EstiloBootstrap, forms.ModelForm):
    CAMPOS_COBERTURA = ("cobertura_nova", "cobertura_preexistente", "cobertura_total")

    class Meta:
        model = RegistroTeste
        fields = ["analista", "data_inicio", "data_fim_prevista", "data_finalizacao", "horas_planejadas",
                  "scripts_codificados", "scripts_ok", "cobertura_nova", "cobertura_preexistente", "cobertura_total",
                  "pendencia", "descricao_pendencia", "observacao"]
        widgets = {"data_inicio": DATA, "data_fim_prevista": DATA, "data_finalizacao": DATA, "horas_planejadas": HORAS,
                   "observacao": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Testes de aceitação/integração não medem cobertura de código: os percentuais nem aparecem.
        if self.instance.pk and not self.instance.mede_cobertura:
            for campo in self.CAMPOS_COBERTURA:
                del self.fields[campo]


class TransicaoTesteForm(EstiloBootstrap, forms.Form):
    status = forms.ChoiceField(label="Novo status")
    analista = forms.ModelChoiceField(label="Analista responsável", queryset=Analista.objects.filter(ativo=True), required=False)
    justificativa = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}),
                                    help_text="Obrigatória para suspender ou cancelar.")

    def __init__(self, teste, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].choices = [(s, RegistroTeste.Status(s).label) for s in RegistroTeste.Status.values if s in destinos_teste(teste)]
        self.fields["analista"].initial = teste.analista_id or teste.acao.analista_id


def modulos_com_acao():
    """Só entra em pacote módulo que já teve ação registrada (a ação nasce antes do pacote)."""
    acoes = Acao.objects.filter(modulo=OuterRef("pk")).exclude(status=Acao.Status.INVALIDADO)
    return Modulo.objects.filter(Exists(acoes))


class PacoteForm(EstiloBootstrap, forms.ModelForm):
    class Meta:
        model = Pacote
        fields = ["numero_requisicao", "sistema", "modulos", "modulo_guia", "data_prevista_implantacao",
                  "horario_previsto_implantacao", "observacao"]
        widgets = {"modulos": forms.SelectMultiple(attrs={"size": 10}), "data_prevista_implantacao": DATA,
                   "horario_previsto_implantacao": HORA, "observacao": forms.Textarea(attrs={"rows": 2})}
        help_texts = {"modulos": "Só aparecem módulos com ação registrada. Use Ctrl para selecionar vários."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sistema"].queryset = Sistema.objects.filter(ativo=True)
        qs = modulos_com_acao()
        if self.instance.pk:  # mantém visíveis os já vinculados
            qs = (qs | self.instance.modulos.all()).distinct()
        self.fields["modulos"].queryset = qs
        self.fields["modulo_guia"].queryset = qs

    def clean(self):
        dados = super().clean()
        modulos = dados.get("modulos")
        guia = dados.get("modulo_guia")
        if not modulos:
            self.add_error("modulos", "O pacote precisa de pelo menos um módulo.")
        elif guia and guia not in modulos:
            self.add_error("modulo_guia", "O módulo guia precisa estar entre os módulos do pacote.")
        return dados


class TransicaoPacoteForm(EstiloBootstrap, forms.Form):
    status = forms.ChoiceField(label="Novo status")
    justificativa = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, pacote, *args, **kwargs):
        super().__init__(*args, **kwargs)
        destinos = TRANSICOES_PACOTE.get(pacote.status, set())
        self.fields["status"].choices = [(s, Pacote.Status(s).label) for s in Pacote.Status.values if s in destinos]


class InspecaoForm(EstiloBootstrap, forms.ModelForm):
    class Meta:
        model = Inspecao
        fields = ["projeto", "modulo", "pacote", "observacao"]
        widgets = {"observacao": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["modulo"].queryset = modulos_com_acao()
        self.fields["pacote"].queryset = Pacote.objects.exclude(status=Pacote.Status.CANCELADO)
        if self.instance.pk:
            self.fields["projeto"].disabled = True
            self.fields["modulo"].disabled = True
            self.fields["pacote"].queryset = Pacote.objects.filter(modulos=self.instance.modulo_id)


class RevisarInspecaoForm(EstiloBootstrap, forms.Form):
    status = forms.ChoiceField(label="Novo status", choices=Inspecao.Status.choices)
    justificativa = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}),
                                    help_text="Obrigatória para retroceder no fluxo.")
