
document.addEventListener("DOMContentLoaded", () => {

    // ELEMENTOS DA PÁGINA
    const listaPontos = document.getElementById("lista-pontos");
    const totalPontos = document.getElementById("total-pontos");
    const mensagemVazia = document.getElementById("mensagem-vazia");
    const campoPesquisa = document.getElementById("pesquisa");
    const botaoFiltrar = document.getElementById("filtrar");
    const selectEstado = document.getElementById("estado");
    const selectCidade = document.getElementById("cidade");
    const selectCategoria = document.getElementById("categoria");
    const selectOrdenar = document.getElementById("ordenar");
    const botaoLimpar = document.getElementById("limpar-filtros");
    const mensagemIbge = document.getElementById("erro-ibge");
    const parametrosUrl = new URLSearchParams(window.location.search);
    campoPesquisa.value =
        parametrosUrl.get("nome") || parametrosUrl.get("cidade") || "";

    // RECEBER OS DESTINOS ENVIADOS PELO FLASK
    const dadosPontos = document.getElementById("dados-pontos");

    let pontosTuristicos = [];

    try {
        pontosTuristicos = JSON.parse(
            dadosPontos.dataset.pontos
        );
    } catch (erro) {
        console.error("Erro ao carregar os destinos:", erro);
    }

    // CARREGAR ESTADOS PELA API DO IBGE
    async function carregarEstados() {

        try {
            const resposta = await fetch(
                "https://servicodados.ibge.gov.br/api/v1/localidades/estados?orderBy=nome"
            );

            if (!resposta.ok) {
                throw new Error("Não foi possível carregar os estados.");
            }

            const estados = await resposta.json();

            estados.forEach((estado) => {
                const opcao = document.createElement("option");

                opcao.value = estado.sigla;
                opcao.textContent = `${estado.nome} (${estado.sigla})`;

                selectEstado.appendChild(opcao);
            });

            mensagemIbge.hidden = true;
            return estados;
        } catch (erro) {
            console.error("Erro ao carregar estados:", erro);
            mensagemIbge.textContent =
                "Não foi possível carregar os estados pelo IBGE. A busca por nome continua disponível.";
            mensagemIbge.hidden = false;
            return [];
        }
    }

    // CARREGAR CIDADES DO ESTADO SELECIONADO
    async function carregarCidades(siglaEstado) {

        selectCidade.innerHTML =
            '<option value="">Carregando cidades...</option>';

        selectCidade.disabled = true;

        try {
            const resposta = await fetch(
                `https://servicodados.ibge.gov.br/api/v1/localidades/estados/${siglaEstado}/municipios`
            );

            if (!resposta.ok) {
                throw new Error("Não foi possível carregar as cidades.");
            }

            const cidades = await resposta.json();

            selectCidade.innerHTML =
                '<option value="">Todas as cidades</option>';

            cidades.forEach((cidade) => {
                const opcao = document.createElement("option");

                opcao.value = cidade.nome;
                opcao.textContent = cidade.nome;

                selectCidade.appendChild(opcao);
            });

            selectCidade.disabled = false;
            mensagemIbge.hidden = true;

        } catch (erro) {
            console.error("Erro ao carregar cidades:", erro);

            selectCidade.innerHTML =
                '<option value="">Erro ao carregar cidades</option>';
            mensagemIbge.textContent =
                "Não foi possível carregar as cidades do IBGE. Tente novamente ou limpe os filtros.";
            mensagemIbge.hidden = false;
        }
    }

    // CARREGAR OS ESTADOS
    // ATUALIZAR CIDADES AO ESCOLHER UM ESTADO
    selectEstado.addEventListener("change", () => {

        const estado = selectEstado.value;

        if (estado) {
            carregarCidades(estado);
        } else {
            selectCidade.innerHTML =
                '<option value="">Todas as cidades</option>';

            selectCidade.disabled = true;
        }
    });

    // EXIBIR OS DESTINOS NA TELA
    function exibirDestinos(destinos) {

        listaPontos.innerHTML = "";

        totalPontos.textContent =
            `${destinos.length} ${destinos.length === 1 ? "local encontrado" : "locais encontrados"}`;

        mensagemVazia.style.display =
            destinos.length === 0 ? "block" : "none";

        destinos.forEach((ponto) => {

            const card = document.createElement("article");

            card.className = "destination-card";

            const imagem = document.createElement("img");
            imagem.alt = ponto.nome;
            imagem.className = "destination-image";
            if (ponto.foto_url && ponto.foto_fallback_url) {
                imagem.addEventListener("error", () => {
                    if (imagem.dataset.fallbackAttempted) {
                        return;
                    }
                    imagem.dataset.fallbackAttempted = "true";
                    imagem.src = ponto.foto_fallback_url;
                });
            }
            imagem.src = ponto.foto_url || ponto.foto_fallback_url;

            const linkImagem = document.createElement("a");
            linkImagem.href = `/destino/${ponto.id}`;
            linkImagem.className = "destination-image-link";
            linkImagem.appendChild(imagem);

            const informacoes = document.createElement("div");
            informacoes.className = "destination-info";

            const categoria = document.createElement("span");
            categoria.className = "destination-category";
            categoria.textContent = ponto.categoria || "Sem categoria";

            const titulo = document.createElement("h3");
            const linkTitulo = document.createElement("a");

            linkTitulo.href = `/destino/${ponto.id}`;
            linkTitulo.textContent = ponto.nome;

            titulo.appendChild(linkTitulo);

            const localizacao = document.createElement("p");
            localizacao.className = "destination-location";
            localizacao.textContent = `${ponto.cidade} - ${ponto.estado}`;

            const avaliacao = document.createElement("p");
            avaliacao.className = "destination-rating";
            avaliacao.textContent = Number(ponto.total_avaliacoes)
                ? `★ ${Number(ponto.media_estrelas).toFixed(1)} (${ponto.total_avaliacoes} avaliações)`
                : "Ainda sem avaliações";

            const linkDestino = document.createElement("a");
            linkDestino.href = `/destino/${ponto.id}`;
            linkDestino.className = "destination-link";
            linkDestino.textContent = "Conhecer destino →";

            informacoes.append(
                categoria,
                titulo,
                localizacao,
                avaliacao,
                linkDestino
            );

            card.append(linkImagem, informacoes);

            listaPontos.appendChild(card);
        });
    }

    // PESQUISAR DESTINOS
    function pesquisarDestinos() {

        const termo = campoPesquisa.value
            .trim()
            .toLocaleLowerCase("pt-BR");

        const estadoSelecionado = selectEstado.value;
        const cidadeSelecionada = selectCidade.value;
        const categoriaSelecionada = selectCategoria.value;

        const resultados = pontosTuristicos.filter((ponto) => {

            const nomeCorresponde = ponto.nome
                .toLocaleLowerCase("pt-BR")
                .includes(termo);

            const estadoCorresponde =
                !estadoSelecionado || ponto.estado === estadoSelecionado;

            const cidadeCorresponde =
                !cidadeSelecionada || ponto.cidade === cidadeSelecionada;
            const categoriaCorresponde =
                !categoriaSelecionada ||
                (ponto.categoria || "")
                    .split(",")
                    .some((nome) => nome.trim() === categoriaSelecionada);

            return nomeCorresponde &&
                estadoCorresponde &&
                cidadeCorresponde &&
                categoriaCorresponde;
        });

        const ordenadores = {
            recentes: (a, b) =>
                new Date(b.criado_em).getTime() - new Date(a.criado_em).getTime(),
            nome: (a, b) => a.nome.localeCompare(b.nome, "pt-BR"),
            avaliacao_desc: (a, b) =>
                Number(b.media_estrelas) - Number(a.media_estrelas) ||
                Number(b.total_avaliacoes) - Number(a.total_avaliacoes) ||
                a.nome.localeCompare(b.nome, "pt-BR"),
            avaliacao_asc: (a, b) =>
                Number(a.media_estrelas) - Number(b.media_estrelas) ||
                Number(a.total_avaliacoes) - Number(b.total_avaliacoes) ||
                a.nome.localeCompare(b.nome, "pt-BR")
        };
        resultados.sort(ordenadores[selectOrdenar.value] || ordenadores.recentes);

        exibirDestinos(resultados);
        atualizarMapa(resultados);
    }

    // BOTÃO DE PESQUISA
    botaoFiltrar.addEventListener("click", pesquisarDestinos);

    // PESQUISAR PRESSIONANDO ENTER
    campoPesquisa.addEventListener("keydown", (evento) => {

        if (evento.key === "Enter") {
            pesquisarDestinos();
        }
    });

    // LIMPAR FILTROS
    botaoLimpar.addEventListener("click", () => {

        campoPesquisa.value = "";
        selectEstado.value = "";
        selectCategoria.value = "";
        selectOrdenar.value = "recentes";

        selectCidade.innerHTML =
            '<option value="">Todas as cidades</option>';

        selectCidade.disabled = true;
        window.history.replaceState(null, "", window.location.pathname);

        exibirDestinos(pontosTuristicos);
        atualizarMapa(pontosTuristicos);
    });

    // INICIALIZAR MAPA
    const mapa = L.map("mapa").setView([-14.2, -51.9], 4);

    // MAPA DO OPENSTREETMAP
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "&copy; OpenStreetMap contributors"
    }).addTo(mapa);

    // MARCADORES
    const marcadores = L.layerGroup().addTo(mapa);

    // ATUALIZAR MAPA
    function atualizarMapa(destinos) {

        marcadores.clearLayers();

        destinos.forEach((ponto) => {

            const marcador = L.marker([
                Number(ponto.latitude),
                Number(ponto.longitude)
            ]);

            const popup = document.createElement("div");

            const nome = document.createElement("strong");
            nome.textContent = ponto.nome;

            const localizacao = document.createElement("p");
            localizacao.textContent =
                `${ponto.cidade} - ${ponto.estado}`;

            const link = document.createElement("a");
            link.href = `/destino/${ponto.id}`;
            link.textContent = "Conhecer destino";

            popup.append(nome, localizacao, link);

            marcador.bindPopup(popup);

            marcadores.addLayer(marcador);
        });
    }

    // MOSTRAR OS DESTINOS AO ABRIR A PÁGINA
    carregarEstados().then(async () => {
        const estado = parametrosUrl.get("uf");
        if (estado) {
            selectEstado.value = estado.toUpperCase();
            await carregarCidades(selectEstado.value);
        }

        const cidade = parametrosUrl.get("cidade");
        if (cidade) {
            selectCidade.value = cidade;
        }
        selectCategoria.value = parametrosUrl.get("categoria") || "";
        selectOrdenar.value = parametrosUrl.get("ordenar") || "recentes";
        pesquisarDestinos();
    });

});
