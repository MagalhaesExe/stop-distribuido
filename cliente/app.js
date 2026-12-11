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
    atualizarLobby(data);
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

$("#campo-modo").addEventListener("change", () => {
  const modo = $("#campo-modo").value;
  const campoLimite = $("#campo-limite");
  if (modo === "rodadas") {
    campoLimite.max = "22"; // letras não se repetem
    if (Number(campoLimite.value) > 22) campoLimite.value = "5";
  } else {
    campoLimite.removeAttribute("max");
    if (Number(campoLimite.value) < 10) campoLimite.value = "100";
  }
});

$("#form-config").addEventListener("submit", (evento) => {
  evento.preventDefault();
  esconderErro();
  const categorias = $("#campo-categorias").value
    .split("\n")
    .map((c) => c.trim())
    .filter(Boolean);
  enviar("iniciar_partida", {
    categorias,
    modo: $("#campo-modo").value,
    limite: Number.parseInt($("#campo-limite").value, 10),
  });
});

function atualizarLobby(data) {
  const souDono = estado.eu !== null && estado.eu === data.dono;
  const aguardando = data.estado === "AGUARDANDO";
  $("#form-config").hidden = !(souDono && aguardando);
  $("#aviso-espera").hidden = !(!souDono && aguardando);

  const suficientes = data.jogadores.length >= 2;
  $("#botao-iniciar").disabled = !suficientes;
  $("#dica-jogadores").hidden = suficientes;

  // se a partida foi cancelada por falta de jogadores, volta pro lobby
  if (aguardando && estado.eu !== null) {
    mostrarTela("tela-lobby");
  }
}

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
