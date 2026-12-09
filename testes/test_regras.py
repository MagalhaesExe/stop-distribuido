"""testes das regras do jogo (servidor/regras.py).

rodar na raiz do projeto:
    python -m unittest discover testes -v

teste com @unittest.skip = regra ainda em TODO. implementou, apaga o skip.
"""

import random
import unittest

from servidor import config, regras


class TestNormalizar(unittest.TestCase):
    def test_minusculas_sem_acento_sem_espacos_nas_pontas(self):
        self.assertEqual(regras.normalizar("  São Paulo "), "sao paulo")

    def test_cedilha_e_til(self):
        self.assertEqual(regras.normalizar("MAÇÃ"), "maca")

    def test_vazia(self):
        self.assertEqual(regras.normalizar("   "), "")


class TestRespostasCompletas(unittest.TestCase):
    categorias = ["nome", "cor", "fruta"]

    def test_todas_preenchidas(self):
        r = {"nome": "Ana", "cor": "Azul", "fruta": "Abacaxi"}
        self.assertTrue(regras.respostas_completas(r, self.categorias))

    def test_categoria_so_com_espacos(self):
        r = {"nome": "Ana", "cor": "  ", "fruta": "Abacaxi"}
        self.assertFalse(regras.respostas_completas(r, self.categorias))

    def test_categoria_faltando(self):
        self.assertFalse(regras.respostas_completas({"nome": "Ana"}, self.categorias))


@unittest.skip("TODO [Servidor] Rodadas: sortear letra")
class TestSortearLetra(unittest.TestCase):
    def test_nao_repete(self):
        rng = random.Random(42)
        usadas = set()
        for _ in config.LETRAS:
            letra = regras.sortear_letra(usadas, rng)
            self.assertNotIn(letra, usadas)
            usadas.add(letra)
        self.assertIsNone(regras.sortear_letra(usadas, rng))

    def test_nunca_sorteia_k_w_x_y(self):
        for semente in range(50):
            self.assertNotIn(regras.sortear_letra(set(), random.Random(semente)), "KWXY")


@unittest.skip("TODO [Regras] Invalidar vazias / letra errada")
class TestAutoInvalidas(unittest.TestCase):
    def test_vazia_e_letra_errada(self):
        respostas = {
            "Ana": {"cor": "Marrom", "fruta": ""},
            "Bia": {"cor": "Azul", "fruta": "Maçã"},
        }
        self.assertEqual(
            regras.auto_invalidas(respostas, "M"),
            {"Ana": {"fruta"}, "Bia": {"cor"}},
        )

    def test_acento_na_primeira_letra(self):
        self.assertEqual(regras.auto_invalidas({"Ana": {"pais": "Áustria"}}, "A"), {"Ana": set()})


@unittest.skip("TODO [Regras] Apurar votos (maioria)")
class TestApurarVotos(unittest.TestCase):
    respostas = {"Ana": {"cor": "Magenta"}, "Bia": {"cor": "Marrom"}, "Caio": {"cor": "Mostarda"}}
    sem_auto = {"Ana": set(), "Bia": set(), "Caio": set()}

    def test_maioria_invalida(self):
        votos = {"Bia": {"Ana": {"cor": False}}, "Caio": {"Ana": {"cor": False}}}
        self.assertEqual(regras.apurar_votos(self.respostas, votos, self.sem_auto)["Ana"], {"cor"})

    def test_empate_conta_como_valida(self):
        votos = {"Bia": {"Ana": {"cor": False}}, "Caio": {"Ana": {"cor": True}}}
        self.assertEqual(regras.apurar_votos(self.respostas, votos, self.sem_auto)["Ana"], set())

    def test_voto_ausente_conta_como_valida(self):
        votos = {"Bia": {"Ana": {"cor": False}}}  # Caio não votou
        self.assertEqual(regras.apurar_votos(self.respostas, votos, self.sem_auto)["Ana"], set())

    def test_voto_na_propria_resposta_e_ignorado(self):
        votos = {"Ana": {"Ana": {"cor": False}}}
        self.assertEqual(regras.apurar_votos(self.respostas, votos, self.sem_auto)["Ana"], set())

    def test_automaticas_continuam_invalidas(self):
        auto = {"Ana": {"cor"}, "Bia": set(), "Caio": set()}
        self.assertEqual(regras.apurar_votos(self.respostas, {}, auto)["Ana"], {"cor"})


@unittest.skip("TODO [Regras] Calcular pontos (10/5/0)")
class TestCalcularPontos(unittest.TestCase):
    def test_unica_repetida_invalida(self):
        respostas = {
            "Ana": {"fruta": "Maçã", "cor": "Marrom"},
            "Bia": {"fruta": " maca", "cor": "Magenta"},
            "Caio": {"fruta": "Manga", "cor": "Mxyz"},
        }
        invalidas = {"Ana": set(), "Bia": set(), "Caio": {"cor"}}
        self.assertEqual(
            regras.calcular_pontos(respostas, invalidas, ["fruta", "cor"]),
            {
                "Ana": {"fruta": 5, "cor": 10},
                "Bia": {"fruta": 5, "cor": 10},
                "Caio": {"fruta": 10, "cor": 0},
            },
        )


@unittest.skip("TODO [Regras] Verificar fim da partida")
class TestFimDaPartida(unittest.TestCase):
    def test_modo_rodadas(self):
        self.assertFalse(regras.partida_terminou("rodadas", 3, 2, {"Ana": 50}))
        self.assertTrue(regras.partida_terminou("rodadas", 3, 3, {"Ana": 50}))

    def test_modo_pontos(self):
        self.assertFalse(regras.partida_terminou("pontos", 100, 9, {"Ana": 95, "Bia": 40}))
        self.assertTrue(regras.partida_terminou("pontos", 100, 9, {"Ana": 105, "Bia": 40}))

    def test_vencedores_com_empate(self):
        self.assertEqual(sorted(regras.vencedores({"Ana": 80, "Bia": 80, "Caio": 30})), ["Ana", "Bia"])


if __name__ == "__main__":
    unittest.main()
