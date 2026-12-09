// cliente do Stop Distribuído.
// fala com o servidor por WebSocket trocando JSON no formato
// {"type": ..., "data": {...}} (ver docs/PROTOCOLO.md).
"use strict";

const estado = {
  eu: null,
  sala: null,
  dono: null,
};

const protocoloWs = location.protocol === "https:" ? "wss" : "ws";
const ws = new WebSocket(`${protocoloWs}://${location.host}/ws`);

ws.addEventListener("open", () => {
  definirStatus("conectado");
  $("#botao-entrar").disabled = false;
});

ws.addEventListener("close", () => {
  definirStatus("desconectado");
  $("#botao-entrar").disabled = true;
  mostrarErro("Conexão com o servidor perdida. Recarregue a página.");
});

ws.addEventListener("message", (evento) => {
  const msg = JSON.parse(evento.data);
  const tratador = tratadores[msg.type];
  if (tratador) {
    tratador(msg.data);
  } else {
    console.warn("mensagem sem tratador:", msg.type, msg.data);
  }
});

function enviar(type, data = {}) {
  ws.send(JSON.stringify({ type, data }));
}

const tratadores = {
  bem_vindo(data) {
    estado.eu = data.voce;
    estado.sala = data.sala;
    $("#nome-sala").textContent = data.sala;
    mostrarTela("tela-lobby");
  },

  sala_atualizada(data) {
    estado.dono = data.dono;
    $("#estado-sala").textContent = data.estado;
    renderizarJogadores(data.jogadores);
  },

  erro(data) {
    mostrarErro(`${data.mensagem} (${data.codigo})`);
  },

  // TODO [Cliente] Formulário da rodada + botão STOP: rodada_iniciada, stop_acionado
  // TODO [Cliente] Tela de votação: votacao_iniciada, progresso
  // TODO [Cliente] Placar / resultado final: resultado_rodada, partida_encerrada
};

$("#form-entrada").addEventListener("submit", (evento) => {
  evento.preventDefault();
  esconderErro();
  enviar("entrar_sala", {
    nome: $("#campo-nome").value.trim(),
    sala: $("#campo-sala").value.trim(),
  });
});

function $(seletor) {
  return document.querySelector(seletor);
}

function mostrarTela(id) {
  document.querySelectorAll(".tela").forEach((tela) => {
    tela.hidden = tela.id !== id;
  });
}

function renderizarJogadores(jogadores) {
  const lista = $("#lista-jogadores");
  lista.replaceChildren();
  for (const nome of jogadores) {
    const item = document.createElement("li");
    item.textContent = nome;
    const marcas = [];
    if (nome === estado.dono) marcas.push("dono");
    if (nome === estado.eu) marcas.push("você");
    if (marcas.length) {
      const marcador = document.createElement("span");
      marcador.className = "marcador";
      marcador.textContent = ` (${marcas.join(", ")})`;
      item.append(marcador);
    }
    lista.append(item);
  }
}

function definirStatus(texto) {
  $("#status-conexao").textContent = texto;
}

function mostrarErro(texto) {
  const caixa = $("#erro");
  caixa.textContent = texto;
  caixa.hidden = false;
}

function esconderErro() {
  $("#erro").hidden = true;
}
