"""Modelo de dados do Argus Inspect.

O Argus documenta o ciclo de inspeção (ação → teste → pacote → implantação)
que antes vivia numa planilha; ele não move módulos nem controla versões.
"""

import re
from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Sum
from django.db.models.functions import Lower
from django.utils import timezone

MEIA_HORA = Decimal("0.5")
REGEX_NOME_MAINFRAME = re.compile(r"^[A-Z0-9]{3,8}$")


def validar_multiplo_meia_hora(valor):
    """Horas são apontadas em frações de 0,5 h, como na regra de suspensão."""
    if valor is None:
        return
    if valor < 0 or (Decimal(valor) % MEIA_HORA) != 0:
        raise ValidationError("Informe horas em múltiplos de 0,5 (ex.: 1,5).")


class Auditoria(models.Model):
    """Quem incluiu e quando; base de todas as entidades de negócio."""

    criado_em = models.DateTimeField("incluído em", auto_now_add=True)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="incluído por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+", editable=False,
    )
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        abstract = True


# ---------------------------------------------------------------- apoio


class Configuracao(models.Model):
    """Tabela de parâmetros globais (registro único), editável em Cadastros › Parâmetros.

    Os percentuais de cobertura ficam aqui, e não no código, para que a regra do indicador
    (bolinha) mude sem nova implantação.
    """

    # "Acima de": o valor medido precisa ser maior que o mínimo (ver `cobertura_nova_ok`).
    meta_cobertura_nova = models.DecimalField(
        "cobertura mínima do código novo (%)", max_digits=5, decimal_places=2, default=Decimal("84"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Satisfatória quando a cobertura do código novo está acima deste valor.",
    )
    meta_cobertura_total = models.DecimalField(
        "cobertura mínima do código total/pré-existente (%)", max_digits=5, decimal_places=2,
        default=Decimal("74"), validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Satisfatória quando a cobertura total (pré-existente) está acima deste valor.",
    )

    class Meta:
        verbose_name = "parâmetros"
        verbose_name_plural = "parâmetros"

    def __str__(self):
        return "Parâmetros do Argus"

    @classmethod
    def obter(cls):
        configuracao, _ = cls.objects.get_or_create(pk=1)
        return configuracao

    def cobertura_nova_ok(self, valor):
        return valor is None or valor > self.meta_cobertura_nova

    def cobertura_total_ok(self, valor):
        return valor is None or valor > self.meta_cobertura_total


class Sistema(models.Model):
    """Sistema de negócio; sua sigla prefixa os nomes de módulos mainframe."""

    sigla = models.CharField(max_length=3, unique=True)
    nome = models.CharField(max_length=100)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["sigla"]

    def __str__(self):
        return f"{self.sigla} — {self.nome}"

    def clean(self):
        self.sigla = (self.sigla or "").upper()
        if not re.fullmatch(r"[A-Z0-9]{3}", self.sigla):
            raise ValidationError({"sigla": "A sigla tem exatamente 3 letras ou números."})


class Feriado(models.Model):
    """Dias sem expediente, descontados do prazo das ações (ponto facultativo não entra)."""

    class Abrangencia(models.TextChoices):
        NACIONAL = "NACIONAL", "Nacional"
        DISTRITAL = "DISTRITAL", "Distrito Federal"
        OUTRA = "OUTRA", "Outra data sem expediente"

    data = models.DateField(unique=True)
    descricao = models.CharField("descrição", max_length=120)
    abrangencia = models.CharField("abrangência", max_length=10, choices=Abrangencia.choices)

    class Meta:
        ordering = ["data"]

    def __str__(self):
        return f"{self.data:%d/%m/%Y} — {self.descricao}"


class TipoAcao(models.Model):
    """Domínio único de ações (unifica as listas de Analista e de Registro de ação)."""

    CODIGO_TESTAR = "TESTAR"

    class Escopo(models.TextChoices):
        MODULO = "MODULO", "Sobre um módulo (módulo obrigatório)"
        PROJETO = "PROJETO", "Do projeto (sem módulo)"
        AMBOS = "AMBOS", "Módulo opcional (com ou sem módulo)"

    codigo = models.CharField("código", max_length=20, unique=True)
    nome = models.CharField(max_length=40)
    escopo = models.CharField(max_length=10, choices=Escopo.choices, default=Escopo.MODULO,
                              help_text="Do projeto: nunca tem módulo (ex.: registro de mudança, teste de aceitação). Módulo opcional: o usuário escolhe; sem módulo, "
                                        "a descrição é obrigatória.")
    registra_teste = models.BooleanField("cria registro de teste", default=False,
                                         help_text="A ação nasce com um registro de teste (scripts, pendência, datas).")
    mede_cobertura = models.BooleanField("mede cobertura de código", default=False,
                                         help_text="Teste unitário: exige os percentuais de cobertura. Sem isto vale só scripts OK e pendência.")
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "tipo de ação"
        verbose_name_plural = "tipos de ação"

    def __str__(self):
        return self.nome

    @property
    def e_teste(self):
        """Só o tipo TESTAR (teste unitário de módulo) é protegido; os demais testes são configurados pelas marcas."""
        return self.codigo == self.CODIGO_TESTAR

    @property
    def e_do_projeto(self):
        return self.escopo == self.Escopo.PROJETO

    def sem_modulo(self, tem_modulo):
        """True se a ação deste tipo, com ou sem módulo informado, é uma ação do projeto (sem módulo)."""
        return self.escopo == self.Escopo.PROJETO or (self.escopo == self.Escopo.AMBOS and not tem_modulo)


class HistoricoStatus(models.Model):
    """Log único de trocas de status (ação, teste, pacote, inspeção, projeto)."""

    tipo_conteudo = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    objeto_id = models.PositiveBigIntegerField()
    objeto = GenericForeignKey("tipo_conteudo", "objeto_id")
    status_anterior = models.CharField(max_length=30, blank=True)
    status_novo = models.CharField(max_length=30)
    justificativa = models.TextField(blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    registrado_em = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-registrado_em", "-id"]
        indexes = [models.Index(fields=["tipo_conteudo", "objeto_id"])]
        verbose_name = "histórico de status"
        verbose_name_plural = "históricos de status"

    def __str__(self):
        return f"{self.status_anterior or '—'} → {self.status_novo}"


class ComHistorico(models.Model):
    """Dá acesso ao histórico de status a qualquer entidade."""

    class Meta:
        abstract = True

    @property
    def historico(self):
        tipo = ContentType.objects.get_for_model(self, for_concrete_model=True)
        return HistoricoStatus.objects.filter(tipo_conteudo=tipo, objeto_id=self.pk).select_related("usuario")

    def rotulo_status(self, codigo):
        return dict(self._meta.get_field("status").choices).get(codigo, codigo)


# ---------------------------------------------------------------- cadastros


class Analista(Auditoria):
    class NivelAcesso(models.IntegerChoices):
        TOTAL = 1, "Nível 1 — acesso total"
        SEM_CADASTRO_ANALISTAS = 2, "Nível 2 — total, exceto cadastro de analistas"
        PROPRIOS_REGISTROS = 3, "Nível 3 — consulta e edita só os próprios registros"

    class HorasDia(models.IntegerChoices):
        H4 = 4, "4 h"
        H6 = 6, "6 h"
        H8 = 8, "8 h"
        H10 = 10, "10 h"
        H12 = 12, "12 h"

    nome = models.CharField(max_length=120)
    apelido = models.CharField(max_length=60, blank=True)
    id_funcional = models.CharField("ID funcional", max_length=30, blank=True)
    cargo = models.CharField(max_length=80)
    horas_dia = models.PositiveSmallIntegerField("horas por dia", choices=HorasDia.choices, default=8)
    # Vínculo opcional e exclusivo: nem todo analista usa o Argus, nem todo usuário é analista.
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, verbose_name="usuário no Argus", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="analista",
    )
    # Só vale quando há usuário vinculado; sem vínculo o acesso é somente consulta.
    nivel_acesso = models.PositiveSmallIntegerField("nível de acesso", choices=NivelAcesso.choices,
                                                    default=NivelAcesso.PROPRIOS_REGISTROS)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.apelido or self.nome


class Plataforma(models.Model):
    """Domínio de plataformas dos módulos (mantido na Administração)."""

    nome = models.CharField(max_length=30, unique=True)
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True, help_text="Inativa não aparece nas telas de cadastro, mas preserva os módulos que já a usam.")

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "plataforma"

    def __str__(self):
        return self.nome


class Linguagem(models.Model):
    """Domínio de linguagens dos módulos (mantido na Administração).

    A marca `mainframe` liga as regras de nome do mainframe (3 a 8 letras maiúsculas/números, começando
    pela sigla de um sistema cadastrado); sem ela o nome é livre (até 60 caracteres) e o sistema é escolhido na tela.
    """

    nome = models.CharField(max_length=20, unique=True)
    mainframe = models.BooleanField("padrão mainframe", default=False,
                                    help_text="Nome de 3 a 8 letras maiúsculas ou números, iniciado pela sigla de um sistema.")
    plataforma_padrao = models.ForeignKey(Plataforma, verbose_name="plataforma sugerida", null=True, blank=True,
                                          on_delete=models.SET_NULL, related_name="+",
                                          help_text="Preenchida sozinha no cadastro do módulo quando o usuário não escolhe outra.")
    ordem = models.PositiveSmallIntegerField(default=0)
    ativo = models.BooleanField(default=True, help_text="Inativa não aparece nas telas de cadastro, mas preserva os módulos que já a usam.")

    class Meta:
        ordering = ["ordem", "nome"]
        verbose_name = "linguagem"
        verbose_name_plural = "linguagens"

    def __str__(self):
        return self.nome


class Modulo(Auditoria):
    nome = models.CharField(max_length=60, help_text="Sem espaços. COBOL/NATURAL/JCL: até 8 letras maiúsculas ou números, começando pela sigla do sistema.")
    linguagem = models.ForeignKey(Linguagem, on_delete=models.PROTECT, related_name="modulos")
    titulo = models.CharField("título", max_length=60)
    descricao = models.CharField("descrição", max_length=255, blank=True)
    plataforma = models.ForeignKey(Plataforma, on_delete=models.PROTECT, null=True, blank=True, related_name="modulos")
    sistema = models.ForeignKey(Sistema, on_delete=models.PROTECT, null=True, blank=True,
                                help_text="Nos módulos mainframe é deduzido das 3 primeiras letras do nome.")

    class Meta:
        ordering = ["nome"]
        verbose_name = "módulo"
        constraints = [models.UniqueConstraint(Lower("nome"), name="modulo_nome_unico_sem_caixa")]

    def __str__(self):
        return self.nome

    @property
    def e_mainframe(self):
        return bool(self.linguagem_id and self.linguagem.mainframe)

    def clean(self):
        nome = (self.nome or "").strip()
        if re.search(r"\s", nome):
            raise ValidationError({"nome": "O nome do módulo não pode ter espaços."})
        if self.e_mainframe:
            nome = nome.upper()
            if not REGEX_NOME_MAINFRAME.fullmatch(nome):
                raise ValidationError({"nome": "COBOL, NATURAL e JCL: de 3 a 8 caracteres, só letras maiúsculas e números."})
            sistema = Sistema.objects.filter(sigla=nome[:3]).first()
            if sistema is None:
                raise ValidationError({"nome": f"Os 3 primeiros caracteres ({nome[:3]}) não correspondem a nenhum sistema cadastrado."})
            self.sistema = sistema
        else:
            if self.sistema_id is None:
                raise ValidationError({"sistema": "Informe o sistema responsável pelo módulo."})
        # Plataforma é sugerida pela linguagem, mas pode ser trocada pelo usuário.
        if self.plataforma_id is None and self.linguagem_id:
            self.plataforma = self.linguagem.plataforma_padrao
        self.nome = nome
        if Modulo.objects.filter(nome__iexact=nome).exclude(pk=self.pk).exists():
            raise ValidationError({"nome": "Já existe um módulo com esse nome."})

    def tem_acao_registrada(self):
        return self.acoes.exclude(status=Acao.Status.INVALIDADO).exists()


class Projeto(Auditoria, ComHistorico):
    class Status(models.TextChoices):
        BACKLOG = "BACKLOG", "Backlog"
        EM_ANDAMENTO = "EM_ANDAMENTO", "Em andamento"
        SUSPENSO = "SUSPENSO", "Suspenso"
        CANCELADO = "CANCELADO", "Cancelado"
        EM_HOMOLOGACAO = "EM_HOMOLOGACAO", "Em homologação"
        HOMOLOGADO = "HOMOLOGADO", "Homologado"
        IMPLANTADO = "IMPLANTADO", "Implantado"

    class Tipo(models.TextChoices):
        CORRETIVA = "CORRETIVA", "Manutenção corretiva"
        MVP = "MVP", "Implementação de MVP"

    titulo = models.CharField("título", max_length=30)
    descricao = models.TextField("descrição", blank=True)
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    numero_identificador = models.CharField("número identificador (HU/atividade)", max_length=30)
    data_inicio = models.DateField("data de início", null=True, blank=True)
    data_prevista_conclusao = models.DateField("data prevista de conclusão", null=True, blank=True)
    data_implantacao = models.DateField("data de implantação", null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.BACKLOG)

    class Meta:
        ordering = ["-id"]
        constraints = [models.UniqueConstraint(fields=["tipo", "numero_identificador"], name="projeto_numero_unico_por_tipo")]

    def __str__(self):
        return f"#{self.pk} {self.numero_identificador} — {self.titulo}"

    def clean(self):
        if self.status == self.Status.IMPLANTADO and not self.data_implantacao:
            raise ValidationError({"data_implantacao": "Obrigatória quando o projeto está implantado."})
        if self.data_inicio and self.data_prevista_conclusao and self.data_prevista_conclusao < self.data_inicio:
            raise ValidationError({"data_prevista_conclusao": "Não pode ser anterior à data de início."})


# ---------------------------------------------------------------- ações e testes


class Acao(Auditoria, ComHistorico):
    """Unidade de trabalho de um analista por vez sobre um módulo, dentro de um projeto."""

    class Status(models.TextChoices):
        PENDENTE = "PENDENTE", "Pendente"
        EM_ANDAMENTO = "EM_ANDAMENTO", "Em andamento"
        BLOQUEADO = "BLOQUEADO", "Bloqueado"
        SUSPENSO = "SUSPENSO", "Suspenso"
        CONCLUIDO = "CONCLUIDO", "Concluído"
        CANCELADO = "CANCELADO", "Cancelado"
        INVALIDADO = "INVALIDADO", "Invalidado"

    projeto = models.ForeignKey(Projeto, on_delete=models.PROTECT, related_name="acoes")
    modulo = models.ForeignKey(Modulo, verbose_name="módulo", null=True, blank=True, on_delete=models.PROTECT, related_name="acoes",
                               help_text="Vazio nas ações do projeto (tipos com escopo “do projeto”).")
    tipo = models.ForeignKey(TipoAcao, verbose_name="ação", on_delete=models.PROTECT, related_name="acoes")
    descricao = models.TextField("o que deve ser feito", blank=True)
    analista = models.ForeignKey(Analista, null=True, blank=True, on_delete=models.PROTECT, related_name="acoes")
    horas_previstas = models.DecimalField("horas previstas", max_digits=6, decimal_places=1,
                                          validators=[validar_multiplo_meia_hora, MinValueValidator(MEIA_HORA)])
    # Cópia das horas/dia do analista no início do timebox: mudar o cadastro depois não altera prazos já dados.
    horas_dia_analista = models.PositiveSmallIntegerField("horas/dia do analista", null=True, blank=True, editable=False)
    data_inicio = models.DateTimeField("início do timebox", null=True, blank=True, editable=False)
    data_fim_prevista = models.DateField("fim previsto", null=True, blank=True, editable=False)
    data_conclusao = models.DateTimeField("data de conclusão", null=True, blank=True, editable=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDENTE, editable=False)

    class Meta:
        ordering = ["-id"]
        verbose_name = "ação"
        verbose_name_plural = "ações"
        indexes = [models.Index(fields=["projeto", "modulo"]), models.Index(fields=["status"])]

    def __str__(self):
        return f"#{self.pk} {self.tipo} {self.alvo}"

    @property
    def alvo(self):
        """O que a ação atinge: o módulo ou, nas ações do projeto, o próprio projeto (com a descrição para distinguir várias)."""
        if self.modulo_id:
            return self.modulo.nome
        return f"Projeto — {self.descricao[:40]}" if self.descricao else "Projeto"

    @property
    def horas_gastas(self):
        # Usa a anotação da listagem quando existir, evitando uma consulta por linha.
        if hasattr(self, "total_horas_gastas"):
            return self.total_horas_gastas or Decimal("0")
        return self.apontamentos.aggregate(total=Sum("horas"))["total"] or Decimal("0")

    @property
    def saldo_horas(self):
        return max(self.horas_previstas - self.horas_gastas, Decimal("0"))

    @property
    def em_atraso(self):
        """Indicador calculado, não status: timebox vencido sem conclusão."""
        return (
            self.status in (self.Status.EM_ANDAMENTO, self.Status.BLOQUEADO)
            and self.data_fim_prevista is not None
            and self.data_fim_prevista < timezone.localdate()
        )

    @property
    def editavel(self):
        return self.status not in (self.Status.CANCELADO, self.Status.INVALIDADO)

    def clean(self):
        if self.tipo_id:
            if self.tipo.e_do_projeto and self.modulo_id:
                raise ValidationError({"modulo": f"“{self.tipo}” é ação do projeto: deixe o módulo vazio."})
            if self.tipo.sem_modulo(self.modulo_id) and not self.descricao.strip():
                raise ValidationError({"descricao": "Ação sem módulo: descreva o que deve ser feito (pode haver várias do mesmo tipo)."})
            if self.tipo.escopo == TipoAcao.Escopo.MODULO and not self.modulo_id:
                sem = ", ".join(TipoAcao.objects.filter(ativo=True).exclude(escopo=TipoAcao.Escopo.MODULO).values_list("nome", flat=True))
                raise ValidationError({"modulo": f"“{self.tipo}” exige módulo." + (f" Para ação sem módulo use: {sem}." if sem else "")})
        # Projeto, módulo e tipo definem a ação; depois de iniciada, trocá-los distorce o histórico.
        if self.pk:
            original = Acao.objects.get(pk=self.pk)
            if original.status != self.Status.PENDENTE and (
                original.projeto_id != self.projeto_id or original.modulo_id != self.modulo_id or original.tipo_id != self.tipo_id
            ):
                raise ValidationError("Projeto, módulo e ação só podem ser trocados enquanto a ação está pendente.")


class Apontamento(models.Model):
    """Horas gastas por analista; a soma dá as horas gastas da ação."""

    acao = models.ForeignKey(Acao, on_delete=models.CASCADE, related_name="apontamentos")
    analista = models.ForeignKey(Analista, on_delete=models.PROTECT, related_name="apontamentos")
    horas = models.DecimalField(max_digits=5, decimal_places=1, validators=[validar_multiplo_meia_hora])
    evento = models.CharField(max_length=30, blank=True, help_text="Status que motivou o apontamento.")
    observacao = models.CharField("observação", max_length=255, blank=True)
    registrado_em = models.DateTimeField(default=timezone.now)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-registrado_em"]

    def __str__(self):
        return f"{self.analista} {self.horas} h"


class RegistroTeste(Auditoria, ComHistorico):
    """Extensão 1:1 de uma ação cujo tipo registra teste (TESTAR e os testes de aceitação/integração), criada junto com ela."""

    class Status(models.TextChoices):
        INCLUIDO = "INCLUIDO", "Incluído"
        INICIADO = "INICIADO", "Iniciado"
        EM_ANDAMENTO = "EM_ANDAMENTO", "Em andamento"
        SUSPENSO = "SUSPENSO", "Suspenso"
        CANCELADO = "CANCELADO", "Cancelado"
        CONCLUIDO = "CONCLUIDO", "Concluído"

    percentual = [MinValueValidator(0), MaxValueValidator(100)]

    acao = models.OneToOneField(Acao, verbose_name="ação de teste", on_delete=models.PROTECT, related_name="registro_teste",
                                limit_choices_to={"tipo__registra_teste": True})
    analista = models.ForeignKey(Analista, verbose_name="analista responsável", null=True, blank=True,
                                 on_delete=models.PROTECT, related_name="testes")
    data_inicio = models.DateField("data de início", null=True, blank=True)
    data_fim_prevista = models.DateField("data prevista de fim", null=True, blank=True)
    data_finalizacao = models.DateField("data de finalização", null=True, blank=True)
    horas_planejadas = models.DecimalField("horas planejadas", max_digits=6, decimal_places=1,
                                           validators=[validar_multiplo_meia_hora, MinValueValidator(MEIA_HORA)])
    scripts_codificados = models.PositiveIntegerField("scripts codificados", null=True, blank=True)
    scripts_ok = models.PositiveIntegerField("scripts OK", null=True, blank=True)
    cobertura_nova = models.DecimalField("% cobertura do código novo", max_digits=5, decimal_places=2, null=True, blank=True, validators=percentual)
    cobertura_preexistente = models.DecimalField("% cobertura do código pré-existente", max_digits=5, decimal_places=2, null=True, blank=True, validators=percentual)
    cobertura_total = models.DecimalField("% cobertura total", max_digits=5, decimal_places=2, null=True, blank=True, validators=percentual)
    data_atualizacao_cobertura = models.DateField("atualização da cobertura", null=True, blank=True, editable=False)
    pendencia = models.BooleanField("há pendência?", default=False)
    descricao_pendencia = models.CharField("descrição da pendência", max_length=255, blank=True)
    observacao = models.TextField("observação", blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INCLUIDO, editable=False)

    class Meta:
        ordering = ["-id"]
        verbose_name = "registro de teste"
        verbose_name_plural = "registros de teste"

    def __str__(self):
        return f"Teste de {self.acao.alvo} (ação #{self.acao_id})"

    def clean(self):
        erros = {}
        if self.scripts_ok is not None and self.scripts_codificados is not None and self.scripts_ok > self.scripts_codificados:
            erros["scripts_ok"] = "Não pode passar do total de scripts codificados."
        if self.status not in (self.Status.INCLUIDO, self.Status.CANCELADO):
            if not self.analista_id:
                erros["analista"] = "Obrigatório a partir do status Iniciado."
            if not self.data_inicio:
                erros["data_inicio"] = "Obrigatória a partir do status Iniciado."
        if self.status == self.Status.CONCLUIDO and not self.data_finalizacao:
            erros["data_finalizacao"] = "Obrigatória para teste concluído."
        if self.pendencia and not self.descricao_pendencia:
            erros["descricao_pendencia"] = "Descreva a pendência."
        if erros:
            raise ValidationError(erros)

    def save(self, *args, **kwargs):
        # Data de atualização da cobertura acompanha qualquer mudança nos percentuais.
        campos = ("cobertura_nova", "cobertura_preexistente", "cobertura_total")
        if self.pk:
            anterior = RegistroTeste.objects.filter(pk=self.pk).values(*campos).first() or {}
            mudou = any(anterior.get(c) != getattr(self, c) for c in campos)
        else:
            mudou = any(getattr(self, c) is not None for c in campos)
        if mudou:
            self.data_atualizacao_cobertura = timezone.localdate()
        super().save(*args, **kwargs)

    @property
    def indicador(self):
        return self.calcular_indicador()

    @property
    def mede_cobertura(self):
        return self.acao.tipo.mede_cobertura

    def calcular_indicador(self, meta=None):
        """verde = metas de cobertura atingidas, todos os scripts OK e sem pendência.

        `meta` permite reaproveitar a configuração numa listagem inteira.
        """
        if not self.mede_cobertura:
            # Teste de aceitação/integração: sem cobertura; vale scripts OK e ausência de pendência.
            if not self.scripts_codificados:
                return "sem_dados"
            return "verde" if self.scripts_ok == self.scripts_codificados and not self.pendencia else "vermelho"
        if self.cobertura_nova is None and self.cobertura_total is None:
            return "sem_dados"
        meta = meta or Configuracao.obter()
        ok = (
            meta.cobertura_nova_ok(self.cobertura_nova)
            and meta.cobertura_total_ok(self.cobertura_total)
            and (self.scripts_codificados is None or self.scripts_ok == self.scripts_codificados)
            and not self.pendencia
        )
        return "verde" if ok else "vermelho"


# ---------------------------------------------------------------- pacote e inspeção


class Pacote(Auditoria, ComHistorico):
    class Status(models.TextChoices):
        PENDENTE = "PENDENTE", "Pendente"
        IMPLANTADO = "IMPLANTADO", "Implantado"
        CANCELADO = "CANCELADO", "Cancelado"

    numero_requisicao = models.CharField("número da requisição", max_length=30, unique=True)
    sistema = models.ForeignKey(Sistema, on_delete=models.PROTECT, related_name="pacotes")
    modulos = models.ManyToManyField(Modulo, verbose_name="módulos", related_name="pacotes")
    modulo_guia = models.ForeignKey(Modulo, verbose_name="módulo guia", null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="pacotes_guiados")
    data_prevista_implantacao = models.DateField("data prevista de implantação", null=True, blank=True)
    horario_previsto_implantacao = models.TimeField("horário previsto de implantação", null=True, blank=True)
    observacao = models.TextField("observação", blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDENTE, editable=False)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        guia = f" ({self.modulo_guia})" if self.modulo_guia_id else ""
        return f"{self.numero_requisicao}{guia}"

    def clean(self):
        self.numero_requisicao = (self.numero_requisicao or "").strip()
        if self.data_prevista_implantacao and not self.horario_previsto_implantacao:
            raise ValidationError({"horario_previsto_implantacao": "Obrigatório quando há data prevista."})


class Inspecao(Auditoria, ComHistorico):
    """Visão consolidada de um módulo num projeto: junta ações, teste, pacote e responsáveis."""

    class Status(models.TextChoices):
        EM_ANDAMENTO = "EM_ANDAMENTO", "Em andamento"
        DISPONIVEL_HOMOLOGAR = "DISPONIVEL_HOMOLOGAR", "Disponível para homologar"
        EM_HOMOLOGACAO = "EM_HOMOLOGACAO", "Em homologação pelo solicitante"
        PRONTO_IMPLANTACAO = "PRONTO_IMPLANTACAO", "Item pronto para implantação"
        PENDENTE_CCM = "PENDENTE_CCM", "Pendente de aprovação pelo comitê CCM"
        IMPLANTADO = "IMPLANTADO", "Implantado em produção"

    STATUS_EXIGEM_PACOTE = {Status.PENDENTE_CCM, Status.IMPLANTADO}

    projeto = models.ForeignKey(Projeto, on_delete=models.PROTECT, related_name="inspecoes")
    modulo = models.ForeignKey(Modulo, verbose_name="módulo", on_delete=models.PROTECT, related_name="inspecoes")
    pacote = models.ForeignKey(Pacote, null=True, blank=True, on_delete=models.PROTECT, related_name="inspecoes")
    observacao = models.TextField("observações/alterações", blank=True)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.EM_ANDAMENTO, editable=False)

    class Meta:
        ordering = ["-id"]
        verbose_name = "inspeção"
        verbose_name_plural = "inspeções"
        constraints = [models.UniqueConstraint(fields=["projeto", "modulo"], name="inspecao_unica_por_projeto_modulo")]

    def __str__(self):
        return f"Inspeção {self.modulo} / projeto #{self.projeto_id}"

    def clean(self):
        if self.projeto_id and self.modulo_id:
            if not Acao.objects.filter(projeto_id=self.projeto_id, modulo_id=self.modulo_id).exclude(status=Acao.Status.INVALIDADO).exists():
                raise ValidationError({"modulo": "O módulo precisa ter ao menos uma ação registrada neste projeto."})
        if self.pacote_id and self.modulo_id and not self.pacote.modulos.filter(pk=self.modulo_id).exists():
            raise ValidationError({"pacote": "O módulo não faz parte desse pacote."})

    # As propriedades abaixo montam o "join" que substitui a linha da planilha.
    def acoes_validas(self):
        return (Acao.objects.filter(projeto_id=self.projeto_id, modulo_id=self.modulo_id)
                .exclude(status=Acao.Status.INVALIDADO).select_related("tipo", "analista"))

    @property
    def acao_desenvolvimento(self):
        return self.acoes_validas().exclude(tipo__codigo=TipoAcao.CODIGO_TESTAR).order_by("-id").first()

    @property
    def acao_teste(self):
        return self.acoes_validas().filter(tipo__codigo=TipoAcao.CODIGO_TESTAR).order_by("-id").first()

    @property
    def registro_teste(self):
        acao = self.acao_teste
        return getattr(acao, "registro_teste", None) if acao else None


class LogImportacao(models.Model):
    """Registro permanente de cada carga em lote: quem importou, quando, qual arquivo e o que aconteceu em cada linha."""

    tipo = models.CharField(max_length=20)                 # modulos | pacotes | testes | acoes
    arquivo = models.CharField("arquivo", max_length=255)
    # Nome guardado como texto para o log continuar legível se o usuário ou o projeto forem excluídos.
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    usuario_nome = models.CharField(max_length=150)
    projeto = models.ForeignKey("Projeto", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    projeto_texto = models.CharField(max_length=255, blank=True)
    data_hora = models.DateTimeField(auto_now_add=True)
    incluidos = models.PositiveIntegerField(default=0)
    ignorados = models.PositiveIntegerField(default=0)
    erros = models.PositiveIntegerField(default=0)
    detalhes = models.JSONField(default=list)              # [{"n", "descricao", "situacao", "mensagens"}]

    class Meta:
        ordering = ["-data_hora", "-id"]
        verbose_name = "log de importação"
        verbose_name_plural = "logs de importação"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.arquivo} · {self.data_hora:%d/%m/%Y %H:%M}"

    def get_tipo_display(self):
        return {"modulos": "Módulos", "pacotes": "Pacotes", "testes": "Testes", "acoes": "Ações"}.get(self.tipo, self.tipo)
