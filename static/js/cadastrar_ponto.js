
document.addEventListener("DOMContentLoaded", () => {

    // ELEMENTOS DO FORMULÁRIO

    const latitudeInput = document.getElementById("latitude");
    const longitudeInput = document.getElementById("longitude");

    const estadoSelect = document.getElementById("estado");
    const cidadeSelect = document.getElementById("cidade");
    const codigoIbgeInput = document.getElementById("codigo_ibge");

    const pesquisaLocal = document.getElementById("pesquisa-local");
    const botaoBuscar = document.getElementById("buscar-local");


    // CONTROLA AS CONSULTAS AO NOMINATIM

    let ultimaConsultaNominatim = 0;

    async function consultarNominatim(url) {

        const agora = Date.now();

        const espera = Math.max(
            0,
            1100 - (agora - ultimaConsultaNominatim)
        );

        if (espera > 0) {
            await new Promise(resolve => setTimeout(resolve, espera));
        }

        ultimaConsultaNominatim = Date.now();

        const resposta = await fetch(url);

        if (!resposta.ok) {
            throw new Error("Erro ao consultar o OpenStreetMap");
        }

        return resposta.json();
    }


    // NORMALIZA TEXTOS PARA COMPARAR NOMES

    function normalizarTexto(texto) {

        return texto
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .toLowerCase()
            .trim();
    }


    // CARREGA OS ESTADOS DO BRASIL

    const estadosCarregados = fetch(
        "https://servicodados.ibge.gov.br/api/v1/localidades/estados?orderBy=nome"
    )
        .then(resposta => {

            if (!resposta.ok) {
                throw new Error("Erro ao carregar estados");
            }

            return resposta.json();

        })
        .then(estados => {

            estados.forEach(estado => {

                const opcao = document.createElement("option");

                opcao.value = estado.sigla;
                opcao.textContent = estado.nome;

                estadoSelect.appendChild(opcao);

            });

            return estados;

        })
        .catch(() => {

            alert("Não foi possível carregar os estados.");

            return [];

        });


    // CARREGA AS CIDADES DE UM ESTADO

    async function carregarCidades(estadoSelecionado, cidadeDesejada = "") {

        cidadeSelect.innerHTML =
            '<option value="">Carregando cidades...</option>';

        cidadeSelect.disabled = true;

        if (!estadoSelecionado) {

            cidadeSelect.innerHTML =
                '<option value="">Selecione primeiro o estado</option>';

            return false;
        }

        try {

            const resposta = await fetch(
                `https://servicodados.ibge.gov.br/api/v1/localidades/estados/${estadoSelecionado}/municipios`
            );

            if (!resposta.ok) {
                throw new Error("Erro ao carregar cidades");
            }

            const cidades = await resposta.json();

            cidadeSelect.innerHTML =
                '<option value="">Selecione uma cidade</option>';

            cidades.forEach(cidade => {

                const opcao = document.createElement("option");

                opcao.value = cidade.nome;
                opcao.textContent = cidade.nome;
                opcao.dataset.codigoIbge = cidade.id;

                cidadeSelect.appendChild(opcao);

            });

            cidadeSelect.disabled = false;

            // SE FOI INFORMADA UMA CIDADE, TENTA SELECIONÁ-LA

            if (cidadeDesejada) {

                const cidadeEncontrada = cidades.find(cidade =>

                    normalizarTexto(cidade.nome) ===
                    normalizarTexto(cidadeDesejada)

                );

                if (cidadeEncontrada) {

                    cidadeSelect.value = cidadeEncontrada.nome;
                    sincronizarCodigoIbge();

                    return true;
                }
            }

            return false;

        } catch (erro) {

            cidadeSelect.innerHTML =
                '<option value="">Erro ao carregar cidades</option>';

            cidadeSelect.disabled = true;

            alert("Não foi possível carregar as cidades.");

            return false;
        }
    }

    function sincronizarCodigoIbge() {
        const opcaoSelecionada = cidadeSelect.selectedOptions[0];
        codigoIbgeInput.value = opcaoSelecionada
            ? opcaoSelecionada.dataset.codigoIbge || ""
            : "";
    }


    // QUANDO UM ESTADO FOR SELECIONADO MANUALMENTE

    estadoSelect.addEventListener("change", () => {

        codigoIbgeInput.value = "";
        carregarCidades(estadoSelect.value);

    });

    cidadeSelect.addEventListener("change", sincronizarCodigoIbge);


    // CRIA O MAPA

    const mapa = L.map("mapa-cadastro").setView(
        [-14.235, -51.9253],
        4
    );


    // ADICIONA O OPENSTREETMAP

    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {

        maxZoom: 19,

        attribution: "&copy; OpenStreetMap"

    }).addTo(mapa);


    // MARCADOR DA LOCALIZAÇÃO

    let marcador = null;


    // ATUALIZA O MAPA PELAS COORDENADAS

    function atualizarMapa() {

        const latitude = Number(latitudeInput.value);
        const longitude = Number(longitudeInput.value);

        if (
            latitudeInput.value === "" ||
            longitudeInput.value === "" ||
            latitude < -90 || latitude > 90 ||
            longitude < -180 || longitude > 180
        ) {
            return;
        }

        if (marcador) {
            mapa.removeLayer(marcador);
        }

        marcador = L.marker([latitude, longitude]).addTo(mapa);

        mapa.setView([latitude, longitude], 15);

        marcador.bindPopup("Localização selecionada!").openPopup();

    }


    latitudeInput.addEventListener("change", atualizarMapa);
    longitudeInput.addEventListener("change", atualizarMapa);


    // IDENTIFICA AUTOMATICAMENTE ESTADO E CIDADE

    let consultaLocalizacao = 0;

    async function preencherLocalizacao(latitude, longitude) {

        const consultaAtual = ++consultaLocalizacao;

        try {

            const url =
                `https://nominatim.openstreetmap.org/reverse?format=jsonv2&addressdetails=1&lat=${latitude}&lon=${longitude}`;

            const resultado = await consultarNominatim(url);

            if (consultaAtual !== consultaLocalizacao) {
                return;
            }

            if (!resultado.address) {
                alert("Não foi possível identificar esse endereço.");
                return;
            }

            const endereco = resultado.address;

            // IDENTIFICA O ESTADO

            const nomeEstado = endereco.state;

            if (!nomeEstado) {
                alert("Não foi possível identificar o estado desse local.");
                return;
            }

            const estados = await estadosCarregados;

            if (consultaAtual !== consultaLocalizacao) {
                return;
            }

            const estadoEncontrado = estados.find(estado =>

                normalizarTexto(estado.nome) ===
                normalizarTexto(nomeEstado)

            );

            if (!estadoEncontrado) {

                alert("Não foi possível identificar o estado na lista do IBGE.");

                return;
            }

            // IDENTIFICA A CIDADE

            const nomeCidade =
                endereco.city ||
                endereco.town ||
                endereco.village ||
                endereco.municipality;

            if (!nomeCidade) {

                estadoSelect.value = estadoEncontrado.sigla;

                await carregarCidades(estadoEncontrado.sigla);

                alert("Estado identificado, mas não foi possível identificar a cidade. Selecione-a manualmente.");

                return;
            }

            // PREENCHE O ESTADO E CARREGA AS CIDADES

            estadoSelect.value = estadoEncontrado.sigla;

            await carregarCidades(
                estadoEncontrado.sigla,
                nomeCidade
            );

            if (consultaAtual !== consultaLocalizacao) {
                return;
            }

            if (!cidadeSelect.value) {

                alert("Estado identificado! Não encontramos a cidade na lista do IBGE. Selecione-a manualmente.");

            } else {

                if (marcador) {
                    marcador.setPopupContent(
                        `${cidadeSelect.value} - ${estadoEncontrado.sigla}`
                    );
                }

            }

        } catch (erro) {

            if (consultaAtual === consultaLocalizacao) {

                alert(
                    "Não foi possível identificar a cidade e o estado. Você pode selecioná-los manualmente."
                );

            }

        }

    }


    // MARCA O LOCAL AO CLICAR NO MAPA

    mapa.on("click", evento => {

        const latitude = evento.latlng.lat;
        const longitude = evento.latlng.lng;

        latitudeInput.value = latitude.toFixed(6);
        longitudeInput.value = longitude.toFixed(6);

        if (marcador) {
            mapa.removeLayer(marcador);
        }

        marcador = L.marker([latitude, longitude]).addTo(mapa);

        marcador.bindPopup("Identificando localização...").openPopup();

        preencherLocalizacao(latitude, longitude);

    });


    // PESQUISA DE LOCALIZAÇÃO

    let resultadosPesquisa = [];


    // CRIA A LISTA DE RESULTADOS

    const listaResultados = document.createElement("select");

    listaResultados.style.width = "100%";
    listaResultados.style.padding = "12px";
    listaResultados.style.marginTop = "10px";
    listaResultados.style.display = "none";

    pesquisaLocal.parentElement.appendChild(listaResultados);


    // BUSCA UM LUGAR

    botaoBuscar.addEventListener("click", async () => {

        const busca = pesquisaLocal.value.trim();

        if (!busca) {

            alert("Digite o nome de um lugar!");

            return;
        }

        botaoBuscar.disabled = true;
        botaoBuscar.textContent = "Pesquisando...";

        try {

            const url =
                `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=5&countrycodes=br&q=${encodeURIComponent(busca)}`;

            const resultados = await consultarNominatim(url);

            resultadosPesquisa = resultados;

            listaResultados.innerHTML = "";

            if (resultados.length === 0) {

                alert("Nenhum lugar encontrado.");

                listaResultados.style.display = "none";

                return;
            }

            resultados.forEach((resultado, indice) => {

                const opcao = document.createElement("option");

                opcao.value = indice;
                opcao.textContent = resultado.display_name;

                listaResultados.appendChild(opcao);

            });

            listaResultados.style.display = "block";

            selecionarResultado(0);

        } catch (erro) {

            alert("Não foi possível realizar a pesquisa.");

        } finally {

            botaoBuscar.disabled = false;
            botaoBuscar.textContent = "Pesquisar";

        }

    });


    // SELECIONA UM RESULTADO

    function selecionarResultado(indice) {

        const lugar = resultadosPesquisa[indice];

        if (!lugar) return;

        const latitude = Number(lugar.lat);
        const longitude = Number(lugar.lon);

        latitudeInput.value = latitude.toFixed(6);
        longitudeInput.value = longitude.toFixed(6);

        atualizarMapa();

        preencherLocalizacao(latitude, longitude);

    }


    // QUANDO OUTRO RESULTADO FOR ESCOLHIDO

    listaResultados.addEventListener("change", () => {

        selecionarResultado(Number(listaResultados.value));

    });

});
