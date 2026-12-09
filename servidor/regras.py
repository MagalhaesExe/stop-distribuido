"""regras do jogo (seção 6 do docs/PROTOCOLO.md).

funções puras: sem rede, sem asyncio, sem estado global. por isso dá pra
testar tudo em testes/test_regras.py sem subir o servidor.

formatos:
    respostas: {jogador: {categoria: str}}
    votos:     {votante: {jogador: {categoria: bool}}}   (True = válida)
    invalidas: {jogador: set(categoria)}
"""

import random

from . import config


def normalizar(texto: str) -> str:
    """forma canônica pra comparar respostas: minúsculas, sem acento, sem espaço nas pontas.

    ex.: "  São Paulo " -> "sao paulo". usada pra checar a letra e achar resposta repetida.

    TODO [Regras] Invalidar vazias / letra errada (parte 1: normalização)
    """
    raise NotImplementedError("TODO: normalizar")


def respostas_completas(respostas: dict, categorias: list[str]) -> bool:
    """true se todas as categorias têm resposta. é a condição pra apertar STOP."""
    return all(
        isinstance(respostas.get(c), str) and respostas[c].strip() for c in categorias
    )


def sortear_letra(usadas: set[str], rng: random.Random | None = None) -> str | None:
    """sorteia uma letra de config.LETRAS que ainda não saiu. None se acabaram.

    TODO [Servidor] Rodadas: sortear letra, estados da sala
    """
    raise NotImplementedError("TODO: sortear_letra")


def auto_invalidas(respostas: dict, letra: str) -> dict[str, set[str]]:
    """inválidas sem precisar de voto: vazias ou que não começam com a letra.

    TODO [Regras] Invalidar vazias / letra errada
    """
    raise NotImplementedError("TODO: auto_invalidas")


def apurar_votos(respostas: dict, votos: dict, automaticas: dict) -> dict[str, set[str]]:
    """inválidas finais: as automáticas + as que perderam na votação.

    inválida só se votos contra > votos a favor. empate, voto em branco e
    quem não votou contam como válida. voto na própria resposta é ignorado.

    TODO [Regras] Apurar votos (maioria)
    """
    raise NotImplementedError("TODO: apurar_votos")


def calcular_pontos(respostas: dict, invalidas: dict, categorias: list[str]) -> dict[str, dict[str, int]]:
    """pontos por jogador e categoria: 10 única, 5 repetida, 0 vazia ou inválida.

    "repetida" = outro jogador deu a mesma resposta depois do normalizar.

    TODO [Regras] Calcular pontos (10/5/0)
    """
    raise NotImplementedError("TODO: calcular_pontos")


def partida_terminou(modo: str, limite: int, rodada: int, placar: dict[str, int]) -> bool:
    """fim da partida, do jeito que o dono configurou.

    "rodadas": acaba quando rodada >= limite.
    "pontos":  acaba quando alguém chega em placar >= limite.

    TODO [Regras] Verificar fim da partida
    """
    raise NotImplementedError("TODO: partida_terminou")


def vencedores(placar: dict[str, int]) -> list[str]:
    """quem tem o maior placar. se empatar, volta todos os empatados.

    TODO [Regras] Verificar fim da partida
    """
    raise NotImplementedError("TODO: vencedores")
