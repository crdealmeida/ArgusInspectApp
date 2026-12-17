"""Testes das regras de negócio do Argus (rodar com: python manage.py test argus)."""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from argus.forms import PacoteForm
from argus.models import Acao, Analista, Feriado, Inspecao, Linguagem, LogImportacao, Modulo, Plataforma, Pacote, Projeto, RegistroTeste, Sistema, TipoAcao
from argus.servicos import status as servico
from argus.servicos.feriados import calcular_pascoa, carregar_feriados
from argus.servicos.prazo import calcular_fim_previsto

A = Acao.Status


def lg(nome):
    """Linguagem do domínio (semeada pela migração 0006) pelo nome."""
    return Linguagem.objects.get(nome=nome)


class BaseArgus(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_superuser("admin", "a@a.com", "senha-forte-123")
        cls.sistema = Sistema.objects.create(sigla="SYS", nome="Sistema")
        cls.analista = Analista.objects.create(nome="Maria", cargo="Analista", horas_dia=8)
        cls.outro = Analista.objects.create(nome="João", cargo="Analista", horas_dia=4)
        cls.projeto = Projeto.objects.create(titulo="P", tipo=Projeto.Tipo.MVP, numero_identificador="HU1")
        cls.modulo = Modulo.objects.create(nome="SYS2583", linguagem=lg("COBOL"), titulo="Mod", sistema=cls.sistema)
        cls.alterar = TipoAcao.objects.get(codigo="ALTERAR")
        cls.testar = TipoAcao.objects.get(codigo="TESTAR")

    def nova_acao(self, tipo=None, horas="8"):
        return servico.criar_acao(Acao(projeto=self.projeto, modulo=self.modulo, tipo=tipo or self.alterar,
                                       horas_previstas=Decimal(horas)), self.usuario)


class FeriadosEPrazoTestes(TestCase):
    def test_pascoa_e_moveis(self):
        self.assertEqual(calcular_pascoa(2026), date(2026, 4, 5))
        carregar_feriados(2026, 2026)
        self.assertTrue(Feriado.objects.filter(data=date(2026, 4, 3)).exists())   # Sexta-feira Santa
        self.assertTrue(Feriado.objects.filter(data=date(2026, 6, 4)).exists())   # Corpus Christi (DF)
        self.assertTrue(Feriado.objects.filter(data=date(2026, 11, 30)).exists())  # Dia do Evangélico (DF)
        self.assertFalse(Feriado.objects.filter(data=date(2026, 2, 17)).exists())  # Carnaval é ponto facultativo

    def test_prazo_pula_fim_de_semana_e_feriado(self):
        segunda = date(2026, 12, 14)
        self.assertEqual(calcular_fim_previsto(segunda, Decimal("10"), 8), date(2026, 12, 15))
        self.assertEqual(calcular_fim_previsto(date(2026, 12, 18), Decimal("16"), 8), date(2026, 12, 21))
        Feriado.objects.create(data=date(2026, 12, 21), descricao="x", abrangencia="OUTRA")
        self.assertEqual(calcular_fim_previsto(date(2026, 12, 18), Decimal("16"), 8), date(2026, 12, 22))


class ModuloTestes(BaseArgus):
    def montar(self, nome, linguagem="COBOL", **kw):
        m = Modulo(nome=nome, linguagem=lg(linguagem), titulo="t", **kw)
        m.full_clean()
        return m

    def test_regras_de_nome(self):
        with self.assertRaises(ValidationError):
            self.montar("SYS X01")
        with self.assertRaises(ValidationError):
            self.montar("SYS123456")  # 9 caracteres
        with self.assertRaises(ValidationError):
            self.montar("ABC001")  # sigla inexistente
        with self.assertRaises(ValidationError):
            self.montar("sys2583")  # duplicado ignorando caixa
        m = self.montar("sys0001")
        self.assertEqual((m.nome, m.sistema, m.plataforma.nome), ("SYS0001", self.sistema, "Alta"))

    def test_java_aceita_especiais_e_exige_sistema(self):
        with self.assertRaises(ValidationError):
            self.montar("com.app-Servico_1", linguagem="JAVA")
        self.montar("com.app-Servico_1", linguagem="JAVA", sistema=self.sistema)


class AcaoTestes(BaseArgus):
    def test_testar_cria_registro_de_teste(self):
        acao = self.nova_acao(self.testar)
        self.assertEqual(acao.registro_teste.status, RegistroTeste.Status.INCLUIDO)
        self.assertEqual(acao.registro_teste.horas_planejadas, Decimal("8"))

    def test_fluxo_suspender_somando_horas(self):
        acao = self.nova_acao(horas="16")
        with self.assertRaises(ValidationError):
            servico.alterar_status_acao(acao, A.EM_ANDAMENTO, self.usuario)  # sem analista
        acao = servico.alterar_status_acao(acao, A.EM_ANDAMENTO, self.usuario, analista=self.analista)
        self.assertEqual(acao.horas_dia_analista, 8)
        self.assertIsNotNone(acao.data_fim_prevista)
        with self.assertRaises(ValidationError):
            servico.alterar_status_acao(acao, A.SUSPENSO, self.usuario, horas="3")  # sem justificativa
        with self.assertRaises(ValidationError):
            servico.alterar_status_acao(acao, A.SUSPENSO, self.usuario, horas="1.3", justificativa="x")  # não múltiplo
        acao = servico.alterar_status_acao(acao, A.SUSPENSO, self.usuario, horas="3", justificativa="aguardando")
        acao = servico.alterar_status_acao(acao, A.EM_ANDAMENTO, self.usuario, analista=self.outro)
        self.assertEqual(acao.analista, self.outro)
        self.assertEqual(acao.horas_dia_analista, 4)
        acao = servico.alterar_status_acao(acao, A.CONCLUIDO, self.usuario, horas="5")
        self.assertEqual(acao.horas_gastas, Decimal("8"))
        self.assertIsNotNone(acao.data_conclusao)
        acao = servico.alterar_status_acao(acao, A.EM_ANDAMENTO, self.usuario, justificativa="reabrir")
        self.assertIsNone(acao.data_conclusao)
        self.assertEqual(acao.historico.count(), 6)  # inclusão + 5 trocas

    def test_suspenso_volta_para_pendente_zerando_timebox(self):
        acao = servico.alterar_status_acao(self.nova_acao(), A.EM_ANDAMENTO, self.usuario, analista=self.analista)
        acao = servico.alterar_status_acao(acao, A.SUSPENSO, self.usuario, horas="2", justificativa="x")
        acao = servico.alterar_status_acao(acao, A.PENDENTE, self.usuario)
        self.assertIsNone(acao.analista)
        self.assertIsNone(acao.data_fim_prevista)
        self.assertEqual(acao.horas_gastas, Decimal("2"))

    def test_bloqueio_so_retoma_mesmo_analista_e_modulo_unico(self):
        acao = servico.alterar_status_acao(self.nova_acao(), A.EM_ANDAMENTO, self.usuario, analista=self.analista)
        segunda = self.nova_acao(self.testar)
        with self.assertRaises(ValidationError):
            servico.alterar_status_acao(segunda, A.EM_ANDAMENTO, self.usuario, analista=self.outro)
        acao = servico.alterar_status_acao(acao, A.BLOQUEADO, self.usuario, horas="0", justificativa="dúvida")
        with self.assertRaises(ValidationError):
            servico.alterar_status_acao(acao, A.EM_ANDAMENTO, self.usuario, analista=self.outro)
        servico.alterar_status_acao(acao, A.EM_ANDAMENTO, self.usuario)


class TestePacoteInspecaoTestes(BaseArgus):
    def test_teste_iniciado_exige_responsavel_e_indicador(self):
        acao = self.nova_acao(self.testar)
        teste = acao.registro_teste
        with self.assertRaises(ValidationError):
            servico.alterar_status_teste(teste, RegistroTeste.Status.INICIADO, self.usuario)
        teste = servico.alterar_status_teste(teste, RegistroTeste.Status.INICIADO, self.usuario, analista=self.analista)
        teste.cobertura_nova, teste.cobertura_total, teste.scripts_codificados, teste.scripts_ok = 85, 75, 8, 8
        teste.save()
        self.assertEqual(teste.indicador, "verde")
        self.assertIsNotNone(teste.data_atualizacao_cobertura)
        # "Acima de": exatamente no mínimo (84 / 74) ainda não é satisfatório.
        teste.cobertura_total = 74
        self.assertEqual(teste.indicador, "vermelho")
        teste.cobertura_total, teste.cobertura_nova = 75, 84
        self.assertEqual(teste.indicador, "vermelho")
        teste.cobertura_nova = 84.01
        self.assertEqual(teste.indicador, "verde")
        with self.assertRaises(ValidationError):
            servico.alterar_status_teste(teste, RegistroTeste.Status.SUSPENSO, self.usuario)

    def test_pacote_so_aceita_modulo_com_acao(self):
        dados = {"numero_requisicao": "REQ1", "sistema": self.sistema.pk, "modulos": [self.modulo.pk]}
        self.assertFalse(PacoteForm(dados).is_valid())
        self.nova_acao()
        form = PacoteForm({**dados, "data_prevista_implantacao": "2026-12-20"})
        self.assertFalse(form.is_valid())  # horário obrigatório com data
        self.assertTrue(PacoteForm(dados).is_valid())

    def test_inspecao_exige_acao_e_pacote_para_ccm(self):
        inspecao = Inspecao(projeto=self.projeto, modulo=self.modulo)
        with self.assertRaises(ValidationError):
            inspecao.full_clean()
        self.nova_acao()
        inspecao.full_clean()
        inspecao.save()
        with self.assertRaises(ValidationError):
            servico.alterar_status_inspecao(inspecao, Inspecao.Status.PENDENTE_CCM, self.usuario)
        servico.alterar_status_inspecao(inspecao, Inspecao.Status.DISPONIVEL_HOMOLOGAR, self.usuario)
        with self.assertRaises(ValidationError):
            servico.alterar_status_inspecao(inspecao, Inspecao.Status.EM_ANDAMENTO, self.usuario)  # retrocesso sem motivo


class TelasTestes(TestCase):
    """Fumaça: todas as telas abrem com os dados de demonstração."""

    def test_telas_abrem(self):
        usuario = get_user_model().objects.create_superuser("admin", "a@a.com", "senha-forte-123")
        call_command("inicializar_argus", verbosity=0)
        call_command("carregar_exemplo", verbosity=0)
        self.client.force_login(usuario)
        acao, teste = Acao.objects.first(), RegistroTeste.objects.first()
        urls = ["painel", "inspecoes", "acoes", "testes", "pacotes", "modulos", "projetos", "analistas",
                "inspecao_nova", "acao_nova", "modulo_novo", "pacote_novo", "projeto_novo", "analista_novo"]
        for nome in urls:
            self.assertEqual(self.client.get(reverse(f"argus:{nome}")).status_code, 200, nome)
        inspecao = Inspecao.objects.first()
        for nome, pk in (("acao", acao.pk), ("teste", teste.pk), ("inspecao", inspecao.pk),
                         ("pacote", Pacote.objects.first().pk), ("modulo", Modulo.objects.first().pk),
                         ("projeto", Projeto.objects.first().pk), ("inspecao_editar", inspecao.pk), ("acao_editar", acao.pk)):
            self.assertEqual(self.client.get(reverse(f"argus:{nome}", args=[pk])).status_code, 200, nome)
        csv = self.client.get(reverse("argus:inspecoes") + "?formato=csv")
        self.assertIn("SYS2583", csv.content.decode("utf-8-sig"))
        # Transições pelas telas (POST) gravam histórico.
        inspecao = Inspecao.objects.first()
        self.client.post(reverse("argus:inspecao_revisar", args=[inspecao.pk]), {"status": "DISPONIVEL_HOMOLOGAR"})
        inspecao.refresh_from_db()
        self.assertEqual(inspecao.status, "DISPONIVEL_HOMOLOGAR")
        pendente = Acao.objects.filter(status=A.PENDENTE).first()
        self.client.post(reverse("argus:acao_status", args=[pendente.pk]),
                         {"status": "EM_ANDAMENTO", "analista": Analista.objects.first().pk})
        pendente.refresh_from_db()
        self.assertEqual(pendente.status, A.EM_ANDAMENTO)
        resposta = self.client.post(reverse("argus:modulo_novo"), {"nome": "xyz 1", "linguagem": lg("COBOL").pk, "titulo": "t"})
        self.assertContains(resposta, "não pode ter espaços")

    def test_login_obrigatorio(self):
        self.assertEqual(self.client.get(reverse("argus:painel")).status_code, 302)


class NiveisDeAcessoTestes(TestCase):
    """Regras de acesso por nível do analista vinculado (argus/acesso.py)."""

    @classmethod
    def setUpTestData(cls):
        call_command("inicializar_argus", verbosity=0)
        Usuario = get_user_model()
        cls.admin = Usuario.objects.create_superuser("admin", "a@a.com", "senha-forte-123")
        call_command("carregar_exemplo", verbosity=0)
        cls.sem_vinculo = Usuario.objects.create_user("consulta", password="senha-forte-123")
        cls.usuarios = {}
        for nivel in (1, 2, 3):
            u = Usuario.objects.create_user(f"nivel{nivel}", password="senha-forte-123")
            cls.usuarios[nivel] = u
        # Nível 3 é o analista Carlos dos dados de demonstração (dono de ações e testes).
        cls.carlos = Analista.objects.get(nome="Carlos Almeida")
        cls.carlos.usuario, cls.carlos.nivel_acesso = cls.usuarios[3], 3
        cls.carlos.save()
        for nivel in (1, 2):
            Analista.objects.create(nome=f"Pessoa {nivel}", cargo="Analista", usuario=cls.usuarios[nivel], nivel_acesso=nivel)

    def entrar(self, usuario):
        self.client.force_login(usuario)

    def abre(self, nome, *args):
        return self.client.get(reverse(f"argus:{nome}", args=args)).status_code == 200

    def test_sem_vinculo_so_consulta_inspecoes_e_acoes(self):
        self.entrar(self.sem_vinculo)
        resposta = self.client.get(reverse("argus:painel"))
        self.assertTemplateUsed(resposta, "argus/painel_consulta.html")
        self.assertTrue(self.abre("inspecoes") and self.abre("acoes") and self.abre("acao", Acao.objects.first().pk))
        for nome in ("testes", "pacotes", "modulos", "projetos", "analistas", "acao_nova", "inspecao_nova"):
            self.assertFalse(self.abre(nome), nome)
        inspecao = Inspecao.objects.first()
        self.client.post(reverse("argus:inspecao_revisar", args=[inspecao.pk]), {"status": "DISPONIVEL_HOMOLOGAR"})
        inspecao.refresh_from_db()
        self.assertEqual(inspecao.status, "EM_ANDAMENTO")

    def test_nivel_1_tem_tudo(self):
        self.entrar(self.usuarios[1])
        for nome in ("analistas", "analista_novo", "acao_nova", "modulo_novo", "pacote_novo", "projeto_novo"):
            self.assertTrue(self.abre(nome), nome)
        self.assertTrue(self.abre("analista_editar", self.carlos.pk))

    def test_nivel_2_sem_cadastro_de_analistas(self):
        self.entrar(self.usuarios[2])
        self.assertFalse(self.abre("analista_novo"))
        self.assertFalse(self.abre("analista_editar", self.carlos.pk))
        lista = self.client.get(reverse("argus:analistas"))
        self.assertNotContains(lista, "ID funcional")
        self.assertContains(lista, "Horas/dia")
        for nome in ("acao_nova", "modulo_novo", "pacote_novo", "projeto_novo", "inspecao_nova"):
            self.assertTrue(self.abre(nome), nome)

    def test_nivel_3_edita_so_o_que_e_dele(self):
        self.entrar(self.usuarios[3])
        self.assertFalse(self.abre("acao_nova"))
        self.assertTrue(self.abre("pacotes") and self.abre("projetos"))
        minha = Acao.objects.filter(analista=self.carlos).first()
        alheia = Acao.objects.exclude(analista=self.carlos).exclude(analista=None).first()
        self.assertTrue(self.abre("acao_editar", minha.pk))
        self.assertFalse(self.abre("acao_editar", alheia.pk))
        self.assertTrue(self.abre("acao", alheia.pk))  # consulta continua liberada
        # Reabrir a própria ação concluída: permitido; a de outro analista: negado.
        self.client.post(reverse("argus:acao_status", args=[alheia.pk]), {"status": "EM_ANDAMENTO", "justificativa": "x"})
        alheia.refresh_from_db()
        self.assertEqual(alheia.status, Acao.Status.CONCLUIDO)
        self.client.post(reverse("argus:acao_status", args=[minha.pk]), {"status": "EM_ANDAMENTO", "justificativa": "ajuste"})
        minha.refresh_from_db()
        self.assertEqual((minha.status, minha.analista), (Acao.Status.EM_ANDAMENTO, self.carlos))
        # Teste de outro analista: abre para consulta, mas não grava.
        teste_alheio = RegistroTeste.objects.exclude(analista=self.carlos).exclude(acao__analista=self.carlos).first()
        self.assertTrue(self.abre("teste", teste_alheio.pk))
        self.client.post(reverse("argus:teste", args=[teste_alheio.pk]), {"horas_planejadas": "9", "analista": teste_alheio.analista_id})
        teste_alheio.refresh_from_db()
        self.assertEqual(teste_alheio.horas_planejadas, Decimal("8"))
        # Inspeção: só a dos módulos em que ele atuou.
        minha_insp = Inspecao.objects.get(modulo__nome="SYS2583")
        alheia_insp = Inspecao.objects.get(modulo__nome="RTXPC028")
        self.assertTrue(self.abre("inspecao_editar", minha_insp.pk))
        self.assertFalse(self.abre("inspecao_editar", alheia_insp.pk))
        self.assertNotContains(self.client.get(reverse("argus:analistas")), "ID funcional")
        self.assertFalse(self.abre("analista_novo"))

    def test_analista_inativo_perde_o_nivel(self):
        self.carlos.ativo = False
        self.carlos.save()
        self.entrar(self.usuarios[3])
        self.assertFalse(self.abre("testes"))

    def test_padroes_e_edicao_por_nivel(self):
        from decimal import Decimal

        from argus.models import Configuracao

        config = Configuracao.obter()
        self.assertEqual((config.meta_cobertura_nova, config.meta_cobertura_total), (Decimal("84"), Decimal("74")))
        url = reverse("argus:parametros")
        # Nível 2 consulta, mas não grava.
        self.entrar(self.usuarios[2])
        self.assertTrue(self.abre("parametros"))
        self.client.post(url, {"meta_cobertura_nova": "50", "meta_cobertura_total": "50"})
        self.assertEqual(Configuracao.obter().meta_cobertura_nova, Decimal("84"))
        # Sem vínculo não abre.
        self.entrar(self.sem_vinculo)
        self.assertFalse(self.abre("parametros"))
        # Nível 1 grava.
        self.entrar(self.usuarios[1])
        self.client.post(url, {"meta_cobertura_nova": "85", "meta_cobertura_total": "75"})
        self.assertEqual(Configuracao.obter().meta_cobertura_total, Decimal("75"))


class RelatorioProjetoTestes(BaseArgus):
    """Dados e download do PDF de apoio do projeto (argus/servicos/relatorio.py)."""

    def setUp(self):
        from argus.servicos import relatorio

        self.relatorio = relatorio
        call_command("inicializar_argus", verbosity=0)

    def montar_cenario(self):
        self.outro_modulo = Modulo.objects.create(nome="SYS2584", linguagem=lg("COBOL"), titulo="Outro", sistema=self.sistema)
        dev = self.nova_acao()
        dev.analista, dev.status = self.analista, A.CONCLUIDO
        dev.save()
        teste = self.nova_acao(self.testar).registro_teste
        teste.analista, teste.status, teste.cobertura_nova, teste.cobertura_total = self.outro, "CONCLUIDO", 84, 80
        teste.save()
        # Ação invalidada e teste cancelado não geram pendência nem alerta.
        invalida = Acao.objects.create(projeto=self.projeto, modulo=self.outro_modulo, tipo=self.alterar, horas_previstas=1,
                                       status=A.INVALIDADO)
        cancelada = servico.criar_acao(Acao(projeto=self.projeto, modulo=self.outro_modulo, tipo=self.testar,
                                            horas_previstas=Decimal("1")), self.usuario)
        RegistroTeste.objects.filter(acao=cancelada).update(status="CANCELADO")
        Acao.objects.filter(pk=cancelada.pk).update(status=A.CANCELADO)
        insp = Inspecao.objects.create(projeto=self.projeto, modulo=self.modulo)
        pacote = Pacote.objects.create(numero_requisicao="REQ1", sistema=self.sistema, modulo_guia=self.modulo)
        pacote.modulos.set([self.outro_modulo, self.modulo])
        insp.pacote = pacote
        insp.save()
        return invalida

    def test_coleta_segue_as_regras_do_relatorio(self):
        self.montar_cenario()
        d = self.relatorio.coletar(self.projeto)
        # Cobertura nova exatamente no mínimo (84) não é "maior que": não satisfatório, com alerta.
        ativo = [t for t in d.testes if not t["cancelado"]]
        self.assertEqual(len(ativo), 1)
        self.assertFalse(ativo[0]["satisfatorio"])
        self.assertTrue(ativo[0]["atencao"])
        self.assertFalse([t for t in d.testes if t["cancelado"] and t["atencao"]])
        # Pendências: inspeção não implantada; ação do teste não concluída; invalidada/cancelada fora das ações abertas.
        self.assertEqual(d.inspecoes_pend, [("SYS2583", "Em andamento")])
        self.assertNotIn("SYS2584", [a[1] for a in d.acoes_pend if a[3] == "Invalidado"])
        # Pacote: guia primeiro na lista de módulos; sem data prevista.
        self.assertEqual(d.pacotes[0][3], ["SYS2583", "SYS2584"])
        self.assertIsNone(d.pacotes[0][4])
        self.assertEqual([e[0] for e in d.equipe], ["Maria"])

    def test_nome_do_arquivo_remove_caracteres_do_windows(self):
        from datetime import datetime

        p = Projeto(numero_identificador="HU/12", titulo='Ajuste: "juros" <novo>?')
        self.assertEqual(self.relatorio.nome_arquivo(p, datetime(2026, 12, 16, 9, 5)), "HU12 - Ajuste juros novo - 2026-12-16_0905.pdf")

    def test_download_do_pdf_e_permissao(self):
        self.montar_cenario()
        self.client.force_login(self.usuario)
        r = self.client.get(reverse("argus:projeto_relatorio", args=[self.projeto.pk]))
        self.assertEqual(r.status_code, 200)
        conteudo = b"".join(r.streaming_content)
        self.assertTrue(conteudo.startswith(b"%PDF"))
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertIn(".pdf", r["Content-Disposition"])
        # Usuário sem vínculo com analista não abre projetos nem o relatório.
        self.client.force_login(get_user_model().objects.create_user("semvinculo", password="senha-forte-123"))
        self.assertNotEqual(self.client.get(reverse("argus:projeto_relatorio", args=[self.projeto.pk])).status_code, 200)


class PainelPorProjetoTestes(BaseArgus):
    """Filtro de projeto do painel e gráficos (argus/servicos/graficos.py)."""

    def montar(self):
        from datetime import datetime, timezone as tz

        call_command("inicializar_argus", verbosity=0)
        self.analista.nome = "<b>Maria</b>"  # nome com HTML: o SVG precisa escapar
        self.analista.save()
        outro_projeto = Projeto.objects.create(titulo="Outro", tipo=Projeto.Tipo.MVP, numero_identificador="HU2")
        Acao.objects.create(projeto=outro_projeto, modulo=self.modulo, tipo=self.alterar, horas_previstas=1)
        a1, a2 = self.nova_acao(), self.nova_acao(self.testar)
        for acao, ini, fim, status in ((a1, datetime(2026, 12, 1, 12, tzinfo=tz.utc), datetime(2026, 12, 4, 12, tzinfo=tz.utc), A.CONCLUIDO),
                                       (a2, datetime(2026, 12, 3, 12, tzinfo=tz.utc), None, A.EM_ANDAMENTO)):
            Acao.objects.filter(pk=acao.pk).update(analista=self.analista, data_inicio=ini, data_conclusao=fim, status=status)
        self.client.force_login(self.usuario)

    def test_filtro_restringe_contagens_e_mostra_graficos(self):
        self.montar()
        url = reverse("argus:painel")
        todos = self.client.get(url)
        self.assertIsNone(todos.context["graficos"])
        filtrado = self.client.get(url, {"projeto": self.projeto.pk})
        self.assertEqual(filtrado.context["projeto_sel"], self.projeto)
        contagem = {rotulo: n for rotulo, n, _ in filtrado.context["acoes_status"]}
        self.assertEqual(contagem["Pendente"], 0)  # a ação pendente do outro projeto ficou de fora
        self.assertEqual(contagem["Concluído"], 1)
        self.assertEqual(filtrado.context["graficos"]["concluidas"]["total"], 1)
        # Texto vindo do banco é escapado dentro do SVG.
        svg = str(filtrado.context["graficos"]["ocupacao"]["svg"])
        self.assertIn("&lt;b&gt;Maria", svg)
        self.assertNotIn("<b>Maria", svg)
        self.assertTrue(self.client.get(url, {"projeto": "abc"}).status_code == 200)
        self.assertTrue(self.client.get(url, {"projeto": "9999"}).status_code == 200)

    def test_ocupacao_do_analista_no_periodo(self):
        from argus.servicos import graficos

        self.montar()
        oc = graficos.ocupacao_analistas(self.projeto)
        self.assertEqual(oc["inicio"], date(2026, 12, 1))
        self.assertGreaterEqual(oc["fim"], date(2026, 12, 3))  # ação em curso vai até hoje
        self.assertEqual(oc["linhas"][0]["pct"], 100)  # sempre com ação em curso, em todos os dias úteis do período


# ---------------------------------------------------------------- importação em lote e ajuda


def _planilha(slug, linhas, csv_texto=None):
    """Arquivo de upload no formato do modelo: `linhas` = lista de dicts {chave da coluna: valor}."""
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from openpyxl import Workbook

    from argus.servicos import importacao

    colunas = importacao.ENTIDADES[slug].colunas
    if csv_texto is not None:
        return SimpleUploadedFile("carga.csv", csv_texto.encode("utf-8"), content_type="text/csv")
    wb = Workbook()
    ws = wb.active
    ws.title = "Dados"
    ws.append([c.cabecalho for c in colunas])
    for linha in linhas:
        ws.append([linha.get(c.chave) for c in colunas])
    buf = io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile("carga.xlsx", buf.getvalue(), content_type="application/octet-stream")


class ImportacaoTestes(BaseArgus):
    def setUp(self):
        self.client.force_login(self.usuario)

    def enviar(self, slug, linhas, **kw):
        return self.client.post(reverse("argus:importar_enviar", args=[slug]), {"arquivo": _planilha(slug, linhas, **kw)})

    def resultado(self):
        log = LogImportacao.objects.get(pk=self.client.session["argus_importacao_resultado"])
        return {i["n"]: i for i in log.detalhes}

    def test_modelos_marcam_obrigatorios_com_asterisco(self):
        import io

        from openpyxl import load_workbook

        from argus.servicos import importacao

        for slug, entidade in importacao.ENTIDADES.items():
            resposta = self.client.get(reverse("argus:importar_modelo", args=[slug]))
            self.assertEqual(resposta.status_code, 200)
            cabecalhos = [c.value for c in load_workbook(io.BytesIO(resposta.content))["Dados"][1]]
            self.assertEqual(cabecalhos, [c.cabecalho for c in entidade.colunas])
            self.assertTrue(all(h.endswith("*") == c.obrigatoria for h, c in zip(cabecalhos, entidade.colunas, strict=True)))
        csv_modelo = self.client.get(reverse("argus:importar_modelo", args=["modulos"]) + "?formato=csv")
        self.assertIn("Nome*;Linguagem*;Título*", csv_modelo.content.decode("utf-8-sig"))

    def test_modulos_ignora_existentes_e_aponta_erros(self):
        base = {"linguagem": "COBOL", "titulo": "Novo"}
        self.enviar("modulos", [
            {**base, "nome": "SYS0001"},                                            # linha 2: novo
            {**base, "nome": "sys2583"},                                            # 3: já existe (sem diferenciar caixa)
            {**base, "nome": "SYS0001"},                                            # 4: repetido no arquivo
            {**base, "nome": "ABC0001"},                                            # 5: sigla inexistente
            {"nome": "com.app-Servico", "linguagem": "JAVA", "titulo": "Svc"},      # 6: JAVA sem sistema
            {"nome": "com.app-Outro", "linguagem": "JAVA", "titulo": "Svc", "sistema": "SYS"},  # 7: ok
        ])
        r = self.resultado()
        self.assertEqual([r[n]["situacao"] for n in range(2, 8)], ["criado", "ignorado", "ignorado", "erro", "erro", "criado"])
        self.assertTrue(Modulo.objects.filter(nome="SYS0001", sistema=self.sistema).exists())
        total = Modulo.objects.count()
        self.enviar("modulos", [{**base, "nome": "SYS0001"}])  # repetir a carga não duplica
        self.assertEqual(Modulo.objects.count(), total)
        self.assertEqual(self.resultado()[2]["situacao"], "ignorado")

    def test_pacotes_chave_e_regras(self):
        self.nova_acao()  # o módulo SYS2583 passa a ter ação
        Modulo.objects.create(nome="SYS0002", linguagem=lg("COBOL"), titulo="Sem ação", sistema=self.sistema)
        ok = {"requisicao": "R1", "sistema": "SYS", "modulo_guia": "SYS2583", "modulos": "SYS2583"}
        self.enviar("pacotes", [
            ok,                                                         # 2: novo
            {**ok, "requisicao": "r1"},                                 # 3: já existe (requisição)
            {**ok, "requisicao": "R2", "data_prevista": "18/01/2027"},  # 4: data sem horário
            {**ok, "requisicao": "R3", "modulos": "SYS2583; SYS0002"},  # 5: módulo sem ação
            {**ok, "requisicao": "R4", "modulo_guia": "SYS0002"},       # 6: guia fora da lista
            {**ok, "requisicao": "R5", "data_prevista": "18/01/2027", "horario": "22:00"},  # 7: ok
        ])
        r = self.resultado()
        self.assertEqual([r[n]["situacao"] for n in range(2, 8)], ["criado", "ignorado", "erro", "erro", "erro", "criado"])
        pacote = Pacote.objects.get(numero_requisicao="R5")
        self.assertEqual((pacote.data_prevista_implantacao, pacote.modulos.count()), (date(2027, 1, 18), 1))

    def test_acoes_painel_vincula_analista_e_ignora_existente(self):
        linha = {"modulo": "SYS2583", "tipo": "Alterar", "horas": "4", "analista": "maria"}
        resposta = self.enviar("acoes", [
            linha,                                    # 2: novo, analista sugerido pela planilha
            {**linha, "tipo": "Testar"},              # 3: Testar tem importação própria
            {**linha, "modulo": "NAOEXISTE"},         # 4: módulo inexistente
            {**linha, "tipo": "Analisar", "analista": ""},  # 5: novo, sem analista (escolhido no painel)
        ])
        self.assertRedirects(resposta, reverse("argus:importar_painel", args=["acoes"]))
        painel = self.client.get(reverse("argus:importar_painel", args=["acoes"]))
        self.assertTrue(all(x["situacao"] == "erro" for x in painel.context["linhas"]))  # sem projeto escolhido
        # Sem projeto o painel não grava nada.
        self.client.post(reverse("argus:importar_painel", args=["acoes"]), {"acao": "importar", "analista_2": str(self.analista.pk)})
        self.assertEqual(Acao.objects.count(), 0)
        painel = self.client.post(reverse("argus:importar_painel", args=["acoes"]), {"acao": "aplicar", "projeto": str(self.projeto.pk)})
        linhas = {x["n"]: x for x in painel.context["linhas"]}
        self.assertEqual(linhas[2]["escolhido"], self.analista.pk)
        self.assertEqual([linhas[n]["situacao"] for n in (2, 3, 4, 5)], ["novo", "erro", "erro", "novo"])
        # "Aplicar a todas" só preenche as linhas vazias, sem gravar nada.
        aplicado = self.client.post(reverse("argus:importar_painel", args=["acoes"]),
                                    {"acao": "aplicar", "projeto": str(self.projeto.pk), "todos": str(self.outro.pk),
                                     "analista_2": str(self.analista.pk)})
        escolhidos = {x["n"]: x["escolhido"] for x in aplicado.context["linhas"]}
        self.assertEqual((escolhidos[2], escolhidos[5]), (self.analista.pk, self.outro.pk))
        self.assertEqual(Acao.objects.count(), 0)
        self.client.post(reverse("argus:importar_painel", args=["acoes"]),
                         {"acao": "importar", "projeto": str(self.projeto.pk),
                          "analista_2": str(self.analista.pk), "analista_5": str(self.outro.pk)})
        acoes = {a.tipo.codigo: a for a in Acao.objects.all()}
        self.assertEqual((acoes["ALTERAR"].analista, acoes["ANALISAR"].analista, acoes["ALTERAR"].status),
                         (self.analista, self.outro, "PENDENTE"))
        self.enviar("acoes", [linha])  # carga repetida: existente é ignorado
        painel = self.client.post(reverse("argus:importar_painel", args=["acoes"]), {"acao": "aplicar", "projeto": str(self.projeto.pk)})
        self.assertEqual(painel.context["linhas"][0]["situacao"], "existe")

    def test_testes_criam_acao_e_registro_com_os_dados(self):
        linha = {"modulo": "SYS2583", "horas": "8", "cobertura_nova": "91,5", "cobertura_total": "80,2",
                 "scripts_codificados": "20", "scripts_ok": "18", "pendencia": "Sim", "descricao_pendencia": "Falta massa"}
        self.enviar("testes", [
            linha,                                                                       # 2: novo (Incluído)
            {**linha, "modulo": "SYS9999"},                                              # 3: módulo inexistente
        ])
        self.client.post(reverse("argus:importar_painel", args=["testes"]), {"acao": "importar", "projeto": str(self.projeto.pk), "analista_2": str(self.analista.pk)})
        self.assertEqual(self.resultado()[2]["situacao"], "criado")
        teste = RegistroTeste.objects.get()
        self.assertEqual((teste.acao.tipo.codigo, teste.acao.status, teste.analista, teste.status), ("TESTAR", "PENDENTE", self.analista, "INCLUIDO"))
        self.assertEqual((teste.cobertura_nova, teste.cobertura_total, teste.scripts_ok, teste.pendencia),
                         (Decimal("91.50"), Decimal("80.20"), 18, True))
        self.assertEqual(teste.indicador, "vermelho")  # tem pendência
        # Já existe teste do módulo no projeto: ignorado.
        self.enviar("testes", [linha])
        reaplicado = self.client.post(reverse("argus:importar_painel", args=["testes"]), {"acao": "aplicar", "projeto": str(self.projeto.pk)})
        self.assertEqual(reaplicado.context["linhas"][0]["situacao"], "existe")

    def test_teste_iniciado_exige_analista_na_gravacao(self):
        linha = {"modulo": "SYS2583", "horas": "8", "status": "Iniciado", "data_inicio": "10/12/2026"}
        self.enviar("testes", [linha])
        painel = self.client.post(reverse("argus:importar_painel", args=["testes"]), {"acao": "aplicar", "projeto": str(self.projeto.pk)})
        self.assertTrue(painel.context["linhas"][0]["avisos"])  # na prévia: só um aviso
        self.client.post(reverse("argus:importar_painel", args=["testes"]), {"acao": "importar", "projeto": str(self.projeto.pk)})
        self.assertEqual(self.resultado()[2]["situacao"], "erro")
        self.assertEqual(RegistroTeste.objects.count(), 0)
        self.assertEqual(Acao.objects.count(), 0)  # transação por linha: nada ficou pela metade
        self.enviar("testes", [linha])
        self.client.post(reverse("argus:importar_painel", args=["testes"]), {"acao": "importar", "projeto": str(self.projeto.pk), "analista_2": str(self.outro.pk)})
        self.assertEqual(RegistroTeste.objects.get().status, "INICIADO")

    def test_log_registra_usuario_data_arquivo_e_projeto(self):
        self.enviar("modulos", [{"nome": "SYS0010", "linguagem": "COBOL", "titulo": "t"}, {"nome": "sys2583", "linguagem": "COBOL", "titulo": "t"}])
        log = LogImportacao.objects.get()
        self.assertEqual((log.usuario, log.usuario_nome, log.arquivo, log.tipo), (self.usuario, "admin", "carga.xlsx", "modulos"))
        self.assertEqual((log.incluidos, log.ignorados, log.erros), (1, 1, 0))
        self.assertIsNotNone(log.data_hora)
        resposta = self.client.get(reverse("argus:importar_resultado"))
        for texto in ("admin", "carga.xlsx", "Usuário", "Data e hora"):
            self.assertContains(resposta, texto)
        self.enviar("acoes", [{"modulo": "SYS2583", "tipo": "Alterar", "horas": "4"}])
        self.client.post(reverse("argus:importar_painel", args=["acoes"]), {"acao": "importar", "projeto": str(self.projeto.pk)})
        ultimo = LogImportacao.objects.first()
        self.assertEqual((ultimo.tipo, ultimo.projeto, ultimo.incluidos), ("acoes", self.projeto, 1))
        historico = self.client.get(reverse("argus:importar_historico"))
        self.assertContains(historico, "carga.xlsx")
        self.assertContains(historico, reverse("argus:importar_log", args=[log.pk]))
        self.assertContains(self.client.get(reverse("argus:importar_log", args=[log.pk])), "SYS0010")

    def test_leitura_csv_e_erros_de_arquivo(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        resposta = self.client.post(reverse("argus:importar_enviar", args=["modulos"]), {"arquivo": _planilha(
            "modulos", [], csv_texto="Nome*;Linguagem*;Título*\nSYS0007;COBOL;Via CSV\n")})
        self.assertRedirects(resposta, reverse("argus:importar_resultado"))
        self.assertTrue(Modulo.objects.filter(nome="SYS0007").exists())
        faltando = SimpleUploadedFile("x.csv", "Nome*;Linguagem*\nA;COBOL\n".encode(), content_type="text/csv")
        resposta = self.client.post(reverse("argus:importar_enviar", args=["modulos"]), {"arquivo": faltando}, follow=True)
        self.assertContains(resposta, "Colunas obrigatórias ausentes")
        invalido = SimpleUploadedFile("x.pdf", b"%PDF", content_type="application/pdf")
        resposta = self.client.post(reverse("argus:importar_enviar", args=["modulos"]), {"arquivo": invalido}, follow=True)
        self.assertContains(resposta, "Formato não aceito")

    def test_percentual_formatado_no_excel_e_data(self):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from openpyxl import Workbook

        from argus.servicos import importacao

        wb = Workbook()
        ws = wb.active
        ws.append([c.cabecalho for c in importacao.ENTIDADES["testes"].colunas])
        ws.append(["SYS2583", 8])
        celula = ws.cell(row=2, column=[c.chave for c in importacao.ENTIDADES["testes"].colunas].index("cobertura_nova") + 1)
        celula.value, celula.number_format = 0.915, "0.0%"
        buf = io.BytesIO()
        wb.save(buf)
        ws.cell(row=2, column=[c.chave for c in importacao.ENTIDADES["testes"].colunas].index("data_inicio") + 1).value = date(2026, 12, 10)
        buf = io.BytesIO()
        wb.save(buf)
        linhas = importacao.ler_arquivo(SimpleUploadedFile("t.xlsx", buf.getvalue()), importacao.ENTIDADES["testes"])
        self.assertEqual((linhas[0]["v"]["cobertura_nova"], linhas[0]["v"]["data_inicio"]), ("91.5", "2026-12-10"))


class ImportacaoPermissaoEAjudaTestes(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("inicializar_argus", verbosity=0)
        Usuario = get_user_model()
        cls.usuarios = {}
        for nivel in (1, 2, 3):
            u = Usuario.objects.create_user(f"n{nivel}", password="senha-forte-123")
            Analista.objects.create(nome=f"Analista {nivel}", cargo="A", usuario=u, nivel_acesso=nivel)
            cls.usuarios[nivel] = u
        cls.sem_vinculo = Usuario.objects.create_user("semv", password="senha-forte-123")

    def test_so_quem_inclui_registros_importa(self):
        for nivel, esperado in ((1, 200), (2, 302), (3, 302)):
            self.client.force_login(self.usuarios[nivel])
            self.assertEqual(self.client.get(reverse("argus:importar")).status_code, esperado, nivel)
            self.assertEqual(self.client.get(reverse("argus:importar_modelo", args=["acoes"])).status_code, esperado, nivel)
        self.client.force_login(self.usuarios[2])
        self.assertNotContains(self.client.get(reverse("argus:painel")), reverse("argus:importar"))
        for rota, args in (("importar_enviar", ["modulos"]), ("importar_painel", ["acoes"])):
            self.assertEqual(self.client.post(reverse(f"argus:{rota}", args=args)).status_code, 302, rota)
        self.client.force_login(self.usuarios[1])
        self.assertContains(self.client.get(reverse("argus:painel")), reverse("argus:importar"))
        self.client.force_login(self.usuarios[2])
        for rota in ("importar_historico", "importar_resultado"):
            self.assertEqual(self.client.get(reverse(f"argus:{rota}")).status_code, 302, rota)
        self.client.force_login(self.sem_vinculo)
        self.assertEqual(self.client.post(reverse("argus:importar_enviar", args=["modulos"])).status_code, 302)
        self.assertEqual(self.client.get(reverse("argus:importar_modelo", args=["inexistente"])).status_code, 404)
        self.client.force_login(self.usuarios[1])
        self.assertEqual(self.client.get(reverse("argus:importar_modelo", args=["inexistente"])).status_code, 404)

    def test_ajuda_abre_todas_as_secoes_busca_e_link_contextual(self):
        from argus import ajuda

        self.client.force_login(self.sem_vinculo)  # ajuda é de todos os usuários logados
        self.assertEqual(self.client.get(reverse("argus:ajuda")).status_code, 200)
        for secao in ajuda.SECOES:
            resposta = self.client.get(reverse("argus:ajuda_secao", args=[secao["slug"]]))
            self.assertEqual(resposta.status_code, 200, secao["slug"])
            self.assertContains(resposta, secao["titulo"])
        self.assertEqual(self.client.get(reverse("argus:ajuda_secao", args=["nao-existe"])).status_code, 404)
        achou = self.client.get(reverse("argus:ajuda"), {"q": "TIMEBOX"}).context["resultados"]
        self.assertIn("acoes", [s["slug"] for s, _ in achou])
        self.assertEqual(self.client.get(reverse("argus:ajuda"), {"q": "zzzqqq"}).context["resultados"], [])
        self.assertContains(self.client.get(reverse("argus:acoes")), reverse("argus:ajuda_secao", args=["acoes"]))
        self.assertContains(self.client.get(reverse("argus:ajuda_secao", args=["importacao"])), "Módulo guia")


class DominiosTestes(BaseArgus):
    """Linguagens, plataformas e tipos de ação são tabelas de domínio mantidas na Administração."""

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_dominios_semeados_pela_migracao(self):
        self.assertEqual(set(Linguagem.objects.filter(mainframe=True).values_list("nome", flat=True)), {"COBOL", "NATURAL", "JCL"})
        self.assertEqual(set(Linguagem.objects.filter(mainframe=False).values_list("nome", flat=True)), {"JAVA", "HTML"})
        self.assertEqual(Plataforma.objects.count(), 3)
        self.assertEqual(lg("COBOL").plataforma_padrao.nome, "Alta")

    def test_nova_linguagem_usa_as_regras_pela_marca_mainframe(self):
        db2 = Linguagem.objects.create(nome="DB2", mainframe=False)
        m = Modulo(nome="ALR.TAB_CLIENTE", linguagem=db2, titulo="Tabela", sistema=self.sistema)
        m.full_clean()  # nome livre
        rpg = Linguagem.objects.create(nome="RPG", mainframe=True, plataforma_padrao=Plataforma.objects.get(nome="Baixa estático"))
        with self.assertRaises(ValidationError):
            Modulo(nome="ALR.TAB", linguagem=rpg, titulo="t").full_clean()  # padrão mainframe: sem ponto
        m = Modulo(nome="sys0099", linguagem=rpg, titulo="t")
        m.full_clean()
        self.assertEqual((m.nome, m.sistema, m.plataforma.nome), ("SYS0099", self.sistema, "Baixa estático"))

    def test_formulario_oferece_so_ativos_mas_preserva_o_gravado(self):
        from argus.forms import ModuloForm

        lg("HTML").ativo = False
        Linguagem.objects.filter(nome="HTML").update(ativo=False)
        Plataforma.objects.filter(nome="Baixa estático").update(ativo=False)
        form = ModuloForm()
        self.assertNotIn("HTML", [str(x) for x in form.fields["linguagem"].queryset])
        self.assertNotIn("Baixa estático", [str(x) for x in form.fields["plataforma"].queryset])
        html = Modulo.objects.create(nome="pagina.html", linguagem=lg("HTML"), titulo="p", sistema=self.sistema)
        self.assertIn("HTML", [str(x) for x in ModuloForm(instance=html).fields["linguagem"].queryset])
        self.assertContains(self.client.get(reverse("argus:modulo_novo")), 'data-mainframe="1"')

    def test_linguagem_em_uso_nao_pode_ser_excluida(self):
        from django.db.models import ProtectedError

        with self.assertRaises(ProtectedError):
            lg("COBOL").delete()

    def test_administracao_abre_e_cadastra_dominios(self):
        for modelo in ("linguagem", "plataforma", "tipoacao"):
            self.assertEqual(self.client.get(f"/admin/argus/{modelo}/").status_code, 200, modelo)
        resposta = self.client.post("/admin/argus/linguagem/add/", {"nome": "PLSQL", "mainframe": "", "ordem": 60, "ativo": "on"})
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(Linguagem.objects.filter(nome="PLSQL").exists())
        self.client.post("/admin/argus/tipoacao/add/", {"codigo": "MODELAR", "nome": "Modelar", "escopo": "MODULO", "ordem": 90, "ativo": "on"})
        self.assertTrue(TipoAcao.objects.filter(codigo="MODELAR").exists())

    def test_tipo_testar_nao_se_exclui_nem_inativa(self):
        self.assertEqual(self.client.post(f"/admin/argus/tipoacao/{self.testar.pk}/delete/", {"post": "yes"}).status_code, 403)
        self.client.post(f"/admin/argus/tipoacao/{self.testar.pk}/change/", {"nome": "Testar", "ordem": 40})  # sem "ativo"
        self.testar.refresh_from_db()
        self.assertTrue(self.testar.ativo)

    def test_tipo_de_acao_inativo_some_do_formulario_e_da_importacao(self):
        from argus.forms import AcaoForm

        TipoAcao.objects.filter(codigo="LIBERAR").update(ativo=False)
        self.assertNotIn("Liberar", [t.nome for t in AcaoForm().fields["tipo"].queryset])
        from argus.servicos import importacao

        self.assertNotIn("liberar", importacao.Contexto().tipos)

    def test_importacao_usa_linguagens_cadastradas(self):
        Linguagem.objects.create(nome="DB2", mainframe=False)
        Linguagem.objects.filter(nome="HTML").update(ativo=False)
        self.client.post(reverse("argus:importar_enviar", args=["modulos"]), {"arquivo": _planilha("modulos", [
            {"nome": "ALR.TAB", "linguagem": "db2", "titulo": "T", "sistema": "SYS", "plataforma": "baixa estatico"},  # ok
            {"nome": "p.html", "linguagem": "HTML", "titulo": "T", "sistema": "SYS"},                                  # inativa
            {"nome": "x.y", "linguagem": "XYZ", "titulo": "T", "sistema": "SYS"},                                      # inexistente
        ])})
        log = LogImportacao.objects.get()
        self.assertEqual([i["situacao"] for i in log.detalhes], ["criado", "erro", "erro"])
        self.assertEqual(Modulo.objects.get(nome="ALR.TAB").plataforma.nome, "Baixa estático")
        import io

        from openpyxl import load_workbook

        modelo = load_workbook(io.BytesIO(self.client.get(reverse("argus:importar_modelo", args=["modulos"])).content))["Dados"]
        listas = [v.formula1 for v in modelo.data_validations.dataValidation]
        self.assertTrue(any("DB2" in f for f in listas))
        self.assertFalse(any("HTML" in f for f in listas))


class AcoesDoProjetoTestes(BaseArgus):
    """Ações sem módulo (RDM, testes de aceitação/integração): domínio por escopo, registro de teste sem cobertura."""

    def setUp(self):
        self.client.force_login(self.usuario)
        self.rdm = TipoAcao.objects.get(codigo="REGISTRAR_RDM")
        self.aceitacao = TipoAcao.objects.get(codigo="TESTAR_ACEITACAO")

    def acao_projeto(self, tipo, descricao):
        return servico.criar_acao(Acao(projeto=self.projeto, tipo=tipo, descricao=descricao, horas_previstas=Decimal("4")), self.usuario)

    def test_tipos_semeados_e_testar_marcado(self):
        self.assertTrue(self.testar.registra_teste and self.testar.mede_cobertura and not self.testar.e_do_projeto)
        self.assertTrue(self.rdm.e_do_projeto and not self.rdm.registra_teste)
        self.assertTrue(self.aceitacao.e_do_projeto and self.aceitacao.registra_teste and not self.aceitacao.mede_cobertura)

    def test_regras_de_modulo_por_escopo(self):
        with self.assertRaises(ValidationError):  # ação do projeto não aceita módulo
            Acao(projeto=self.projeto, modulo=self.modulo, tipo=self.rdm, descricao="x", horas_previstas=Decimal("1")).full_clean()
        with self.assertRaises(ValidationError):  # e exige descrição
            Acao(projeto=self.projeto, tipo=self.rdm, horas_previstas=Decimal("1")).full_clean()
        with self.assertRaises(ValidationError):  # ação de módulo exige módulo
            Acao(projeto=self.projeto, tipo=self.alterar, horas_previstas=Decimal("1")).full_clean()
        Acao(projeto=self.projeto, tipo=self.rdm, descricao="RDM da implantação", horas_previstas=Decimal("1")).full_clean()

    def test_varias_acoes_de_aceitacao_no_mesmo_projeto(self):
        a1 = self.acao_projeto(self.aceitacao, "Aceitação — fluxo de contratação")
        a2 = self.acao_projeto(self.aceitacao, "Aceitação — fluxo de cancelamento")
        self.assertEqual(RegistroTeste.objects.filter(acao__in=[a1, a2]).count(), 2)
        self.assertEqual(str(a1.alvo), "Projeto — Aceitação — fluxo de contratação")
        # Ações do projeto andam em paralelo (a exclusividade é por módulo).
        servico.alterar_status_acao(a1, A.EM_ANDAMENTO, self.usuario, analista=self.analista)
        servico.alterar_status_acao(a2, A.EM_ANDAMENTO, self.usuario, analista=self.outro)
        self.assertEqual(Acao.objects.filter(status=A.EM_ANDAMENTO, modulo__isnull=True).count(), 2)
        # RDM não cria registro de teste.
        self.assertFalse(RegistroTeste.objects.filter(acao=self.acao_projeto(self.rdm, "RDM da implantação")).exists())

    def test_indicador_do_teste_sem_cobertura(self):
        teste = RegistroTeste.objects.get(acao=self.acao_projeto(self.aceitacao, "Aceitação"))
        self.assertEqual(teste.indicador, "sem_dados")
        teste.scripts_codificados, teste.scripts_ok = 10, 9
        self.assertEqual(teste.indicador, "vermelho")
        teste.scripts_ok = 10
        self.assertEqual(teste.indicador, "verde")
        teste.pendencia = True
        self.assertEqual(teste.indicador, "vermelho")

    def test_formulario_do_teste_sem_cobertura_e_telas(self):
        from argus.forms import RegistroTesteForm

        teste = RegistroTeste.objects.get(acao=self.acao_projeto(self.aceitacao, "Aceitação"))
        self.assertNotIn("cobertura_nova", RegistroTesteForm(instance=teste).fields)
        unitario = RegistroTeste.objects.get(acao=self.nova_acao(self.testar))
        self.assertIn("cobertura_nova", RegistroTesteForm(instance=unitario).fields)
        for rota, args in (("acao", [teste.acao_id]), ("teste", [teste.pk]), ("testes", []), ("acoes", []), ("painel", []),
                           ("projeto", [self.projeto.pk])):
            self.assertEqual(self.client.get(reverse(f"argus:{rota}", args=args)).status_code, 200, rota)
        self.assertContains(self.client.get(reverse("argus:projeto", args=[self.projeto.pk])), "Ações do projeto (sem módulo)")
        self.assertContains(self.client.get(reverse("argus:inspecoes"), {"projeto": self.projeto.pk}), "Aceitação")

    def test_formulario_de_acao_aceita_acao_do_projeto(self):
        resposta = self.client.post(reverse("argus:acao_nova"), {
            "projeto": self.projeto.pk, "tipo": self.rdm.pk, "descricao": "RDM da implantação", "horas_previstas": "2"})
        self.assertEqual(resposta.status_code, 302)
        self.assertIsNone(Acao.objects.get(tipo=self.rdm).modulo)
        invalido = self.client.post(reverse("argus:acao_nova"), {"projeto": self.projeto.pk, "tipo": self.alterar.pk, "horas_previstas": "2"})
        self.assertEqual(invalido.status_code, 200)  # ação de módulo sem módulo volta com erro

    def test_relatorio_pdf_com_acoes_do_projeto(self):
        from argus.servicos import relatorio

        self.acao_projeto(self.rdm, "RDM da implantação")
        self.acao_projeto(self.aceitacao, "Aceitação — fluxo A")
        dados = relatorio.coletar(self.projeto)
        self.assertTrue(any(p[1].startswith("Projeto") for p in dados.acoes_pend))
        self.assertTrue(any(t["modulo"].startswith("Testar aceitação") and not t["mede_cobertura"] for t in dados.testes))
        self.assertEqual(self.client.get(reverse("argus:projeto_relatorio", args=[self.projeto.pk])).status_code, 200)

    def test_importacao_de_acoes_do_projeto(self):
        def enviar(linhas):
            self.client.post(reverse("argus:importar_enviar", args=["acoes"]), {"arquivo": _planilha("acoes", linhas)})
            return self.client.post(reverse("argus:importar_painel", args=["acoes"]), {"acao": "aplicar", "projeto": str(self.projeto.pk)})

        painel = enviar([
            {"tipo": "Registrar RDM", "horas": "2", "descricao": "RDM da implantação"},                          # 2: ok
            {"tipo": "Testar aceitação", "horas": "8", "descricao": "Fluxo A"},                                  # 3: ok
            {"tipo": "Testar aceitação", "horas": "8", "descricao": "Fluxo B"},                                  # 4: ok (outra descrição)
            {"tipo": "Testar aceitação", "horas": "8", "descricao": "Fluxo B"},                                  # 5: repetida no arquivo
            {"tipo": "Registrar RDM", "horas": "2"},                                                              # 6: sem descrição
            {"tipo": "Registrar RDM", "horas": "2", "modulo": "SYS2583", "descricao": "x"},                      # 7: com módulo
            {"tipo": "Alterar", "horas": "2"},                                                                    # 8: ação de módulo sem módulo
        ])
        self.assertEqual([x["situacao"] for x in painel.context["linhas"]], ["novo", "novo", "novo", "existe", "erro", "erro", "erro"])
        self.client.post(reverse("argus:importar_painel", args=["acoes"]), {"acao": "importar", "projeto": str(self.projeto.pk)})
        self.assertEqual(Acao.objects.filter(modulo__isnull=True).count(), 3)
        self.assertEqual(RegistroTeste.objects.count(), 2)  # os dois de aceitação
        painel = enviar([{"tipo": "Testar aceitação", "horas": "8", "descricao": "fluxo a"}])  # já existe (sem diferenciar caixa)
        self.assertEqual(painel.context["linhas"][0]["situacao"], "existe")

    def test_tipo_com_modulo_opcional_aceita_acao_sem_modulo(self):
        analisar = TipoAcao.objects.get(codigo="ANALISAR")
        self.assertEqual(analisar.escopo, "AMBOS")
        Acao(projeto=self.projeto, modulo=self.modulo, tipo=analisar, horas_previstas=Decimal("1")).full_clean()  # com módulo
        Acao(projeto=self.projeto, tipo=analisar, descricao="Modelagem da tabela DB2", horas_previstas=Decimal("1")).full_clean()  # sem
        with self.assertRaises(ValidationError):  # sem módulo exige descrição
            Acao(projeto=self.projeto, tipo=analisar, horas_previstas=Decimal("1")).full_clean()
        # Tipo de módulo sem módulo: a mensagem indica os tipos que aceitam ação sem módulo.
        with self.assertRaises(ValidationError) as erro:
            Acao(projeto=self.projeto, tipo=self.alterar, descricao="x", horas_previstas=Decimal("1")).full_clean()
        self.assertIn("Registrar RDM", str(erro.exception))
        self.assertIn("Analisar", str(erro.exception))
        # O administrador pode liberar qualquer tipo: Alterar passa a aceitar ação sem módulo.
        TipoAcao.objects.filter(pk=self.alterar.pk).update(escopo="AMBOS")
        Acao(projeto=self.projeto, tipo=TipoAcao.objects.get(pk=self.alterar.pk), descricao="x", horas_previstas=Decimal("1")).full_clean()
