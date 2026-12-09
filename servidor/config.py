"""parâmetros do servidor e do jogo. HOST e PORTA dá pra trocar por variável de ambiente (docker)."""

import os

# rede
HOST = os.environ.get("STOP_HOST", "0.0.0.0")
PORTA = int(os.environ.get("STOP_PORTA", "8080"))
HEARTBEAT_S = 20  # ping do WebSocket: detecta cliente que caiu sem fechar a conexão

# jogo
TEMPO_RODADA_S = 120
PRAZO_COLETA_S = 3
PRAZO_VOTACAO_S = 45
MIN_JOGADORES = 2
MIN_CATEGORIAS = 3
MAX_CATEGORIAS = 10
LETRAS = "ABCDEFGHIJLMNOPQRSTUVZ"  # sem K, W, X, Y
TAM_MAX_NOME = 20  # vale pro nome do jogador e da sala
TAM_MAX_CATEGORIA = 30
TAM_MAX_RESPOSTA = 50
