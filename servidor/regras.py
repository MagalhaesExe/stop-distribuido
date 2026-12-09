"""regras do jogo (seção 6 do docs/PROTOCOLO.md).

funções puras: sem rede, sem asyncio, sem estado global. por isso dá pra
testar tudo em testes/test_regras.py sem subir o servidor.

formatos:
    respostas: {jogador: {categoria: str}}
    votos:     {votante: {jogador: {categoria: bool}}}   (True = válida)
    invalidas: {jogador: set(categoria)}
"""

import random
import unicodedata
from collections import Counter

from . import config


def normalizar(texto: str) -> str:
    """forma canônica pra comparar respostas: minúsculas, sem acento, sem espaço nas pontas.

    ex.: "  São Paulo " -> "sao paulo". usada pra checar a letra e achar resposta repetida.
    """
    # NFD separa "ã" em "a" + til; aí é só jogar fora as marcas
    decomposto = unicodedata.normalize("NFD", texto.strip().lower())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def respostas_completas(respostas: dict, categorias: list[str]) -> bool:
    """true se todas as categorias têm resposta. é a condição pra apertar STOP."""
    return all(
        isinstance(respostas.get(c), str) and respostas[c].strip() for c in categorias
    )


def sortear_letra(usadas: set[str], rng: random.Random | None = None) -> str | None:
    """sorteia uma letra de config.LETRAS que ainda não saiu. None se acabaram."""
    disponiveis = [l for l in config.LETRAS if l not in usadas]
    if not disponiveis:
        return None
    return (rng or random.Random()).choice(disponiveis)


def auto_invalidas(respostas: dict, letra: str) -> dict[str, set[str]]:
    """inválidas sem precisar de voto: vazias ou que não começam com a letra."""
    letra = normalizar(letra)
    # vazia cai junto: "".startswith("m") é False
    return {
        jogador: {cat for cat, texto in resp.items() if not normalizar(texto).startswith(letra)}
        for jogador, resp in respostas.items()
    }


def apurar_votos(respostas: dict, votos: dict, automaticas: dict) -> dict[str, set[str]]:
    """inválidas finais: as automáticas + as que perderam na votação.

    inválida só se votos contra > votos a favor. empate, voto em branco e
    quem não votou contam como válida. voto na própria resposta é ignorado.
    """
    invalidas = {j: set(automaticas.get(j, set())) for j in respostas}

    # eleitor = quem jogou a rodada. voto de fora de `respostas` nem é olhado
    for jogador, resp in respostas.items():
        eleitores = [v for v in respostas if v != jogador]
        for cat in resp:
            if cat in invalidas[jogador]:
                continue
            contra = sum(1 for v in eleitores if _voto(votos, v, jogador, cat) is False)
            # quem não votou (ou mandou lixo) conta a favor, então a_favor é o resto
            if contra > len(eleitores) - contra:
                invalidas[jogador].add(cat)

    return invalidas


def _voto(votos: dict, votante: str, jogador: str, cat: str):
    # vem do cliente: qualquer nível pode não ser dict
    cedula = votos.get(votante)
    do_jogador = cedula.get(jogador) if isinstance(cedula, dict) else None
    return do_jogador.get(cat) if isinstance(do_jogador, dict) else None


def calcular_pontos(respostas: dict, invalidas: dict, categorias: list[str]) -> dict[str, dict[str, int]]:
    """pontos por jogador e categoria: 10 única, 5 repetida, 0 vazia ou inválida.

    "repetida" = outro jogador deu a mesma resposta depois do normalizar.
    """
    pontos = {j: {} for j in respostas}
    for cat in categorias:
        validas = {
            j: normalizar(r.get(cat, ""))
            for j, r in respostas.items()
            if cat not in invalidas.get(j, set())
        }
        # só válida entra na contagem: copiar uma resposta anulada não rouba os 10 de ninguém
        contagem = Counter(v for v in validas.values() if v)
        for j in respostas:
            v = validas.get(j, "")
            pontos[j][cat] = 0 if not v else (10 if contagem[v] == 1 else 5)
    return pontos


def partida_terminou(modo: str, limite: int, rodada: int, placar: dict[str, int]) -> bool:
    """fim da partida, do jeito que o dono configurou.

    "rodadas": acaba quando rodada >= limite.
    "pontos":  acaba quando alguém chega em placar >= limite.
    """
    if modo == "rodadas":
        return rodada >= limite
    if modo == "pontos":
        return any(p >= limite for p in placar.values())
    raise ValueError(f"modo desconhecido: {modo}")


def vencedores(placar: dict[str, int]) -> list[str]:
    """quem tem o maior placar. se empatar, volta todos os empatados."""
    if not placar:
        return []
    maior = max(placar.values())
    return [j for j, p in placar.items() if p == maior]
