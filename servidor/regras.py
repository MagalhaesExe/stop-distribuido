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
    """Converte um texto para a forma canónica (minúsculas, sem acentos e sem espaços nas pontas).

    Parâmetros:
        texto (str): texto original a normalizar (ex.: "  São Paulo ").
    Retorno:
        str: texto normalizado (ex.: "sao paulo").
    """
    # NFD separa "ã" em "a" + til; aí é só jogar fora as marcas
    decomposto = unicodedata.normalize("NFD", texto.strip().lower())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def respostas_completas(respostas: dict, categorias: list[str]) -> bool:
    """Verifica se todas as categorias da partida possuem uma resposta não vazia.

    Parâmetros:
        respostas (dict): mapa de categoria para resposta submetida pelo jogador.
        categorias (list[str]): lista de categorias válidas na partida.
    Retorno:
        bool: True se todas as categorias estiverem preenchidas, False caso contrário.
    """
    return all(
        isinstance(respostas.get(c), str) and respostas[c].strip() for c in categorias
    )


def sortear_letra(usadas: set[str], rng: random.Random | None = None) -> str | None:
    """Sorteia uma letra disponível de config.LETRAS que ainda não tenha sido usada.

    Parâmetros:
        usadas (set[str]): conjunto de letras já sorteadas na partida.
        rng (random.Random | None): gerador aleatório opcional (útil para testes).
    Retorno:
        str | None: letra sorteada ou None caso não existam letras disponíveis.
    """
    disponiveis = [l for l in config.LETRAS if l not in usadas]
    if not disponiveis:
        return None
    return (rng or random.Random()).choice(disponiveis)


def auto_invalidas(respostas: dict, letra: str) -> dict[str, set[str]]:
    """Identifica respostas automaticamente inválidas (vazias ou que não começam pela letra da rodada).

    Parâmetros:
        respostas (dict): mapa {jogador: {categoria: str}} com as respostas da rodada.
        letra (str): letra sorteada para a rodada atual.
    Retorno:
        dict[str, set[str]]: mapa de jogador para o conjunto de categorias invalidadas automaticamente.
    """
    letra = normalizar(letra)
    # vazia cai junto: "".startswith("m") é False
    return {
        jogador: {cat for cat, texto in resp.items() if not normalizar(texto).startswith(letra)}
        for jogador, resp in respostas.items()
    }


def apurar_votos(respostas: dict, votos: dict, automaticas: dict) -> dict[str, set[str]]:
    """Determina as respostas inválidas finais combinando as automáticas com a votação por maioria simples.

    Parâmetros:
        respostas (dict): mapa {jogador: {categoria: str}} com as respostas da rodada.
        votos (dict): mapa {votante: {jogador: {categoria: bool}}} com os votos recebidos.
        automaticas (dict): mapa {jogador: set(categoria)} de respostas já invalidadas automaticamente.
    Retorno:
        dict[str, set[str]]: mapa de jogador para o conjunto final de categorias inválidas.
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
    """Obtém de forma segura o voto de um votante para a resposta de um jogador numa categoria.

    Parâmetros:
        votos (dict): estrutura completa de votos recebidos.
        votante (str): nome do jogador que votou.
        jogador (str): nome do jogador autor da resposta.
        cat (str): nome da categoria avaliada.
    Retorno:
        Any: valor booleano do voto ou None se o registo estiver ausente ou malformado.
    """
    # vem do cliente: qualquer nível pode não ser dict
    cedula = votos.get(votante)
    do_jogador = cedula.get(jogador) if isinstance(cedula, dict) else None
    return do_jogador.get(cat) if isinstance(do_jogador, dict) else None


def calcular_pontos(respostas: dict, invalidas: dict, categorias: list[str]) -> dict[str, dict[str, int]]:
    """Calcula a pontuação por jogador e categoria (10 única, 5 repetida, 0 vazia ou inválida).

    Parâmetros:
        respostas (dict): mapa {jogador: {categoria: str}} com as respostas da rodada.
        invalidas (dict): mapa {jogador: set(categoria)} com as respostas consideradas inválidas.
        categorias (list[str]): lista de categorias da partida.
    Retorno:
        dict[str, dict[str, int]]: mapa de jogador para categoria com os respetivos pontos.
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
    """Verifica se a condição de término configurada para a partida foi atingida.

    Parâmetros:
        modo (str): modo de jogo ("rodadas" ou "pontos").
        limite (int): número máximo de rodadas ou pontuação alvo para vencer.
        rodada (int): número da rodada atual já concluída.
        placar (dict[str, int]): pontuação acumulada por jogador.
    Retorno:
        bool: True se a partida tiver terminado, False caso contrário.
    """
    if modo == "rodadas":
        return rodada >= limite
    if modo == "pontos":
        return any(p >= limite for p in placar.values())
    raise ValueError(f"modo desconhecido: {modo}")


def vencedores(placar: dict[str, int]) -> list[str]:
    """Devolve a lista de jogadores com a pontuação mais elevada no placar.

    Parâmetros:
        placar (dict[str, int]): pontuação final acumulada por jogador.
    Retorno:
        list[str]: lista com o nome do vencedor ou dos jogadores empatados em primeiro lugar.
    """
    if not placar:
        return []
    maior = max(placar.values())