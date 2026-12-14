"""Testes das regras de negócio do Argus (rodar com: python manage.py test argus)."""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from argus.forms import PacoteForm
from argus.models import Acao, Analista, Feriado, Inspecao, Modulo, Pacote, Projeto, RegistroTeste, Sistema, TipoAcao
from argus.servicos import status as servico
from argus.servicos.feriados import calcular_pascoa, carregar_feriados
from argus.servicos.prazo import calcular_fim_previsto

A = Acao.Status


class BaseArgus(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_superuser("admin", "a@a.com", "senha-forte-123")
        cls.sistema = Sistema.objects.create(sigla="SYS", nome="Sistema")
        cls.analista = Analista.objects.create(nome="Maria", cargo="Analista", horas_dia=8)
        cls.outro = Analista.objects.create(nome="João", cargo="Analista", horas_dia=4)
        cls.projeto = Projeto.objects.create(titulo="P", tipo=Projeto.Tipo.MVP, numero_identificador="HU1")
        cls.modulo = Modulo.objects.create(nome="SYS2583", linguagem="COBOL", titulo="Mod", sistema=cls.sistema)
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
        m = Modulo(nome=nome, linguagem=linguagem, titulo="t", **kw)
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
        self.assertEqual((m.nome, m.sistema, m.plataforma), ("SYS0001", self.sistema, "ALTA"))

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
        teste.cobertura_nova, teste.cobertura_total, teste.scripts_codificados, teste.scripts_ok = 90, 90, 8, 8
        teste.save()
        self.assertEqual(teste.indicador, "verde")
        self.assertIsNotNone(teste.data_atualizacao_cobertura)
        teste.cobertura_total = 87
        self.assertEqual(teste.indicador, "vermelho")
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
        resposta = self.client.post(reverse("argus:modulo_novo"), {"nome": "xyz 1", "linguagem": "COBOL", "titulo": "t"})
        self.assertContains(resposta, "não pode ter espaços")

    def test_login_obrigatorio(self):
        self.assertEqual(self.client.get(reverse("argus:painel")).status_code, 302)
