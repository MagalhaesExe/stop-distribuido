"""testes da sala (servidor/sala.py) sem rede: o WebSocket é trocado por um falso
que só guarda o que seria enviado.

rodar na raiz do projeto:
    python -m unittest discover testes -v
"""

import asyncio
import json
import unittest
from unittest import mock

from servidor import config, protocolo
from servidor.protocolo import ErroProtocolo
from servidor.sala import Estado, Jogador, Sala

CONFIG_OK = {"categorias": ["nome", "cor", "fruta"], "modo": "rodadas", "limite": 3}


class WsFalso:
    def __init__(self):
        self.recebidas: list[dict] = []

    async def send_str(self, texto: str) -> None:
        self.recebidas.append(json.loads(texto))
        await asyncio.sleep(0)  # cede a vez, como a rede de verdade: é aí que as corridas aparecem

    def tipos(self) -> list[str]:
        return [m["type"] for m in self.recebidas]


class BaseSala(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sala = Sala("teste")
        self.ws = {}
        for nome in ("Ana", "Bia"):
            self.ws[nome] = WsFalso()
            self.sala.adicionar(Jogador(nome, self.ws[nome]))

    async def asyncTearDown(self):
        self.sala._cancelar_prazo()

    async def assertErro(self, codigo, corrotina):
        with self.assertRaises(ErroProtocolo) as ctx:
            await corrotina
        self.assertEqual(ctx.exception.codigo, codigo)


class TestIniciarPartida(BaseSala):
    async def test_inicia_primeira_rodada(self):
        await self.sala.iniciar_partida("Ana", CONFIG_OK)

        self.assertEqual(self.sala.estado, Estado.JOGANDO)
        self.assertEqual(self.sala.rodada, 1)
        self.assertIn(self.sala.letra, config.LETRAS)
        self.assertEqual(self.sala.placar, {"Ana": 0, "Bia": 0})
        self.assertIsNotNone(self.sala.prazo)
        for ws in self.ws.values():
            msg = next(m for m in ws.recebidas if m["type"] == protocolo.RODADA_INICIADA)
            self.assertEqual(msg["data"]["rodada"], 1)
            self.assertEqual(msg["data"]["letra"], self.sala.letra)
            self.assertEqual(msg["data"]["categorias"], ["nome", "cor", "fruta"])

    async def test_so_o_dono_inicia(self):
        await self.assertErro(protocolo.NAO_E_DONO, self.sala.iniciar_partida("Bia", CONFIG_OK))

    async def test_jogador_sozinho(self):
        await self.sala.remover("Bia")
        await self.assertErro(
            protocolo.JOGADORES_INSUFICIENTES, self.sala.iniciar_partida("Ana", CONFIG_OK)
        )

    async def test_configs_invalidas(self):
        invalidas = [
            {**CONFIG_OK, "categorias": ["nome", "cor"]},
            {**CONFIG_OK, "categorias": ["nome", "cor", "Cor "]},
            {**CONFIG_OK, "categorias": ["nome", "cor", "  "]},
            {**CONFIG_OK, "categorias": "nome,cor,fruta"},
            {**CONFIG_OK, "modo": "tempo"},
            {**CONFIG_OK, "limite": 0},
            {**CONFIG_OK, "limite": True},
            {**CONFIG_OK, "limite": "3"},
            {**CONFIG_OK, "limite": len(config.LETRAS) + 1},
        ]
        for data in invalidas:
            with self.subTest(data=data):
                await self.assertErro(protocolo.CONFIG_INVALIDA, self.sala.iniciar_partida("Ana", data))
                self.assertEqual(self.sala.estado, Estado.AGUARDANDO)

    async def test_modo_pontos_aceita_limite_alto(self):
        await self.sala.iniciar_partida("Ana", {**CONFIG_OK, "modo": "pontos", "limite": 500})
        self.assertEqual(self.sala.estado, Estado.JOGANDO)

    async def test_segundo_inicio_e_recusado(self):
        await self.sala.iniciar_partida("Ana", CONFIG_OK)
        await self.assertErro(protocolo.ESTADO_INVALIDO, self.sala.iniciar_partida("Ana", CONFIG_OK))
        self.assertEqual(self.sala.rodada, 1)


class TestProximaRodada(BaseSala):
    async def test_nova_letra_sem_repetir(self):
        await self.sala.iniciar_partida("Ana", CONFIG_OK)
        primeira = self.sala.letra
        self.sala.estado = Estado.RESULTADO  # atalho: votação ainda não existe

        await self.sala.proxima_rodada("Ana", {})

        self.assertEqual(self.sala.estado, Estado.JOGANDO)
        self.assertEqual(self.sala.rodada, 2)
        self.assertNotEqual(self.sala.letra, primeira)

    async def test_fora_do_resultado(self):
        await self.sala.iniciar_partida("Ana", CONFIG_OK)
        await self.assertErro(protocolo.ESTADO_INVALIDO, self.sala.proxima_rodada("Ana", {}))

    async def test_letras_acabaram_encerra_partida(self):
        await self.sala.iniciar_partida("Ana", {**CONFIG_OK, "modo": "pontos", "limite": 500})
        self.sala.letras_usadas = set(config.LETRAS)
        self.sala.placar = {"Ana": 40, "Bia": 30}
        self.sala.estado = Estado.RESULTADO

        await self.sala.proxima_rodada("Ana", {})

        self.assertEqual(self.sala.estado, Estado.AGUARDANDO)
        self.assertIsNone(self.sala.prazo)
        fim = next(m for m in self.ws["Bia"].recebidas if m["type"] == protocolo.PARTIDA_ENCERRADA)
        self.assertEqual(fim["data"]["vencedores"], ["Ana"])


class TestPrazo(BaseSala):
    async def test_reagendar_dentro_do_proprio_prazo(self):
        # o caso que o `self.prazo = None` no _esperar evita. no jogo real a
        # "primeira fase" agenda a coleta e depois faz o broadcast do stop_acionado
        resto_rodou = asyncio.Event()

        async def segunda_fase():
            pass

        async def primeira_fase():
            self.sala._agendar(60, segunda_fase)
            await asyncio.sleep(0)  # se tivesse se cancelado, morreria aqui
            resto_rodou.set()

        self.sala._agendar(0, primeira_fase)
        await asyncio.wait_for(resto_rodou.wait(), timeout=1)
        self.assertFalse(self.sala.prazo.cancelled())

    async def test_tempo_esgotado_de_rodada_velha_e_ignorado(self):
        await self.sala.iniciar_partida("Ana", CONFIG_OK)
        self.sala.rodada = 2  # simula que já passou pra outra rodada
        await self.sala._tempo_esgotado(1)
        self.assertEqual(self.sala.estado, Estado.JOGANDO)
        self.assertNotIn(protocolo.STOP_ACIONADO, self.ws["Ana"].tipos())


def respostas_com(letra: str) -> dict:
    return {"respostas": {c: f"{letra}xxx" for c in CONFIG_OK["categorias"]}}


class BaseRodada(BaseSala):
    jogadores_extras = ()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        for nome in self.jogadores_extras:
            self.ws[nome] = WsFalso()
            self.sala.adicionar(Jogador(nome, self.ws[nome]))
        await self.sala.iniciar_partida("Ana", CONFIG_OK)
        self.letra = self.sala.letra

    def contar(self, nome: str, tipo: str) -> int:
        return self.ws[nome].tipos().count(tipo)


class TestStop(BaseRodada):
    async def test_stop_incompleto(self):
        data = respostas_com(self.letra)
        data["respostas"]["cor"] = "   "
        await self.assertErro(protocolo.STOP_INCOMPLETO, self.sala.receber_stop("Ana", data))
        self.assertEqual(self.sala.estado, Estado.JOGANDO)

    async def test_stop_valido(self):
        await self.sala.receber_stop("Bia", respostas_com(self.letra))

        self.assertEqual(self.sala.estado, Estado.COLETANDO)
        self.assertIn("Bia", self.sala.respostas)
        stop = next(m for m in self.ws["Ana"].recebidas if m["type"] == protocolo.STOP_ACIONADO)
        self.assertEqual(stop["data"], {"por": "Bia", "prazo_s": config.PRAZO_COLETA_S})

    async def test_dois_stops_juntos_um_ganha(self):
        await asyncio.gather(
            self.sala.receber_stop("Ana", respostas_com(self.letra)),
            self.sala.receber_stop("Bia", respostas_com(self.letra)),
        )
        for nome in ("Ana", "Bia"):
            self.assertEqual(self.contar(nome, protocolo.STOP_ACIONADO), 1)
        stop = next(m for m in self.ws["Bia"].recebidas if m["type"] == protocolo.STOP_ACIONADO)
        self.assertEqual(stop["data"]["por"], "Ana")
        # o stop da Bia virou envio de respostas, e com isso todo mundo enviou
        self.assertEqual(self.sala.estado, Estado.VOTANDO)
        self.assertEqual(self.sala.respostas["Bia"], respostas_com(self.letra)["respostas"])

    async def test_reenvio_de_quem_deu_stop_e_ignorado(self):
        await self.sala.receber_stop("Ana", respostas_com(self.letra))
        await self.sala.receber_respostas("Ana", {"respostas": {}})
        self.assertEqual(self.sala.respostas["Ana"], respostas_com(self.letra)["respostas"])
        self.assertEqual(self.sala.estado, Estado.COLETANDO)

    async def test_resposta_atrasada_e_ignorada_sem_erro(self):
        await asyncio.gather(
            self.sala.receber_stop("Ana", respostas_com(self.letra)),
            self.sala.receber_stop("Bia", respostas_com(self.letra)),
        )
        # o reenvio automático dos clientes chega com a votação já aberta
        await self.sala.receber_respostas("Bia", {"respostas": {}})
        self.assertEqual(self.sala.respostas["Bia"], respostas_com(self.letra)["respostas"])
        for nome in ("Ana", "Bia"):
            tipos = self.ws[nome].tipos()
            self.assertNotIn(protocolo.ERRO, tipos)
            # nada da coleta depois que a votação abriu
            depois = tipos[tipos.index(protocolo.VOTACAO_INICIADA):]
            self.assertNotIn(protocolo.PROGRESSO, depois)
            self.assertNotIn(protocolo.STOP_ACIONADO, depois)

    async def test_stop_fora_de_hora(self):
        self.sala.estado = Estado.VOTANDO
        await self.assertErro(
            protocolo.ESTADO_INVALIDO, self.sala.receber_stop("Ana", respostas_com(self.letra))
        )

    async def test_respostas_vindas_do_cliente_sao_limpas(self):
        await self.sala.receber_stop("Ana", respostas_com(self.letra))
        await self.sala.receber_respostas(
            "Bia", {"respostas": {"nome": 42, "cor": "  Azul  ", "intrusa": "x", "fruta": "M" * 999}}
        )
        self.assertEqual(
            self.sala.respostas["Bia"],
            {"nome": "", "cor": "Azul", "fruta": "M" * config.TAM_MAX_RESPOSTA},
        )

    async def test_respostas_sem_o_campo(self):
        await self.sala.receber_stop("Ana", respostas_com(self.letra))
        await self.assertErro(protocolo.MENSAGEM_INVALIDA, self.sala.receber_respostas("Bia", {}))


class TestColeta(BaseRodada):
    jogadores_extras = ("Caio",)

    async def test_progresso_e_votacao_quando_todos_enviam(self):
        await self.sala.receber_stop("Ana", respostas_com(self.letra))
        await self.sala.receber_respostas("Bia", respostas_com(self.letra))

        progresso = [m["data"] for m in self.ws["Caio"].recebidas if m["type"] == protocolo.PROGRESSO]
        self.assertEqual(progresso[-1], {"fase": "coleta", "concluidos": 2, "total": 3})
        self.assertEqual(self.sala.estado, Estado.COLETANDO)

        await self.sala.receber_respostas("Caio", respostas_com("Q" if self.letra != "Q" else "R"))
        self.assertEqual(self.sala.estado, Estado.VOTANDO)
        votacao = next(m for m in self.ws["Ana"].recebidas if m["type"] == protocolo.VOTACAO_INICIADA)
        self.assertEqual(votacao["data"]["auto_invalidas"]["Caio"], CONFIG_OK["categorias"])
        self.assertEqual(votacao["data"]["auto_invalidas"]["Ana"], [])

    async def test_ultimas_respostas_juntas_abrem_uma_votacao_so(self):
        await self.sala.receber_stop("Ana", respostas_com(self.letra))
        await asyncio.gather(
            self.sala.receber_respostas("Bia", respostas_com(self.letra)),
            self.sala.receber_respostas("Caio", respostas_com(self.letra)),
        )
        for nome in ("Ana", "Bia", "Caio"):
            self.assertEqual(self.contar(nome, protocolo.VOTACAO_INICIADA), 1)

    async def test_prazo_da_coleta(self):
        with mock.patch.object(config, "PRAZO_COLETA_S", 0.01):
            await self.sala.receber_stop("Ana", respostas_com(self.letra))
            await asyncio.sleep(0.05)
        self.assertEqual(self.sala.estado, Estado.VOTANDO)
        vazias = {c: "" for c in CONFIG_OK["categorias"]}
        self.assertEqual(self.sala.respostas["Bia"], vazias)
        self.assertEqual(self.sala.automaticas["Bia"], set(CONFIG_OK["categorias"]))

    async def test_quem_caiu_sai_da_votacao(self):
        await self.sala.receber_stop("Ana", respostas_com(self.letra))
        await self.sala.receber_respostas("Caio", respostas_com(self.letra))
        await self.sala.remover("Caio")
        await self.sala._coleta_esgotada(self.sala.rodada)
        self.assertEqual(set(self.sala.respostas), {"Ana", "Bia"})


class TestTempoDaRodada(BaseSala):
    async def test_tempo_acaba_e_servidor_da_stop(self):
        with mock.patch.object(config, "TEMPO_RODADA_S", 0.01):
            await self.sala.iniciar_partida("Ana", CONFIG_OK)
            await asyncio.sleep(0.05)
        self.assertEqual(self.sala.estado, Estado.COLETANDO)
        stop = next(m for m in self.ws["Bia"].recebidas if m["type"] == protocolo.STOP_ACIONADO)
        self.assertIsNone(stop["data"]["por"])


if __name__ == "__main__":
    unittest.main()
